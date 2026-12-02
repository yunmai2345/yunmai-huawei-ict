from __future__ import annotations

import compileall
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
DIST = ROOT / "dist"
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))


def git(*args: str) -> str:
    try:
        return subprocess.check_output(
            ["git", *args],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unavailable"


def main() -> int:
    started = time.time()
    compile_ok = compileall.compile_dir(str(BACKEND), quiet=1)
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(BACKEND), str(BACKEND / "tests"), env.get("PYTHONPATH", "")])
    )
    test = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_tests.py")],
        cwd=ROOT,
        env=env,
        text=True,
    )
    fingerprint_parts = []
    source_groups = [
        sorted((ROOT / "backend").rglob("*.py")),
        sorted((ROOT / "backend" / "fixtures").rglob("*.json")),
        sorted((ROOT / "frontend").glob("*")),
        sorted((ROOT / "scripts").glob("*.py")),
        sorted((ROOT / "scripts").glob("*.ps1")),
        sorted((ROOT / "db").glob("*.sql")),
        sorted(
            path
            for path in (ROOT / "deploy").rglob("*")
            if path.is_file()
        ),
        sorted((ROOT / "agent").rglob("*.yaml")),
        sorted((ROOT / "agent").rglob("*.json")),
        [ROOT / "config.example.yaml"],
        sorted((ROOT / "config").glob("*.json")),
        [ROOT / ".env.example"],
        [ROOT / "requirements-real.txt"],
    ]
    for path in [item for group in source_groups for item in group if item.is_file()]:
        fingerprint_parts.append(hashlib.sha256(path.read_bytes()).hexdigest())
    DIST.mkdir(exist_ok=True)
    report = {
        "build_id": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(started)),
        "status": "passed" if compile_ok and test.returncode == 0 else "failed",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "git_commit": git("rev-parse", "HEAD"),
        "git_worktree": git("status", "--short"),
        "compileall": compile_ok,
        "tests_exit_code": test.returncode,
        "source_fingerprint": hashlib.sha256("".join(fingerprint_parts).encode()).hexdigest(),
        "elapsed_seconds": round(time.time() - started, 3),
    }
    report_path = DIST / "build-report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Build report: {report_path}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

