#!/usr/bin/env python3
"""
flow2api ST Pusher — 轻量版
在独立 VPS 上运行 Chrome，定时提取 Session Token 推送到远程 flow2api。
"""
import json
import time
import sys
import os
import subprocess
import signal

try:
    import tomllib
except ImportError:
    import tomli as tomllib

import requests
from requests import RequestException
from playwright.sync_api import sync_playwright


STATUS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "status.json")


def load_config():
    cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.toml")
    with open(cfg_path, "rb") as f:
        return tomllib.load(f)


def chrome_running(port):
    try:
        r = requests.get(f"http://127.0.0.1:{port}/json/version", timeout=3)
        return r.ok
    except Exception:
        return False


def start_chrome(cfg):
    os.makedirs(cfg["chrome_profile_dir"], exist_ok=True)
    env = os.environ.copy()
    env["DISPLAY"] = cfg.get("display", ":99")
    env.setdefault("XDG_RUNTIME_DIR", "/tmp")
    cmd = [
        cfg.get("chrome_binary", "/usr/bin/google-chrome"),
        f"--remote-debugging-port={cfg['chrome_port']}",
        f"--user-data-dir={cfg['chrome_profile_dir']}",
        "--no-first-run", "--no-default-browser-check", "--no-sandbox",
        "--disable-dev-shm-usage", "--disable-gpu", "--disable-software-rasterizer",
        "--disable-background-networking", "--disable-default-apps",
        "--disable-extensions", "--disable-sync", "--disable-translate",
        "--metrics-recording-only", "--mute-audio",
        "--safebrowsing-disable-auto-update",
        cfg.get("start_url", "https://labs.google/fx/vi/tools/flow"),
    ]
    log = open(cfg.get("log_file", "/var/log/st-pusher-chrome.log"), "a")
    proc = subprocess.Popen(cmd, stdout=log, stderr=log, env=env)
    print(f"[INFO] Chrome started, PID={proc.pid}")
    return proc


def extract_session_token(port, cfg=None):
    endpoint = f"http://127.0.0.1:{port}"
    start_url = "https://labs.google/fx/vi/tools/flow"
    if cfg:
        start_url = cfg.get("start_url", start_url)

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(endpoint)
        try:
            # Ensure we are on the Flow page — after Google login Chrome may
            # stay on an internal chrome:// page, causing stale tokens.
            page = None
            for ctx in browser.contexts:
                if ctx.pages:
                    page = ctx.pages[0]
                    break

            if page:
                cur = page.url or ""
                if not cur.startswith("https://labs.google/"):
                    print(f"[INFO] Current page is '{cur}', navigating to Flow page")
                    page.goto(start_url, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(5000)
                else:
                    # Still on Flow — do a soft reload to refresh the token cookie
                    page.reload(wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(3000)

            cookies = []
            for ctx in browser.contexts:
                try:
                    cookies.extend(ctx.cookies())
                except Exception:
                    pass
            st = None
            for c in cookies:
                if c.get("name") == "__Secure-next-auth.session-token":
                    st = c.get("value")
                    break
            return st
        finally:
            browser.close()


def push_to_flow2api(cfg, session_token):
    url = cfg["flow2api_url"].rstrip("/") + "/api/plugin/update-token"
    try:
        r = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {cfg['connection_token']}",
                "Content-Type": "application/json",
            },
            json={"session_token": session_token},
            timeout=60,
        )
        return {
            "ok": r.status_code == 200,
            "status": r.status_code,
            "body": r.text,
        }
    except RequestException as e:
        return {
            "ok": False,
            "status": None,
            "body": str(e),
        }


def load_status():
    if not os.path.exists(STATUS_FILE):
        return {}
    try:
        with open(STATUS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def refresh_flow_page_and_token(cfg, port):
    endpoint = f"http://127.0.0.1:{port}"
    start_url = cfg.get("start_url", "https://labs.google/fx/vi/tools/flow")
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(endpoint)
        page = None
        try:
            for ctx in browser.contexts:
                if ctx.pages:
                    page = ctx.pages[0]
                    break
            if page is None:
                ctx = browser.contexts[0] if browser.contexts else browser.new_context()
                page = ctx.new_page()
            page.goto(start_url, wait_until="domcontentloaded", timeout=60000)
            page.reload(wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000)

            cookies = []
            for ctx in browser.contexts:
                try:
                    cookies.extend(ctx.cookies())
                except Exception:
                    pass
            for c in cookies:
                if c.get("name") == "__Secure-next-auth.session-token":
                    return c.get("value")
            return None
        finally:
            browser.close()


def restart_chrome_and_get_token(cfg, port):
    try:
        subprocess.run(["pkill", "-f", f"remote-debugging-port={port}"], check=False)
    except Exception:
        pass

    time.sleep(3)
    start_chrome(cfg)

    for _ in range(12):
        if chrome_running(port):
            break
        time.sleep(2)

    if not chrome_running(port):
        return None

    time.sleep(8)
    return refresh_flow_page_and_token(cfg, port)


def save_status(data):
    tmp_file = STATUS_FILE + ".tmp"
    with open(tmp_file, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_file, STATUS_FILE)


def update_status(**fields):
    status = load_status()
    if "last_manage_verify_code" in status and "last_manage_verify_code" not in fields:
        status.pop("last_manage_verify_code", None)
    if "last_manage_verify_message" in status and "last_manage_verify_message" not in fields:
        status.pop("last_manage_verify_message", None)
    status.update(fields)
    save_status(status)


def run_once(cfg):
    port = cfg["chrome_port"]
    ts = time.strftime("%Y-%m-%d %H:%M:%S")

    if not chrome_running(port):
        update_status(
            last_attempt_at=ts,
            last_result="error",
            last_error_code="chrome_not_running",
            last_error_message=f"Chrome not running on port {port}",
        )
        print(f"[{ts}] ERROR chrome_not_running: Chrome not running on port {port}")
        return False

    try:
        st = extract_session_token(port, cfg)
    except Exception as e:
        update_status(
            last_attempt_at=ts,
            last_result="error",
            last_error_code="token_extract_failed",
            last_error_message=str(e),
        )
        print(f"[{ts}] ERROR token_extract_failed: {e}")
        return False

    if not st:
        update_status(
            last_attempt_at=ts,
            last_result="error",
            last_error_code="session_token_missing",
            last_error_message="No session token found in Chrome cookies",
        )
        print(f"[{ts}] ERROR session_token_missing: No session token found in Chrome cookies")
        return False

    result = push_to_flow2api(cfg, st)
    status = result["status"]
    body = result["body"][:300]

    if result["ok"]:
        update_status(
            last_attempt_at=ts,
            last_result="success",
            last_http_status=200,
            last_success_at=ts,
            last_error_code=None,
            last_error_message=None,
            last_response=body,
        )
        print(f"[{ts}] SUCCESS token_updated (HTTP 200): {body}")
        return True

    error_code = "token_update_failed"
    error_message = body

    if status is None:
        error_code = "flow2api_unreachable"
        print(f"[{ts}] ERROR flow2api_unreachable: {body}")
    elif status == 401:
        print(f"[{ts}] WARN upstream_session_unauthorized (HTTP 401): remote flow rejected the current Google session token, retrying after refreshing Flow page")
        try:
            refreshed_st = refresh_flow_page_and_token(cfg, port)
        except Exception as e:
            refreshed_st = None
            print(f"[{ts}] ERROR token_refresh_failed: {e}")

        if refreshed_st and refreshed_st != st:
            retry_result = push_to_flow2api(cfg, refreshed_st)
            retry_status = retry_result["status"]
            retry_body = retry_result["body"][:300]
            if retry_result["ok"]:
                update_status(
                    last_attempt_at=ts,
                    last_result="success",
                    last_http_status=200,
                    last_success_at=ts,
                    last_error_code=None,
                    last_error_message=None,
                    last_response=retry_body,
                )
                print(f"[{ts}] SUCCESS token_updated_after_refresh (HTTP 200): {retry_body}")
                return True
            print(f"[{ts}] WARN token_retry_after_refresh_failed: HTTP {retry_status}: {retry_body}")

        print(f"[{ts}] WARN restarting_chrome_for_new_session: refresh did not recover a usable token")
        try:
            restarted_st = restart_chrome_and_get_token(cfg, port)
        except Exception as e:
            restarted_st = None
            print(f"[{ts}] ERROR chrome_restart_failed: {e}")

        if restarted_st and restarted_st != st:
            retry_result = push_to_flow2api(cfg, restarted_st)
            retry_status = retry_result["status"]
            retry_body = retry_result["body"][:300]
            if retry_result["ok"]:
                update_status(
                    last_attempt_at=ts,
                    last_result="success",
                    last_http_status=200,
                    last_success_at=ts,
                    last_error_code=None,
                    last_error_message=None,
                    last_response=retry_body,
                )
                print(f"[{ts}] SUCCESS token_updated_after_chrome_restart (HTTP 200): {retry_body}")
                return True
            error_code = "upstream_session_unauthorized_after_chrome_restart"
            error_message = f"retry after chrome restart failed with HTTP {retry_status}: {retry_body}"
            print(f"[{ts}] ERROR upstream_session_unauthorized_after_chrome_restart: {error_message}")
        else:
            error_code = "upstream_session_unauthorized"
            error_message = "remote flow rejected the Google session token; refresh and chrome restart did not produce a newer usable token"
            print(f"[{ts}] ERROR upstream_session_unauthorized: {error_message}")
    elif status == 403:
        error_code = "plugin_auth_forbidden"
        error_message = f"flow2api rejected the connection token or plugin access. body={body}"
        print(f"[{ts}] ERROR plugin_auth_forbidden (HTTP 403): {error_message}")
    elif status >= 500:
        error_code = "flow2api_server_error"
        print(f"[{ts}] ERROR flow2api_server_error (HTTP {status}): {body}")
    else:
        print(f"[{ts}] ERROR token_update_failed (HTTP {status}): {body}")

    update_status(
        last_attempt_at=ts,
        last_result="error",
        last_http_status=status,
        last_error_code=error_code,
        last_error_message=error_message,
        last_response=body,
    )
    return False


def daemon(cfg):
    interval = cfg.get("refresh_interval_minutes", 30) * 60
    print(f"[INFO] Daemon mode: refresh every {cfg.get('refresh_interval_minutes', 30)} min")

    # Start Chrome if not running
    chrome_proc = None
    if not chrome_running(cfg["chrome_port"]):
        chrome_proc = start_chrome(cfg)
        print("[INFO] Waiting 10s for Chrome to start...")
        time.sleep(10)

    def shutdown(sig, frame):
        print("\n[INFO] Shutting down...")
        if chrome_proc:
            chrome_proc.terminate()
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    while True:
        try:
            run_once(cfg)
        except Exception as e:
            print(f"[ERROR] {e}")
        time.sleep(interval)


if __name__ == "__main__":
    cfg = load_config()
    if len(sys.argv) > 1 and sys.argv[1] == "once":
        run_once(cfg)
    elif len(sys.argv) > 1 and sys.argv[1] == "status":
        print(json.dumps(load_status(), ensure_ascii=False, indent=2))
    else:
        daemon(cfg)
