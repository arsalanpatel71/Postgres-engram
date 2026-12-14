from __future__ import annotations

import psycopg

from .connector import connect
from .execute import (
    SESSION_COLLECTION,
    append_session_entry,
    PROFILE_COLLECTION,
    append_to_row,
    create_collection,
    delete_row,
    fetch_collections,
    fetch_rows,
    init_schema,
    insert_row,
    update_entry,
    validate_collection_name,
)
from .models import AppendResult, Collection, DeleteResult, Item, Row, WriteResult


# Save `text` into `collection`, creating the collection's table first if it is new
def save_memory(
    conn: psycopg.Connection,
    *,
    user_id: str,
    session_id: str,
    collection: str,
    text: str,
    description: str | None = None,
    row_id: int | None = None,
    label: str | None = None,
    metadata: dict | None = None,
) -> WriteResult:
    if collection not in {c.name for c in fetch_collections(conn)}:
        if not description:
            raise ValueError(f"Collection {collection!r} is new, so a description is required.")
        create_collection(conn, collection, description)
    if row_id is not None:
        return append_to_row(conn, user_id, collection, row_id, text, metadata)
    return insert_row(conn, user_id, collection, session_id, label or text[:60], text, metadata)


# Connect, make sure the catalog and `sessions` table exist, then save
def main(
    *,
    user_id: str,
    session_id: str,
    collection: str,
    text: str,
    description: str | None = None,
    row_id: int | None = None,
    label: str | None = None,
    metadata: dict | None = None,
    dsn: str | None = None,
) -> WriteResult:
    with connect(dsn) as conn:
        init_schema(conn)
        return save_memory(
            conn, user_id=user_id, session_id=session_id, collection=collection, text=text,
            description=description, row_id=row_id, label=label, metadata=metadata,
        )


__all__ = [
    "PROFILE_COLLECTION",
    "SESSION_COLLECTION",
    "AppendResult",
    "Collection",
    "DeleteResult",
    "Item",
    "Row",
    "WriteResult",
    "append_session_entry",
    "append_to_row",
    "connect",
    "create_collection",
    "delete_row",
    "fetch_collections",
    "fetch_rows",
    "init_schema",
    "insert_row",
    "main",
    "save_memory",
    "update_entry",
    "validate_collection_name",
]
