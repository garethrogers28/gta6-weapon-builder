from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api.builds import router as builds_router
from .api.catalogue import get_snapshot_path, router as catalogue_router
from .api.health import router as health_router
from .db.connection import BACKEND_DIRECTORY, get_database_path
from .db.initialise import initialise_database
from .refresh_metaforge import start_automatic_refresh

# The Vite development server runs on a different port, so browsers treat it
# as a different origin and block its requests unless the API allows them.
# Only the local development addresses are allowed. POST is needed to
# evaluate builds, and the Content-Type header is needed to send them as
# JSON, which makes browsers check with the API first.
LOCAL_FRONTEND_ORIGINS = ["http://127.0.0.1:5173", "http://localhost:5173"]


@asynccontextmanager
async def lifespan(app: FastAPI, *, initialise_storage: bool = False):
    # Uses the same database as the API, including any test or preview override.
    database_path = app.dependency_overrides.get(get_database_path, get_database_path)()
    snapshot_path = get_snapshot_path()
    if initialise_storage:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        initialise_database(database_path)

    # Runs in the background and only contacts MetaForge if 24 hours have passed.
    start_automatic_refresh(database_path, snapshot_path)
    yield


def create_app(frontend_dist: Path | None = None) -> FastAPI:
    application = FastAPI(
        title="GTA 6 Weapon Builder",
        lifespan=partial(lifespan, initialise_storage=frontend_dist is not None),
    )
    application.include_router(health_router)
    application.include_router(catalogue_router)
    application.include_router(builds_router)

    if frontend_dist is None:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=LOCAL_FRONTEND_ORIGINS,
            allow_methods=["GET", "POST"],
            allow_headers=["Content-Type"],
        )
    else:
        index = frontend_dist / "index.html"
        if not index.is_file():
            raise RuntimeError(f"Built frontend is missing at {index}. Run the Vite production build.")

        @application.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
        def frontend_index() -> FileResponse:
            return FileResponse(index)

        # React uses in-page navigation, so no catch-all can intercept API requests.
        application.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")
        images = frontend_dist / "images"
        if images.is_dir():
            application.mount("/images", StaticFiles(directory=images), name="images")

    return application


def create_production_app() -> FastAPI:
    return create_app(BACKEND_DIRECTORY / "frontend-dist")


app = create_app()
