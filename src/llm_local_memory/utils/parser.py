from __future__ import annotations

import json
import re

from .models import MemoryReply

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def find_json_object(raw: str, key: str | None = None) -> dict | None:
    text = _FENCE.sub("", raw.strip())
    decoder = json.JSONDecoder()
    for start, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and (key is None or key in value):
            return value
    return None


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


# Turn the model's raw text into a MemoryReply
def parse_reply(raw: str) -> MemoryReply:
    data = find_json_object(raw, "response")
    if data is None:
        return MemoryReply(response=raw.strip(), raw=raw, parsed=False)

    response = data["response"]
    if not isinstance(response, str):
        response = str(response)

    saved_text = data.get("is_saved_text")
    saved_text = saved_text.strip() if isinstance(saved_text, str) else ""
    saved = _as_bool(data.get("is_saved_for_future")) and bool(saved_text)

    return MemoryReply(
        response=response,
        is_saved_for_future=saved,
        is_saved_text=saved_text if saved else "",
        raw=raw,
    )
