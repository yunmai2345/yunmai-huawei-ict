from __future__ import annotations

import argparse
import json
import sys

from yunmai.api import create_server
from yunmai.cache import create_cache
from yunmai.capabilities import (
    CapabilityPreflightError,
    require_ready_capabilities,
)
from yunmai.config import load_config
from yunmai.database import SchemaValidationError, create_database


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Yunmai with configured storage adapters")
    parser.add_argument("--config", default=None, help="Path to a YAML config file")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    if args.host:
        config = config.__class__(**{**config.__dict__, "host": args.host})
    if args.port:
        config = config.__class__(**{**config.__dict__, "port": args.port})
    try:
        capabilities = require_ready_capabilities(config)
    except CapabilityPreflightError as exc:
        print(f"Yunmai startup blocked: {exc}", file=sys.stderr)
        return 2
    database = create_database(config)
    try:
        schema = database.require_schema()
    except SchemaValidationError as exc:
        print(f"Yunmai startup blocked: {exc}", file=sys.stderr)
        print(
            "Run explicit migration first: python scripts\\migrate.py "
            "--config config.example.yaml",
            file=sys.stderr,
        )
        return 2
    cache = create_cache(config)
    server = create_server(config, database, cache)
    print(f"Yunmai {config.environment} listening on http://{config.host}:{config.port}")
    print(f"Database: {config.db_driver}; cache: {config.cache_driver}")
    print(
        "Capabilities: "
        + json.dumps(capabilities.as_dict(), ensure_ascii=False, separators=(",", ":"))
    )
    print(f"Schema: {schema['schema_version']}")
    if config.db_driver == "sqlite":
        print(f"SQLite: {config.sqlite_path}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

