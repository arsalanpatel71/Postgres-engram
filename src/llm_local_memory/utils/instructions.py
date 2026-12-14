from __future__ import annotations

from importlib import resources


def load_instructions() -> str:
    return (
        resources.files("llm_local_memory")
        .joinpath("instructions", "memory_instructions.md")
        .read_text(encoding="utf-8")
    )


# Memory rules first, then what we know about this user, then the app's own prompt
def build_system_prompt(
    instructions: str,
    *,
    user_system: str | None = None,
    memory_context: str | None = None,
) -> str:
    parts = [instructions.strip()]
    if memory_context and memory_context.strip():
        parts.append("## Known about this user\n\n" + memory_context.strip())
    if user_system and user_system.strip():
        parts.append("## Application instructions\n\n" + user_system.strip())
    return "\n\n".join(parts)
