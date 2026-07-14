# 헥사고날 대신 레이어드 아키텍처를 사용한 이유

이 프로젝트는 **헥사고날(포트 & 어댑터)** 대신 **레이어드/파이프라인 아키텍처**
(`stages/` → `retrievers/`/`stores/`, 데이터 정규화를 담당하는 `adapters/`)를 사용한다.
이는 의도적인 선택이지 실수가 아니다 — 그 이유를 설명한다.

## 현재 코드가 실제로 하는 일

`stages/candidate_generation.py`, `stages/filtering.py`, `stages/ranking.py`,
`stages/reranking.py`, `retrievers/*.py`, 그리고 `serving/grpc_server.py` /
`serving/model_server.py`는 모두 구체 클래스인 `FeatureStore` / `ModelRegistry`를 직접
import한다:

```python
from recom_poc.stores.feature_store import FeatureStore
```

`FeatureStore`가 구현하는 `FeatureStorePort` 인터페이스는 없으며, 경계에 배선된 별도의
`RedisFeatureStoreAdapter` / `InMemoryFeatureStoreAdapter` 쌍도 없다. 대신 `FeatureStore`와
`ResultCache`는 각각 *내부적으로* Redis 또는 in-memory 백엔드를 선택하고
(`stores/feature_store.py`의 `_RedisBackend` / `_InMemoryBackend`), 그 객체 자체가 평범한
생성자 주입(constructor injection)을 통해 stages/retrievers에 전달된다. 이는 의존성 주입
(dependency injection)이지만, 헥사고날에서 말하는 의존성 **역전**(inversion)은 아니다:
의존성의 방향은 여전히 비즈니스 로직(stages)에서 인프라(stores) 쪽으로 향하는데, 이것이
바로 레이어드 아키텍처의 특징이지 헥사고날(모든 의존성이 포트를 통해 도메인 코어 쪽으로
향하는)의 특징은 아니다.

이 코드베이스에서 헥사고날처럼 *보이는* 두 가지가 있는데, 명시적으로 구분해 둘 가치가 있다:

- `stages/base.py`의 `Stage` Protocol과 `retrievers/base.py`의 `Retriever` Protocol은
  실제 추상화이지만, 이들은 **파이프라인 플러그인 계약**(스테이지들이 서로 어떻게 조합되는지)
  이지 **인프라 포트**(도메인이 외부 세계와 어떻게 통신하는지)가 아니다.
- `adapters/result_adapter.py`는 이름에 "adapter"가 들어가고 실제로 데이터를 변환하지만,
  이는 **데이터 정규화 어댑터**(서로 다른 retriever의 점수를 하나의 `CandidateSet` 형태로
  보정하는 것)이지 **헥사고날 포트 어댑터**(안정된 인터페이스 뒤에서 다른 인프라 구현체로
  교체하는 것)가 아니다. 같은 단어, 다른 개념 — 흔히 혼동되는 지점이라 명시적으로 짚어둘
  필요가 있다.

## 이번 PoC에서 레이어드를 선택한 이유

1. **핵심 문제가 파이프라인이지, 여러 driving/driven 액터의 집합이 아니다.** 헥사고날
   아키텍처는 도메인 코어가 여러 다른 액터(REST API, CLI, 메시지 큐, 스케줄 작업)에 의해
   대칭적으로 도달되어야 하고, 도메인 로직과 독립적으로 교체 가능한 여러 인프라 백엔드에
   도달해야 할 때 진가를 발휘한다. 이 PoC는 driving 메커니즘이 정확히 하나(`POST /recommend`)
   이고, 데이터 흐름도 선형적이다(`CandidateSet`이 스테이지별로 변환됨). 레이어드/파이프라인
   구조는 이 현실에 바로 들어맞는다. 헥사고날의 포트 대칭성은 그에 상응하는 필요 없이
   구조만 추가하는 셈이 된다.

2. **이 PoC의 모든 "포트"는 이미 의도적으로 임시로 세운 것이며, 계획 문서에 실제 교체
   지점이 명시되어 있다.** `docs/design-plan.md` §1에는 인프로세스
   `ModelServer`가 Triton을, SQLite가 MLflow를, APScheduler가 Argo Workflows를 대신한다고
   명시되어 있다 — 그리고 어댑터 경계(`serving/model_server.py`의 좁은
   `score(model_name, features) -> float` 인터페이스)가 나중에 실제 Triton/gRPC 클라이언트로
   "스테이지 코드를 건드리지 않고" 교체할 수 있게 하려는 명시적 의도도 담겨 있다. 이는
   실제 인프라 교체가 예상되는 딱 한 군데의 이음매(모델 서빙)에만 선택적으로 적용된
   헥사고날적 *사고방식*이지, 모든 store에 균일하게 적용된 것이 아니다 — 균일하게
   적용했다면 이 PoC의 수명 동안 교체되지도 않을 인프라를 위한 포트 인터페이스를 작성하고
   유지보수해야 했을 것이다.

3. **1인 개발자 PoC를 위한 속도.** 완전한 헥사고날 배선을 하려면: 외부 의존성(피처 스토어,
   캐시, 모델 레지스트리, 모델 서버)마다 포트 인터페이스 하나, 백엔드마다 구체 어댑터
   클래스 하나, 그리고 각 포트에 알맞은 어댑터를 배선하는 composition root가 필요하다.
   *스테이지/retriever/어댑터 계약 설계 자체*를 검증하는 것이 목적인 PoC
   (계획 §3의 10가지 인수 기준은 파이프라인 동작 — 병합/폴백/게이팅/스큐 방지 — 에 관한
   것이지 인프라 교체 가능성에 관한 것이 아니다)에서, 그런 격식은 정작 검증이 필요한
   부분의 반복 속도를 늦추는 대가로, 아직 이 PoC에 필요하지 않은 유연성을 사는 셈이다.

4. **테스트 용이성은 더 저렴한 방식으로 달성했다.** 헥사고날의 주된 실질적 이점은 포트
   뒤의 모의(mock) 어댑터를 통한 손쉬운 테스트다. 여기서는 같은 효과를 더 저렴하게
   달성한다: `FeatureStore`/`ResultCache`는 `in_memory` 플래그를 받고 Redis에 연결할 수
   없으면 자동으로 폴백하며, `create_app()` / `Executor` / 모든 스테이지 생성자는 store
   객체를 평범한 인자로 받는다. `tests/`의 모든 테스트는 이 방식으로 in-memory
   `FeatureStore`와 `tmp_path` 범위의 `ModelRegistry`를 주입한다 — 포트 인터페이스 하나
   없이도 완전한 테스트 격리를 이룬다.

## 언제 바뀌어야 하는가

만약 이 PoC가 파이프라인 설계 검증 단계를 넘어서 (a) 실제로 Redis를 다른 store로 교체해야
하거나, (b) 하나 이상의 진입점(REST + 메시지 큐 컨슈머 등)에 의해 구동되어야 하거나,
(c) 실제 Triton/Argo/MLflow 백엔드를 연결해야 하는 시스템으로 발전한다면, 그것이 바로
필요한 이음매에 실제 포트를 도입해야 할 신호다 — 가장 명백하게는 `serving/model_server.py`의
`ModelServer`(이미 포트처럼 생겼다)와 `stores/feature_store.py`의 `FeatureStore`(현재는
내부 백엔드 스위치를 가진 구체 클래스이지, 뒤에 어댑터를 둔 포트가 아니다)가 그 대상이다.
이는 실제로 필요한 이음매에서 점진적으로 이루어져야 하며, 헥사고날 골격으로의 전면 재작성이
되어서는 안 된다.

---

# FastAPI vs gRPC — 트레이드오프와 전환 이유

서빙 API는 FastAPI(REST)로 시작했다가 이후 gRPC로 전환되었다. 두 선택 모두 각 시점에서는
합당한 선택이었다. 이 섹션은 그 트레이드오프와 전환이 일어난 이유를 기록한다.

## FastAPI (REST/HTTP+JSON) — 얻은 것과 잃은 것

**장점:**
- PoC를 가장 빠르게 동작시킬 수 있는 경로: 스키마 컴파일 단계도, 코드 생성도 필요 없고,
  curl/Postman/브라우저가 클라이언트 라이브러리 없이 바로 엔드포인트를 호출할 수 있다.
- 공짜 인터랙티브 문서(OpenAPI/Swagger UI)와 Pydantic 모델을 통한 자동 요청 검증 — 같은
  `pydantic.BaseModel` 클래스가 그대로 wire 스키마 역할도 겸한다.
- 어디서나 쓸 수 있는 도구(curl, 브라우저 개발자 도구, 어떤 언어의 어떤 HTTP 클라이언트든)로
  디버깅 가능 — 호출자 쪽에 protobuf 툴체인이 필요 없다.
- JSON은 디코더 없이도 로그/트레이스에서 사람이 읽을 수 있다.

**단점:**
- JSON (역)직렬화와 HTTP/1.1 텍스트 프레이밍은 바이너리 프로토콜보다 더 많은 CPU와
  wire상의 바이트를 소모한다 — 계획의 p99 < 200ms 지연 예산과 직접 충돌한다(원본 문서
  §4/§9-1: gRPC가 바로 이 이유로 서빙 API의 ★ 추천 후보다).
- 클라이언트와 서버 사이에 컴파일 타임 계약이 없다 — 필드 이름 오타나 잘못된 타입은
  빌드 타임이 아니라 요청 시점(Pydantic 검증)에서야 잡힌다.
- HTTP/2 기반 gRPC만큼 깔끔한 네이티브 스트리밍/멀티플렉싱 방식이 없다. 각 요청은 uvicorn의
  ASGI 스택을 거치는 독립적인 HTTP/1.1(또는 HTTP/1.1 방식) 왕복이다.
- 원본 문서의 §9-1 표 자체가 REST의 트레이드오프를 명시하고 있다: "직렬화 비용·스키마 느슨"
  대 gRPC의 "낮은 지연·스트리밍·스키마(proto) 강제".

## gRPC — 얻은 것과 잃은 것

**장점:**
- Protobuf 바이너리 인코딩 + HTTP/2 프레이밍: JSON/HTTP1.1보다 직렬화 비용과 호출당
  오버헤드가 낮다 — p99 < 200ms 서빙 예산에 직접적으로 중요하다.
- `.proto` 파일은 컴파일러가 강제하는 계약이다: 클라이언트와 서버가 같은 스키마로부터
  생성되므로, 필드 이름/타입 불일치는 런타임의 놀라움이 아니라 빌드 타임 에러가 된다.
  이는 이 프로젝트가 학습/서빙 피처 스키마 계약에 이미 기대고 있는 것과 정확히 같은
  "스키마가 문서화되는 것을 넘어 강제된다"는 속성이다(`src/recom_poc/AGENTS.md`의
  `RANKING_FEATURE_NAMES` 관련 설명 참고) — gRPC는 그 동일한 규율을 네트워크 경계까지
  확장한다.
- HTTP/2 멀티플렉싱과 네이티브 스트리밍 RPC는 나중에 REST API에 SSE/WebSocket을 억지로
  붙이지 않고도 스트리밍 추천이나 서버 푸시 방식 재랭킹으로 가는 깔끔한 경로를 제공한다.
- 핵심 내부 서빙 경로에 대한 원본 문서의 명시적 ★ 추천
  (`docs/design-plan.md` §9-1 / 원본 SERVE 문서 §9-1)과 일치한다.

**단점:**
- 브라우저 네이티브 클라이언트가 없다(브라우저가 직접 호출해야 한다면 gRPC-Web이나 REST
  게이트웨이가 필요하다 — 서비스 간 통신인 이 PoC의 범위 밖).
- 코드 생성 단계(`grpc_tools.protoc`)와 빌드에 생성된 `_pb2.py`/`_pb2_grpc.py` 파일이
  필요하다 — "그냥 FastAPI를 import"하는 것보다 움직이는 부품이 하나 더 있는 셈이다.
- 디버깅하려면 일반 curl 대신 gRPC를 아는 클라이언트(`grpcurl`, 생성된 stub, 또는 gRPC를
  지원하는 REST 프록시)가 필요하다 — 수동 테스트/데모 시 실질적인 편의성 비용이다.
- Protobuf 페이로드는 디코딩 없이는 wire상에서 사람이 읽을 수 없다 — 로그/트레이스에
  proto를 이해하는 뷰어가 필요하다.

## 지금 전환이 일어난 이유

원래 FastAPI 선택은 명시적으로 PoC 속도를 위한 것이었다
(`docs/design-plan.md` §1: "FastAPI... 파이썬 네이티브,
gRPC보다 PoC를 가장 빠르게 동작시킴"). 그 트레이드오프는 파이프라인 설계 자체
(스테이지 계약, retriever pushdown, 학습/서빙 스큐 방지 — Phase 4 리뷰가 실제로 버그를
발견한 부분들)를 검증하는 것이 우선순위였을 때는 합리적이었다. 파이프라인 설계가
검증되고 프로젝트가 원본 아키텍처 문서가 핵심 서빙 경로에 실제로 추천한 방향으로
옮겨가면서, gRPC의 지연 시간과 스키마 강제 속성이 REST의 제로-툴링 편의성보다
우선순위가 높아졌다 — 그래서 서빙 계층은 둘을 병행 운영하는 대신 완전히 전환되었다.

---

# 왜 두 계층 DSL인가 — `ModelSignature`를 대체한 이유

원래 `schemas.py`에는 `ModelSignature`라는 파이썬 클래스가 있었고, 학습 파이프라인
(`training/package.py`)이 이 클래스의 인스턴스를 만들어 모델 레지스트리에 저장했다.
문제는 이 계약이 코드로만 존재해서 (a) 바꾸려면 배포가 필요했고, (b) 스테이지 합성
(어떤 retriever를 쓸지, `top_n`을 얼마로 할지)을 담당하던 기존 `pipeline.yaml` DSL과는
전혀 다른 방식(파이썬 클래스 vs YAML)으로 관리되고 있었다는 점이다.

## 두 계층으로 나눈 이유

하나의 DSL 파일에 다 넣지 않고 **두 계층**으로 분리했다(`dsl.py` 상단 docstring 참고):

- **Layer 1 — 스키마 DSL** (`config/schemas.yaml` → `dsl.SchemaConfig`/`dsl.ModelSchema`):
  "이 모델은 어떤 피처를 기대하는가"라는 **모델/피처 계약**만 선언한다
  (`ModelSchema.input_features` + `output_name`). 학습(`training/package.py`,
  `training/train.py`)과 서빙(`serving/model_server.py`의 skew guard,
  `stages/ranking.py`)이 모두 정확히 이 선언 하나를 참조하므로, 학습이 학습한 피처와
  서빙이 조회하는 피처가 서로 다른 소스에서 따로 정의되어 몰래 어긋나는(skew) 사고가
  구조적으로 불가능해진다.
- **Layer 2 — 파이프라인 DSL** (`config/pipeline.yaml` → `dsl.PipelineConfig`/
  `StageConfig`/`RetrieverConfig`): "어떤 스테이지를, 어떤 리트리버 조합으로, 어떤
  파라미터로 돌릴 것인가"라는 **스테이지/리트리버 합성**만 선언한다. 이건 원래부터
  있던 DSL이고 구조는 바뀌지 않았다.

두 관심사를 한 파일에 합치지 않은 이유는 단순하다 — "모델이 어떤 피처를 기대하는가"는
학습 파이프라인이 쓰고 검증하는 계약이고, "스테이지를 어떻게 조합할 것인가"는 서빙
파이프라인만 신경 쓰는 설정이다. 분리해야 각 계층을 그 계층을 실제로 쓰는 코드(학습
vs 서빙)의 관점에서 독립적으로 바꿀 수 있다 — 예를 들어 랭킹 모델의 피처를 늘리는
변경(Layer 1)이 리랭킹 다양성 파라미터를 조정하는 변경(Layer 2)과 우연히 같은 파일의
diff에서 뒤섞이는 일이 없다.

## 왜 `ModelSignature`를 병행 유지하지 않고 완전히 대체했는가

파이썬 클래스와 YAML 선언을 동시에 유지하는 절충안도 가능했지만, 그러면 "진짜 소스
오브 트루스가 어느 쪽인가"라는 질문이 남는다 — 서로 다른 곳에 있는 두 선언이 드리프트할
여지를 다시 만드는 셈이라, 애초에 스큐를 막으려던 목적과 모순된다. 그래서
`ModelSignature` 클래스는 `schemas.py`에서 완전히 제거하고 `dsl.ModelSchema`(Layer 1)로
유일하게 대체했다 — `stores/model_registry.py`의 `RegistryEntry.signature` 필드도 이제
`dsl.ModelSchema`를 그대로 담는다(별도 클래스 정의 없음).

## Redis 핫 리로드 + SQLite 버전관리로 확장된 이유

두 계층 모두 YAML 파일을 고치는 것만으로는 운영 중인 서버에 반영되지 않는다(원래는
재시작이 필요했다). 모델 자체는 이미 SQLite 레지스트리로 버전관리·롤백되고 있는데,
그걸 조합/검증하는 DSL 두 계층만 재시작 없이는 못 바꾼다면 일관성이 없다 — 그래서
`stores/dsl_cache.py`(`DslConfigStore`: Redis cache-aside 읽기 + pub/sub 핫 리로드)와
`stores/dsl_registry.py`(`DslConfigRegistry`: SQLite 버전 이력 + 롤백,
`model_registry.py`와 동일한 패턴)를 추가해, 두 DSL 계층도 모델과 똑같은 수준의 운영
편의성(무중단 변경, 이력 추적, 즉시 롤백)을 갖게 했다. 자세한 동작 순서는
`flow.md`§8과 `serve_pipeline_kr.md`§8을 참고.
