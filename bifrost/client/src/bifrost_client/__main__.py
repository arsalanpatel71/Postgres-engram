from .client import get_client, load_config

config = load_config()
reply = get_client(config).messages.create(
    model=config.model,
    max_tokens=50,
    messages=[{"role": "user", "content": "Reply with the single word: ok"}],
)
print(f"{config.model} via {config.base_url}: {reply.content[0].text}")
