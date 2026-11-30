from fastapi import FastAPI, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from app.routes.api import router
from app.routes.predict import router as predict_router

app = FastAPI(title="Millennium Copilot", version="0.1.0")
app.include_router(router)
app.include_router(predict_router)
# Solo nombres locales: evita accesos por DNS rebinding a datos privados.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


@app.middleware("http")
async def avoid_caching_private_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response
