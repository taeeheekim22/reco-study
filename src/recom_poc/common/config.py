"""Central settings for recom_poc, environment-driven per plan §2 (common/config.py)."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RECOM_POC_")

    redis_url: str = "redis://localhost:6379/0"
    use_in_memory_store: bool = False
    sqlite_path: str = "data/model_registry.sqlite3"
    dsl_registry_sqlite_path: str = "data/dsl_registry.sqlite3"
    data_dir: str = "data"

    latency_budget_ms: int = 200
    top_k_default: int = 10
    overfetch_factor: int = 5

    gate_metric: str = "recall_at_10"


settings = Settings()
