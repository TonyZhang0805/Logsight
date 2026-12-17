from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    app_name: str = "Logsight"
    app_env: str = "local"
    llm_mode: str = "mock"  # mock | deepseek
    deepseek_api_key: str | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    agent_model: str = "deepseek-chat"
    input_cache_hit_usd_per_million: float = 0.003
    input_cache_miss_usd_per_million: float = 0.15
    output_usd_per_million: float = 0.60
    zhipu_api_key: str | None = None
    web_search_provider: str = "zhipu"
    zhipu_search_engine: str = "search_std"
    zhipu_search_intent: bool = False
    zhipu_search_count: int = 5
    zhipu_search_content_size: str = "medium"
    zhipu_search_recency: str = "noLimit"
    chat_context_budget_tokens: int = 48000
    auto_seed: bool = True
    db_path: Path = REPO_ROOT / "logsight.db"
    data_dir: Path = REPO_ROOT / "data/local/diary"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env.local"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.db_path}"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
