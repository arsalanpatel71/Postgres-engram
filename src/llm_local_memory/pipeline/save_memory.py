from __future__ import annotations

import logging
from datetime import datetime, timezone

import psycopg

from ..config import get_settings
from ..db_connector.postgres import (
    SESSION_COLLECTION,
    append_session_entry,
    append_to_row,
    create_collection,
    delete_row,
    fetch_collections,
    fetch_rows,
    insert_row,
    update_entry,
    validate_collection_name,
)
from ..db_connector.postgres.models import Collection, Row
from ..jev_connector import JevClient
from ..llm_connector import LLMConnector
from ..utils import MemoryReply, find_json_object
from .models import Decision, PipelineResult, Ranking, RowDecision

log = logging.getLogger(__name__)

NO_MATCH = "none_of_these"
LABEL_LENGTH = 60
FORGET_PREFIX = "forget:"

RANK_INSTRUCTIONS = (
    "Which collection should this saved memory be filed under? "
    f"Choose {NO_MATCH} if it is a different kind of information from every collection."
)
NO_MATCH_DESCRIPTION = "None of the above: a different kind of information from every collection listed."

PROPOSE_PROMPT = """A memory needs a new collection (a database table) to be filed in. Reply with one JSON object and nothing else:
{{"name": "<snake_case, 2 to 40 characters>", "description": "<one sentence>"}}

The description says what kind of information the collection holds, in general terms, so that similar \
future memories fit it too. Do not put the specific fact in the description.

Existing collection names (do not reuse): {existing}

Memory to file: {text}"""

CONTEXT = """Context
- Today: {date}
- User: {user}
- Session: {session} (rows marked [this session] were started in it)
- The user's message that led to this: {source!r}

Existing rows of this user, most recently updated first, each with its current entries.
row_id and entry in your answer are plain whole numbers, for example 7 and 0:
{rows}
"""

RECONCILE_PROMPT = """You keep one user's memories in the database table "{table}" ({description}).
Each row groups related memories under a label.

Read what is stored, then decide what to do with the new memory. Reply with one JSON object and nothing else:
{{"action": "duplicate"}}                                   it is already stored, change nothing
{{"action": "add", "row_id": R}}                            same topic as row R, with a new detail
{{"action": "update", "row_id": R, "entry": E}}             it contradicts or replaces entry E of row R (a changed name, a corrected fact)
{{"action": "new_row", "label": "<3 to 8 words>"}}          a different topic from every row

""" + CONTEXT + """
New memory: {text}"""

FORGET_PROMPT = """The user explicitly asked to forget something. Find it in the database table "{table}" ({description}).

Reply with one JSON object and nothing else:
{{"action": "delete", "row_id": R}}     remove row R, which holds what the user asked to forget
{{"action": "none"}}                    no row clearly holds it, or the request is unclear

Delete only if the user's message clearly asks to remove or forget it.

""" + CONTEXT + """
What to forget: {text}"""


# Every turn goes into this session's row in the `sessions` table
def log_turn(
    conn: psycopg.Connection, user_id: str, session_id: str, user_message: str, response: str
) -> None:
    append_session_entry(conn, user_id, session_id, user_message, role="user")
    append_session_entry(conn, user_id, session_id, response, role="assistant")


def is_forget_request(saved_text: str) -> bool:
    return saved_text.strip().lower().startswith(FORGET_PREFIX)


def strip_forget_prefix(saved_text: str) -> str:
    return saved_text.strip()[len(FORGET_PREFIX):].strip() if is_forget_request(saved_text) else saved_text


def fetch_collection_catalog(conn: psycopg.Connection) -> list[Collection]:
    return [c for c in fetch_collections(conn) if c.name != SESSION_COLLECTION]


# Ask Jev how close `text` is to each collection's description
def rank_collections(jev: JevClient, text: str, catalog: list[Collection]) -> Ranking:
    criteria = {c.name: c.description or None for c in catalog}
    criteria[NO_MATCH] = NO_MATCH_DESCRIPTION
    answer = jev.choice(state=text, instructions=RANK_INSTRUCTIONS, criteria=criteria)
    return Ranking(
        scores={c.name: answer.probabilities.get(c.name, 0.0) for c in catalog},
        none_score=answer.probabilities.get(NO_MATCH, 0.0),
        confidence=answer.confidence,
    )


# Reuse the best collection if its score reaches the threshold, otherwise make a new one
def decide_target(ranking: Ranking, threshold: float) -> Decision:
    best_name, best_score = max(ranking.scores.items(), key=lambda item: item[1])
    if best_score >= threshold:
        return Decision(collection=best_name, score=best_score)
    return Decision(collection=None, score=best_score)


# Have the LLM name and describe a new collection for `text`
def propose_collection(llm: LLMConnector, text: str, existing: list[str]) -> Collection:
    raw = llm.complete_text(PROPOSE_PROMPT.format(existing=", ".join(existing) or "none", text=text))
    data = find_json_object(raw, "name") or {}
    name, description = str(data.get("name", "")).strip(), str(data.get("description", "")).strip()
    try:
        validate_collection_name(name)
    except ValueError as exc:
        raise ValueError(f"LLM proposed an unusable collection ({exc}): {raw[:200]!r}") from exc
    if name == NO_MATCH or name in existing or not description:
        raise ValueError(f"LLM proposed an unusable collection: {raw[:200]!r}")
    return Collection(name=name, description=description)


def ensure_collection(conn: psycopg.Connection, target: Collection, *, is_new: bool) -> None:
    if is_new:
        create_collection(conn, target.name, target.description)


def build_metadata(
    user_id: str, session_id: str, user_message: str, now: datetime | None = None
) -> dict:
    now = now or datetime.now(timezone.utc)
    return {
        "date": now.date().isoformat(),
        "user": user_id,
        "session_id": session_id,
        "source_message": user_message,
    }


def fetch_row_candidates(conn: psycopg.Connection, user_id: str, collection: str) -> list[Row]:
    return fetch_rows(conn, user_id, collection)


def _describe_rows(rows: list[Row], session_id: str) -> str:
    lines = []
    for row in rows:
        mark = " [this session]" if row.session_id == session_id else ""
        lines.append(f"row {row.id}: {row.label or '(no label)'}{mark}")
        lines += [f"    entry {item.index} ({item.date or '?'}): {item.text}" for item in row.items]
    return "\n".join(lines)


def _fallback(text: str, rows: list[Row], session_id: str, *, forget: bool) -> RowDecision:
    if forget:
        return RowDecision(action="none", source="fallback")
    same_session = next((row for row in rows if row.session_id == session_id), None)
    if same_session:
        return RowDecision(action="add", row_id=same_session.id, source="fallback")
    return RowDecision(action="new_row", label=text[:LABEL_LENGTH], source="fallback")


def _as_int(value: object, row_id: int | None = None) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and float(value) == int(value):
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if text.isdigit():
            return int(text)
        row_part, _, entry_part = text.partition(".")
        if row_id is not None and row_part == str(row_id) and entry_part.isdigit():
            return int(entry_part)
    return None


def _parse_decision(data: dict, rows: list[Row], *, forget: bool) -> RowDecision | None:
    by_id = {row.id: row for row in rows}
    action = data.get("action")
    row = by_id.get(_as_int(data.get("row_id")))
    if forget:
        if action == "delete" and row:
            return RowDecision(action="delete", row_id=row.id, source="llm")
        return RowDecision(action="none", source="llm") if action == "none" else None
    if action == "duplicate":
        return RowDecision(action="duplicate", source="llm")
    if action == "add" and row:
        return RowDecision(action="add", row_id=row.id, source="llm")
    entry = _as_int(data.get("entry"), row.id if row else None)
    if action == "update" and row and entry in {item.index for item in row.items}:
        return RowDecision(action="update", row_id=row.id, entry=entry, source="llm")
    label = str(data.get("label", "")).strip()
    if action == "new_row" and label:
        return RowDecision(action="new_row", label=label[:LABEL_LENGTH], source="llm")
    return None


# Have the LLM read this user's rows in the table and decide what to do with the memory
def reconcile(
    llm: LLMConnector, target: Collection, text: str, metadata: dict, rows: list[Row], *, forget: bool = False
) -> RowDecision:
    if not rows:
        if forget:
            return RowDecision(action="none", source="first_row")
        return RowDecision(action="new_row", label=text[:LABEL_LENGTH], source="first_row")

    prompt = (FORGET_PROMPT if forget else RECONCILE_PROMPT).format(
        table=target.name, description=target.description, date=metadata["date"],
        user=metadata["user"], session=metadata["session_id"], source=metadata["source_message"],
        rows=_describe_rows(rows, metadata["session_id"]), text=text,
    )
    log.info("Reading stored rows: %d row(s) in %r, deciding what to do%s", len(rows), target.name, " (forget request)" if forget else "")
    try:
        data = find_json_object(llm.complete_text(prompt), "action") or {}
    except Exception as exc:
        log.warning("Row decision failed (%s); using the fallback", exc)
        return _fallback(text, rows, metadata["session_id"], forget=forget)

    decision = _parse_decision(data, rows, forget=forget)
    if decision is None:
        log.warning("Row decision unusable (%r); using the fallback", data)
        return _fallback(text, rows, metadata["session_id"], forget=forget)
    log.info("Row decision successful: %s", decision)
    return decision


# Apply the LLM's decision to the rows
def apply_decision(
    conn: psycopg.Connection,
    user_id: str,
    session_id: str,
    collection: str,
    text: str,
    decision: RowDecision,
    metadata: dict,
) -> PipelineResult:
    base = {"saved": True, "collection": collection, "row_source": decision.source}
    if decision.action == "duplicate":
        log.info("Already stored; nothing written")
        return PipelineResult(**base, row_action="duplicate")
    if decision.action == "none":
        log.info("Nothing matched the request to forget; nothing deleted")
        return PipelineResult(**{**base, "saved": False}, row_action="nothing_to_forget")
    if decision.action == "delete":
        deleted = delete_row(conn, user_id, collection, decision.row_id)
        return PipelineResult(**base, row_id=deleted.row_id, row_action="deleted")
    if decision.action == "update":
        written = update_entry(conn, user_id, collection, decision.row_id, decision.entry, text, metadata)
        return PipelineResult(**base, row_id=written.row_id, row_action="updated", replaced=written.replaced)
    if decision.action == "add":
        written = append_to_row(conn, user_id, collection, decision.row_id, text, metadata)
        return PipelineResult(**base, row_id=written.row_id, row_action="added")
    written = insert_row(conn, user_id, collection, session_id, decision.label, text, metadata)
    return PipelineResult(**base, row_id=written.row_id, row_action="new_row")


# Run the whole flow for one LLM reply
def main(
    conn: psycopg.Connection,
    llm: LLMConnector,
    jev: JevClient,
    *,
    user_id: str,
    session_id: str,
    user_message: str,
    reply: MemoryReply,
    threshold: float | None = None,
) -> PipelineResult:
    log_turn(conn, user_id, session_id, user_message, reply.response)
    if not reply.is_saved_for_future:
        log.info("Nothing to remember in this reply; only the sessions table was written")
        return PipelineResult(saved=False)

    forget = is_forget_request(reply.is_saved_text)
    text = strip_forget_prefix(reply.is_saved_text)
    log.info("%s: %r", "Forget request" if forget else "Memory flagged for saving", text)

    threshold = get_settings().jev_match_threshold if threshold is None else threshold
    catalog = fetch_collection_catalog(conn)
    decision = Decision(collection=None, score=0.0)
    if catalog:
        decision = decide_target(rank_collections(jev, text, catalog), threshold)
        if decision.collection:
            log.info("Decision: reuse %r (score %.2f >= threshold %.2f)", decision.collection, decision.score, threshold)
        else:
            log.info("Decision: new collection (best score %.2f < threshold %.2f)", decision.score, threshold)
    else:
        log.info("Decision: new collection (no collections yet, Jev skipped)")

    if forget and decision.collection is None:
        log.info("No collection holds what the user asked to forget; nothing deleted")
        return PipelineResult(saved=False, row_action="nothing_to_forget", score=decision.score)

    if decision.collection is None:
        target = propose_collection(llm, text, [c.name for c in catalog])
        log.info("New collection proposed: %s - %s", target.name, target.description)
    else:
        target = next(c for c in catalog if c.name == decision.collection)
    is_new = decision.collection is None
    ensure_collection(conn, target, is_new=is_new)

    metadata = build_metadata(user_id, session_id, user_message)
    rows = [] if is_new else fetch_row_candidates(conn, user_id, target.name)
    row_decision = reconcile(llm, target, text, metadata, rows, forget=forget)
    result = apply_decision(conn, user_id, session_id, target.name, text, row_decision, metadata)
    return PipelineResult(**{**result.__dict__, "created_collection": is_new, "score": decision.score})
