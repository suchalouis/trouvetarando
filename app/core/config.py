from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "trouvetarando"
    environment: str = "dev"
    debug: bool = False

    database_url: str = (
        "postgresql+asyncpg://trouvetarando:trouvetarando@localhost:5433/trouvetarando"
    )
    redis_url: str = "redis://localhost:6379/0"
    brouter_url: str = "http://localhost:17777"
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    overpass_timeout_s: int = 30
    overpass_cache_ttl_s: int = 86400  # 24h
    overpass_user_agent: str = "trouvetarando/0.1"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
