from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    RABBITMQ_URL: str = "amqp://transcriber:change-me@rabbitmq:5672/%2Fmolitva"
    RABBITMQ_PASSWORD_FILE: str | None = None
    RABBITMQ_TLS_CA_FILE: str | None = None
    RABBITMQ_TLS_CERT_FILE: str | None = None
    RABBITMQ_TLS_KEY_FILE: str | None = None
    EVENT_EXCHANGE: str = "molitva.events"
    EVENT_RETRY_EXCHANGE: str = "molitva.retry"
    TRANSCRIPTION_QUEUE: str = "transcriber.jobs"
    EVENT_PREFETCH: int = 1
    EVENT_MAX_BYTES: int = 1_048_576
    EVENT_MAX_ATTEMPTS: int = 5
    EVENT_RECONNECT_MIN_SECONDS: float = 1.0
    EVENT_RECONNECT_MAX_SECONDS: float = 30.0

    MODEL_PATH: str
    MEDIA_BASE_URL: str = "http://media:3004"
    MEDIA_DOWNLOAD_TIMEOUT_SECONDS: float = 120.0
    MEDIA_MAX_BYTES: int = 1_073_741_824


settings = Settings()
