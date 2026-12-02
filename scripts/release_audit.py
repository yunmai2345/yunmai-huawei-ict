from __future__ import annotations

import argparse
import io
import json
import re
import struct
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"

TEXT_EXTENSIONS = {
    ".css",
    ".csv",
    ".html",
    ".ini",
    ".js",
    ".json",
    ".md",
    ".ps1",
    ".py",
    ".sql",
    ".toml",
    ".txt",
    ".yaml",
    ".yml",
}

FORBIDDEN_PARTS = {
    ".git",
    ".pytest_cache",
    "__pycache__",
    "data",
    "dist",
    "node_modules",
}

FORBIDDEN_SUFFIXES = {
    ".db",
    ".db-journal",
    ".log",
    ".pyc",
    ".pyo",
    ".sqlite",
    ".sqlite3",
}

REQUIRED_PATHS = [
    ".env.example",
    ".dockerignore",
    "CONTRIBUTORS.md",
    "LICENSE",
    "README.md",
    "SUBMISSION_CHECKLIST.md",
    "THIRD_PARTY_NOTICES.md",
    "config.example.yaml",
    "db/init.sql",
    "db/init_sqlite.sql",
    "deploy/ai-developer-space/Dockerfile",
    "deploy/cloud/Dockerfile",
    "deploy/cloud/README.md",
    "deploy/cloud/codearts-deploy-prompt.md",
    "deploy/cloud/env.cloud.example",
    "scripts/cloud_entrypoint.py",
    "scripts/cloud_smoke.py",
    "docs/api-reference.md",
    "docs/architecture.md",
    "docs/cost-gate-and-release.md",
    "docs/deployment-ai-developer-space-devbridge.md",
    "docs/getting-started.md",
    "docs/security-boundaries.md",
    "docs/testing-and-acceptance.md",
    "demo/README.md",
    "demo/recording-script.md",
    "demo/shot-list.md",
    "demo/yunmai-huawei-ict-promotion-20261118.pptx",
    "evidence/step06-cockpit-initial.png",
    "evidence/step06-cockpit-mobile.png",
    "evidence/step06-cockpit-resolved.png",
    "evidence/step06-cockpit-rolled-back.png",
    "evidence/step06-ui-check.json",
    "evidence/competition-step04-cloud-deployment-complete.md",
    "evidence/codearts/README.md",
    "evidence/codearts/screenshots/codearts-01-cloud-plan-and-access.jpg",
    "evidence/codearts/screenshots/codearts-02-ecs-and-internal-access.jpg",
    "evidence/codearts/screenshots/codearts-03-rds-redis-health.jpg",
    "evidence/codearts/screenshots/codearts-04-service-build-and-fix.jpg",
    "evidence/codearts/screenshots/codearts-05-smoke-evidence-created.jpg",
    "evidence/codearts/screenshots/codearts-06-initial-blockers.jpg",
    "demo/yunmai-huawei-ict-promotion-cloud-20261124.pptx",
]

RULES = {
    "private_key": re.compile(
        r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
    ),
    "github_token": re.compile(r"gh[pousr]_[A-Za-z0-9_]{30,}"),
    "aws_access_key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "slack_token": re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    "bearer_literal": re.compile(r"Bearer\s+[A-Za-z0-9._~-]{24,}"),
    "local_user_path": re.compile(
        r"(?:[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s\"'<>]+|"
        r"/(?:Users|home)/[^/\s\"'<>]+)"
    ),
    "secret_assignment": re.compile(
        r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?key|"
        r"password|passwd|token|cookie)\b\s*[:=]\s*[\"']?"
        r"([A-Za-z0-9_./+=:@-]{12,})"
    ),
    "account_id_assignment": re.compile(
        r"(?i)\b(?:account[_-]?id|domain[_-]?id)\b\s*[:=]\s*[\"']?"
        r"([A-Za-z0-9-]{10,})"
    ),
}

PLACEHOLDER_HINTS = (
    "example",
    "fixture",
    "placeholder",
    "redacted",
    "dummy",
    "sample",
    "test-only",
    "intentionally",
)


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def git_paths(*args: str) -> list[Path]:
    result = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    return [
        ROOT / item.decode("utf-8", errors="strict")
        for item in result.stdout.split(b"\0")
        if item
    ]


def is_forbidden(path: Path) -> bool:
    relative = path.relative_to(ROOT)
    lowered_parts = {part.lower() for part in relative.parts}
    name = relative.name.lower()
    return (
        bool(lowered_parts & FORBIDDEN_PARTS)
        or relative.suffix.lower() in FORBIDDEN_SUFFIXES
        or name == ".env"
        or name.startswith(".env.")
        and name != ".env.example"
        or name in {"cookies.txt", "credentials.json"}
        or relative.suffix.lower() in {".pem", ".key", ".p12", ".pfx"}
    )


def line_is_ignored(line: str) -> bool:
    lowered = line.lower().strip()
    return (
        lowered.startswith("#")
        or any(hint in lowered for hint in PLACEHOLDER_HINTS)
        or any(
            reference in lowered
            for reference in (
                "self.",
                "values.get(",
                "os.environ",
                "os.getenv(",
                "${",
            )
        )
        or re.search(r"(?i)\b(?:blank|must|never|required|false|enabled)\b", lowered)
        is not None
        and "=" not in lowered
    )


def scan_text(path: Path) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeDecodeError:
        return [
            {
                "rule": "invalid_utf8",
                "path": path.relative_to(ROOT).as_posix(),
                "line": 0,
            }
        ]
    for number, line in enumerate(lines, start=1):
        for rule, pattern in RULES.items():
            match = pattern.search(line)
            if not match:
                continue
            if rule in {"secret_assignment", "account_id_assignment"}:
                if line_is_ignored(line):
                    continue
            findings.append(
                {
                    "rule": rule,
                    "path": path.relative_to(ROOT).as_posix(),
                    "line": number,
                }
            )
    return findings


def scan_png_metadata(path: Path) -> list[dict[str, Any]]:
    text = path.read_bytes().decode("latin-1", errors="ignore")
    findings: list[dict[str, Any]] = []
    for rule in ("private_key", "local_user_path", "github_token", "bearer_literal"):
        if RULES[rule].search(text):
            findings.append(
                {
                    "rule": f"binary_{rule}",
                    "path": path.relative_to(ROOT).as_posix(),
                    "line": 0,
                }
            )
    return findings


def scan_pptx(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    info: dict[str, Any] = {
        "path": path.relative_to(ROOT).as_posix(),
        "valid_zip": False,
        "slides": 0,
    }
    try:
        with zipfile.ZipFile(path) as archive:
            info["valid_zip"] = archive.testzip() is None
            info["slides"] = sum(
                name.startswith("ppt/slides/slide") and name.endswith(".xml")
                for name in archive.namelist()
            )
            for name in archive.namelist():
                if not name.endswith((".xml", ".rels")):
                    continue
                text = archive.read(name).decode("utf-8", errors="ignore")
                for rule, pattern in RULES.items():
                    if rule in {
                        "private_key",
                        "github_token",
                        "aws_access_key",
                        "slack_token",
                        "bearer_literal",
                        "local_user_path",
                        "secret_assignment",
                    } and pattern.search(text):
                        findings.append(
                            {
                                "rule": f"pptx_xml_{rule}",
                                "path": f"{path.relative_to(ROOT).as_posix()}!{name}",
                                "line": 0,
                            }
                        )
    except zipfile.BadZipFile:
        findings.append(
            {
                "rule": "pptx_bad_zip",
                "path": path.relative_to(ROOT).as_posix(),
                "line": 0,
            }
        )
    return findings, info


def png_dimensions(path: Path) -> tuple[int, int] | None:
    data = path.read_bytes()[:24]
    if len(data) < 24 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    return struct.unpack(">II", data[16:24])


def validate_required() -> tuple[list[str], dict[str, Any]]:
    missing = [item for item in REQUIRED_PATHS if not (ROOT / item).is_file()]
    images: dict[str, Any] = {}
    for path in sorted((ROOT / "evidence").glob("*.png")):
        size = png_dimensions(path)
        images[path.name] = {
            "valid_png": size is not None,
            "width": size[0] if size else None,
            "height": size[1] if size else None,
            "bytes": path.stat().st_size,
        }
        if size is None or size[0] < 300 or size[1] < 300:
            missing.append(f"invalid_image:{path.relative_to(ROOT).as_posix()}")

    for path in (ROOT / "evidence").glob("*.json"):
        try:
            json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            missing.append(f"invalid_json:{path.relative_to(ROOT).as_posix()}")

    ui_reports = [
        json.loads(path.read_text(encoding="utf-8-sig"))
        for path in sorted((ROOT / "evidence").glob("*ui-check.json"))
    ]
    if not ui_reports or not any(item.get("passed") is True for item in ui_reports):
        missing.append("headless_ui_passed_evidence")
    return missing, {"images": images, "ui_report_count": len(ui_reports)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Yunmai release safety")
    parser.add_argument(
        "--output",
        type=Path,
        default=DIST / "release-audit.json",
    )
    args = parser.parse_args()

    tracked = git_paths("ls-files", "-z")
    project_files = git_paths("ls-files", "-co", "--exclude-standard", "-z")
    tracked_forbidden = [
        path.relative_to(ROOT).as_posix() for path in tracked if is_forbidden(path)
    ]
    forbidden_untracked = [
        path.relative_to(ROOT).as_posix()
        for path in project_files
        if is_forbidden(path)
    ]

    findings: list[dict[str, Any]] = []
    for path in project_files:
        if not path.is_file() or is_forbidden(path):
            continue
        if path.suffix.lower() in TEXT_EXTENSIONS:
            findings.extend(scan_text(path))
        elif path.suffix.lower() == ".png":
            findings.extend(scan_png_metadata(path))

    pptx_info: list[dict[str, Any]] = []
    for path in sorted((ROOT / "demo").glob("*.pptx")):
        ppt_findings, info = scan_pptx(path)
        findings.extend(ppt_findings)
        pptx_info.append(info)

    missing, evidence_info = validate_required()
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8-sig")
    config_example = (ROOT / "config.example.yaml").read_text(encoding="utf-8-sig")
    mysql_schema = (ROOT / "db" / "init.sql").read_text(encoding="utf-8-sig")
    sqlite_schema = (ROOT / "db" / "init_sqlite.sql").read_text(
        encoding="utf-8-sig"
    )
    cloud_dockerfile = (ROOT / "deploy" / "cloud" / "Dockerfile").read_text(
        encoding="utf-8-sig"
    )
    checks = {
        "no_tracked_forbidden_runtime_or_secret_files": not tracked_forbidden,
        "no_nonignored_forbidden_runtime_or_secret_files": not forbidden_untracked,
        "default_env_offline": (
            "YUNMAI_EXECUTION_MODE=s0_offline" in env_example
            and "YUNMAI_ALLOW_REAL_READS=false" in env_example
            and "YUNMAI_ALLOW_REAL_WRITES=false" in env_example
            and "YUNMAI_MAAS_ENABLED=false" in env_example
        ),
        "default_config_offline": (
            "execution_mode: s0_offline" in config_example
            and "allow_real_reads: false" in config_example
            and "allow_real_writes: false" in config_example
            and "enabled: false" in config_example
        ),
        "mysql_schema_has_005": "VALUES ('005'" in mysql_schema,
        "sqlite_schema_has_005": "VALUES ('005'" in sqlite_schema,
        "cloud_image_installs_real_drivers": (
            "requirements-real.txt" in cloud_dockerfile
            and "pip install" in cloud_dockerfile
        ),
        "required_documents_and_assets": not missing,
        "sensitive_scan_clean": not findings,
        "no_secret_values_in_output": True,
    }
    report = {
        "generated_at": utc_now(),
        "status": "passed" if all(checks.values()) else "failed",
        "checks": checks,
        "scanned_files": len(project_files),
        "tracked_files": len(tracked),
        "findings": findings,
        "tracked_forbidden": tracked_forbidden,
        "forbidden_untracked": forbidden_untracked,
        "missing_or_invalid": missing,
        "evidence": evidence_info,
        "presentations": pptx_info,
        "notes": [
            "Secret values are never copied into this report.",
            "A clean scan complements but does not replace human DLP and platform review.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Release audit: {args.output.resolve()}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

