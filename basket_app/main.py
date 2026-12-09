import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from .config import PROJECT_ROOT

from .api import api_router
from .auth import auth_router
from .personal_data import router as private_dataset_router
from .tasks import router as task_router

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
app.include_router(private_dataset_router)
app.include_router(task_router)
logger = logging.getLogger("uvicorn.error")


@app.exception_handler(SQLAlchemyError)
async def database_error_response(request: Request, exc: SQLAlchemyError) -> JSONResponse:
    reference = uuid4().hex[:12]
    route = getattr(request.scope.get("route"), "path", "unknown")
    logger.error(
        "Database error %s on %s %s: %s (SQLSTATE %s)",
        reference, request.method, route, type(exc).__name__,
        getattr(getattr(exc, "orig", None), "sqlstate", None),
    )
    status = 503 if isinstance(exc, OperationalError) else 500
    return JSONResponse(status_code=status, content={
        "detail": f"The database request could not be completed. Reference {reference}.",
    })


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
