from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
ZIP_NAME = "yunmai-huawei-ict-submission-v1.0.zip"
TOP_DIR = "yunmai-huawei-ict-submission-v1.0"


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_output(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout.strip()


def tracked_files() -> list[Path]:
    raw = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout
    return [
        ROOT / item.decode("utf-8")
        for item in raw.split(b"\0")
        if item
    ]


def validate_archive_name(name: str) -> None:
    candidate = Path(name)
    if candidate.is_absolute() or ".." in candidate.parts or "\\" in name:
        raise ValueError(f"Unsafe archive path: {name}")


def write_manifests(stage: Path) -> list[dict[str, Any]]:
    excluded = {"FILE_MANIFEST.csv", "SHA256SUMS.txt"}
    rows: list[dict[str, Any]] = []
    for path in sorted(item for item in stage.rglob("*") if item.is_file()):
        relative = path.relative_to(stage).as_posix()
        if relative in excluded:
            continue
        rows.append(
            {
                "path": relative,
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
        )
    with (stage / "FILE_MANIFEST.csv").open(
        "w",
        encoding="utf-8-sig",
        newline="",
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=["path", "bytes", "sha256"])
        writer.writeheader()
        writer.writerows(rows)
    (stage / "SHA256SUMS.txt").write_text(
        "".join(f"{row['sha256']}  {row['path']}\n" for row in rows),
        encoding="utf-8",
    )
    return rows


def create_zip(stage: Path, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        output,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
    ) as archive:
        for path in sorted(item for item in stage.rglob("*") if item.is_file()):
            relative = path.relative_to(stage).as_posix()
            validate_archive_name(relative)
            info = zipfile.ZipInfo(f"{TOP_DIR}/{relative}")
            info.date_time = (2026, 11, 18, 0, 0, 0)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Yunmai submission ZIP")
    parser.add_argument("--output", type=Path, default=DIST / ZIP_NAME)
    parser.add_argument("--version", default="1.0.0-rc.1")
    parser.add_argument("--allow-dirty", action="store_true")
    args = parser.parse_args()

    dirty = git_output("status", "--porcelain", "--untracked-files=normal")
    if dirty and not args.allow_dirty:
        raise SystemExit(
            "Refusing to package a dirty worktree. Commit source changes first "
            "or rerun with --allow-dirty for a non-release candidate."
        )

    audit_path = DIST / "release-audit.json"
    build_path = DIST / "build-report.json"
    for required in (audit_path, build_path):
        if not required.is_file():
            raise SystemExit(f"Missing release report: {required}")
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    build = json.loads(build_path.read_text(encoding="utf-8"))
    if audit.get("status") != "passed" or build.get("status") != "passed":
        raise SystemExit("Release audit and build report must both pass")

    tag = git_output("describe", "--tags", "--exact-match", "HEAD")
    commit = git_output("rev-parse", "HEAD")
    with tempfile.TemporaryDirectory(prefix="yunmai-stage-", dir=DIST) as temp:
        stage = Path(temp) / TOP_DIR
        stage.mkdir()
        for source in tracked_files():
            relative = source.relative_to(ROOT)
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

        release_evidence = stage / "release-evidence"
        release_evidence.mkdir()
        shutil.copy2(build_path, release_evidence / "build-report.json")
        shutil.copy2(audit_path, release_evidence / "release-audit.json")
        release_info = {
            "project": "Yunmai - Huawei Cloud data-center anomaly diagnosis agent",
            "team": "逐光者2456",
            "version": args.version,
            "git_commit": commit,
            "git_tag": tag,
            "built_at": utc_now(),
            "license": "MIT",
            "default_execution_mode": "S0-offline",
            "real_cloud_requests": 0,
            "maas_calls": 0,
            "real_actions_executed": 0,
            "cloud_resources_created": False,
            "estimated_cost_cny": 0,
        }
        (stage / "RELEASE_INFO.json").write_text(
            json.dumps(release_info, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        rows = write_manifests(stage)
        output = args.output.resolve()
        create_zip(stage, output)
        manifest_copy = output.with_suffix(".files.csv")
        shutil.copy2(stage / "FILE_MANIFEST.csv", manifest_copy)

    digest = sha256(output)
    checksum_file = output.with_suffix(output.suffix + ".sha256")
    checksum_file.write_text(
        f"{digest}  {output.name}\n",
        encoding="ascii",
    )
    summary = {
        "zip": str(output),
        "sha256": digest,
        "checksum_file": str(checksum_file),
        "file_manifest": str(manifest_copy),
        "version": args.version,
        "git_commit": commit,
        "git_tag": tag,
        "files_before_manifest": len(rows),
        "zip_bytes": output.stat().st_size,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

