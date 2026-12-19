"""PiNode Guard — HTTP server (standard library only).

The dashboard is one page; everything it shows comes from these routes.

    GET  /                      dashboard
    GET  /health                healthcheck (Docker, SoloHost)
    GET  /api/i18n              the five-language string table
    GET  /api/status            current snapshot + settings + recent events
    GET  /api/timeline?range=   24 h / 7 d uptime buckets
    GET  /api/events?limit=     state-change log
    POST /api/check             run one check right now
    POST /api/settings          save settings (secrets may be cleared explicitly)
    POST /api/alerts/test       one-click test to Telegram / Discord / webhook
"""

from __future__ import annotations

import html
import json
import os
import re
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from . import __version__, alerts, guide, i18n, monitor, net, store

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
VERSION = __version__
STARTED = time.time()
MAX_JSON = 64 * 1024

store.init()
MONITOR = monitor.MONITOR
MONITOR.start()

LOCAL_URL = os.environ.get("PUBLIC_URL") or f"http://127.0.0.1:{os.environ.get('PORT', '8080')}"
alerts.set_dashboard_url(LOCAL_URL)


def status_payload(lang: str) -> Dict[str, Any]:
    snap = MONITOR.snapshot()
    return {
        "ok": True,
        "version": VERSION,
        "lang": lang,
        "now": int(time.time()),
        "uptime_s": round(time.time() - STARTED, 1),
        "snapshot": snap,
        "settings": store.public_settings(),
        "events": store.events(limit=30),
        "guide": guide.payload(snap, lang),
        "links": {
            "shop": store.get_settings().get("shop_url", ""),
            "tip": store.get_settings().get("tip_url", ""),
            "banner": store.get_settings().get("banner_url", ""),
        },
        "i18n": {"langs": list(i18n.LANGS), "labels": i18n.LABELS},
    }


def health_payload() -> Dict[str, Any]:
    snap = MONITOR.snapshot()
    node = snap.get("node") or {}
    ports = snap.get("ports") or {}
    mon = snap.get("monitor") or {}
    return {
        "status": "ok",
        "version": VERSION,
        "uptime_s": round(time.time() - STARTED, 1),
        "node_name": snap.get("node_name") or store.get_settings().get("node_name"),
        "state": snap.get("state"),
        "healthy": bool(snap.get("healthy")),
        "monitor": {"running": bool(mon.get("running")), "checks": mon.get("checks", 0),
                    "last_check": mon.get("last", 0), "interval": snap.get("interval"),
                    "errors": mon.get("errors", 0)},
        "ports": {"open": ports.get("open", 0), "total": ports.get("total", 0),
                  "required": ports.get("required", [])},
        "node": {"reachable": bool(node.get("reachable")), "lag": node.get("lag"),
                 "sync_ok": node.get("sync_ok"), "ledger": node.get("local_ledger")},
        "uptime": snap.get("uptime"),
        "features": ["i18n:ko,en,ja,zh,es", "ports:tcp", "sync:ledger-lag",
                     "alerts:telegram,discord,webhook", "uptime:24h,7d",
                     "guide:quick-fix"],
        "i18n": list(i18n.LANGS),
    }


def _valid_http_url(value: str) -> bool:
    if not value:
        return True
    if not re.match(r"^https?://[^\s/]+", value, re.I):
        return False
    return " " not in value


def validate_settings(body: Dict[str, Any]) -> Dict[str, str]:
    """Turn a dashboard form into settings values; raise ValueError(code) on bad input."""
    out: Dict[str, str] = {}
    for key, value in body.items():
        if key not in store.DEFAULTS:
            continue
        text = "" if value is None else str(value).strip()
        if key in ("port_range", "required_ports"):
            net.parse_port_range(text or store.DEFAULTS[key])  # raises on nonsense
            out[key] = text or store.DEFAULTS[key]
        elif key in ("interval", "sync_max_lag", "repeat_minutes",
                     "cpu_alert", "mem_alert", "disk_alert"):
            if text == "":
                out[key] = store.DEFAULTS[key]
                continue
            if not re.fullmatch(r"\d{1,5}(\.\d{1,2})?", text):
                raise ValueError("bad_number")
            number = float(text)
            limits = {"interval": (10, 3600), "sync_max_lag": (0, 5000),
                      "repeat_minutes": (0, 1440)}
            if key in limits:
                low, high = limits[key]
                if not low <= number <= high:
                    raise ValueError("bad_number")
                out[key] = str(int(number))
            else:
                if not 1 <= number <= 100:
                    raise ValueError("bad_number")
                out[key] = str(number)
        elif key == "network":
            out[key] = text if text in net.HORIZON else "mainnet"
        elif key == "alert_lang":
            out[key] = text if text in i18n.LANGS else "en"
        elif key == "ip_override":
            if text and not net._valid_ip(text):
                raise ValueError("bad_request")
            out[key] = text
        elif key in ("node_api_url", "discord_url", "custom_url", "shop_url", "tip_url",
                     "banner_url", "reference_url"):
            if not _valid_http_url(text):
                raise ValueError("invalid_url")
            out[key] = text
        else:
            out[key] = text
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "PiNodeGuard/" + VERSION
    sys_version = ""
    protocol_version = "HTTP/1.1"
    lang: str = i18n.DEFAULT_LANG
    _cookies_out: list = []

    # ---------- plumbing ----------
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        import sys
        sys.stderr.write("%s %s %s\n" % (
            time.strftime("%H:%M:%S"), self.command, urlparse(self.path).path))

    def _begin(self, query: Optional[Dict[str, str]] = None) -> str:
        query = query or {}
        self._cookies_out = []
        cookie_lang = self._cookies().get(i18n.COOKIE)
        self.lang = i18n.resolve(query.get("lang"), cookie_lang,
                                 self.headers.get("Accept-Language"))
        wanted = i18n.normalize(query.get("lang"))
        if wanted:
            self._cookies_out.append(self._lang_cookie(wanted))
        self._had_lang_cookie = bool(cookie_lang)
        return self.lang

    def _lang_cookie(self, code: str) -> str:
        return (f"{i18n.COOKIE}={code}; Path=/; Max-Age={i18n.COOKIE_MAX_AGE}; SameSite=Lax")

    def _pin_lang(self) -> None:
        if not getattr(self, "_had_lang_cookie", False) and self.lang:
            if not any(i18n.COOKIE + "=" in c for c in self._cookies_out):
                self._cookies_out.append(self._lang_cookie(self.lang))

    def _t(self, key: str, **variables: Any) -> str:
        return i18n.t(self.lang, key, **variables)

    def _send(self, status: int, ctype: str, body: bytes,
              extra: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'",
        )
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        for cookie in self._cookies_out:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj: Any, status: int = 200, extra: Optional[Dict[str, str]] = None) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        headers = {"Cache-Control": "no-store"}
        headers.update(extra or {})
        self._send(status, "application/json; charset=utf-8", body, headers)

    def _err(self, status: int, code: str) -> None:
        key = "err." + code
        message = self._t(key) if i18n.has(key) else code
        self._json({"ok": False, "error": code, "message": message}, status)

    def _cookies(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for part in (self.headers.get("Cookie") or "").split(";"):
            if "=" in part:
                key, value = part.split("=", 1)
                out[key.strip()] = value.strip()
        return out

    def _body(self, limit: int = MAX_JSON) -> Dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("bad_request")
        if length <= 0:
            return {}
        if length > limit:
            raise ValueError("bad_request")
        raw = self.rfile.read(length)
        if not raw:
            return {}
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("bad_request")
        return data

    def _static(self, rel: str) -> None:
        rel = rel.lstrip("/") or "index.html"
        target = (STATIC_DIR / rel).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self._err(404, "not_found")
            return
        import mimetypes
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json",
                                                  "image/svg+xml"):
            ctype += "; charset=utf-8"
        body = target.read_bytes()
        if rel == "index.html":
            # the first paint is already in the right language
            text = body.decode("utf-8")
            text = text.replace('<html lang="en"', f'<html lang="{self.lang}"', 1)
            body = text.encode("utf-8")
        cache = "no-cache" if rel.endswith((".html", ".js", ".css")) else "public, max-age=3600"
        self._send(200, ctype, body, {"Cache-Control": cache})

    # ---------- GET ----------
    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            self._begin(query)

            if path == "/health":
                self._json(health_payload())
                return
            if path == "/api/i18n":
                payload = i18n.browser_payload()
                payload["lang"] = self.lang
                self._json(payload, extra={"Cache-Control": "public, max-age=3600",
                                           "Content-Language": self.lang})
                return
            if path == "/api/status":
                self._json(status_payload(self.lang))
                return
            if path == "/api/timeline":
                span = query.get("range", "24h")
                if span == "7d":
                    grid = store.timeline(7 * 86400, 168)
                    meta = {"range": "7d", "bucket_seconds": 3600, "window_seconds": 7 * 86400}
                else:
                    grid = store.timeline(86400, 288)
                    meta = {"range": "24h", "bucket_seconds": 300, "window_seconds": 86400}
                self._json({"ok": True, **meta, "buckets": grid})
                return
            if path == "/api/events":
                try:
                    limit = max(1, min(200, int(query.get("limit", "40"))))
                except ValueError:
                    limit = 40
                self._json({"ok": True, "events": store.events(limit=limit)})
                return
            if path in ("/", "/index.html"):
                self._pin_lang()
                self._static("index.html")
                return
            if path.startswith("/static/"):
                self._static(path[len("/static/"):])
                return
            if path == "/favicon.svg":
                self._static("favicon.svg")
                return
            self._err(404, "not_found")
        except Exception:
            traceback.print_exc()
            self._err(500, "server_error")

    # ---------- POST ----------
    def do_POST(self) -> None:  # noqa: N802
        try:
            parsed = urlparse(self.path)
            path = parsed.path
            self._begin({k: v[0] for k, v in parse_qs(parsed.query).items()})

            if path == "/api/check":
                snapshot = MONITOR.run_once()
                self._json({"ok": True, "snapshot": snapshot,
                            "events": store.events(limit=10),
                            "guide": guide.payload(snapshot, self.lang)})
                return

            if path == "/api/settings":
                body = self._body()
                try:
                    values = validate_settings({k: v for k, v in body.items() if k != "clear"})
                except ValueError as exc:
                    code = str(exc) if str(exc) in ("bad_port_range", "bad_number",
                                                    "invalid_url") else "bad_request"
                    self._err(400, code)
                    return
                # secrets: blank means "keep", an explicit clear removes it
                clear = body.get("clear") or []
                if isinstance(clear, str):
                    clear = [clear]
                for key in store.SECRET_KEYS:
                    if key in clear:
                        values[key] = ""
                    elif values.get(key) == "":
                        values.pop(key, None)
                saved = store.set_settings(values)
                # a new interval should take effect now, not after the old wait
                snapshot = MONITOR.snapshot()
                self._json({"ok": True, "settings": store.public_settings(),
                            "saved_keys": sorted(values.keys()),
                            "snapshot": snapshot,
                            "guide": guide.payload(snapshot, self.lang)})
                return

            if path == "/api/alerts/test":
                body = self._body()
                channel = str(body.get("channel") or "all")
                settings = store.get_settings()
                if channel != "all":
                    if channel not in ("telegram", "discord", "custom"):
                        self._err(400, "bad_request")
                        return
                    settings = {
                        "telegram_token": settings.get("telegram_token", "") if channel == "telegram" else "",
                        "telegram_chat": settings.get("telegram_chat", "") if channel == "telegram" else "",
                        "discord_url": settings.get("discord_url", "") if channel == "discord" else "",
                        "custom_url": settings.get("custom_url", "") if channel == "custom" else "",
                        "alert_lang": settings.get("alert_lang", "en"),
                        "node_name": settings.get("node_name", "My Pi Node"),
                    }
                if not alerts.configured_channels(settings):
                    self._err(400, "no_channel")
                    return
                lang = settings.get("alert_lang") or self.lang
                result = alerts.test(settings, lang, settings.get("node_name", "My Pi Node"))
                store.add_event("test", "info", "", {"ok": result["ok"],
                                                     "channels": result["configured"]})
                self._json({"ok": result["ok"], "result": result})
                return

            self._err(404, "not_found")
        except ValueError:
            self._err(400, "bad_request")
        except BrokenPipeError:
            pass
        except Exception:
            traceback.print_exc()
            self._err(500, "server_error")


def main() -> None:
    host = os.environ.get("BIND_HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    settings = store.get_settings()
    print(f"PiNode Guard {VERSION} on http://{host}:{port}", flush=True)
    print(f"node: {settings.get('node_name')} · api: {settings.get('node_api_url')} · "
          f"ports: {settings.get('port_range')}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        MONITOR.stop()
        server.server_close()


if __name__ == "__main__":
    main()
