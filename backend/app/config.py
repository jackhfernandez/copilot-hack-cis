from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        extra="ignore",
    )

    millennium_api_base_url: str = ""
    millennium_api_key: SecretStr = SecretStr("")
    millennium_api_mode: Literal["mock", "http"] = "mock"
    ai_provider: str = "mock"
    ai_api_key: SecretStr = SecretStr("")
    ai_model: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
