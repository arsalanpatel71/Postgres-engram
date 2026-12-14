from __future__ import annotations

import logging
import re
from importlib import resources

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from .models import AppendResult, Collection, DeleteResult, Item, Row, WriteResult

log = logging.getLogger(__name__)

SESSION_COLLECTION = "sessions"
SESSION_DESCRIPTION = "Every turn of every session, kept per user and session."
PROFILE_COLLECTION = "profile"
PROFILE_DESCRIPTION = (
    "The user's own personal information only: their name, nickname, email, age, location, language and "
    "contact details. Nothing about work, projects, preferences or opinions."
)
PROFILE_ITEMS_PER_ROW = 15

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
RESERVED_NAMES = {"collections", SESSION_COLLECTION}

_COLLECTION_TABLE = sql.SQL(
    """
    CREATE TABLE IF NOT EXISTS {table} (
        id         BIGSERIAL PRIMARY KEY,
        user_id    TEXT NOT NULL,
        label      TEXT NOT NULL DEFAULT '',
        session_id TEXT NOT NULL,
        entries    JSONB NOT NULL DEFAULT '[]',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )
    """
)
_COLLECTION_INDEX = sql.SQL("CREATE INDEX IF NOT EXISTS {index} ON {table} (user_id, updated_at DESC)")

_SESSION_APPEND = """
    INSERT INTO sessions (user_id, session_id, entries)
    VALUES (%(user_id)s, %(session_id)s, jsonb_build_array(jsonb_build_object('ts', now()) || %(entry)s))
    ON CONFLICT (user_id, session_id)
    DO UPDATE SET entries = sessions.entries || EXCLUDED.entries, updated_at = now()
    RETURNING (xmax = 0) AS created, jsonb_array_length(sessions.entries) AS entries
"""

_INSERT_ROW = sql.SQL(
    """
    INSERT INTO {table} (user_id, label, session_id, entries)
    VALUES (%(user_id)s, %(label)s, %(session_id)s,
            jsonb_build_array(jsonb_build_object('ts', now()) || %(entry)s))
    RETURNING id AS row_id, true AS created, 1 AS entries
    """
)

_APPEND_TO_ROW = sql.SQL(
    """
    UPDATE {table}
    SET entries = entries || jsonb_build_array(jsonb_build_object('ts', now()) || %(entry)s),
        updated_at = now()
    WHERE id = %(row_id)s AND user_id = %(user_id)s
    RETURNING id AS row_id, false AS created, jsonb_array_length(entries) AS entries
    """
)

_FETCH_ROWS = sql.SQL(
    """
    SELECT id, label, session_id, entries
    FROM {table}
    WHERE user_id = %(user_id)s
    ORDER BY updated_at DESC
    LIMIT %(limit)s
    """
)

_UPDATE_ENTRY = sql.SQL(
    """
    UPDATE {table}
    SET entries = jsonb_set(entries, ARRAY[%(index)s::text],
                            (entries -> %(index)s::int) || jsonb_build_object('superseded', true, 'superseded_at', now()))
                  || jsonb_build_array(jsonb_build_object('ts', now(), 'supersedes', %(index)s::int) || %(entry)s),
        updated_at = now()
    WHERE id = %(row_id)s AND user_id = %(user_id)s
      AND jsonb_typeof(entries -> %(index)s::int) = 'object'
      AND coalesce((entries -> %(index)s::int ->> 'superseded')::boolean, false) = false
    RETURNING id AS row_id, false AS created, jsonb_array_length(entries) AS entries,
              entries -> %(index)s::int ->> 'text' AS replaced
    """
)

_DELETE_ROW = sql.SQL("DELETE FROM {table} WHERE id = %(row_id)s AND user_id = %(user_id)s RETURNING id AS row_id, label")


def validate_collection_name(name: str) -> None:
    if not NAME_PATTERN.match(name) or name.startswith("pg_"):
        raise ValueError(f"Invalid collection name {name!r}: use 2-40 chars of a-z, 0-9, _ starting with a letter.")
    if name in RESERVED_NAMES:
        raise ValueError(f"Collection name {name!r} is reserved.")


def _reject_old_layout(conn: psycopg.Connection) -> None:
    old = conn.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'collections' AND column_name = 'id'
        """
    ).fetchone()
    if old:
        raise RuntimeError(
            "This database has a `collections` table from an older layout. "
            "Use a fresh database, or rename the old `collections` and `documents` tables first."
        )


# Create the `collections` catalog and the `sessions` table if missing
def init_schema(conn: psycopg.Connection) -> None:
    _reject_old_layout(conn)
    conn.execute(resources.files(__package__).joinpath("schema.sql").read_text(encoding="utf-8"))
    conn.execute(
        "INSERT INTO collections (name, description) VALUES (%s, %s) ON CONFLICT (name) DO NOTHING",
        (SESSION_COLLECTION, SESSION_DESCRIPTION),
    )
    create_collection(conn, PROFILE_COLLECTION, PROFILE_DESCRIPTION)
    conn.execute(
        "UPDATE collections SET description = %s WHERE name = %s AND description <> %s",
        (PROFILE_DESCRIPTION, PROFILE_COLLECTION, PROFILE_DESCRIPTION),
    )
    conn.execute(
        "UPDATE collections SET description = %s WHERE name = %s AND description <> %s",
        (SESSION_DESCRIPTION, SESSION_COLLECTION, SESSION_DESCRIPTION),
    )


# Create a new table for `name` and list it in the catalog
def create_collection(conn: psycopg.Connection, name: str, description: str) -> Collection:
    validate_collection_name(name)
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (name,))
        conn.execute(_COLLECTION_TABLE.format(table=sql.Identifier(name)))
        conn.execute(
            _COLLECTION_INDEX.format(index=sql.Identifier(f"{name}_user_idx"), table=sql.Identifier(name))
        )
        row = conn.execute(
            """
            INSERT INTO collections (name, description) VALUES (%s, %s)
            ON CONFLICT (name) DO UPDATE SET name = collections.name
            RETURNING name, description
            """,
            (name, description),
        ).fetchone()
    log.info("Collection ready: table %r (%s)", row["name"], row["description"])
    return Collection(**row)


def fetch_collections(conn: psycopg.Connection) -> list[Collection]:
    rows = conn.execute("SELECT name, description FROM collections ORDER BY name").fetchall()
    return [Collection(**row) for row in rows]


def _require_collection(conn: psycopg.Connection, collection: str) -> None:
    if conn.execute("SELECT 1 FROM collections WHERE name = %s", (collection,)).fetchone() is None:
        log.warning("DB access rejected: no collection %r in the catalog", collection)
        raise LookupError(f"No collection {collection!r}.")


def _entry(text: str, metadata: dict | None, **extra: str) -> Jsonb:
    return Jsonb({"text": text, **(metadata or {}), **extra})


def append_session_entry(
    conn: psycopg.Connection, user_id: str, session_id: str, text: str, role: str | None = None
) -> AppendResult:
    log.info("DB save started: user=%s table=%s session=%s", user_id, SESSION_COLLECTION, session_id)
    try:
        row = conn.execute(
            _SESSION_APPEND,
            {
                "user_id": user_id,
                "session_id": session_id,
                "entry": _entry(text, None, **({"role": role} if role else {})),
            },
        ).fetchone()
    except psycopg.Error as exc:
        log.error("DB save failed: table=%s session=%s error=%s", SESSION_COLLECTION, session_id, exc)
        raise
    log.info(
        "DB saved: table=%s session=%s %s, entries in row=%s",
        SESSION_COLLECTION, session_id, "new row" if row["created"] else "appended to existing row", row["entries"],
    )
    return AppendResult(session_id=session_id, **row)


def _current_items(entries: list[dict]) -> tuple[Item, ...]:
    items = [
        Item(index=i, text=e.get("text", ""), date=e.get("date"))
        for i, e in enumerate(entries)
        if not e.get("superseded")
    ]
    return tuple(items[-PROFILE_ITEMS_PER_ROW:])


def fetch_rows(conn: psycopg.Connection, user_id: str, collection: str, limit: int = 30) -> list[Row]:
    _require_collection(conn, collection)
    rows = conn.execute(
        _FETCH_ROWS.format(table=sql.Identifier(collection)), {"user_id": user_id, "limit": limit}
    ).fetchall()
    return [
        Row(
            id=row["id"], label=row["label"], session_id=row["session_id"],
            entries=len(row["entries"]), items=_current_items(row["entries"]),
        )
        for row in rows
    ]


def insert_row(
    conn: psycopg.Connection,
    user_id: str,
    collection: str,
    session_id: str,
    label: str,
    text: str,
    metadata: dict | None = None,
) -> WriteResult:
    log.info("DB save started: user=%s table=%s new row %r", user_id, collection, label)
    _require_collection(conn, collection)
    try:
        row = conn.execute(
            _INSERT_ROW.format(table=sql.Identifier(collection)),
            {
                "user_id": user_id,
                "label": label,
                "session_id": session_id,
                "entry": _entry(text, metadata),
            },
        ).fetchone()
    except psycopg.Error as exc:
        log.error("DB save failed: table=%s error=%s", collection, exc)
        raise
    log.info("DB saved: table=%s new row id=%s", collection, row["row_id"])
    return WriteResult(collection=collection, **row)


def append_to_row(
    conn: psycopg.Connection,
    user_id: str,
    collection: str,
    row_id: int,
    text: str,
    metadata: dict | None = None,
) -> WriteResult:
    log.info("DB save started: user=%s table=%s append to row id=%s", user_id, collection, row_id)
    _require_collection(conn, collection)
    try:
        row = conn.execute(
            _APPEND_TO_ROW.format(table=sql.Identifier(collection)),
            {"user_id": user_id, "row_id": row_id, "entry": _entry(text, metadata)},
        ).fetchone()
    except psycopg.Error as exc:
        log.error("DB save failed: table=%s row=%s error=%s", collection, row_id, exc)
        raise
    if row is None:
        log.warning("DB save rejected: no row id=%s in %r for user=%s", row_id, collection, user_id)
        raise LookupError(f"No row {row_id} in {collection!r} for this user.")
    log.info("DB saved: table=%s appended to row id=%s, entries in row=%s", collection, row["row_id"], row["entries"])
    return WriteResult(collection=collection, **row)


def update_entry(
    conn: psycopg.Connection,
    user_id: str,
    collection: str,
    row_id: int,
    entry_index: int,
    text: str,
    metadata: dict | None = None,
) -> WriteResult:
    log.info("DB save started: user=%s table=%s update entry %s of row id=%s", user_id, collection, entry_index, row_id)
    _require_collection(conn, collection)
    try:
        row = conn.execute(
            _UPDATE_ENTRY.format(table=sql.Identifier(collection)),
            {
                "user_id": user_id,
                "row_id": row_id,
                "index": entry_index,
                "entry": _entry(text, metadata),
            },
        ).fetchone()
    except psycopg.Error as exc:
        log.error("DB save failed: table=%s row=%s error=%s", collection, row_id, exc)
        raise
    if row is None:
        log.warning("DB save rejected: no current entry %s in row id=%s of %r for user=%s", entry_index, row_id, collection, user_id)
        raise LookupError(f"No current entry {entry_index} in row {row_id} of {collection!r} for this user.")
    log.info("DB saved: table=%s row id=%s entry %s superseded (was %r)", collection, row["row_id"], entry_index, row["replaced"])
    return WriteResult(collection=collection, **row)


def delete_row(conn: psycopg.Connection, user_id: str, collection: str, row_id: int) -> DeleteResult:
    log.info("DB delete started: user=%s table=%s row id=%s", user_id, collection, row_id)
    _require_collection(conn, collection)
    try:
        row = conn.execute(
            _DELETE_ROW.format(table=sql.Identifier(collection)), {"user_id": user_id, "row_id": row_id}
        ).fetchone()
    except psycopg.Error as exc:
        log.error("DB delete failed: table=%s row=%s error=%s", collection, row_id, exc)
        raise
    if row is None:
        log.warning("DB delete rejected: no row id=%s in %r for user=%s", row_id, collection, user_id)
        raise LookupError(f"No row {row_id} in {collection!r} for this user.")
    log.info("DB deleted: table=%s row id=%s (%r)", collection, row["row_id"], row["label"])
    return DeleteResult(collection=collection, **row)
