from llm_local_memory.db_connector import postgres as pg

USER, SESSION = "user@example.com", "session-001"

first = pg.main(
    user_id=USER, session_id=SESSION, collection="personal_name", label="Maya's name",
    text="User's name is Maya Rao.", description="The user's name and what they like to be called.",
)
print("first write:", first)
print("second write:", pg.main(user_id=USER, session_id=SESSION, collection="personal_name",
                               row_id=first.row_id, text="User goes by May."))

with pg.connect() as conn:
    print("\ncollections (the catalog):")
    for c in pg.fetch_collections(conn):
        print(f"  {c.name}: {c.description}")
    print("\npersonal_name table:")
    for row in conn.execute("SELECT id, user_id, label, session_id, entries FROM personal_name"):
        print(" ", row)
