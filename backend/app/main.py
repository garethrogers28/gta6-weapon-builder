from fastapi import FastAPI

from .api.catalogue import router as catalogue_router
from .api.health import router as health_router

app = FastAPI(title="GTA 6 Weapon Builder")
app.include_router(health_router)
app.include_router(catalogue_router)
