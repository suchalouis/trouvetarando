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

    # M-05 — Altimétrie
    ign_alti_url: str = "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json"
    ign_alti_timeout_s: float = 3.0  # au-delà → fallback Open-Meteo
    ign_alti_batch_size: int = 50  # limite API IGN par requête
    elevation_fallback_url: str = "https://api.open-meteo.com/v1/elevation"
    elevation_cache_ttl_s: int = 86400  # 24h

    # M-06 — Refinement BRouter
    brouter_profile: str = "hiking-mountain"
    brouter_timeout_s: float = 15.0
    refinement_max_iterations: int = 3
    refinement_tolerance: float = 0.15  # 15% écart toléré

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
