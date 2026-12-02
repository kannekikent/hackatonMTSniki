from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from psycopg import Error as PostgresError
from pydantic import BaseModel

from database import DatabaseSettings


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class HealthError(BaseModel):
    code: Literal["database_unavailable"] = "database_unavailable"
    message: str = "PostgreSQL is unavailable."


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.database = DatabaseSettings.from_env()
    yield


app = FastAPI(title="MTS Digital ML Team", lifespan=lifespan)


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
