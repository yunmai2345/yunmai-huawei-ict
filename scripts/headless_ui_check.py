from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EDGE = Path(
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
)


class WebSocket:
    def __init__(self, url: str):
        parsed = urlparse(url)
        self.host = parsed.hostname or "127.0.0.1"
        self.port = parsed.port or 80
        self.path = parsed.path or "/"
        if parsed.query:
            self.path += f"?{parsed.query}"
        self.socket = socket.create_connection((self.host, self.port), timeout=15)
        self.socket.settimeout(15)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "Origin: http://127.0.0.1\r\n"
            "\r\n"
        )
        self.socket.sendall(request.encode("ascii"))
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = self.socket.recv(4096)
            if not chunk:
                raise RuntimeError("WebSocket handshake closed unexpectedly")
            response += chunk
        if not response.startswith(b"HTTP/1.1 101 "):
            raise RuntimeError(response.decode("latin-1", errors="replace"))

    def close(self) -> None:
        try:
            self._send_frame(0x8, b"")
        except OSError:
            pass
        self.socket.close()

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        first = 0x80 | opcode
        mask = os.urandom(4)
        length = len(payload)
        header = bytearray([first])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.socket.sendall(bytes(header) + mask + masked)

    def _read_exact(self, count: int) -> bytes:
        result = b""
        while len(result) < count:
            chunk = self.socket.recv(count - len(result))
            if not chunk:
                raise ConnectionError("WebSocket closed")
            result += chunk
        return result

    def _read_frame(self) -> tuple[int, bytes]:
        first, second = self._read_exact(2)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._read_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._read_exact(8))[0]
        mask = self._read_exact(4) if masked else b""
        payload = self._read_exact(length)
        if masked:
            payload = bytes(
                byte ^ mask[index % 4] for index, byte in enumerate(payload)
            )
        return opcode, payload

    def send_json(self, payload: dict) -> None:
        self._send_frame(
            0x1,
            json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        )

    def receive_json(self) -> dict:
        fragments = b""
        while True:
            opcode, payload = self._read_frame()
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0x8:
                raise ConnectionError("WebSocket closed by browser")
            if opcode in {0x1, 0x0}:
                fragments += payload
                if opcode == 0x1 or opcode == 0x0:
                    try:
                        return json.loads(fragments.decode("utf-8"))
                    except json.JSONDecodeError:
                        continue


class DevTools:
    def __init__(self, websocket_url: str):
        self.websocket = WebSocket(websocket_url)
        self.next_id = 1
        self.events: list[dict] = []

    def close(self) -> None:
        self.websocket.close()

    def call(self, method: str, params: dict | None = None) -> dict:
        request_id = self.next_id
        self.next_id += 1
        self.websocket.send_json(
            {"id": request_id, "method": method, "params": params or {}}
        )
        while True:
            message = self.websocket.receive_json()
            if message.get("id") == request_id:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message.get("result", {})
            self.events.append(message)

    def evaluate(self, expression: str):
        result = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        )
        if result.get("exceptionDetails"):
            raise RuntimeError(result["exceptionDetails"])
        return result.get("result", {}).get("value")

    def wait_for(self, expression: str, expected=True, timeout=25.0):
        deadline = time.monotonic() + timeout
        last_value = None
        while time.monotonic() < deadline:
            last_value = self.evaluate(expression)
            if (expected is True and last_value) or (
                expected is not True and last_value == expected
            ):
                return last_value
            time.sleep(0.12)
        raise TimeoutError(
            f"Timed out waiting for {expression!r}; last value={last_value!r}"
        )

    def screenshot(self, path: Path) -> None:
        metrics = self.call("Page.getLayoutMetrics")
        content = metrics.get("cssContentSize") or metrics["contentSize"]
        width = max(1, int(content["width"]))
        height = min(12000, max(1, int(content["height"])))
        result = self.call(
            "Page.captureScreenshot",
            {
                "format": "png",
                "captureBeyondViewport": True,
                "clip": {
                    "x": 0,
                    "y": 0,
                    "width": width,
                    "height": height,
                    "scale": 1,
                },
            },
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(result["data"]))


def wait_for_page(debug_port: int) -> str:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{debug_port}/json/list", timeout=2
            ) as response:
                pages = json.loads(response.read().decode("utf-8"))
            for page in pages:
                if page.get("type") == "page" and page.get("webSocketDebuggerUrl"):
                    return page["webSocketDebuggerUrl"]
        except OSError:
            pass
        time.sleep(0.2)
    raise TimeoutError("Edge DevTools endpoint did not become ready")


def stop_process_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    subprocess.run(
        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
        capture_output=True,
        text=True,
        check=False,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Headless Edge cockpit acceptance")
    parser.add_argument("--base-url", default="http://127.0.0.1:18765")
    parser.add_argument("--edge", type=Path, default=DEFAULT_EDGE)
    parser.add_argument("--debug-port", type=int, default=9335)
    parser.add_argument("--output", type=Path, default=ROOT / "evidence" / "step05-ui-check.json")
    parser.add_argument(
        "--evidence-prefix",
        default="step05",
        help="Screenshot filename prefix under evidence/",
    )
    args = parser.parse_args()
    if not args.edge.is_file():
        raise FileNotFoundError(args.edge)
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.evidence_prefix):
        raise ValueError("evidence-prefix may contain only letters, digits, _ and -")

    profile_dir = tempfile.TemporaryDirectory(
        prefix="yunmai-edge-",
        ignore_cleanup_errors=True,
    )
    edge = subprocess.Popen(
        [
            str(args.edge),
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--hide-scrollbars",
            "--remote-allow-origins=*",
            f"--remote-debugging-port={args.debug_port}",
            f"--user-data-dir={profile_dir.name}",
            "--window-size=1440,1200",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    devtools = None
    try:
        devtools = DevTools(wait_for_page(args.debug_port))
        devtools.call("Page.enable")
        devtools.call("Runtime.enable")
        devtools.call("Network.enable")
        devtools.call("Emulation.setDeviceMetricsOverride", {
            "width": 1440,
            "height": 1200,
            "deviceScaleFactor": 1,
            "mobile": False,
        })
        devtools.call("Page.navigate", {"url": f"{args.base_url}/"})
        devtools.wait_for("document.querySelectorAll('.scenario-card').length === 2")
        devtools.wait_for("document.querySelectorAll('.agent-node').length === 6")
        initial_shot = (
            ROOT / "evidence" / f"{args.evidence_prefix}-cockpit-initial.png"
        )
        devtools.screenshot(initial_shot)

        devtools.evaluate(
            "(() => {"
            "const profile=document.querySelector('#verification-profile');"
            "profile.value='normal';"
            "profile.dispatchEvent(new Event('change',{bubbles:true}));"
            "document.querySelector('#run-all').click();"
            "})()"
        )
        devtools.wait_for(
            "document.querySelector('#busy-indicator').textContent === 'RUNNING'",
            timeout=5,
        )
        devtools.wait_for(
            "document.querySelector('#busy-indicator').textContent === 'IDLE'"
            " && document.querySelector('#plan-status').textContent.includes('EXECUTED')",
            timeout=35,
        )
        resolved = devtools.evaluate(
            """
            (() => ({
              planStatus: document.querySelector('#plan-status')?.textContent || '',
              drillStatus: document.querySelector('#drill-status')?.textContent || '',
              incidentStatus: document.querySelector('#metric-incident')?.textContent || '',
              timelineItems: document.querySelectorAll('.timeline-item').length,
            }))()
            """
        )
        resolved_shot = (
            ROOT / "evidence" / f"{args.evidence_prefix}-cockpit-resolved.png"
        )
        devtools.screenshot(resolved_shot)

        devtools.evaluate(
            "(() => {"
            "document.querySelector('[data-scenario=\"rds-slow-query\"]').click();"
            "const profile=document.querySelector('#verification-profile');"
            "profile.value='residual_anomaly';"
            "profile.dispatchEvent(new Event('change',{bubbles:true}));"
            "document.querySelector('#run-all').click();"
            "})()"
        )
        devtools.wait_for(
            "document.querySelector('#busy-indicator').textContent === 'RUNNING'",
            timeout=5,
        )
        devtools.wait_for(
            "document.querySelector('#busy-indicator').textContent === 'IDLE'"
            " && document.querySelector('#plan-status').textContent.includes('ROLLED BACK')",
            timeout=35,
        )
        devtools.evaluate("window.scrollTo(0,0)")

        desktop = devtools.evaluate(
            """
            (() => ({
              title: document.title,
              scenarioCards: document.querySelectorAll('.scenario-card').length,
              banner: document.querySelector('.simulation-banner')?.innerText || '',
              agentNodes: document.querySelectorAll('.agent-node').length,
              completedAgents: document.querySelectorAll('.agent-node.completed').length,
              readyEvidence: document.querySelectorAll('.evidence-card.ready').length,
              candidates: document.querySelectorAll('.candidate').length,
              risks: document.querySelectorAll('.risk-item').length,
              timelineItems: document.querySelectorAll('.timeline-item').length,
              planStatus: document.querySelector('#plan-status')?.textContent || '',
              approvalStatus: document.querySelector('#approval-status')?.textContent || '',
              drillStatus: document.querySelector('#drill-status')?.textContent || '',
              incidentStatus: document.querySelector('#metric-incident')?.textContent || '',
              notice: document.querySelector('#notice')?.textContent || '',
              horizontalOverflow: document.documentElement.scrollWidth > window.innerWidth + 2,
              viewport: [window.innerWidth, window.innerHeight],
            }))()
            """
        )
        final_shot = (
            ROOT / "evidence" / f"{args.evidence_prefix}-cockpit-rolled-back.png"
        )
        devtools.screenshot(final_shot)

        devtools.call("Emulation.setDeviceMetricsOverride", {
            "width": 390,
            "height": 844,
            "deviceScaleFactor": 1,
            "mobile": True,
        })
        devtools.evaluate("window.scrollTo(0,0)")
        time.sleep(0.4)
        mobile = devtools.evaluate(
            """
            (() => ({
              viewport: [window.innerWidth, window.innerHeight],
              scenarioColumns: getComputedStyle(document.querySelector('.scenario-grid')).gridTemplateColumns,
              agentColumns: getComputedStyle(document.querySelector('.agent-grid')).gridTemplateColumns,
              evidenceColumns: getComputedStyle(document.querySelector('.evidence-grid')).gridTemplateColumns,
              horizontalOverflow: document.documentElement.scrollWidth > window.innerWidth + 2,
              bodyWidth: document.documentElement.scrollWidth,
              simulationBannerVisible: Boolean(document.querySelector('.simulation-banner')?.offsetHeight),
              minTouchTarget: Math.min(...[...document.querySelectorAll('button')]
                .filter((button) => button.offsetParent !== null)
                .map((button) => button.getBoundingClientRect().height)),
            }))()
            """
        )
        mobile_shot = (
            ROOT / "evidence" / f"{args.evidence_prefix}-cockpit-mobile.png"
        )
        devtools.screenshot(mobile_shot)

        exceptions = [
            event for event in devtools.events
            if event.get("method") in {
                "Runtime.exceptionThrown",
                "Log.entryAdded",
                "Network.loadingFailed",
            }
        ]
        checks = {
            "scenario_cards": desktop["scenarioCards"] == 2,
            "simulation_banner": "SIMULATED DATA" in desktop["banner"],
            "agent_nodes": desktop["agentNodes"] == 6,
            "agent_completed": desktop["completedAgents"] == 6,
            "four_evidence_cards": desktop["readyEvidence"] == 4,
            "top_three_causes": desktop["candidates"] == 3,
            "remediation_risks": desktop["risks"] >= 3,
            "timeline_populated": desktop["timelineItems"] >= 10,
            "normal_recovery_resolved": (
                "EXECUTED" in resolved["planStatus"]
                and "VERIFIED" in resolved["drillStatus"]
                and "RESOLVED" in resolved["incidentStatus"]
            ),
            "rollback_visible": "ROLLED BACK" in desktop["planStatus"],
            "approval_visible": "APPROVED" in desktop["approvalStatus"],
            "drill_visible": "ROLLED BACK" in desktop["drillStatus"],
            "desktop_no_horizontal_overflow": not desktop["horizontalOverflow"],
            "mobile_no_horizontal_overflow": not mobile["horizontalOverflow"],
            "mobile_single_column_scenarios": len(
                [item for item in mobile["scenarioColumns"].split(" ") if item]
            ) == 1,
            "mobile_single_column_agents": len(
                [item for item in mobile["agentColumns"].split(" ") if item]
            ) == 1,
            "mobile_simulation_banner": mobile["simulationBannerVisible"],
            "mobile_touch_targets": mobile["minTouchTarget"] >= 44,
            "no_browser_exceptions": not exceptions,
        }
        report = {
            "generated_at": datetime.now(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z"),
            "base_url": args.base_url,
            "execution_mode": "S0-offline",
            "simulation_only": True,
            "maas_calls": 0,
            "real_actions_executed": 0,
            "cloud_resources_created": False,
            "estimated_cost_cny": 0,
            "checks": checks,
            "desktop": desktop,
            "normal_recovery": resolved,
            "mobile": mobile,
            "browser_exceptions": exceptions,
            "screenshots": {
                "initial": str(initial_shot.relative_to(ROOT)),
                "resolved": str(resolved_shot.relative_to(ROOT)),
                "rolled_back": str(final_shot.relative_to(ROOT)),
                "mobile": str(mobile_shot.relative_to(ROOT)),
            },
            "passed": all(checks.values()),
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["passed"] else 1
    finally:
        if devtools:
            devtools.close()
        stop_process_tree(edge)
        time.sleep(0.5)
        profile_dir.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
