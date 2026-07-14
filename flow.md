# recom-poc 서빙 워크플로우 — API 페이로드 입력 시점부터

gRPC 요청 `{"user_id": "user_0", "k": 10, "exclude_out_of_stock_ids": [...], "recently_purchased_ids": [...]}` 이 들어왔다고 가정하고 끝까지 추적한 흐름입니다.

## 0. 진입점: gRPC `Recommend` RPC

[grpc_server.py:62-88](src/recom_poc/serving/grpc_server.py#L62-L88)의 `RecommendationServicer.Recommend`가 요청을 받습니다.

1. **검증 & 정규화** — `_validate_and_normalize_k` ([grpc_server.py:37-55](src/recom_poc/serving/grpc_server.py#L37-L55)): `user_id` 1~128자, 리스트 필드 각각 최대 1000개, `k` 음수면 즉시 `INVALID_ARGUMENT`로 abort. `k`가 0이면(=proto3에서 "미설정"과 구분 불가) 기본값 10 사용, 100 초과면 거부.
2. **A/B 라우팅** — `assign_variant(user_id)` ([router.py](src/recom_poc/serving/router.py)): `user_id`를 SHA-256 해시해 `control`/`treatment`로 결정론적 배정 (같은 유저는 항상 같은 variant).
3. **RequestContext 생성** — [schemas.py:59-81](src/recom_poc/schemas.py#L59-L81)의 `RequestContext`에 담김: `user_id`, `k`, `variant`, 하드 제약(`exclude_out_of_stock_ids`), 소프트 제약(`recently_purchased_ids`), 200ms 데드라인(`deadline_at`), 그리고 관측용 빈 딕셔너리(`stage_latencies_ms`, `fallbacks_triggered`).

## 1. Executor — DSL 기반 스테이지 체인 실행

[executor.py:56-63](src/recom_poc/executor.py#L56-L63) `Executor.run(ctx)`가 빈 `CandidateSet`으로 시작해 `config/pipeline.yaml`에 정의된 5개 스테이지를 순서대로 통과시킵니다. 스테이지 인스턴스는 서버 기동 시 1회만 생성됨(요청마다 재생성 안 함).

**(업데이트) 더 이상 재시작이 필요 없습니다** — `Executor`가 `DslConfigStore`를 주입받으면 기동 시 Redis 캐시에서 `PipelineConfig`를 cache-aside로 읽어오고, Redis pub/sub 채널을 구독해 새 설정이 발행되면 그 자리에서 스테이지를 다시 빌드합니다(`_on_config_changed`, [executor.py](src/recom_poc/executor.py)). 자세한 내용은 §8 참고.

## 2. Stage 1 — Candidate Generation

[candidate_generation.py](src/recom_poc/stages/candidate_generation.py), `pipeline.yaml`의 `top_n: 200, overfetch_factor: 5` 설정 사용.

- **하드 제약 pushdown**: 품절 상품(`feature_store.out_of_stock_ids()`) + 요청의 `exclude_out_of_stock_ids`를 미리 계산해 `excluded_ids`로 만들고, 각 리트리버에 전달 — 검색 슬롯을 애초에 차지하지 못하게 함.
- **3개 리트리버를 ThreadPoolExecutor로 병렬 실행** (fetch_n = 200×5 = 1000개씩 요청, 각자 timeout 있음):
  - `popularity` (timeout 50ms) — 세그먼트별 인기 랭킹
  - `item_cf` (timeout 80ms) — 아이템-아이템 협업필터링 이웃
  - `mf_ann` (timeout 100ms) — 유저 벡터 → FAISS(또는 numpy 브루트포스 폴백) ANN 검색 ([mf_ann.py](src/recom_poc/retrievers/mf_ann.py))
  - 개별 리트리버가 실패/타임아웃하면 조용히 스킵하고 `ctx.fallbacks_triggered`에 `retriever:{name}` 기록.
- **정규화 & 병합** — `result_adapter.py`: 리트리버마다 점수 스케일이 다르므로 (min-max) 0~1로 정규화 후, `weight`를 곱하고, 아이템별로 여러 소스에서 나오면 최고점 소스만 남기며 병합 → `top_k(200)`.
- **전체 backfill**: 병합 결과가 비어있으면 `fallback_source: popularity`로 강제 채우고 `candidate_generation:backfill` 기록.

## 3. Stage 2 — Filtering

[filtering.py](src/recom_poc/stages/filtering.py): 하드 제약(품절/연령)을 방어적으로 재검사(pushdown 우회 대비 이중 방어), 그다음 소프트 제약인 `recently_purchased_ids` 제외, 마지막 `dedup`.

## 4. Stage 3 — Ranking

[ranking.py](src/recom_poc/stages/ranking.py): `model_server.get_expected_features("ranker_v1")`로 **Layer 1 스키마 DSL**(`config/schemas.yaml`)에 선언된 피처 목록(기본 `["popularity_score", "recency_days", "price"]`)을 얻고, 남은 각 후보에 대해 `feature_store.get_ranking_features(item_id, feature_names)`로 그 피처를 조회한 뒤 `ModelServer.score("ranker_v1", features)` 호출.

- [model_server.py](src/recom_poc/serving/model_server.py): SQLite 레지스트리에서 production 모델을 가져오고, **skew guard**로 저장된 `ModelSchema.input_features`가 **현재 스키마 DSL에 선언된 계약**(`dsl.SchemaConfig`, 하드코딩 상수가 아님)과 다르면 모델을 거부하고 휴리스틱(`popularity_score` 그대로 반환)으로 폴백 — train/serve skew를 원천 차단. (구 `ModelSignature` 클래스는 스키마 DSL로 대체됨 — §8 참고.)
- 모델이 있으면 `LogisticRegression.predict_proba`로 실제 점수 산출.

## 5. Stage 4 — Re-ranking

[reranking.py](src/recom_poc/stages/reranking.py):
1. 신상품 부스트 — `created_at_days_ago < 30`이면 `+0.05` (`new_item_boost`).
2. MMR 스타일 카테고리 다양성 — 같은 카테고리가 이미 몇 개 선택됐는지에 비례해 `diversity_lambda(0.3) × count` 만큼 페널티 감산, 재정렬.

## 6. Stage 5 — Post-processing

[postprocessing.py](src/recom_poc/stages/postprocessing.py): `blocked_item_ids` 제거 → `pinned_item_ids`를 지정된 순서대로 맨 앞에 고정 배치 → 나머지 채움 → `k`개로 자름(**여기서 정렬을 다시 하지 않음** — pin 순서가 깨지지 않도록).

## 7. 최종 truncate & 응답 조립

`Executor.run`이 마지막에 `candidates.truncate(ctx.k)`를 한 번 더 호출하지만 이건 안전망일 뿐(재정렬 안 함, Post-processing이 비활성화된 경우 대비). [grpc_server.py:76-88](src/recom_poc/serving/grpc_server.py#L76-L88)에서 `RecommendResponse`로 조립:
- `items`: `item_id`, `score`, `source`
- `serving_metadata`: `variant`, `stages_traversed`(스테이지 통과 이력), `stage_latencies_ms`(스테이지별 소요시간), `fallbacks_triggered`(어떤 폴백이 발동했는지), `total_latency_ms`

## 8. (업데이트) 두 계층 DSL — 스키마 계층 + 조합 계층, 핫 리로드, 버전관리/롤백

서빙 이후 이 문서에 반영되지 않았던 변경사항들을 정리합니다. 자세한 배경은 `explain_kr.md` 참고.

### 8-1. 두 계층 구조

- **Layer 1 (스키마 DSL, `config/schemas.yaml` → `dsl.SchemaConfig`)**: 모델/피처 계약 — 모델이 어떤 피처를 기대하는지. 기존 `ModelSignature` 파이썬 클래스를 대체했습니다. `dsl.ModelSchema`가 `input_features`/`output_name`을 담고, `training/package.py`·`training/train.py`·`serving/model_server.py`가 모두 이 하나의 선언을 참조합니다(하드코딩된 `RANKING_FEATURE_NAMES` 상수 대신).
- **Layer 2 (파이프라인 DSL, `config/pipeline.yaml` → `dsl.PipelineConfig`)**: 기존과 동일한 스테이지/리트리버 조합.

### 8-2. Redis 캐시 + Pub/Sub 핫 리로드

[dsl_cache.py](src/recom_poc/stores/dsl_cache.py)의 `DslConfigStore`가 두 계층 모두에 대해:
- **Cache-aside 읽기**: `get_pipeline_config()`/`get_schema_config()` — Redis에 캐시가 있으면 그걸 쓰고, 없으면 YAML에서 읽어 캐시에 채웁니다.
- **발행 + 알림**: `publish_pipeline_config()`/`publish_schema_config()` — Redis 캐시를 갱신하고 pub/sub 채널에 알림을 발행합니다.

`Executor`와 `ModelServer`가 `dsl_store`를 주입받으면 기동 시 캐시에서 읽고, 이 pub/sub 채널을 구독해 변경이 발행될 때마다 **재시작 없이** 스테이지를 다시 빌드하거나(`Executor`) 스큐 가드에 쓸 스키마를 다시 로드합니다(`ModelServer`). `uv run recom-poc reload-config` CLI가 `config/pipeline.yaml`/`config/schemas.yaml`을 다시 읽어 발행하는 운영자용 진입점입니다.

### 8-3. 버전관리 + 롤백

[dsl_registry.py](src/recom_poc/stores/dsl_registry.py)의 `DslConfigRegistry`(SQLite)가 두 계층 모두의 버전 이력을 관리합니다 — `stores/model_registry.py`의 모델 버전관리(`staged`/`production`/`blocked`)와 동일한 패턴입니다.

- `publish_*_config()`를 호출할 때마다(즉 `reload-config` 실행 시) 새 버전이 하나 기록되고 활성(active) 상태가 됩니다. 이전 버전은 삭제되지 않고 비활성 상태로 남습니다.
- `uv run recom-poc list-config-versions {pipeline|schema}` — 각 계층의 전체 버전 이력 조회(어느 게 활성인지 표시).
- `uv run recom-poc rollback-config {pipeline|schema} {version}` — 과거 버전을 다시 활성화하고 즉시 발행(캐시 갱신 + pub/sub 알림) — 이력을 훼손하지 않고 라이브 서버에 그 즉시 반영됩니다.

## 핵심 설계 포인트

- **DSL 기반 무배포 변경**: `config/pipeline.yaml`만 고치면 스테이지 on/off, top_n, 가중치, 리트리버 조합을 코드 배포 없이 변경 가능. **(업데이트)** 이제 `reload-config`로 발행하면 재시작 없이도 반영됩니다(§8-2).
- **Train/Serve skew 방지**: **(업데이트)** `config/schemas.yaml`(Layer 1 스키마 DSL)을 단일 진실 소스로 공유, 불일치 시 서빙이 자동으로 안전한 휴리스틱으로 폴백(§8-1).
- **후보 부족 방어**: overfetch(5배) + 하드제약 pushdown + 전체 실패 시 popularity backfill의 3중 방어.
- **설정 버전관리/롤백**: **(신규)** 두 DSL 계층 모두 SQLite에 버전 이력이 남고, 잘못된 설정을 발행해도 이전 버전으로 즉시 롤백 가능(§8-3).
