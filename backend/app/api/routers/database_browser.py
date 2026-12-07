"""Local database browser routes."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, JsonValue

from app.api.database_browser_view import render_database_browser
from app.db import database_browser


def require_local_client(request: Request) -> None:
    if request.client is None or request.client.host not in (
        "127.0.0.1",
        "::1",
        "::ffff:127.0.0.1",
    ):
        raise HTTPException(403, "Просмотр базы доступен только на локальном сервере")


router = APIRouter(
    prefix="/database",
    tags=["database"],
    dependencies=[Depends(require_local_client)],
)


class TableName(BaseModel):
    schema_name: str = Field(alias="schema")
    name: str


class TableCatalog(BaseModel):
    tables: list[TableName]


class TablePreview(BaseModel):
    columns: list[str]
    rows: list[dict[str, JsonValue]]


@router.get("/browser", response_class=HTMLResponse, include_in_schema=False)
def browser(request: Request, schema: str | None = None, table: str | None = None):
    content = render_database_browser(
        request.app.state.settings.database_url, schema, table
    )
    return HTMLResponse(
        content,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/tables", response_model=TableCatalog)
def list_tables(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {
        "tables": database_browser.list_tables(request.app.state.settings.database_url)
    }


@router.get("/tables/{schema}/{table}", response_model=TablePreview)
def preview_table(schema: str, table: str, request: Request, response: Response):
    result = database_browser.preview_table(
        request.app.state.settings.database_url, schema, table
    )
    if result is None:
        raise HTTPException(404, "Таблица не найдена")
    response.headers["Cache-Control"] = "no-store"
    return result
