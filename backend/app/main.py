from fastapi import FastAPI

from .api.health import router

app = FastAPI(title="GTA 6 Weapon Builder")
app.include_router(router)
