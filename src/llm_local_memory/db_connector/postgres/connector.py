from __future__ import annotations

import logging

import psycopg
from psycopg.rows import dict_row

from ...config import get_settings

log = logging.getLogger(__name__)


def connect(dsn: str | None = None) -> psycopg.Connection:
    dsn = dsn or get_settings().database_url
    if not dsn:
        raise RuntimeError("No database URL. Set DATABASE_URL in .env (see .env.example).")
    conn = psycopg.connect(dsn, autocommit=True, row_factory=dict_row)
    info = conn.info
    log.info("DB connected: %s@%s:%s/%s", info.user, info.host, info.port, info.dbname)
    return conn
