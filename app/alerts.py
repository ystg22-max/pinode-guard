"""PiNode Guard — outbound alerts: Telegram bot, Discord webhook, custom webhook.

Every send is a plain HTTPS POST with a short timeout. A failing channel never
stops the others, and the result of each is reported back to the dashboard so
the one-click test says exactly which channel answered with what.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from . import __version__, i18n

TIMEOUT = 8.0
DASHBOARD_URL = "http://127.0.0.1:18773"
SEVERITY_EMOJI = {"critical": "🔴", "warning": "🟠", "info": "🟢", "recovery": "🟢"}


def set_dashboard_url(url: str) -> None:
    global DASHBOARD_URL
    if url:
        DASHBOARD_URL = url.rstrip("/")


def _post(url: str, payload: Dict[str, Any], timeout: float = TIMEOUT) -> Dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json",
        "User-Agent": f"PiNodeGuard/{__version__} (+solohost)",
    })
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(4096).decode("utf-8", "ignore")
            ok = 200 <= resp.status < 300
            detail = body[:200]
            if ok and body:
                try:
                    parsed = json.loads(body)
                    if isinstance(parsed, dict) and parsed.get("ok") is False:
                        ok = False
                        detail = str(parsed.get("description") or parsed)[:200]
                except ValueError:
                    pass
            return {"ok": ok, "status": resp.status, "ms": int((time.time() - started) * 1000),
                    "detail": detail}
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read(400).decode("utf-8", "ignore")
        except Exception:
            pass
        return {"ok": False, "status": exc.code, "ms": int((time.time() - started) * 1000),
                "error": f"http_{exc.code}", "detail": body[:200]}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "status": 0, "ms": int((time.time() - started) * 1000),
                "error": str(getattr(exc, "reason", exc))[:160]}


def configured_channels(settings: Dict[str, str]) -> List[str]:
    out = []
    if settings.get("telegram_token") and settings.get("telegram_chat"):
        out.append("telegram")
    if settings.get("discord_url"):
        out.append("discord")
    if settings.get("custom_url"):
        out.append("custom")
    return out


def _escape_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def send(settings: Dict[str, str], text: str, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Send one message to every configured channel; return one result per channel."""
    results: List[Dict[str, Any]] = []
    token = settings.get("telegram_token", "")
    chat = settings.get("telegram_chat", "")
    if token and chat:
        body = {"chat_id": chat, "text": _escape_html(text)[:4000],
                "disable_web_page_preview": True, "parse_mode": "HTML"}
        outcome = _post(f"https://api.telegram.org/bot{token}/sendMessage", body)
        results.append({"channel": "telegram", **outcome})
    if settings.get("discord_url"):
        outcome = _post(settings["discord_url"], {"content": text[:1900],
                                                 "username": "PiNode Guard"})
        results.append({"channel": "discord", **outcome})
    if settings.get("custom_url"):
        body = {
            "source": "pinode-guard",
            "version": __version__,
            "ts": int(time.time()),
            "dashboard": DASHBOARD_URL,
            "text": text,
            **payload,
        }
        outcome = _post(settings["custom_url"], body)
        results.append({"channel": "custom", **outcome})
    return results


def compose(lang: str, node_name: str, changes: List[Dict[str, Any]],
            severity: str, extra_lines: Optional[List[str]] = None) -> str:
    """A compact plain-text message: one line per change, then where to look."""
    emoji = SEVERITY_EMOJI.get(severity, "🔴")
    head = {
        "ko": "PiNode Guard 알림",
        "en": "PiNode Guard alert",
        "ja": "PiNode Guard 通知",
        "zh": "PiNode Guard 通知",
        "es": "Aviso de PiNode Guard",
    }.get(lang, "PiNode Guard alert")
    lines = [f"{emoji} {head} — {node_name}"]
    for change in changes:
        lines.append("• " + describe(lang, change))
    for line in extra_lines or []:
        lines.append(line)
    lines.append(time.strftime("%Y-%m-%d %H:%M:%S"))
    lines.append(DASHBOARD_URL)
    return "\n".join(lines)


def describe(lang: str, event: Dict[str, Any]) -> str:
    """Localised one-line description of a state change."""
    kind = event.get("kind", "")
    detail = event.get("detail") or {}
    target = event.get("target") or ""
    if kind in ("port_closed", "port_opened", "port_local"):
        key = {"port_closed": "ev.portClosed", "port_opened": "ev.portOpened",
               "port_local": "ev.portLocal"}[kind]
        return i18n.t(lang, key, port=target or "?")
    if kind in ("node_down", "node_up", "sync_stalled", "sync_recovered"):
        key = {"node_down": "ev.nodeDown", "node_up": "ev.nodeUp",
               "sync_stalled": "ev.syncStalled", "sync_recovered": "ev.syncRecovered"}[kind]
        return i18n.t(lang, key, lag=detail.get("lag", "?"))
    if kind in ("cpu_high", "mem_high", "disk_high"):
        key = {"cpu_high": "ev.cpuHigh", "mem_high": "ev.memHigh",
               "disk_high": "ev.diskHigh"}[kind]
        return i18n.t(lang, key, pct=detail.get("pct", "?"))
    if kind == "resource_ok":
        return i18n.t(lang, "ev.resourceOk")
    if kind == "started":
        return i18n.t(lang, "ev.started")
    if kind == "test":
        return i18n.t(lang, "ev.test")
    return kind


def test_message(lang: str, node_name: str) -> str:
    lines = {
        "ko": ["✅ PiNode Guard 테스트 알림입니다.", "알림이 이 채널로 정상 도착했습니다.", "결과: OK"],
        "en": ["✅ This is a PiNode Guard test alert.", "Alerts reach this channel correctly.", "Result: OK"],
        "ja": ["✅ PiNode Guard のテスト通知です。", "このチャンネルに正常に届いています。", "結果: OK"],
        "zh": ["✅ 这是 PiNode Guard 测试通知。", "通知已正常送达此渠道。", "结果: OK"],
        "es": ["✅ Este es un aviso de prueba de PiNode Guard.", "Los avisos llegan correctamente a este canal.", "Resultado: OK"],
    }.get(lang, ["✅ PiNode Guard test alert.", "Result: OK"])
    return "\n".join(lines) + f"\n{node_name}\n" + time.strftime("%Y-%m-%d %H:%M:%S") + f"\n{DASHBOARD_URL}"


def test(settings: Dict[str, str], lang: str, node_name: str) -> Dict[str, Any]:
    text = test_message(lang, node_name)
    payload = {"event": "test", "severity": "info", "node": node_name, "text": text}
    results = send(settings, text, payload)
    return {
        "ok": bool(results) and all(r.get("ok") for r in results),
        "configured": configured_channels(settings),
        "results": results,
        "text": text,
    }
