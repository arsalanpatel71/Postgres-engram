from __future__ import annotations

import psycopg

from ..db_connector.postgres import PROFILE_COLLECTION, fetch_rows


# The small always-loaded profile: the user's email and everything current in `profile`
def load_profile(conn: psycopg.Connection, user_id: str) -> str:
    lines = [f"email_id: {user_id}"]
    try:
        for row in fetch_rows(conn, user_id, PROFILE_COLLECTION):
            lines += [f"- {item.text}" for item in row.items]
    except LookupError:
        pass
    return "\n".join(lines)
