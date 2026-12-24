#!/usr/bin/env python3
"""Lightweight Media Stack Control Panel (Windows / Docker Desktop, no HDD services).

Pure Python 3 stdlib — no external dependencies, zero hardcoded secrets.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


load_dotenv(BASE_DIR / ".env")

HOST = os.environ.get("MEDIA_PANEL_HOST", "127.0.0.1")
PORT = int(os.environ.get("MEDIA_PANEL_PORT", "5100"))
PUBLIC_HOST = os.environ.get("PUBLIC_HOST", "localhost")
HOOK_PORT = int(os.environ.get("MEDIA_HOOK_PORT", "5099"))

APPDATA_ROOT = Path(os.environ.get("APPDATA_ROOT", str(BASE_DIR / "AppData")))
DATA_ROOT = Path(os.environ.get("DATA_ROOT", str(BASE_DIR / "Data")))
UI_PATH = BASE_DIR / "panel" / "index.html"
HOOK_LOG_FILE = BASE_DIR / "logs" / "media-hook.log"

HOOK_BASE = f"http://127.0.0.1:{HOOK_PORT}"
RADARR_URL = "http://127.0.0.1:7878"
SONARR_URL = "http://127.0.0.1:8989"
RADARR_CFG = APPDATA_ROOT / "radarr" / "config" / "config.xml"
SONARR_CFG = APPDATA_ROOT / "sonarr" / "config" / "config.xml"

CONTAINERS = [
    ("jellyfin", "Jellyfin", 8096, True),
    ("seerr", "Seerr", 5055, True),
    ("radarr", "Radarr", 7878, False),
    ("sonarr", "Sonarr", 8989, False),
    ("bazarr", "Bazarr", 6767, False),
    ("prowlarr", "Prowlarr", 9696, False),
    ("transmission", "Transmission", 9091, False),
]
ALLOWED_CONTAINERS = {c[0] for c in CONTAINERS}


def run_cmd(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
    )


def http_json(url: str, headers: dict[str, str] | None = None, method: str = "GET", timeout: int = 5) -> Any:
    req = urllib.request.Request(url, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


def read_xml_api_key(path: Path) -> str | None:
    try:
        node = ET.parse(path).getroot().find("ApiKey")
        return node.text.strip() if node is not None and node.text else None
    except Exception:
        return None


def get_disk_summary() -> dict[str, Any]:
    target = DATA_ROOT if DATA_ROOT.exists() else BASE_DIR
    try:
        total, used, free = shutil.disk_usage(str(target))
        pct = round((used / total) * 100, 1) if total > 0 else 0.0
        return {
            "path": str(DATA_ROOT),
            "exists": DATA_ROOT.exists(),
            "total_bytes": total,
            "used_bytes": used,
            "free_bytes": free,
            "used_pct": pct,
        }
    except OSError:
        return {"path": str(DATA_ROOT), "exists": False}


def count_entries(path: Path) -> int:
    if not path.is_dir():
        return 0
    try:
        return sum(1 for e in os.scandir(path) if not e.name.startswith("."))
    except OSError:
        return 0


def get_docker_stats_map() -> dict[str, str]:
    stats: dict[str, str] = {}
    try:
        r = run_cmd(["docker", "stats", "--no-stream", "--format", "{{.Name}}\t{{.MemUsage}}"], timeout=12)
        if r.returncode == 0:
            for line in r.stdout.splitlines():
                if "\t" in line:
                    name, mem = line.split("\t", 1)
                    stats[name.strip()] = mem.strip().split("/")[0].strip()
    except Exception:
        pass
    return stats


def get_containers() -> list[dict[str, Any]]:
    states: dict[str, str] = {}
    try:
        r = run_cmd(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}"], timeout=10)
        if r.returncode == 0:
            for line in r.stdout.splitlines():
                if "\t" in line:
                    name, st = line.split("\t", 1)
                    states[name.strip()] = st.strip()
    except Exception:
        pass

    mem_map = get_docker_stats_map()
    out: list[dict[str, Any]] = []
    for cname, label, port, always_on in CONTAINERS:
        state = states.get(cname, "missing")
        out.append(
            {
                "name": cname,
                "label": label,
                "port": port,
                "url": f"http://{PUBLIC_HOST}:{port}",
                "always_on": always_on,
                "state": state,
                "running": state == "running",
                "mem": mem_map.get(cname, "") if state == "running" else "",
            }
        )
    return out


def get_media_hook_status() -> dict[str, Any]:
    try:
        return http_json(f"{HOOK_BASE}/status", timeout=3)
    except Exception:
        return {"ok": False, "error": "unreachable"}


def get_active_downloads(containers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    running = {c["name"] for c in containers if c["running"]}
    items: list[dict[str, Any]] = []

    for svc, url, cfg in (
        ("Radarr", RADARR_URL, RADARR_CFG),
        ("Sonarr", SONARR_URL, SONARR_CFG),
    ):
        if svc.lower() not in running:
            continue
        key = read_xml_api_key(cfg)
        if not key:
            continue
        try:
            q = http_json(f"{url}/api/v3/queue?pageSize=20", headers={"X-Api-Key": key}, timeout=4)
            for rec in q.get("records", []):
                size = rec.get("size") or 0
                left = rec.get("sizeleft") or 0
                pct = round(((size - left) / size) * 100, 1) if size > 0 else 0.0
                items.append(
                    {
                        "service": svc,
                        "title": rec.get("title") or "Bilinmeyen",
                        "status": rec.get("status") or "",
                        "progress_pct": pct,
                        "timeleft": rec.get("timeleft") or "",
                    }
                )
        except Exception:
            pass
    return items


def build_status() -> dict[str, Any]:
    containers = get_containers()
    return {
        "ok": True,
        "public_host": PUBLIC_HOST,
        "disk": get_disk_summary(),
        "library": {
            "movies_count": count_entries(DATA_ROOT / "Vault" / "movies"),
            "series_count": count_entries(DATA_ROOT / "Vault" / "series"),
            "downloads_count": count_entries(DATA_ROOT / "Downloads" / "incomplete"),
        },
        "containers": containers,
        "media_hook": get_media_hook_status(),
        "downloads": get_active_downloads(containers),
    }


def read_hook_logs(limit: int = 80) -> list[str]:
    try:
        if HOOK_LOG_FILE.is_file():
            return HOOK_LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]
    except OSError:
        pass
    return []


class PanelHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def send_json(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/":
            if not UI_PATH.is_file():
                self.send_json(500, {"ok": False, "error": "ui_missing"})
                return
            html = UI_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if path == "/api/status":
            self.send_json(200, build_status())
            return

        if path == "/api/logs":
            self.send_json(200, {"ok": True, "lines": read_hook_logs(100)})
            return

        self.send_json(404, {"ok": False, "error": "not_found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]

        if path in ("/api/stack/wake", "/api/stack/sleep"):
            action = "wake" if path.endswith("/wake") else "sleep"
            try:
                resp = http_json(f"{HOOK_BASE}/{action}", method="POST", timeout=5)
                self.send_json(200, {"ok": True, "action": action, "hook": resp})
            except Exception as e:
                self.send_json(502, {"ok": False, "error": f"media-hook ulasilamadi: {e}"})
            return

        if path.startswith("/api/container/"):
            parts = path.strip("/").split("/")
            if len(parts) == 4:
                cname, op = parts[2], parts[3]
                if cname not in ALLOWED_CONTAINERS or op not in ("start", "stop", "restart"):
                    self.send_json(400, {"ok": False, "error": "invalid_request"})
                    return
                try:
                    r = run_cmd(["docker", op, cname], timeout=30)
                    if r.returncode == 0:
                        self.send_json(200, {"ok": True, "container": cname, "op": op})
                    else:
                        self.send_json(500, {"ok": False, "error": r.stderr.strip() or "docker_error"})
                except Exception as e:
                    self.send_json(500, {"ok": False, "error": str(e)})
                return

        self.send_json(404, {"ok": False, "error": "not_found"})


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), PanelHandler)
    print(f"[media-panel] Listening on http://{HOST}:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
