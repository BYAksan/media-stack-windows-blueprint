#!/usr/bin/env python3
"""Lightweight Seerr webhook listener + idle auto-sleeper (Windows / Docker Desktop).

Keeps Jellyfin and Seerr always on. On a Seerr media request webhook (or POST /wake),
starts Prowlarr, Transmission, Radarr, Sonarr, and Bazarr in two stages, waits for
APIs to become ready, retries failed Seerr requests if needed, and stops the 5
containers again after IDLE_TIMEOUT_SECONDS with no active downloads or queues.

Pure Python 3 stdlib — no external dependencies, no HDD services required.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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

HOST = os.environ.get("MEDIA_HOOK_HOST", "0.0.0.0")
PORT = int(os.environ.get("MEDIA_HOOK_PORT", "5099"))
IDLE_TIMEOUT_SECONDS = int(os.environ.get("IDLE_TIMEOUT_SECONDS", "1200"))
POLL_INTERVAL_SECONDS = int(os.environ.get("POLL_INTERVAL_SECONDS", "60"))

APPDATA_ROOT = Path(os.environ.get("APPDATA_ROOT", str(BASE_DIR / "AppData")))
DATA_ROOT = Path(os.environ.get("DATA_ROOT", str(BASE_DIR / "Data")))
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "media-hook.log"

LOCAL_BASE = "http://127.0.0.1"
TRANSMISSION_RPC_URL = f"{LOCAL_BASE}:9091/transmission/rpc"
SEERR_URL = f"{LOCAL_BASE}:5055"
RADARR_URL = f"{LOCAL_BASE}:7878"
SONARR_URL = f"{LOCAL_BASE}:8989"
PROWLARR_URL = f"{LOCAL_BASE}:9696"

SEERR_SETTINGS_PATH = APPDATA_ROOT / "seerr" / "config" / "settings.json"
RADARR_CONFIG_PATH = APPDATA_ROOT / "radarr" / "config" / "config.xml"
SONARR_CONFIG_PATH = APPDATA_ROOT / "sonarr" / "config" / "config.xml"
PROWLARR_CONFIG_PATH = APPDATA_ROOT / "prowlarr" / "config" / "config.xml"

DOWNLOAD_DIRS = [
    DATA_ROOT / "Downloads" / "incomplete",
    DATA_ROOT / "Downloads" / "complete" / "radarr",
    DATA_ROOT / "Downloads" / "complete" / "tv-sonarr",
]

PHASE1_CONTAINERS = ["prowlarr", "transmission"]
PHASE2_CONTAINERS = ["radarr", "sonarr", "bazarr"]
START_ORDER = PHASE1_CONTAINERS + PHASE2_CONTAINERS
STOP_ORDER = ["bazarr", "radarr", "sonarr", "prowlarr", "transmission"]

WAKE_EVENTS = {
    "MEDIA_PENDING",
    "MEDIA_APPROVED",
    "MEDIA_AUTO_APPROVED",
    "MEDIA_FAILED",
    "MEDIA_AUTO_REQUESTED",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [media-hook] %(levelname)s %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)
log = logging.getLogger("media-hook")

state_lock = threading.Lock()
wake_lock = threading.Lock()
state: dict = {
    "last_activity": time.time(),
    "last_wake_at": None,
    "last_sleep_at": None,
    "last_event": None,
    "waking": False,
    "active_reasons": [],
}

last_retry_at: dict[str, float] = {}
RETRY_COOLDOWN_SECONDS = 15


def read_xml_api_key(path: Path) -> str | None:
    try:
        return ET.parse(path).getroot().findtext("ApiKey")
    except Exception:
        return None


def read_seerr_api_key() -> str | None:
    try:
        with open(SEERR_SETTINGS_PATH, encoding="utf-8") as f:
            return json.load(f).get("main", {}).get("apiKey")
    except Exception:
        return None


def http_json(url: str, method: str = "GET", headers=None, data=None, timeout: int = 6):
    body = json.dumps(data).encode() if data is not None else None
    hdrs = dict(headers or {})
    if body is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}


def docker_status_map() -> dict[str, str]:
    result: dict[str, str] = {}
    try:
        out = subprocess.check_output(
            ["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}"],
            text=True,
            timeout=10,
        )
        for line in out.splitlines():
            if "\t" in line:
                name, st = line.split("\t", 1)
                if name in START_ORDER:
                    result[name] = st.strip()
    except Exception as e:
        log.warning("docker ps failed: %s", e)
    for name in START_ORDER:
        result.setdefault(name, "missing")
    return result


def running_managed_set() -> set[str]:
    statuses = docker_status_map()
    return {name for name, st in statuses.items() if st == "running"}


def wait_for_transmission(timeout: int = 45) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            req = urllib.request.Request(TRANSMISSION_RPC_URL, method="GET")
            urllib.request.urlopen(req, timeout=4)
            log.info("transmission is ready (200)")
            time.sleep(3)
            return True
        except urllib.error.HTTPError as e:
            if e.code in (401, 409):
                log.info("transmission is ready (HTTP %s)", e.code)
                time.sleep(3)
                return True
            time.sleep(2)
        except Exception:
            time.sleep(2)
    log.warning("transmission did not become ready within %ss", timeout)
    return False


def wait_for_arr(url: str, cfg_path: Path, name: str, timeout: int = 90) -> bool:
    key = read_xml_api_key(cfg_path)
    if not key:
        return False
    api_ver = "v1" if name == "prowlarr" else "v3"
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            http_json(
                f"{url}/api/{api_ver}/system/status",
                headers={"X-Api-Key": key},
                timeout=4,
            )
            log.info("%s is ready", name)
            return True
        except Exception:
            time.sleep(2)
    log.warning("%s did not become ready within %ss", name, timeout)
    return False


def retry_seerr_request_if_failed(request_id) -> None:
    if not request_id:
        return
    req_key = str(request_id)
    with state_lock:
        if state.get("waking"):
            log.info("Skipping immediate retry for request id=%s (wake still in progress)", req_key)
            return
        now = time.time()
        last = last_retry_at.get(req_key, 0.0)
        if now - last < RETRY_COOLDOWN_SECONDS:
            log.info(
                "Skipping retry for request id=%s (cooldown %ss)",
                req_key,
                int(RETRY_COOLDOWN_SECONDS - (now - last)),
            )
            return
        last_retry_at[req_key] = now

    sk = read_seerr_api_key()
    if not sk:
        return
    hdr = {"X-Api-Key": sk}
    time.sleep(3)
    try:
        r = http_json(f"{SEERR_URL}/api/v1/request/{req_key}", headers=hdr, timeout=8)
        status = r.get("status")
        # In Seerr: 1=PENDING, 2=APPROVED, 3=DECLINED, 4=FAILED, 5=COMPLETED
        if status == 4:
            log.info("Retrying failed Seerr request id=%s", req_key)
            http_json(f"{SEERR_URL}/api/v1/request/{req_key}/retry", method="POST", headers=hdr, timeout=10)
        else:
            log.info("Seerr request id=%s status=%s (no retry needed)", req_key, status)
    except Exception as e:
        log.warning("Could not check/retry Seerr request id=%s: %s", req_key, e)


def wake_services(reason: str, request_id=None) -> None:
    with state_lock:
        state["last_activity"] = time.time()
        state["last_event"] = reason

    if not wake_lock.acquire(blocking=False):
        log.info("Wake already in progress (reason=%s), timer refreshed", reason)
        if request_id:
            with state_lock:
                state.setdefault("pending_retries", set()).add(request_id)
        return

    try:
        with state_lock:
            state["waking"] = True
        statuses = docker_status_map()
        phase1 = [c for c in PHASE1_CONTAINERS if statuses.get(c) not in ("running", "missing")]
        phase2 = [c for c in PHASE2_CONTAINERS if statuses.get(c) not in ("running", "missing")]

        if phase1 or phase2:
            log.info("Starting containers (%s): %s", reason, ", ".join(phase1 + phase2))
            for c in phase1:
                subprocess.run(
                    ["docker", "start", c],
                    check=False,
                    timeout=30,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
            with state_lock:
                state["last_wake_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

            # Wait for Prowlarr + Transmission BEFORE starting Radarr/Sonarr
            if statuses.get("prowlarr") != "missing":
                wait_for_arr(PROWLARR_URL, PROWLARR_CONFIG_PATH, "prowlarr", timeout=60)
            if statuses.get("transmission") != "missing":
                wait_for_transmission(timeout=45)

            for c in phase2:
                subprocess.run(
                    ["docker", "start", c],
                    check=False,
                    timeout=30,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
            if phase2:
                with state_lock:
                    state["last_wake_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            if statuses.get("radarr") != "missing":
                wait_for_arr(RADARR_URL, RADARR_CONFIG_PATH, "radarr", timeout=90)
            if statuses.get("sonarr") != "missing":
                wait_for_arr(SONARR_URL, SONARR_CONFIG_PATH, "sonarr", timeout=90)
        else:
            log.info("All managed containers already running (reason=%s), timer refreshed", reason)

        if request_id:
            with state_lock:
                state.setdefault("pending_retries", set()).add(request_id)
    except Exception as e:
        log.exception("wake_services failed: %s", e)
    finally:
        with state_lock:
            state["waking"] = False
            state["last_activity"] = time.time()
            pending = list(state.pop("pending_retries", set()))
        wake_lock.release()
        for rid in pending:
            threading.Thread(target=retry_seerr_request_if_failed, args=(rid,), daemon=True).start()


def get_active_reasons() -> list[str]:
    reasons: list[str] = []
    # 1. Check download directories
    for d in DOWNLOAD_DIRS:
        try:
            if d.is_dir() and any(os.scandir(d)):
                reasons.append(f"files in {d.name}")
        except OSError:
            pass

    # 2. Check Radarr & Sonarr queues if running
    statuses = docker_status_map()
    if statuses.get("radarr") == "running":
        rk = read_xml_api_key(RADARR_CONFIG_PATH)
        if rk:
            try:
                q = http_json(f"{RADARR_URL}/api/v3/queue?pageSize=1", headers={"X-Api-Key": rk}, timeout=6)
                if q.get("totalRecords", 0) > 0:
                    reasons.append(f"radarr queue={q['totalRecords']}")
            except Exception as e:
                log.debug("radarr queue check error: %s", e)

    if statuses.get("sonarr") == "running":
        sk = read_xml_api_key(SONARR_CONFIG_PATH)
        if sk:
            try:
                q = http_json(f"{SONARR_URL}/api/v3/queue?pageSize=1", headers={"X-Api-Key": sk}, timeout=6)
                if q.get("totalRecords", 0) > 0:
                    reasons.append(f"sonarr queue={q['totalRecords']}")
            except Exception as e:
                log.debug("sonarr queue check error: %s", e)

    # 3. Check Bazarr active subtitle sync (subsync_worker / ffsubsync / alass)
    if statuses.get("bazarr") == "running":
        try:
            r = subprocess.run(
                ["docker", "top", "bazarr", "-o", "pid,args"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if r.returncode == 0 and any(k in r.stdout for k in ("subsync_worker", "ffsubsync", "alass")):
                reasons.append("bazarr subsync active")
        except Exception as e:
            log.debug("bazarr subsync check error: %s", e)

    return reasons


def sleep_services(reason: str = "idle") -> None:
    statuses = docker_status_map()
    to_stop = [c for c in STOP_ORDER if statuses.get(c) == "running"]
    if not to_stop:
        return
    log.info("Stopping containers (%s): %s", reason, ", ".join(to_stop))
    for c in to_stop:
        subprocess.run(
            ["docker", "stop", "-t", "15", c],
            check=False,
            timeout=30,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    with state_lock:
        state["last_sleep_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        state["active_reasons"] = []
        state["last_event"] = f"sleep:{reason}"
    log.info("Managed containers are now sleeping.")


def idle_watcher() -> None:
    prev_running = running_managed_set()
    while True:
        time.sleep(POLL_INTERVAL_SECONDS)
        try:
            with state_lock:
                if state["waking"]:
                    prev_running = running_managed_set()
                    continue
            running_now = running_managed_set()
            if not running_now:
                prev_running = set()
                with state_lock:
                    state["active_reasons"] = []
                continue

            newly_started = running_now - prev_running
            if newly_started:
                now = time.time()
                with state_lock:
                    state["last_activity"] = now
                prev_running = running_now
                log.info(
                    "Detected manually started container(s) %s — resetting idle timer (%ss)",
                    ", ".join(sorted(newly_started)),
                    IDLE_TIMEOUT_SECONDS,
                )
                continue
            prev_running = running_now

            reasons = get_active_reasons()
            now = time.time()
            with state_lock:
                state["active_reasons"] = reasons
                if reasons:
                    state["last_activity"] = now
                    continue
                idle_for = now - state["last_activity"]

            if idle_for >= IDLE_TIMEOUT_SECONDS:
                sleep_services(reason=f"idle>={IDLE_TIMEOUT_SECONDS}s")
                prev_running = set()
            else:
                log.debug("Idle %.0fs / %ss", idle_for, IDLE_TIMEOUT_SECONDS)
        except Exception as e:
            log.warning("idle_watcher error: %s", e)


class HookHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        log.info("%s %s", self.client_address[0], fmt % args)

    def send_json(self, code: int, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/status") or self.path == "/":
            statuses = docker_status_map()
            now = time.time()
            with state_lock:
                idle_elapsed = int(now - state["last_activity"]) if any(s == "running" for s in statuses.values()) else 0
                snap = {
                    "ok": True,
                    "containers": statuses,
                    "waking": state["waking"],
                    "idle_elapsed_seconds": idle_elapsed,
                    "idle_timeout_seconds": IDLE_TIMEOUT_SECONDS,
                    "active_reasons": list(state["active_reasons"]),
                    "last_wake_at": state["last_wake_at"],
                    "last_sleep_at": state["last_sleep_at"],
                    "last_event": state["last_event"],
                }
            self.send_json(200, snap)
            return

        if self.path.startswith("/logs"):
            lines: list[str] = []
            try:
                if LOG_FILE.is_file():
                    content = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
                    lines = content[-80:]
            except OSError:
                pass
            self.send_json(200, {"ok": True, "lines": lines})
            return

        self.send_json(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(min(length, 65536)).decode("utf-8", errors="ignore") if length > 0 else "{}"
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except Exception:
            payload = {}

        if self.path.startswith("/wake"):
            threading.Thread(target=wake_services, args=("manual_wake", None), daemon=True).start()
            self.send_json(200, {"ok": True, "action": "waking"})
            return

        if self.path.startswith("/sleep"):
            threading.Thread(target=sleep_services, args=("manual_sleep",), daemon=True).start()
            self.send_json(200, {"ok": True, "action": "sleeping"})
            return

        if self.path.startswith("/hook"):
            notif_type = str(payload.get("notification_type", "")).upper()
            subject = str(payload.get("subject", ""))
            req_obj = payload.get("request") or {}
            req_id = req_obj.get("request_id") or req_obj.get("id")
            if notif_type == "TEST_NOTIFICATION":
                log.info("Received Seerr TEST_NOTIFICATION")
                self.send_json(200, {"ok": True, "action": "test_ok"})
                return
            if notif_type in WAKE_EVENTS or req_obj:
                reason = f"seerr:{notif_type or 'request'}:{subject}"
                log.info("Triggering wake for %s (request_id=%s)", reason, req_id)
                threading.Thread(target=wake_services, args=(reason, req_id), daemon=True).start()
                self.send_json(200, {"ok": True, "action": "waking", "event": notif_type})
                return
            log.info("Ignoring non-wake event: %s", notif_type)
            self.send_json(200, {"ok": True, "action": "ignored", "event": notif_type})
            return

        self.send_json(404, {"ok": False, "error": "not_found"})


def main() -> None:
    watcher = threading.Thread(target=idle_watcher, daemon=True)
    watcher.start()
    server = ThreadingHTTPServer((HOST, PORT), HookHandler)
    log.info(
        "Listening on %s:%s (idle timeout=%ss, poll=%ss)",
        HOST,
        PORT,
        IDLE_TIMEOUT_SECONDS,
        POLL_INTERVAL_SECONDS,
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
