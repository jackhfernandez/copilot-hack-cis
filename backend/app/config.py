import os
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


def private_dir() -> Path:
    """Carpeta local fuera del repositorio para claves, datos y salidas reales.

    Orden: variable MILLENNIUM_DATA_DIR, la antigua MILLENNIUM_PRIVATE_DIR y, si no, la primera
    carpeta `millennium-privado` junto al repositorio o en una carpeta superior.
    """
    configured = os.environ.get("MILLENNIUM_DATA_DIR") or os.environ.get("MILLENNIUM_PRIVATE_DIR")
    if configured:
        return Path(configured)
    for parent in ROOT.parents:
        candidate = parent / "millennium-privado"
        if candidate.is_dir():
            return candidate
    return ROOT.parent / "millennium-privado"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        # Windows puede guardar el .env con marca BOM; se acepta igual.
        env_file_encoding="utf-8-sig",
        extra="ignore",
    )

    millennium_api_base_url: str = ""
    millennium_api_key: SecretStr = SecretStr("")
    millennium_api_mode: Literal["mock", "http"] = "mock"
    millennium_workbook_path: str = ""
    millennium_cutoff_date: date = date(2026, 11, 1)
    millennium_artifacts_dir: str = ""
    ai_provider: str = "local"
    ai_model: str = ""
    ai_base_url: str = "http://127.0.0.1:11434"

    def artifacts_dir(self) -> Path:
        if self.millennium_artifacts_dir:
            return ROOT / self.millennium_artifacts_dir
        if self.millennium_api_mode == "http":
            return private_dir() / "salidas"
        return ROOT / "artifacts" / "demo"


@lru_cache
def get_settings() -> Settings:
    # El .env privado solo se lee cuando se pide explícitamente el modo real.
    if os.environ.get("MILLENNIUM_API_MODE") == "http":
        return Settings(_env_file=[ROOT / ".env", private_dir() / ".env"])
    return Settings()
