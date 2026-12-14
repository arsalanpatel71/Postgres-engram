import argparse
import dataclasses
import json
import logging
import uuid

from llm_local_memory import get_connector
from llm_local_memory.config import get_settings
from llm_local_memory.db_connector import postgres as pg
from llm_local_memory.jev_connector import JevClient
from llm_local_memory.memory_tools import MemoryTools, load_profile
from llm_local_memory.pipeline import PipelineResult, log_turn, main as run_pipeline

logging.basicConfig(level=logging.WARNING, format="  [%(asctime)s] %(message)s", datefmt="%H:%M:%S")
logging.getLogger("llm_local_memory").setLevel(logging.INFO)

parser = argparse.ArgumentParser()
parser.add_argument("--user", default="local-user", help="logged-in user id (comes from auth in a real app)")
parser.add_argument("--session", default=str(uuid.uuid4()), help="session id")
args = parser.parse_args()

settings = get_settings()
llm = get_connector(settings=settings)
model_name = llm.model
jev = JevClient() if settings.typesafe_api_key else None
conn = pg.connect()
pg.init_schema(conn)
history: list[dict] = []

print(f"Chatting with {model_name} ({settings.use_model}) as {args.user}, session {args.session}. /quit exits.")
if jev is None:
    print("No TYPESAFE_API_KEY: turns are logged, but memories are not filed into collections.")
print()

while True:
    try:
        text = input("you> ").strip()
    except (EOFError, KeyboardInterrupt):
        break
    if not text:
        continue
    if text == "/quit":
        break

    history.append({"role": "user", "content": text})
    reply = llm.generate(
        history,
        memory_context=load_profile(conn, args.user),
        tools=MemoryTools(conn, args.user),
    )
    if reply.response.strip():
        history.append({"role": "assistant", "content": reply.response})

    try:
        print("\n" + json.dumps(json.loads(reply.raw), indent=2, ensure_ascii=False))
    except ValueError:
        print("\n" + reply.raw)

    try:
        if jev is None:
            log_turn(conn, args.user, args.session, text, reply.response)
            result = PipelineResult(saved=False)
        else:
            result = run_pipeline(
                conn, llm, jev, user_id=args.user, session_id=args.session,
                user_message=text, reply=reply,
            )
        print("\n[pipeline] " + json.dumps(dataclasses.asdict(result), ensure_ascii=False) + "\n")
    except Exception as exc:
        print(f"\n[pipeline error] {type(exc).__name__}: {exc}\n")
