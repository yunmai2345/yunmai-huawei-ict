from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from yunmai.cache import InMemoryCache
from yunmai.config import load_config
from yunmai.database import SQLiteDatabase


class TempEnvironment:
    def __init__(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name)
        self.db_path = self.path / "test.db"
        self.config = load_config(
            env={
                "YUNMAI_DB_DRIVER": "sqlite",
                "YUNMAI_SQLITE_PATH": str(self.db_path),
                "YUNMAI_CACHE_DRIVER": "memory",
                "YUNMAI_MAAS_ENABLED": "false",
                "YUNMAI_MAAS_BUDGET_CONFIRMED": "false",
                "YUNMAI_MAAS_AUTHORIZATION_REF": "",
                "YUNMAI_MAAS_API_KEY": "",
            }
        )
        self.database = SQLiteDatabase(self.db_path)
        self.database.migrate()
        self.cache = InMemoryCache("test-yunmai")

    def close(self) -> None:
        self.directory.cleanup()


def table_names(database: SQLiteDatabase) -> set[str]:
    rows: list[dict[str, Any]] = database.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    )
    return {row["name"] for row in rows}

