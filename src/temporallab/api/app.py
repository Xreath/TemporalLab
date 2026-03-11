"""FastAPI application entry point."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from temporallab.api.routes import router
from temporallab.db.session import engine
from temporallab.models.order import Base


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Create tables on startup (dev convenience)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


app = FastAPI(
    title="TemporalLab — Order Management",
    description="Fault-tolerant e-commerce order processing with Temporal workflows",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(router, prefix="/api")
