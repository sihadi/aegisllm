"""Configuration centrale lue depuis l'environnement et le fichier .env (pydantic-settings).

Aucune valeur sensible n'est écrite en dur : les secrets ont une valeur vide par défaut
et doivent être fournis par .env (voir .env.example).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Base de données
    postgres_user: str = "aegis"
    postgres_password: SecretStr = SecretStr("")
    postgres_db: str = "aegis"
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    database_url: str | None = None  # prioritaire si fourni (ex. sqlite pour les tests)

    # Stockage objet (DVC, artefacts MLflow)
    minio_root_user: str = ""
    minio_root_password: SecretStr = SecretStr("")
    mlflow_tracking_uri: str = "http://mlflow:5000"

    # Sécurité
    jwt_secret: SecretStr = SecretStr("")
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 30
    rate_limit_chat: str = "30/minute"
    rate_limit_login: str = "5/minute"
    cors_origins: list[str] = Field(default_factory=lambda: ["https://localhost"])
    max_request_bytes: int = 64 * 1024  # taille max d'une requête (section 12)
    max_message_chars: int = 4000  # au-delà : 413

    # Modèle de la garde d'entrée
    model_source: str = "registry"  # registry (alias production) ou file
    model_path: str = "models/v1/model.joblib"  # utilisé si model_source=file ou en secours
    model_reload_seconds: int = 60  # vérification de l'alias production (section 9.3)

    # LLM (section 13)
    llm_provider: str = "ollama"  # ollama, ou fake (faux client hors ligne, démonstration et CI)
    ollama_url: str = "http://ollama:11434"
    ollama_model: str = "llama3.2:3b"  # famille llama3, taille adaptée au CPU (ADR 0006)
    ollama_timeout_s: float = 30.0
    ollama_retries: int = 2
    # Longueur maximale d'une réponse (tokens). Mesure E11 sur CPU chargé : 0,3 à 0,55 s par token,
    # plus 2 à 5 s de lecture du message ; 40 tokens tiennent dans le délai de 30 s (ADR 0012).
    ollama_num_predict: int = 40
    assistant_data_path: str = "data/demo/atlas_sa.json"  # créé par scripts/seed_demo.py

    # Observabilité
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr = SecretStr("")
    langfuse_host: str = "http://langfuse:3000"
    alert_webhook_url: str = ""
    prometheus_url: str = "http://prometheus:9090"
    minio_url: str = "http://minio:9000"
    aegis_api_url: str = "http://api:8000"  # API vue du worker (campagnes Red Team)

    # Comptes de démonstration
    demo_admin_password: SecretStr = SecretStr("")
    demo_analyst_password: SecretStr = SecretStr("")
    demo_user_password: SecretStr = SecretStr("")

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url:
            return self.database_url
        pwd = self.postgres_password.get_secret_value()
        return (
            f"postgresql+psycopg://{self.postgres_user}:{pwd}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
