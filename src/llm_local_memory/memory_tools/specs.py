from __future__ import annotations

TOOL_SPECS: list[dict] = [
    {
        "name": "list_collections",
        "description": "List the memory collections (database tables) with a description of what each holds.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "describe_collection",
        "description": "Show the real column names and types of one collection. Call this before query_collection if unsure.",
        "input_schema": {
            "type": "object",
            "properties": {"collection": {"type": "string"}},
            "required": ["collection"],
        },
    },
    {
        "name": "query_collection",
        "description": (
            "Read this user's rows from one collection. Only the current user's data is ever returned. "
            "The `entries` column is a list of memories; entries marked superseded are old history and "
            "are hidden unless include_history is true."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "collection": {"type": "string"},
                "columns": {"type": "array", "items": {"type": "string"}, "description": "Columns to return. Default: all."},
                "filters": {
                    "type": "array",
                    "description": "All filters must match.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "column": {"type": "string"},
                            "op": {"type": "string", "enum": ["eq", "ne", "gt", "gte", "lt", "lte", "contains"]},
                            "value": {"type": "string"},
                        },
                        "required": ["column", "op", "value"],
                    },
                },
                "order_by": {"type": "string", "description": "A column name. Default: most recently updated first."},
                "descending": {"type": "boolean"},
                "limit": {"type": "integer", "description": "1 to 50. Default 20."},
                "include_history": {"type": "boolean"},
            },
            "required": ["collection"],
        },
    },
    {
        "name": "search_memory",
        "description": "Keyword search across all of this user's collections. Use it when you do not know which collection holds something.",
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "limit": {"type": "integer", "description": "Rows per collection, 1 to 10. Default 5."},
                "include_sessions": {"type": "boolean", "description": "Also search past conversations. Default false."},
            },
            "required": ["text"],
        },
    },
]
