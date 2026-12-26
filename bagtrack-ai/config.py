from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    APP_NAME: str = "Bag Beacon"
    STAFF_PIN: str = "2468"
    JWT_SECRET: str = "bagbeacon-local-dev-secret-change-me"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_MINUTES: int = 15
    REFRESH_TOKEN_DAYS: int = 7
    COOKIE_SECURE: bool = False
    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'bagtrack.db').as_posix()}"

    TURNSTILE_SITE_KEY: str = "1x00000000000000000000AA"
    TURNSTILE_SECRET_KEY: str = "1x0000000000000000000000000000000AA"

    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"

    # Montreal Convention Rules (configurable)
    MONTREAL_LIABILITY_SDR: float = 1519.0
    SDR_TO_USD_RATE: float = 1.33
    DAMAGE_CLAIM_WINDOW_DAYS: int = 7
    DELAY_CLAIM_WINDOW_DAYS: int = 21
    MAX_UPLOAD_MB: int = 5

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def max_liability_usd(self) -> float:
        return round(self.MONTREAL_LIABILITY_SDR * self.SDR_TO_USD_RATE, 2)

    @property
    def max_upload_bytes(self) -> int:
        return self.MAX_UPLOAD_MB * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
