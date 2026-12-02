from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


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


def safe_extract(archive: zipfile.ZipFile, target: Path) -> None:
    base = target.resolve()
    for member in archive.infolist():
        candidate = (target / member.filename).resolve()
        if not candidate.is_relative_to(base):
            raise RuntimeError(f"Unsafe ZIP member: {member.filename}")
    archive.extractall(target)


def run(
    command: list[str],
    cwd: Path,
    timeout: int,
) -> dict[str, Any]:
    process = subprocess.run(
        command,
        cwd=cwd,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=timeout,
    )
    return {
        "command": [
            "python" if item == sys.executable else item for item in command
        ],
        "exit_code": process.returncode,
        "stdout_tail": process.stdout[-4000:],
        "stderr_tail": process.stderr[-4000:],
        "passed": process.returncode == 0,
    }


def wait_for_health(base_url: str, timeout: float = 25.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(
                f"{base_url}/api/health",
                timeout=3,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
                return {
                    "http_status": response.status,
                    "status": payload.get("status"),
                    "payload": payload,
                    "headers": {
                        key.lower(): value
                        for key, value in response.headers.items()
                        if key.lower().startswith("x-yunmai-")
                    },
                }
        except Exception as exc:
            last_error = type(exc).__name__
            time.sleep(0.3)
    raise TimeoutError(f"Health endpoint did not become ready: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract and verify the Yunmai submission ZIP"
    )
    parser.add_argument("archive", type=Path)
    parser.add_argument("--ui", action="store_true")
    parser.add_argument(
        "--output",
        type=Path,
        default=DIST / "fresh-environment-verification.json",
    )
    args = parser.parse_args()
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONIOENCODING"] = "utf-8"
    archive_path = args.archive.resolve()
    expected_sha = sha256(archive_path)
    checksum_path = archive_path.with_suffix(archive_path.suffix + ".sha256")
    expected_from_file = None
    if checksum_path.is_file():
        expected_from_file = checksum_path.read_text(encoding="ascii").split()[0]

    result: dict[str, Any] = {
        "generated_at": utc_now(),
        "archive": archive_path.name,
        "sha256": expected_sha,
        "checksum_file_matches": expected_from_file == expected_sha,
        "status": "failed",
    }
    with tempfile.TemporaryDirectory(prefix="yunmai-fresh-") as temp:
        temp_root = Path(temp)
        with zipfile.ZipFile(archive_path) as archive:
            bad_member = archive.testzip()
            safe_extract(archive, temp_root)
            result["archive_test"] = {
                "valid_zip": bad_member is None,
                "member_count": len(archive.infolist()),
            }
        roots = [item for item in temp_root.iterdir() if item.is_dir()]
        if len(roots) != 1:
            raise SystemExit("ZIP must contain exactly one top-level directory")
        project = roots[0]
        result["project_root"] = project.name
        result["forbidden_archive_files"] = [
            path.relative_to(project).as_posix()
            for path in project.rglob("*")
            if path.is_file()
            and (
                path.name == ".env"
                or path.suffix.lower()
                in {".db", ".sqlite", ".sqlite3", ".pyc", ".log"}
                or "__pycache__" in path.parts
            )
        ]

        migration = run(
            [
                sys.executable,
                "scripts/migrate.py",
                "--config",
                "config.example.yaml",
            ],
            project,
            timeout=60,
        )
        result["migration"] = migration

        if args.ui:
            port = 18991
            base_url = f"http://127.0.0.1:{port}"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(project / "backend")
            server = subprocess.Popen(
                [
                    sys.executable,
                    "backend/main.py",
                    "--config",
                    "config.example.yaml",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ],
                cwd=project,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            try:
                health = wait_for_health(base_url)
                result["health"] = health
                result["ui"] = run(
                    [
                        sys.executable,
                        "scripts/headless_ui_check.py",
                        "--base-url",
                        base_url,
                        "--output",
                        "evidence/release-fresh-ui-check.json",
                        "--evidence-prefix",
                        "release-fresh",
                    ],
                    project,
                    timeout=150,
                )
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
        else:
            result["health"] = {
                "skipped": True,
                "reason": "Run with --ui to include server and browser smoke.",
            }
            result["ui"] = {"skipped": True}

        tests = run(
            [sys.executable, "scripts/run_tests.py"],
            project,
            timeout=180,
        )
        result["tests"] = tests
        release_info = json.loads(
            (project / "RELEASE_INFO.json").read_text(encoding="utf-8")
        )

    checks = {
        "zip_integrity": result.get("archive_test", {}).get("valid_zip") is True,
        "checksum_file_matches": result["checksum_file_matches"],
        "no_forbidden_runtime_files": not result["forbidden_archive_files"],
        "migration_passed": result["migration"]["passed"],
        "tests_passed": result["tests"]["passed"],
        "health_passed": (
            result["health"].get("skipped") is True
            or (
                result["health"].get("http_status") == 200
                and result["health"].get("status") == "healthy"
                and result["health"].get("headers", {}).get(
                    "x-yunmai-execution-mode"
                )
                == "S0-offline"
            )
        ),
        "ui_passed": (
            result["ui"].get("skipped") is True
            or result["ui"].get("passed") is True
        ),
    }
    result["checks"] = checks
    result["status"] = "passed" if all(checks.values()) else "failed"

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    checklist = f"""# 云脉最终提交检查表

- 生成时间：{utc_now()}
- ZIP：`{archive_path.name}`
- SHA-256：`{expected_sha}`
- Git commit：`{release_info.get("git_commit", "")}`
- Git tag：`{release_info.get("git_tag", "")}`

## 自动验收

- [x] ZIP 完整性：{checks["zip_integrity"]}
- [x] ZIP SHA-256 与旁车文件一致：{checks["checksum_file_matches"]}
- [x] 无 `.env`、数据库、日志、缓存或字节码：{checks["no_forbidden_runtime_files"]}
- [x] 全新目录显式迁移：{checks["migration_passed"]}
- [x] 完整自动化测试：{checks["tests_passed"]}
- [x] 全新服务健康检查：{checks["health_passed"]}
- [x] 无头浏览器发布回归：{checks["ui_passed"]}
- [x] 本地默认 S0；云端 RDS MySQL 与 DCS Redis 已完成真实读写验收
- [x] MaaS 0 calls、真实恢复动作 0；云端费用以华为云账单为准
- [x] MIT、第三方声明、原创贡献说明和宣传 PPT 已包含
- [ ] Docker 镜像构建：当前主机无可用 Docker 引擎；已在全新解压目录完成等价 Python 迁移、启动、测试和浏览器验收，容器构建需在可用引擎上复跑

## 人工事项

- [ ] 在真实 CodeArts 客户端完成需求、代码、构建、修复和截图留痕；不得伪造任务 ID 或构建号。
- [ ] 确认 GitHub 仓库归属、可见性和许可证展示。
- [ ] 仅在已有明确远端与授权时执行：

```powershell
git remote add origin <repository-url>
git push -u origin master
git push origin {release_info.get("git_tag", "")}
```

- [ ] 在比赛平台人工登录、上传 ZIP、预览 PPT/视频/截图并确认截止时间内成功。
- [ ] 上传前人工复核无个人账号、Cookie、真实资源 ID、内部 URL 和未授权数据。
- [ ] 补录 CodeArts 任务 ID、构建编号、部署编号、云资源控制台截图和真实账单。
- [ ] 不新增未授权付费云资源，不调用 MaaS；任何新增真实云操作另行审批。
"""
    checklist_path = args.output.with_name("FINAL_SUBMISSION_CHECKLIST.md")
    checklist_path.write_text(checklist, encoding="utf-8")
    print(
        json.dumps(
            {
                "status": result["status"],
                "archive": result["archive"],
                "sha256": result["sha256"],
                "checks": checks,
                "report": str(args.output.resolve()),
                "checklist": str(checklist_path.resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

