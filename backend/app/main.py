from fastapi import FastAPI, Request

from app.routes.api import router

app = FastAPI(title="Millennium Copilot", version="0.1.0")
app.include_router(router)


@app.middleware("http")
async def avoid_caching_private_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response
