from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://temporallab:temporallab@localhost:5432/temporallab"

    temporal_host: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "order-processing"

    app_host: str = "0.0.0.0"
    app_port: int = 8000

    model_config = {"env_file": ".env"}


settings = Settings()
