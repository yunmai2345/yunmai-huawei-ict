from __future__ import annotations

import argparse
import os
import runpy
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def enabled(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run optional cloud schema migration before Yunmai"
    )
    parser.add_argument("--config", default="config.example.yaml")
    args = parser.parse_args()

    if enabled("YUNMAI_MIGRATE_ON_START"):
        migration = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "migrate.py"),
                "--config",
                args.config,
            ],
            cwd=ROOT,
            check=False,
        )
        if migration.returncode != 0:
            print("Cloud migration failed; application startup is blocked", file=sys.stderr)
            return migration.returncode or 2

    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT / "backend"))
    sys.argv = [
        str(ROOT / "backend" / "main.py"),
        "--config",
        args.config,
    ]
    runpy.run_path(str(ROOT / "backend" / "main.py"), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
