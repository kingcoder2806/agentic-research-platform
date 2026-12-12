"""FastAPI application entry point."""

from fastapi import FastAPI
from pydantic import BaseModel

from backend.config import get_settings


class HealthResponse(BaseModel):
    status: str
    app: str
    environment: str


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.app_name)

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        # Liveness only: reports that the process is up and serving requests.
        # Dependency checks (Postgres, Pinecone) belong in a separate readiness check later.
        return HealthResponse(status="ok", app=settings.app_name, environment=settings.app_env)

    return app


app = create_app()
