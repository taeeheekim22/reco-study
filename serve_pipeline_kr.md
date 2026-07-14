# SERVE 파이프라인 상세 설명
### candidate_generation → filtering → ranking → reranking → postprocessing

`executor.py`가 `config/pipeline.yaml`을 읽어 이 5개 스테이지 인스턴스를 서버 기동 시 한 번만
만들어 두고, 요청이 들어올 때마다 빈 `CandidateSet`에서 시작해 이 순서대로 통과시킨다. 각
스테이지는 `run(candidates: CandidateSet, ctx: RequestContext) -> CandidateSet` 계약을
따르며, 스테이지를 통과할 때마다 `ctx.stage_latencies_ms`에 소요 시간이, `stage_trace`에
스테이지 이름이 누적된다. 마지막 스테이지(postprocessing)를 나온 결과를 executor가
`truncate(ctx.k)`로 자르는데, 여기서 재정렬을 하지 않는 것이 중요하다 — 이유는 아래
postprocessing 절에서 설명한다.

**(업데이트)** `Executor`가 `DslConfigStore`를 주입받아 만들어진 경우, 스테이지를 "서버
기동 시 한 번만" 만드는 것은 여전히 맞지만 그게 끝이 아니다 — Redis pub/sub으로 새
`config/pipeline.yaml` 내용이 발행되면 그 즉시 스테이지를 다시 빌드한다(재시작 불필요).
`uv run recom-poc reload-config`로 발행하거나, 잘못된 설정을 발행했다면
`uv run recom-poc rollback-config pipeline {version}`으로 이전 버전으로 되돌릴 수 있다.
자세한 설계는 `flow.md`의 §8, `explain_kr.md` 참고.

---

## 1. Candidate Generation (`stages/candidate_generation.py`)

**역할**: "많이 추려오기". 3개의 서로 다른 retriever를 병렬로 돌려 후보를 모으고, 하나의
`CandidateSet`으로 정규화·병합한다.

**동작 순서**:

1. **파라미터 읽기**: `top_n`(기본 200), `overfetch_factor`(기본 5), `pre_filter_pushdown`
   (기본 true) 를 스테이지 설정에서 읽는다. 실제로 retriever에 요청하는 개수는
   `fetch_n = top_n * overfetch_factor` — 병합·중복 제거 과정에서 후보가 줄어드는 것을
   흡수하기 위한 오버페치다.

2. **하드 제약 계산** (`_compute_hard_excluded_ids`): `pre_filter_pushdown`이 켜져 있으면
   품절 아이템(`feature_store.out_of_stock_ids()`), 요청에서 명시적으로 제외한 아이템
   (`ctx.exclude_out_of_stock_ids`), 그리고 미성년자인데 연령 제한 아이템인 경우
   (`ctx.user_age < ctx.min_age`일 때 `feature_store.age_restricted_ids()`)를 모아
   `excluded_ids`라는 집합으로 만든다. 이 집합을 retriever 호출 시 함께 넘긴다 — 즉
   "나중에 걸러내는" 게 아니라 "애초에 못 뽑히게" 만드는 pushdown 방식이다.

3. **병렬 retriever 호출**: 설정에 있는 retriever들(`popularity`, `item_cf`, `mf_ann`)을
   `ThreadPoolExecutor`에 동시에 제출한다. 각 retriever는
   `retrieve(ctx, fetch_n, excluded_ids)`를 받아 `(item_id, raw_score)` 튜플 리스트를
   반환한다:
   - **popularity**: Redis에 미리 저장된 전역 인기 순위 테이블에서 상위 N개를 조회. 추론
     없음, 순수 조회.
   - **item_cf**: 유저의 최근 상호작용 아이템 몇 개를 시드로 삼아, 그 아이템들의
     item-item 이웃 테이블을 조회하고 점수를 합산. 추론 없음.
   - **mf_ann**: 유저의 MF 잠재 벡터로 FAISS(또는 numpy 폴백) ANN 검색을 수행해 가장
     가까운 아이템 벡터들을 찾는다. 유일하게 벡터 유사도 계산이 들어가는 retriever.
   
   각 retriever 호출에는 개별 타임아웃이 걸리는데, 이 타임아웃은 설정된
   `timeout_ms`와 `ctx.remaining_budget_s()`(요청 전체에 남은 지연 예산) 중 더 짧은
   쪽으로 정해진다. 즉 개별 retriever 설정값과 상관없이, 요청 전체의 남은 시간 예산을
   넘어서까지 기다리지는 않는다.

4. **실패 처리**: 어떤 retriever가 타임아웃되거나 예외를 던지면, 그 retriever의 결과는
   그냥 버리고 `ctx.fallbacks_triggered`에 `"retriever:{이름}"`을 기록한다. 다른
   retriever들의 결과는 그대로 살아남는다 — 한 retriever의 실패가 전체 요청을 막지
   않는다.

5. **정규화와 가중치 적용**: 살아남은 각 retriever의 원시 결과를
   `adapters/result_adapter.py`의 `normalize_retriever_output()`으로 min-max 정규화한
   뒤(서로 다른 스케일의 점수를 0~1 범위로 맞춤), 설정에 있는 retriever별 `weight`를
   곱한다.

6. **병합**: `merge()`가 여러 소스의 `CandidateSet`을 하나로 합친다. 같은 아이템이 여러
   소스에서 나오면 점수가 더 높은 쪽의 소스 태그를 남긴다(승자 독식, 가중 평균 아님).
   병합 후 `top_k(top_n)`으로 정렬·절단해 오버페치한 만큼을 다시 `top_n`으로 줄인다.

7. **백필(backfill)**: 병합 결과가 완전히 비어 있으면(모든 retriever가 실패했거나 원래
   후보가 하나도 없으면), 설정된 `fallback_source`(기본 popularity)를 직접 한 번 더
   호출해 그 결과로 채운다. `ctx.fallbacks_triggered`에 `"candidate_generation:backfill"`
   을 기록한다. 이것이 "후보가 0개인 채로 다음 스테이지로 넘어가지 않는다"는 안정성
   보장이다.

**핵심 설계 포인트**: 하드 제약은 여기서 "예방"되고, 소프트 제약은 다음 filtering
스테이지에서 "사후 처리"된다. 이 구분이 성능(불필요한 후보를 애초에 안 만듦)과 유연성
(값비싼 계산이 필요한 제약은 뒤로 미룸)의 균형이다.

---

## 2. Filtering (`stages/filtering.py`)

**역할**: 조건에 안 맞는 후보 제거. 하드 제약의 방어선(backstop) + 소프트 제약의 실제
처리 + 중복 제거.

**동작 순서**:

1. **하드 제약 재검증**: candidate_generation에서 이미 pushdown으로 걸러졌어야 할
   품절/연령 제약을 여기서 한 번 더 검사한다. 왜 두 번? candidate_generation의
   pushdown은 "효율을 위한 예방"이고, 여기는 "정확성을 위한 방어선"이다 — 만약
   `pre_filter_pushdown`이 설정으로 꺼져 있거나, 어떤 retriever가 pushdown 로직을
   완전히 지키지 않는 경우에도, 최종 응답에 품절/연령제한 아이템이 새어나가지 않도록
   보장한다.

2. **소프트 제약 처리**: `exclude_recently_purchased`가 켜져 있으면
   `ctx.recently_purchased_ids`에 있는 아이템을 제거한다. 이건 하드 제약과 달리
   candidate_generation에서 미리 걸러지지 않고 여기서 처음 처리된다 — "최근 구매"라는
   조건은 비싸거나(사용자별 이력 조회) 상황에 따라 유연하게 켜고 끌 수 있어야 하는
   조건이기 때문에, retriever 단계가 아니라 조립 로직에서 처리하는 게 더 적합하다는
   설계 판단이다.

3. **중복 제거**: `dedup`이 켜져 있으면 먼저 나온 것을 우선해 같은 `item_id`가 두 번
   나오지 않게 한다(여러 retriever가 같은 아이템을 다른 점수로 내놓을 수 있는데, 이미
   candidate_generation의 `merge()`가 아이템당 하나만 남기므로 사실 이 단계에서 중복이
   발생할 여지는 적지만, 방어적으로 한 번 더 확인한다).

**순서가 중요한 이유**: 하드 제약 → 소프트 제약 → 중복 제거 순서로 처리하는데, 만약
순서가 바뀌어 소프트 제약을 먼저 처리하면 이미 하드 제약으로 제거됐어야 할 품절 아이템에
대해 불필요한 "최근 구매인지" 조회를 하게 되는 낭비가 생긴다.

---

## 3. Ranking (`stages/ranking.py`)

**역할**: "좋은 순으로 줄 세우기". 지금까지의 후보 각각에 실제 모델 점수를 매긴다.

**동작 순서**:

1. 설정에서 `model_name`(기본 `ranker_v1`)을 읽는다.
2. **(업데이트)** `model_server.get_expected_features(model_name)`을 호출해 **Layer 1
   스키마 DSL**(`config/schemas.yaml` → `dsl.SchemaConfig`)에 선언된 피처 목록(기본
   `popularity_score`, `recency_days`, `price`)을 얻는다. 각 후보에 대해
   `feature_store.get_ranking_features(item_id, feature_names)`를 호출해 그 피처를
   가져온다. 이 피처 이름 목록은 학습 시 랭커가 학습한 피처 목록과 정확히 같은 스키마 DSL
   선언을 참조한다 — 학습/서빙 스큐 방지의 핵심. (예전에는 `RANKING_FEATURE_NAMES`라는
   하드코딩 상수와 `ModelSignature` 클래스가 이 역할을 했으나, 지금은 재로딩 가능한 YAML
   선언 하나로 대체됨 — `explain_kr.md`의 관련 절 참고.)
3. `serving/model_server.py`의 `ModelServer.score(model_name, features)`를 호출해 점수를
   받는다. `ModelServer`는 내부적으로 모델 레지스트리의 production 모델을 로드하고
   (저장된 `ModelSchema`가 **현재 스키마 DSL에 선언된 계약**과 다르면 사용을 거부하고
   폴백), 없거나 거부되면 `features["popularity_score"]`를 그대로 반환하는 휴리스틱으로
   대체한다. 스키마 DSL은 `DslConfigStore`를 통해 Redis pub/sub로 핫 리로드되므로, 서버
   재시작 없이 `uv run recom-poc reload-config`만으로 이 계약을 바꿀 수 있다.
4. 원래 후보의 `source`, `features`는 유지한 채 `score`만 모델이 준 값으로 교체한
   새 `Candidate`를 만들어 반환한다.

**핵심 설계 포인트**: candidate_generation 단계의 점수(정규화된 retriever 점수)는 여기서
완전히 버려지고 랭킹 모델의 점수로 대체된다. 즉 candidate_generation의 점수는 "이
아이템이 후보 풀에 남을 자격이 있는가"를 결정하는 데만 쓰이고, 최종 노출 순서는 전적으로
ranking 스테이지가 결정한다.

---

## 4. Re-ranking (`stages/reranking.py`)

**역할**: 랭킹 결과에 다양성과 신상품 노출을 섞어 넣는다.

**동작 순서**:

1. **신상품 부스트**: 각 후보의 `created_at_days_ago`(아이템 메타데이터)가 30일 미만이면
   `new_item_boost`(기본 0.05)만큼 점수를 더한다.
2. **부스트 반영 후 정렬**: 부스트가 반영된 점수로 한 번 정렬한다.
3. **카테고리 다양성 페널티(그리디 MMR 방식)**: 정렬된 순서대로 아이템을 하나씩 보면서,
   그 아이템의 카테고리가 이미 몇 번 나왔는지 세고(`used_categories` 카운터), 나온
   횟수 × `diversity_lambda`(기본 0.3)만큼 점수에서 뺀다. 즉 같은 카테고리가 연속으로
   나올수록 그 카테고리의 다음 아이템은 점점 더 큰 페널티를 받는다 — 결과적으로 여러
   카테고리가 골고루 섞인 순서가 된다.
4. **최종 재정렬**: 페널티가 반영된 점수로 다시 정렬한다.

**핵심 설계 포인트**: 이건 진짜 MMR(Maximal Marginal Relevance) 알고리즘의 정확한
구현이라기보다 그리디하게 흉내 낸 단순화 버전이다 — 카테고리 단위로만 다양성을 재고,
실제 임베딩 유사도 기반 MMR(문서에 언급된 "임베딩 유사도" 방식)은 PoC 범위 밖이다.

---

## 5. Post-processing (`stages/postprocessing.py`)

**역할**: 비즈니스 규칙(핀 고정/차단)을 적용하고, **여기서 최종적으로 `ctx.k`개로
자른다**.

**동작 순서**:

1. **차단 리스트 제거**: `blocked_item_ids`에 있는 아이템을 제거.
2. **핀 고정 분리**: 남은 후보 중 `pinned_item_ids`에 있는 것들을, 점수 순이 아니라
   **설정에 적힌 순서 그대로**(`pinned.index(c.item_id)` 기준 정렬) 골라낸다 — 예를 들어
   `pinned_item_ids: [A, B]`라면 A가 항상 1번, B가 항상 2번 슬롯이다.
3. **나머지는 점수 순**: 핀 고정되지 않은 나머지는 이전 스테이지가 정한 점수 순서
   그대로 유지.
4. **결합 후 절단**: `(핀 고정 목록 + 나머지)[:ctx.k]` — 여기서 바로 `ctx.k`개로 자른다.

**왜 여기서 자르는가 (버그였던 부분)**: 원래는 executor가 마지막에
`candidates.top_k(ctx.k)`를 호출했는데, `top_k`는 점수 기준으로 다시 정렬한다. 핀 고정된
아이템은 점수가 낮을 수도 있는데(그게 핀 고정의 의미니까), 점수로 재정렬해버리면 핀
고정 순서가 사라지고 심지어 점수가 너무 낮으면 `k`개 안에도 못 들 수 있다. 그래서
post-processing이 스스로 `ctx.k`로 자르면서 핀 고정 순서를 확정하고, executor는 그
순서를 절대 건드리지 않도록 재정렬 없는 `truncate(ctx.k)`만 호출하게 고쳤다(Phase 4 코드
리뷰에서 발견된 실제 버그).

---

## 전체 흐름 요약

```
빈 CandidateSet
  → [candidate_generation] 3개 retriever 병렬 실행 + 하드제약 pushdown + 오버페치 + 병합 + 백필
  → [filtering] 하드제약 방어선 + 최근구매 제외 + 중복제거
  → [ranking] 랭킹 모델로 점수 재산정 (학습/서빙 공통 피처 스키마 사용)
  → [reranking] 신상품 부스트 + 카테고리 다양성 페널티
  → [postprocessing] 차단 제거 + 핀 고정(순서 지정) + 최종 k개로 절단
  → executor.truncate(k) (재정렬 없이 그대로 반환)
```

각 스테이지는 독립적으로 켜고 끌 수 있고(설정 파일 하나만 바꾸면 됨), 실패해도 전체
요청이 죽지 않도록 각자 나름의 방어 로직(백필, 방어선, 휴리스틱 폴백)을 갖고 있다.
