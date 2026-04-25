from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_metadata_path() -> str:
    current_dir = Path(__file__).resolve().parent
    local_candidate = current_dir / "metadata" / "schema.yaml"
    repo_candidate = current_dir.parent / "metadata" / "schema.yaml"

    if local_candidate.exists():
        return str(local_candidate)
    return str(repo_candidate)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[1] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Text2SQL Agent API"
    app_env: str = "dev"
    log_level: str = "INFO"
    db_url: str = "postgresql+asyncpg://dbuser:dbpass@db:5432/text2sql"
    metadata_path: str = _default_metadata_path()
    sandbox_image: str = "text2sql_sandbox:latest"
    llm_backend: str = Field(
        default="openai_compatible",
        validation_alias=AliasChoices("LLM_BACKEND"),
    )
    llm_base_url: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_BASE_URL", "OPENAI_BASE_URL"),
    )
    llm_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_API_KEY", "OPENAI_API_KEY"),
    )
    llm_model: str = Field(
        default="",
        validation_alias=AliasChoices("LLM_MODEL", "CHAT_MODEL"),
    )
    llm_timeout_seconds: int = 45
    llm_temperature: float = 0.0

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_base_url.strip() and self.llm_model.strip())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
