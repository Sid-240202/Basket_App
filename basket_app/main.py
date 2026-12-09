from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import PROJECT_ROOT

from .api import api_router
from .auth import auth_router

app = FastAPI(
    title="Supermarket Basket Analytics API",
    version="1.0.0",
    description="Authenticated API for supermarket basket data, analytics and recommendations.",
)

app.mount(
    "/static",
    StaticFiles(directory=PROJECT_ROOT / "frontend" / "static"),
    name="static",
)
app.include_router(auth_router)
app.include_router(api_router)


@app.exception_handler(RequestValidationError)
async def validation_error_response(request, exc: RequestValidationError) -> JSONResponse:
    detail = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "frontend" / "index.html")


@app.get("/health", tags=["health"])
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}
