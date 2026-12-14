# llm-local-memory

Per-user long-term memory for LLM agents. Memories are filed into Postgres tables you own, and the model reads them back in later conversations.

It is a memory control plane for AI agents: one shared layer that decides what is worth remembering, where it is filed, and how any agent reads it back. If you run several agents that need to pass context to each other, point them all at the same database and user id. Whatever one agent saves, the others can look up, so context carries across agents and sessions without each agent keeping its own store.

It is not a message bus: agents don't talk to each other through it, they share memory through it. It is a Python library, not an app or a server. You call it from your own chatbot or agent. `scripts/chat.py` is a small terminal demo.

## Who it's for

- Developers building a chatbot or agent (Claude SDK or Ollama) that should remember each user across sessions.
- Multi-agent setups where agents need a common place to share context about a user.
- Teams that want memory in their own Postgres, not in a vendor's.
- People who want to run it fully local with an Ollama model.

## How it works

```
 user message
      |
      v
+--------------------+   profile + read tools    +--------------------------+
|  LLM (USE_MODEL)   | <-----------------------> | Postgres                 |
|  claude, bifrost   |   list_collections        |  profile   who the user  |
|  or local          |   describe_collection     |  sessions  every turn    |
+--------------------+   query_collection        |  collections  catalog    |
      |                  search_memory           |  <topic> tables, 1 each  |
      | JSON: response, is_saved_for_future,     +--------------------------+
      |       is_saved_text                                  ^
      |                                                      |
      +--> reply shown to the user                           |
      |                                                      |
      +--> log the turn to `sessions` ---------------------->|
      |
      +--> if worth saving:
             1. Jev ranks which collection fits the text
             2. no good match -> the LLM proposes a new collection (table)
             3. the LLM compares with existing rows:
                duplicate | add | update | new row | delete
             4. write the result to Postgres  -------------->|
```

### Your database, your rules

The data lives in your own Postgres (`DATABASE_URL`). Nothing is stored with a vendor, and you can read, edit or delete any row with plain SQL.

You also control what gets saved. The rules the model follows (what is worth remembering, what to never save such as passwords, how to word it) are in [memory_instructions.md](src/llm_local_memory/instructions/memory_instructions.md). Edit that file, pass your own text as `instructions=` to `ClaudeConnector` or `OllamaConnector`, or add app-specific rules per call with `llm.generate(..., system="...")`.

### How it reads

Reading is cheap and mostly on demand, not a full scan every turn:

1. **Every turn, always:** the user's profile (their id plus the current facts in the `profile` table) is put into the system prompt. This is one small query, so basic questions need no search.
2. **Only when needed:** if the user asks about something not in the profile, the model decides to call a read-only tool: `list_collections` and `describe_collection` to see what exists, `query_collection` to fetch rows, or `search_memory` for a keyword search across all of that user's collections (past conversations are searched only if asked). Results are capped (50 rows per query).
3. **Scoped to one user:** every read is filtered by that user's id, so one user's memory never reaches another.

Writing happens after the reply: the model flags what is worth keeping, and the pipeline files it.

## Quick start

```
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # fill in the keys for your USE_MODEL
docker compose up -d          # local Postgres (or point DATABASE_URL at your own)
python scripts/chat.py --user you@example.com
```

You need: Python 3.10+, Postgres, a model (see below), and a Jev key (`TYPESAFE_API_KEY`) for filing memories into collections. Without the Jev key, turns are logged but not filed.

## Choose the model

One line in `.env` switches the LLM used for everything:

```
USE_MODEL=claude    # default
```

| `USE_MODEL` | Uses | Set in `.env` |
|---|---|---|
| `claude` | Claude through the Anthropic SDK | `ANTHROPIC_API_KEY`, optional `CLAUDE_MODEL` |
| `bifrost` | Claude through a Bifrost gateway | `BIFROST_BASE_URL`, `BIFROST_API_KEY`, `BIFROST_MODEL` |
| `local` | A model served by Ollama | `OLLAMA_MODEL`, `OLLAMA_BASE_URL` |

**If you dont have claude access then you can use `bifrost`.**

- `bifrost/client` is the Python package (`bifrost-client`). `requirements.txt` installs it; it is only used when `USE_MODEL=bifrost`.
- If you already have a gateway URL and key, put them in `.env` and you are done.
- To run a gateway yourself (needs Node; pinned to `@maximhq/bifrost` 1.6.3): `cd bifrost && cp .env.example .env`, add your provider key, then `npm start`.

To switch, change `USE_MODEL` and restart. Nothing else changes.

## Use it in your code

```python
from llm_local_memory import get_connector
from llm_local_memory.db_connector import postgres as pg
from llm_local_memory.jev_connector import JevClient
from llm_local_memory.memory_tools import MemoryTools, load_profile
from llm_local_memory.pipeline import main as file_memory

llm, jev, conn = get_connector(), JevClient(), pg.connect()
pg.init_schema(conn)

# one turn
reply = llm.generate(
    history,                                       # [{"role": "user", "content": "..."}]
    memory_context=load_profile(conn, user_id),    # what the model already knows
    tools=MemoryTools(conn, user_id),              # lets it look memories up
)
print(reply.response)
file_memory(conn, llm, jev, user_id=user_id, session_id=session_id,
            user_message=text, reply=reply)       # logs the turn and files what is worth keeping
```

Already have an Anthropic client in your agent? Pass it in: `ClaudeConnector(client=my_client)`.
To add another provider, subclass `LLMConnector` and implement `_complete(system, messages)`.

## Not built yet

- An MCP server, so Claude Desktop or Claude Code could use the memory without code.

## Status

The Ollama path was run live (Gemma 4). The Claude, Bifrost and Jev integrations follow their public APIs but have not been run against live accounts by me. Reports and fixes are welcome.

## License

Apache-2.0. See [LICENSE](LICENSE).
