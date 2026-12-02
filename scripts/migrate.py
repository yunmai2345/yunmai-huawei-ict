from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from yunmai.config import load_config
from yunmai.database import create_database


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run explicit Yunmai schema migrations"
    )
    parser.add_argument("--config", default=None)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    database = create_database(config)
    result = database.migrate()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
