from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        extra="ignore",
    )

    millennium_api_base_url: str = ""
    millennium_api_key: SecretStr = SecretStr("")
    millennium_api_mode: Literal["mock", "http"] = "mock"
    millennium_workbook_path: str = ""
    millennium_cutoff_date: date = date(2026, 11, 1)
    ai_provider: str = "mock"
    ai_api_key: SecretStr = SecretStr("")
    ai_model: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
