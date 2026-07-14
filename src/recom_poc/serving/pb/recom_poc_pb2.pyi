from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class RecommendRequest(_message.Message):
    __slots__ = ("user_id", "k", "exclude_out_of_stock_ids", "recently_purchased_ids")
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    K_FIELD_NUMBER: _ClassVar[int]
    EXCLUDE_OUT_OF_STOCK_IDS_FIELD_NUMBER: _ClassVar[int]
    RECENTLY_PURCHASED_IDS_FIELD_NUMBER: _ClassVar[int]
    user_id: str
    k: int
    exclude_out_of_stock_ids: _containers.RepeatedScalarFieldContainer[str]
    recently_purchased_ids: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, user_id: _Optional[str] = ..., k: _Optional[int] = ..., exclude_out_of_stock_ids: _Optional[_Iterable[str]] = ..., recently_purchased_ids: _Optional[_Iterable[str]] = ...) -> None: ...

class RecommendedItem(_message.Message):
    __slots__ = ("item_id", "score", "source")
    ITEM_ID_FIELD_NUMBER: _ClassVar[int]
    SCORE_FIELD_NUMBER: _ClassVar[int]
    SOURCE_FIELD_NUMBER: _ClassVar[int]
    item_id: str
    score: float
    source: str
    def __init__(self, item_id: _Optional[str] = ..., score: _Optional[float] = ..., source: _Optional[str] = ...) -> None: ...

class ServingMetadata(_message.Message):
    __slots__ = ("variant", "stages_traversed", "stage_latencies_ms", "fallbacks_triggered", "total_latency_ms")
    class StageLatenciesMsEntry(_message.Message):
        __slots__ = ("key", "value")
        KEY_FIELD_NUMBER: _ClassVar[int]
        VALUE_FIELD_NUMBER: _ClassVar[int]
        key: str
        value: float
        def __init__(self, key: _Optional[str] = ..., value: _Optional[float] = ...) -> None: ...
    VARIANT_FIELD_NUMBER: _ClassVar[int]
    STAGES_TRAVERSED_FIELD_NUMBER: _ClassVar[int]
    STAGE_LATENCIES_MS_FIELD_NUMBER: _ClassVar[int]
    FALLBACKS_TRIGGERED_FIELD_NUMBER: _ClassVar[int]
    TOTAL_LATENCY_MS_FIELD_NUMBER: _ClassVar[int]
    variant: str
    stages_traversed: _containers.RepeatedScalarFieldContainer[str]
    stage_latencies_ms: _containers.ScalarMap[str, float]
    fallbacks_triggered: _containers.RepeatedScalarFieldContainer[str]
    total_latency_ms: float
    def __init__(self, variant: _Optional[str] = ..., stages_traversed: _Optional[_Iterable[str]] = ..., stage_latencies_ms: _Optional[_Mapping[str, float]] = ..., fallbacks_triggered: _Optional[_Iterable[str]] = ..., total_latency_ms: _Optional[float] = ...) -> None: ...

class RecommendResponse(_message.Message):
    __slots__ = ("items", "serving_metadata")
    ITEMS_FIELD_NUMBER: _ClassVar[int]
    SERVING_METADATA_FIELD_NUMBER: _ClassVar[int]
    items: _containers.RepeatedCompositeFieldContainer[RecommendedItem]
    serving_metadata: ServingMetadata
    def __init__(self, items: _Optional[_Iterable[_Union[RecommendedItem, _Mapping]]] = ..., serving_metadata: _Optional[_Union[ServingMetadata, _Mapping]] = ...) -> None: ...

class HealthCheckRequest(_message.Message):
    __slots__ = ()
    def __init__(self) -> None: ...

class HealthCheckResponse(_message.Message):
    __slots__ = ("status",)
    STATUS_FIELD_NUMBER: _ClassVar[int]
    status: str
    def __init__(self, status: _Optional[str] = ...) -> None: ...
