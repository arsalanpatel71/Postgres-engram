from __future__ import annotations

import json
import logging

import psycopg
from psycopg import sql

from ..db_connector.postgres import SESSION_COLLECTION, fetch_collections
from .specs import TOOL_SPECS

log = logging.getLogger(__name__)

MAX_QUERY_ROWS = 50
MAX_RESULT_CHARS = 8000
OPERATORS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


def _without_history(entries: list[dict]) -> list[dict]:
    return [e for e in entries if not e.get("superseded")]


def _like(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# The read tools for one logged-in user
class MemoryTools:
    def __init__(self, conn: psycopg.Connection, user_id: str) -> None:
        self._conn = conn
        self._user_id = user_id
        self._handlers = {
            "list_collections": self.list_collections,
            "describe_collection": self.describe_collection,
            "query_collection": self.query_collection,
            "search_memory": self.search_memory,
        }

    def specs(self) -> list[dict]:
        return TOOL_SPECS

    def run(self, name: str, arguments: dict) -> str:
        log.info("Memory tool called: %s %s", name, json.dumps(arguments, default=str)[:300])
        handler = self._handlers.get(name)
        try:
            if handler is None:
                raise ValueError(f"Unknown tool {name!r}.")
            result = handler(**arguments)
        except (LookupError, ValueError, TypeError, psycopg.Error) as exc:
            log.warning("Memory tool %s failed: %s", name, exc)
            result = {"error": str(exc)}
        text = json.dumps(result, default=str, ensure_ascii=False)
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + " ...[truncated, narrow the query]"
        return text

    def list_collections(self) -> list[dict]:
        return [{"name": c.name, "description": c.description} for c in fetch_collections(self._conn)]

    def _catalog_names(self) -> set[str]:
        return {c.name for c in fetch_collections(self._conn)}

    def _columns(self, collection: str) -> list[dict]:
        if collection not in self._catalog_names():
            raise LookupError(f"No collection {collection!r}. Use list_collections to see what exists.")
        rows = self._conn.execute(
            """
            SELECT column_name AS "column", data_type AS type FROM information_schema.columns
            WHERE table_schema = current_schema() AND table_name = %s ORDER BY ordinal_position
            """,
            (collection,),
        ).fetchall()
        return rows

    def describe_collection(self, collection: str) -> dict:
        return {"collection": collection, "columns": self._columns(collection)}

    def query_collection(
        self,
        collection: str,
        columns: list[str] | None = None,
        filters: list[dict] | None = None,
        order_by: str | None = None,
        descending: bool = True,
        limit: int = 20,
        include_history: bool = False,
    ) -> dict:
        real = {c["column"] for c in self._columns(collection)}
        columns = columns or sorted(real)
        for name in [*columns, *([order_by] if order_by else []), *[f.get("column") for f in filters or []]]:
            if name not in real:
                raise ValueError(f"Unknown column {name!r}. Columns of {collection!r}: {sorted(real)}")

        conditions = [sql.SQL("user_id = %s")]
        params: list = [self._user_id]
        for f in filters or []:
            column, op, value = f["column"], f.get("op"), f.get("value")
            if op == "contains":
                conditions.append(sql.SQL("{}::text ILIKE %s").format(sql.Identifier(column)))
                params.append(_like(str(value)))
            elif op in OPERATORS:
                if column == "entries":
                    raise ValueError("The entries column only supports the 'contains' operator.")
                conditions.append(sql.SQL("{} {} %s").format(sql.Identifier(column), sql.SQL(OPERATORS[op])))
                params.append(value)
            else:
                raise ValueError(f"Unknown operator {op!r}. Use one of: {sorted([*OPERATORS, 'contains'])}")

        order = order_by or ("updated_at" if "updated_at" in real else None)
        query = sql.SQL("SELECT {cols} FROM {table} WHERE {where}").format(
            cols=sql.SQL(", ").join(sql.Identifier(c) for c in columns),
            table=sql.Identifier(collection),
            where=sql.SQL(" AND ").join(conditions),
        )
        if order:
            query += sql.SQL(" ORDER BY {} {}").format(sql.Identifier(order), sql.SQL("DESC" if descending else "ASC"))
        query += sql.SQL(" LIMIT %s")
        params.append(max(1, min(int(limit), MAX_QUERY_ROWS)))

        rows = self._conn.execute(query, params).fetchall()
        if "entries" in columns and not include_history:
            for row in rows:
                row["entries"] = _without_history(row["entries"])
        return {"collection": collection, "rows": rows}

    def search_memory(self, text: str, limit: int = 5, include_sessions: bool = False) -> list[dict]:
        limit = max(1, min(int(limit), 10))
        needle = text.strip().lower()
        if not needle:
            raise ValueError("text must not be empty.")
        found = []
        for collection in sorted(self._catalog_names()):
            if collection == SESSION_COLLECTION and not include_sessions:
                continue
            rows = self._conn.execute(
                sql.SQL(
                    "SELECT t.id, to_jsonb(t) ->> 'label' AS label, t.entries FROM {table} t "
                    "WHERE t.user_id = %s AND t.entries::text ILIKE %s ORDER BY t.updated_at DESC LIMIT %s"
                ).format(table=sql.Identifier(collection)),
                (self._user_id, _like(text.strip()), limit),
            ).fetchall()
            for row in rows:
                matches = [
                    {"text": e.get("text", ""), "date": e.get("date")}
                    for e in _without_history(row["entries"])
                    if needle in e.get("text", "").lower()
                ]
                if matches:
                    found.append({"collection": collection, "row_id": row["id"], "label": row["label"], "matches": matches})
        return found
