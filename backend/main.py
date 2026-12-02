from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import Error as PostgresError, InterfaceError, OperationalError
from pydantic import BaseModel

from api import ApiError, router
from projects import load_projects
from database import DatabaseSettings


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class HealthError(BaseModel):
    code: Literal["database_unavailable"] = "database_unavailable"
    message: str = "PostgreSQL is unavailable."


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.database = DatabaseSettings.from_env()
    app.state.projects = load_projects()
    yield


app = FastAPI(title="MTS Digital ML Team", lifespan=lifespan)
app.include_router(router)


@app.exception_handler(ApiError)
async def api_error(request: Request, exc: ApiError):
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={
        "code": "invalid_input", "message": "Request fields or query parameters are invalid.",
    })


@app.exception_handler(InterfaceError)
@app.exception_handler(OperationalError)
async def database_unavailable(request: Request, exc: PostgresError):
    return JSONResponse(status_code=503, content=HealthError().model_dump())


@app.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"model": HealthError, "description": "PostgreSQL is unavailable"}},
)
def health(request: Request, response: Response) -> HealthResponse | JSONResponse:
    headers = {"Cache-Control": "no-store"}
    try:
        request.app.state.database.check()
    except PostgresError:
        return JSONResponse(status_code=503, content=HealthError().model_dump(), headers=headers)

    response.headers.update(headers)
    return HealthResponse()
