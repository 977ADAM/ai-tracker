"""Server-rendered HTML for the local PostgreSQL browser."""

import json
from html import escape
from urllib.parse import urlencode

from app.db import database_browser

PAGE_STYLE = """
  :root { color-scheme: light dark; font: 14px system-ui, sans-serif; }
  body { margin: 0; padding: 2px; }
  main { display: grid; grid-template-columns: minmax(0, 15rem) minmax(0, 1fr); gap: 1rem; }
  nav, .preview { border: 1px solid GrayText; border-radius: 8px; overflow: auto; }
  nav { padding: .375rem; max-height: 75vh; align-self: start; }
  nav a { display: block; padding: .5rem; border-radius: 4px; color: inherit;
          text-decoration: none; overflow-wrap: anywhere; }
  nav a[aria-current], nav a:hover { background: color-mix(in srgb, CanvasText 12%, Canvas); }
  h2 { margin: 0 0 .75rem; font-size: 1.125rem; overflow-wrap: anywhere; }
  table { width: 100%; border-collapse: collapse; text-align: left; }
  th, td { padding: .5rem .75rem; border-bottom: 1px solid GrayText; vertical-align: top; }
  tr:last-child td { border-bottom: 0; }
  th { background: color-mix(in srgb, CanvasText 8%, Canvas); white-space: nowrap; }
  td div { min-width: 5rem; max-width: 22rem; max-height: 8rem; overflow: auto;
           white-space: pre-wrap; overflow-wrap: anywhere; font: .85rem monospace; }
  .preview p { padding: 0 .75rem; }
  @media (max-width: 700px) {
    main { grid-template-columns: minmax(0, 1fr); }
    nav { max-height: 12rem; }
  }
"""


def _format_cell(value: object) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, str):
        return escape(value)
    return escape(json.dumps(value, ensure_ascii=False))


def render_database_browser(dsn: str, schema: str | None, table: str | None) -> str:
    tables = database_browser.list_tables(dsn)
    if not tables:
        content = "<p>В базе нет доступных таблиц.</p>"
    else:
        selected = next(
            (
                item
                for item in tables
                if (item["schema"], item["name"]) == (schema, table)
            ),
            None,
        ) or next(
            (
                item
                for item in tables
                if (item["schema"], item["name"]) == ("public", "projects")
            ),
            tables[0],
        )
        links = []
        for item in tables:
            query = escape(urlencode({"schema": item["schema"], "table": item["name"]}))
            label = escape(f"{item['schema']}.{item['name']}")
            current = ' aria-current="page"' if item == selected else ""
            links.append(f'<a href="?{query}"{current}>{label}</a>')

        title = escape(f"{selected['schema']}.{selected['name']}")
        preview = database_browser.preview_table(
            dsn, selected["schema"], selected["name"]
        )
        if preview is None:
            result = "<p>Таблица не найдена.</p>"
        else:
            columns = preview["columns"]
            headers = "".join(
                f'<th scope="col">{escape(column)}</th>' for column in columns
            )
            rows = []
            for row in preview["rows"]:
                cells = "".join(
                    f"<td><div>{_format_cell(row[column])}</div></td>"
                    for column in columns
                )
                rows.append(f"<tr>{cells}</tr>")
            empty = "" if rows else "<p>В таблице нет строк.</p>"
            result = (
                f'<div class="preview"><table aria-label="Первые 10 строк"><thead><tr>{headers}</tr></thead>'
                f"<tbody>{''.join(rows)}</tbody></table>{empty}</div>"
            )
        content = (
            f'<main><nav aria-label="Таблицы базы данных">{"".join(links)}</nav>'
            f'<section aria-labelledby="selected"><h2 id="selected">{title}</h2>{result}</section></main>'
        )

    return (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Таблицы базы данных</title><style>{PAGE_STYLE}</style></head>"
        f"<body>{content}</body></html>"
    )
