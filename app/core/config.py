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

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
