# TRAIN 파이프라인 상세 설명
### data → train → validate → package → register

`training/pipeline.py`의 `run_full_training_pipeline()`이 이 5단계를 순서대로 실행하는
오케스트레이터다. `cli.py`의 `train` 명령이나 `training/scheduler.py`의 3가지 트리거
(정기/데이터 신선도/성능 저하)가 모두 결국 이 함수 하나를 호출한다.

---

## 1. Data (`training/data.py`)

**역할**: 학습에 쓸 카탈로그와 유저-아이템 상호작용 로그를 만든다. 실제 사내 로그에
접근할 수 없는 PoC이므로 결정적 시드 기반 합성 데이터 생성기가 그 자리를 대신한다.

**카탈로그 생성**:
- `item_ids`: `item_0`부터 `item_{n-1}`까지.
- `category`: 5개 카테고리(beauty, electronics, food, home, fashion)를 순환 배정.
- `price`, `created_at_days_ago`: 각각 균등분포·정수분포로 무작위 배정.
- `out_of_stock`: 전체의 약 5%를 무작위로 품절 처리.
- `age_restricted`: 품절이 아닌 아이템 중 약 8%를 연령 제한으로 표시(품절 아이템과 겹치지
  않게 먼저 품절을 제외한 목록에서 뽑는다).
- `topic_vectors`: 아이템마다 8차원 잠재 토픽 벡터를 무작위로 부여 — 이게 "진짜 신호"의
  근원이다.

**유저 생성**: `user_ids`와 각 유저의 8차원 잠재 토픽 벡터(`user_topic_vectors`).

**상호작용 생성**: 유저마다,
1. 인기도 편향(`popularity_bias`, 지수분포)을 전역적으로 한 번 생성해두고,
2. 유저 벡터와 각 아이템 벡터의 내적(dot product) + 인기도 편향을 "친화도"로 계산.
3. 품절 아이템의 친화도는 `-inf`로 만들어 절대 선택되지 않게 한다.
4. 친화도를 softmax로 확률 분포화한 뒤, 비복원추출로 `interactions_per_user`개(기본
   30개) 아이템을 뽑는다.
5. 각 상호작용은 20% 확률로 `purchase`, 80%는 `click`으로 표시된다.

이 구조 덕분에 popularity·item-cf·MF 세 retriever 모두 "진짜" 학습할 신호가 있다 —
완전히 무작위였다면 어떤 모델도 의미 있게 학습되지 않았을 것이다.

**홀드아웃 분할** (`train_holdout_split`): 유저별로 상호작용을 시간 순서(`t` 필드)로
정렬한 뒤, **가장 최근 상호작용 1개만 떼어내 정답(label)으로 보존**하고 나머지를 학습
데이터로 쓴다. 이것이 원본 문서가 말하는 "point-in-time join"(미래 정보 누수 방지)을
PoC 규모로 단순화한 버전이다 — 학습 시점에는 그 유저가 마지막으로 무엇을 선택했는지
전혀 알 수 없다.

---

## 2. Train (`training/train.py`)

**역할**: 데이터로부터 실제로 쓸 신호와 모델을 만든다. `run_training()` 함수 하나가
아래 4가지를 전부 계산하고, feature_store에 기록한 뒤, 나중 단계에서 쓸
`TrainingRun` 객체로 묶어 반환한다.

1. **Popularity 테이블** (`_build_popularity`): 학습 데이터의 상호작용을 이벤트별
   가중치(구매는 2배, 클릭은 1배)로 집계해 아이템별 점수를 만들고, 상위 100개를
   전체 합으로 나눠 비율 점수로 정규화한다.

2. **Item-CF 이웃 테이블** (`_build_item_cf`): 유저별로 상호작용한 아이템 집합을 모은
   뒤, 같은 유저가 함께 상호작용한 아이템 쌍의 동시출현(co-occurrence) 횟수를 세고,
   아이템별 등장 빈도로 나눠 정규화한 뒤 아이템마다 상위 20개 이웃을 남긴다.

3. **MF 벡터** (`_train_mf`): 유저×아이템 상호작용 행렬(구매=2, 클릭=1 가중치)을
   만들고, **닫힌 형태(closed-form)의 교대 릿지 회귀**로 유저/아이템 잠재 벡터(16차원,
   10회 반복)를 학습한다:
   `U = R @ V @ inv(VᵀV + λI)`, 그다음 `V = Rᵀ @ U @ inv(UᵀU + λI)`. 유저·아이템 전체를
   한 번에 배치로 갱신하는 벡터화된 방식이라 유저/아이템별 반복문 없이 빠르다.

4. **랭커 모델** (`_train_ranker`): 학습 데이터의 (유저, 아이템) 양성 쌍마다 그 유저가
   상호작용하지 않은 임의의 아이템 하나를 음성 샘플로 뽑아 이진 분류 데이터셋을
   만들고, 피처는 `popularity_score`/`recency_days`/`price`(=`RANKING_FEATURE_NAMES`),
   모델은 `StandardScaler + LogisticRegression` 파이프라인으로 학습한다.

**feature_store에 기록**: 위 4가지 결과 전부와, 아이템 메타데이터(카테고리, 품절 여부,
연령 제한 여부, 등록 경과일), 랭킹 피처, 유저별 최근 상호작용 아이템 목록까지 전부
`FeatureStore`에 직접 써넣는다. 이게 원본 문서가 말하는 "배치 파이프라인이 사전계산
신호를 실시간 피처 Redis에 적재"하는 과정이다 — popularity/item-cf/MF는 "모델"이
아니라 사전계산된 신호로 취급되어 레지스트리를 거치지 않고 바로 서빙 스토어에
들어간다.

**주의할 점**: 데이터 생성 시 난수 생성기(`numpy.random.default_rng(seed)`)가 정해진
순서로 소비되기 때문에, `age_restricted` 같은 필드를 하나 추가하는 것만으로도 그
뒤에 이어지는 모든 난수 호출(토픽 벡터, 상호작용 샘플링 등)이 밀려서, 같은 시드를
써도 학습 결과 지표가 달라질 수 있다. 이건 버그가 아니라 시드 기반 생성기의 자연스러운
특성이다.

---

## 3. Validate (`training/validate.py`)

**역할**: 오프라인 지표로 랭커를 채점하고, 등록해도 되는지 게이트로 판단한다.

**평가 방식**: 홀드아웃이 유저당 정답 1개이므로, 사실상 히트율(hit-rate) 계산과
같다. 유저마다:
1. 이미 학습 데이터에서 상호작용한 아이템을 제외한 나머지 후보 전체를 대상으로,
2. 주어진 점수 함수(`score_fn`)로 점수를 매겨 정렬하고,
3. 상위 K개(기본 10) 안에 정답 아이템이 있는지 확인한다.

이렇게 모든 유저에 대해 계산한 뒤 Recall@10(히트율), Precision@10, NDCG@10(순위가
높을수록 가점), MAP을 평균낸다.

**두 가지 점수 함수**:
- `evaluate_ranker`: 실제로 학습된 랭커의 `predict_proba` 확률을 점수로 사용.
- `evaluate_baseline`: 랭커 없이 `popularity_score` 피처 값 그대로를 점수로 사용
  (아무 모델도 없을 때의 기본 성능).

**게이트** (`passes_gate`): 후보(랭커) 지표가 베이스라인(popularity) 지표
이상이어야 통과. 원본 문서의 "기존 챔피언 대비 ≥ N%"라는 모호한 플레이스홀더를
구체적인 숫자 비교로 대체한 것이다. 랭커가 개인화 신호 없이 popularity/recency/price
3개 피처만 보기 때문에, 실제로는 베이스라인과 거의 비슷하거나 살짝 지는 경우도 자주
나온다 — 이건 게이트가 제 역할을 하고 있다는 뜻이지 고장이 아니다.

---

## 4. Package (`training/package.py`)

**역할**: 학습된 랭커를 배포 가능한 아티팩트로 포장한다.

1. `joblib.dump()`로 랭커(`StandardScaler + LogisticRegression` 파이프라인 전체)를
   `data/artifacts/ranker_v1_{버전}.joblib` 경로에 저장한다. 버전 힌트는 밀리초
   단위 타임스탬프.
2. `ModelSignature(model_name="ranker_v1", version=버전, input_features=RANKING_FEATURE_NAMES)`
   를 만든다 — 이 시그니처가 나중에 서빙 쪽 `ModelServer`가 "이 모델을 믿고 써도
   되는지" 검증하는 데 쓰인다.

패키징 단계는 "서빙과 동일한 런타임 보장"이라는 원본 문서의 요구를 aloblib 직렬화
하나로 최대한 단순하게 만족시킨다 — 실제 MLflow Model 포맷 같은 표준화는 PoC
범위 밖이다.

---

## 5. Register (`training/register.py`)

**역할**: 검증을 통과한 모델만 정식으로 등록하고, 배포 포인터를 옮긴다.

**동작 순서** (`register_and_gate`):
1. `passes_gate(후보지표, 베이스라인지표)`를 호출해 통과 여부를 판정한다.
2. **통과한 경우**: `staged` 상태로 SQLite 레지스트리에 새 버전을 등록한 뒤, 곧바로
   `production`으로 승격한다. 승격 시 기존에 `production`이었던 버전은 자동으로
   `archived`로 내려간다 — 항상 최대 한 개의 버전만 `production`일 수 있다.
3. **실패한 경우**: `blocked` 상태로만 등록하고 끝난다. 승격 로직 자체가 호출되지
   않으므로, 기존 `production` 포인터는 전혀 건드리지 않는다 — 나쁜 모델이 자동으로
   배포되는 것을 막는 원본 문서의 "가드레일" 요구사항이다.

**서빙과의 연결**: `serving/model_server.py`의 `ModelServer`는 매 호출마다
`registry.get_production(model_name)`으로 현재 production 버전을 확인하고, 버전이
바뀌었으면 그 시점에만 joblib 파일을 다시 로드한다(버전이 같으면 캐시된 모델 재사용).
즉 register 단계에서 승격이 일어나는 순간, 재배포 없이 다음 서빙 요청부터 자동으로
새 모델이 쓰인다 — 원본 문서가 말하는 "핫 스왑"이다.

---

## 전체 흐름 요약

```
generate_synthetic_dataset() (data)
  → 유저별 최근 상호작용 1개를 홀드아웃으로 분리
  → run_training() (train)
      - popularity/item-cf 테이블, MF 벡터 계산 → feature_store에 직접 기록
      - 랭커(StandardScaler+LogisticRegression) 학습
  → evaluate_ranker() vs evaluate_baseline() (validate)
      - 홀드아웃 유저별 top-K 히트율 기반 Recall/Precision/NDCG/MAP 계산
      - passes_gate(): 랭커가 popularity 베이스라인을 이겨야 통과
  → package_ranker() (package)
      - joblib 아티팩트 저장 + ModelSignature 생성
  → register_and_gate() (register)
      - 통과 → staged 등록 후 production 승격 (이전 production은 archived)
      - 실패 → blocked 등록만, production 포인터 불변
```

popularity/item-cf/MF는 "모델"이 아니라 "사전계산 신호"로 취급되어 게이트 없이 바로
feature_store에 들어가고, 오직 랭커만 SQLite 레지스트리의 staged/production/blocked
게이트를 거친다는 것이 이 파이프라인의 핵심 구분이다.
