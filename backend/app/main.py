from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.builds import router as builds_router
from .api.catalogue import get_database_path, get_snapshot_path, router as catalogue_router
from .api.health import router as health_router
from .refresh_metaforge import start_automatic_refresh

# The Vite development server runs on a different port, so browsers treat it
# as a different origin and block its requests unless the API allows them.
# Only the local development addresses are allowed. POST is needed to
# evaluate builds, and the Content-Type header is needed to send them as
# JSON, which makes browsers check with the API first.
LOCAL_FRONTEND_ORIGINS = ["http://127.0.0.1:5173", "http://localhost:5173"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Uses the same database as the API, including any test or preview override.
    database_path = app.dependency_overrides.get(get_database_path, get_database_path)()
    # Runs in the background and only contacts MetaForge if 24 hours have passed.
    start_automatic_refresh(database_path, get_snapshot_path())
    yield


app = FastAPI(title="GTA 6 Weapon Builder", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=LOCAL_FRONTEND_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
app.include_router(health_router)
app.include_router(catalogue_router)
app.include_router(builds_router)
