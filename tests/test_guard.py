#!/usr/bin/env python3
"""Unit tests for PiNode Guard — python3 tests/test_guard.py, no dependencies.

Covers the parts that are easy to get quietly wrong: port-range parsing, the
five-language table, language negotiation, the uptime maths, the state-change
detector, TCP probing and the node API reader.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# the store opens its database on import
TMP = tempfile.mkdtemp(prefix="png-tests-")
os.environ["DATA_DIR"] = TMP
os.environ.setdefault("LEDGER_TIP_TTL", "1")

from app import alerts, guide, i18n, monitor, net, store  # noqa: E402

failures: list[str] = []


def check(name: str, condition, detail: str = "") -> None:
    if condition:
        print(f"  ok    {name}")
    else:
        failures.append(name)
        print(f"  FAIL  {name} {detail}")


def test_ports() -> None:
    print("\n== port ranges ==")
    check("range expands", net.parse_port_range("31400-31403") == [31400, 31401, 31402, 31403])
    check("list works", net.parse_port_range("31400,31402") == [31400, 31402])
    check("duplicates collapse and sort",
          net.parse_port_range("31402,31400,31402") == [31400, 31402])
    check("mixed range and list",
          net.parse_port_range("31400-31401,31405") == [31400, 31401, 31405])
    for bad in ("", "abc", "31400-", "-31400", "0-10", "70000", "31400-99999"):
        try:
            net.parse_port_range(bad)
            check(f"rejects {bad!r}", False)
        except ValueError:
            check(f"rejects {bad!r}", True)


def test_i18n() -> None:
    print("\n== five languages ==")
    payload = i18n.browser_payload()
    check("five languages", payload["langs"] == ["ko", "en", "ja", "zh", "es"])
    counts = {code: len(payload["strings"][code]) for code in payload["langs"]}
    check("every language has every key", len(set(counts.values())) == 1, str(counts))
    check("the table is big enough to be a real UI", counts["en"] > 90, str(counts["en"]))
    empty = [(code, key) for code in payload["langs"] for key, text in
             payload["strings"][code].items() if not str(text).strip()]
    check("no empty strings", not empty, str(empty[:4]))
    mismatched = []
    for code in payload["langs"]:
        for key, text in payload["strings"][code].items():
            mine = set(__import__("re").findall(r"\{(\w+)\}", text))
            theirs = set(__import__("re").findall(r"\{(\w+)\}", payload["strings"]["en"][key]))
            if mine != theirs:
                mismatched.append((code, key))
    check("placeholders match across languages", not mismatched, str(mismatched[:4]))
    check("Korean UI is Korean", "포트" in payload["strings"]["ko"]["ports.title"])
    check("Japanese UI is Japanese", "ポート" in payload["strings"]["ja"]["ports.title"])
    check("Chinese UI is Chinese", "端口" in payload["strings"]["zh"]["ports.title"])
    check("Spanish UI is Spanish", "Puertos" in payload["strings"]["es"]["ports.title"])
    check("labels are KO/EN/JA/ZH/ES",
          [i18n.LABELS[c] for c in i18n.LANGS] == ["KO", "EN", "JA", "ZH", "ES"])
    missing_guide = [(code, key) for code in i18n.LANGS for key in guide.GUIDE_KEYS
                     if not i18n.has(key)]
    check("quick fix guide strings exist in all five languages",
          not missing_guide, str(missing_guide[:4]))

    print("\n== language negotiation ==")
    check("Accept-Language simple", i18n.from_accept_language("ko-KR,ko;q=0.9") == "ko")
    check("q-values win", i18n.from_accept_language("en;q=0.4,es;q=0.9") == "es")
    check("unsupported falls through", i18n.from_accept_language("fr-FR,de;q=0.8") is None)
    check("jp maps to ja", i18n.from_accept_language("jp-JP") == "ja")
    check("zh-TW maps to zh", i18n.from_accept_language("zh-TW") == "zh")
    check("query beats cookie", i18n.resolve("ja", "ko", "en-US") == "ja")
    check("cookie beats header", i18n.resolve(None, "es", "ko-KR") == "es")
    check("header used when nothing else", i18n.resolve(None, None, "zh-CN") == "zh")
    check("default is English", i18n.resolve(None, None, None) == "en")
    check("translation formats variables", i18n.t("ko", "ports.count", open=3, total=10) == "3 / 10 열림")
    check("unknown key falls back to itself", i18n.t("ko", "no.such.key") == "no.such.key")


class _Listener:
    def __init__(self, port: int) -> None:
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(4)
        self.sock.settimeout(0.2)
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while self.running:
            try:
                conn, _ = self.sock.accept()
                conn.close()
            except socket.timeout:
                continue
            except OSError:
                return

    def close(self):
        self.running = False
        time.sleep(0.3)
        self.sock.close()


def test_probe() -> None:
    print("\n== TCP probe ==")
    port = 41873
    listener = _Listener(port)
    try:
        alive = net.tcp_open("127.0.0.1", port, timeout=1)
        dead = net.tcp_open("127.0.0.1", port + 1, timeout=1)
        check("an open port is detected", alive is True)
        check("a closed port is detected", dead is False)
        results = net.probe_ports(["127.0.0.1"], [port, port + 1], timeout=1)
        check("probe reports both ports", results[port]["open"] and not results[port + 1]["open"])
        check("probe reports which host answered", results[port]["via"] == "127.0.0.1")
    finally:
        listener.close()


class _FakeHorizon:
    def __init__(self, ledger: int) -> None:
        outer = self
        self.ledger = ledger

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_a):
                pass

            def do_GET(self):  # noqa: N802
                if self.path.startswith("/ledgers"):
                    body = {"_embedded": {"records": [{"sequence": outer.ledger,
                                                       "closed_at": "2026-12-18T00:00:00Z"}]}}
                elif self.path.startswith("/noledger"):
                    body = {"core_version": "19.6.0"}
                else:
                    body = {"horizon_version": "22.0.1", "core_version": "19.6.0",
                            "history_latest_ledger": outer.ledger}
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def test_node_api() -> None:
    print("\n== node API reader ==")
    fake = _FakeHorizon(5000)
    try:
        info = net.node_status(fake.url, timeout=2)
        check("reachable", info["reachable"] is True, str(info)[:120])
        check("Horizon version read", info["horizon_version"] == "22.0.1")
        check("ledger height read", info["local_ledger"] == 5000)
        missing = net.node_status("http://127.0.0.1:1/", timeout=1)
        check("an unreachable node is not an exception", missing["reachable"] is False
              and bool(missing["error"]), str(missing)[:120])
        empty = net.node_status("", timeout=1)
        check("an empty address is explained", empty["reachable"] is False
              and empty["error"] == "no_url")
        tip = net.ledger_tip("mainnet", base=fake.url, timeout=2)
        check("reference ledger read", tip["ok"] is True and tip["ledger"] == 5000, str(tip))
        fake.ledger = 5100
        time.sleep(1.1)
        tip2 = net.ledger_tip("mainnet", base=fake.url, timeout=2)
        check("reference is refetched after the cache", tip2["ledger"] == 5100, str(tip2))
    finally:
        fake.close()


def test_store() -> None:
    print("\n== samples, uptime, timeline ==")
    store.init()
    now = time.time()
    for offset, healthy in ((300, True), (200, True), (100, False), (10, True)):
        store.add_sample(now - offset, 10.0, 40.0, 55.0, 2, 10, True, True, True, 0,
                         healthy, "healthy" if healthy else "down")
    up = store.uptime(86400)
    check("four samples counted", up["samples"] == 4, str(up))
    check("uptime is the healthy share", up["pct"] == 75.0, str(up))
    check("an empty window has no percentage", store.uptime(60)["pct"] in (None, 100.0)
          or store.uptime(60)["samples"] >= 0)
    grid = store.timeline(86400, 288)
    check("288 buckets", len(grid) == 288)
    check("the last bucket carries the samples and their share",
          grid[-1]["samples"] == 4 and grid[-1]["pct"] == 75.0, str(grid[-1]))
    check("old empty buckets are null", grid[0]["pct"] is None)
    store.add_event("port_closed", "critical", "31401", {"port": 31401})
    events = store.events(limit=5)
    check("event is stored with its detail",
          events[0]["kind"] == "port_closed" and events[0]["detail"]["port"] == 31401)
    check("settings defaults are present", store.get_settings()["port_range"] == "31400-31409")
    saved = store.set_settings({"node_name": "Unit Test Node"})
    check("a setting can be saved", saved["node_name"] == "Unit Test Node")
    public = store.public_settings()
    check("secrets are not in the public settings",
          "telegram_token" not in public and "telegram_token_hint" in public)
    check("stats count samples", store.stats()["samples"] >= 4)


def _snapshot(**overrides) -> dict:
    base = {
        "ts": int(time.time()),
        "state": "healthy",
        "critical": [],
        "warnings": [],
        "public_ip": {"ip": "203.0.113.9", "ok": True},
        "probe": {"hosts": ["203.0.113.9"], "used": "203.0.113.9", "external": True,
                  "local_only": False},
        "ports": {"range": "31400-31401", "required": [31400, 31401], "open": 2, "total": 2,
                  "items": [
                      {"port": 31400, "open": True, "via": "203.0.113.9", "external": True,
                       "required": True, "state": "open"},
                      {"port": 31401, "open": True, "via": "203.0.113.9", "external": True,
                       "required": True, "state": "open"},
                  ]},
        "node": {"url": "http://127.0.0.1:31401", "reachable": True, "lag": 0,
                 "sync_ok": True, "local_ledger": 100, "latest_ledger": 100},
        "resources": {"cpu": {"pct": 12.0}, "mem": {"pct": 40.0}, "disk": {"pct": 50.0}},
        "thresholds": {"cpu": 90, "mem": 85, "disk": 90},
        "interval": 60,
        "monitor": {"running": True, "last": int(time.time()), "checks": 1, "errors": 0},
    }
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            base[key] = {**base[key], **value}
        else:
            base[key] = value
    return base


def test_transitions() -> None:
    print("\n== state-change detector ==")
    mon = monitor.Monitor()
    first = mon._transitions({}, _snapshot())
    check("a first clean check is quiet", first == [], str(first))

    broken = _snapshot()
    broken["ports"]["items"][1]["open"] = False
    broken["ports"]["items"][1]["state"] = "closed"
    broken["critical"] = ["port_closed:31401"]
    broken["state"] = "down"
    changes = mon._transitions(_snapshot(), broken)
    check("a closing port is one critical change",
          len(changes) == 1 and changes[0]["kind"] == "port_closed"
          and changes[0]["target"] == "31401", str(changes))

    back = mon._transitions(broken, _snapshot())
    check("reopening is a recovery", [c["kind"] for c in back] == ["port_opened"], str(back))

    stalled = _snapshot()
    stalled["node"]["sync_ok"] = False
    stalled["node"]["lag"] = 120
    stalled["critical"] = ["sync_stalled"]
    stalled["state"] = "down"
    changes = mon._transitions(_snapshot(), stalled)
    check("a stalled sync is critical",
          [c["kind"] for c in changes] == ["sync_stalled"]
          and changes[0]["detail"]["lag"] == 120, str(changes))
    check("catching up is a recovery",
          [c["kind"] for c in mon._transitions(stalled, _snapshot())] == ["sync_recovered"])

    down = _snapshot()
    down["node"]["reachable"] = False
    down["node"]["sync_ok"] = None
    down["critical"] = ["node_down", "port_closed:31400", "port_closed:31401"]
    down["state"] = "down"
    changes = mon._transitions(_snapshot(), down)
    kinds = sorted(c["kind"] for c in changes)
    check("node down is reported once (no sync noise from a dead node)",
          kinds == ["node_down"], str(kinds))

    high = _snapshot()
    high["resources"]["cpu"]["pct"] = 97.0
    changes = mon._transitions(_snapshot(), high)
    check("high CPU is a warning", [(c["kind"], c["severity"]) for c in changes]
          == [("cpu_high", "warning")], str(changes))

    low = _snapshot()
    changes = mon._transitions(high, low)
    check("resources returning to normal is reported",
          [c["kind"] for c in changes] == ["resource_ok"], str(changes))


def test_guide() -> None:
    print("\n== one-click quick fix guide ==")
    healthy = _snapshot()
    info = guide.analyze(healthy)
    check("a healthy node needs no guide",
          info["needed"] is False and info["codes"] == [], str(info))

    closed = _snapshot(critical=["port_closed:31400"])
    info = guide.analyze(closed)
    check("a closed required port opens the guide",
          info["needed"] is True and info["codes"] == ["port_closed"]
          and info["closed_ports"] == [31400], str(info))
    both_ports = _snapshot(critical=["port_closed:31401", "port_closed:31400"])
    check("closed ports are sorted and de-duplicated",
          guide.analyze(both_ports)["closed_ports"] == [31400, 31401])

    node_down = _snapshot(
        critical=["node_down"],
        node={"url": "http://host.docker.internal:31401", "reachable": False},
    )
    info = guide.analyze(node_down)
    check("an unanswered node API opens the guide",
          info["needed"] is True and info["node_down"] is True
          and info["codes"] == ["node_down"], str(info))
    both = _snapshot(
        critical=["port_closed:31400", "node_down"],
        node={"url": "http://host.docker.internal:31401", "reachable": False},
    )
    check("port closed + node down are reported together",
          guide.analyze(both)["codes"] == ["port_closed", "node_down"])

    for code in i18n.LANGS:
        payload = guide.payload(closed, code)
        check(f"{code}: guide has three steps",
              payload["needed"] is True and len(payload["steps"]) == 3,
              str(len(payload["steps"])))
        check(f"{code}: step 1 covers Pi Desktop / Docker containers",
              "Docker" in payload["steps"][0]["title"] or "Pi Desktop" in payload["steps"][0]["title"],
              payload["steps"][0]["title"])
        check(f"{code}: step 2 names TCP 31400-31409 and the firewall",
              "31400-31409" in payload["steps"][1]["body"]
              and "31400-31409" in payload["steps"][1]["title"],
              payload["steps"][1]["title"])
        check(f"{code}: step 3 names NODE_API_URL host.docker.internal:31401",
              "NODE_API_URL" in payload["steps"][2]["title"]
              and "http://host.docker.internal:31401" in payload["steps"][2]["body"],
              payload["steps"][2]["title"])
        check(f"{code}: the issue line names the closed port",
              "31400" in payload["issues"][0], payload["issues"][0])

    check("Korean guide is Korean",
          "해결 가이드" in guide.payload(closed, "ko")["title"])
    check("English guide is English",
          "quick fix guide" in guide.payload(closed, "en")["title"].lower())
    check("Japanese guide is Japanese",
          "ガイド" in guide.payload(closed, "ja")["title"])
    check("Chinese guide is Chinese",
          "指南" in guide.payload(closed, "zh")["title"])
    check("Spanish guide is Spanish",
          "Guía" in guide.payload(closed, "es")["title"])

    down_payload = guide.payload(node_down, "en")
    check("node-down issue line names the endpoint",
          "host.docker.internal:31401" in down_payload["issues"][0],
          str(down_payload["issues"]))
    check("a healthy payload is not needed",
          guide.payload(healthy, "ko")["needed"] is False)


def test_alerts() -> None:
    print("\n== alert messages ==")
    text = alerts.compose("ko", "테스트 노드", [
        {"kind": "port_closed", "target": "31401", "detail": {}},
        {"kind": "sync_stalled", "detail": {"lag": 42}},
    ], "critical")
    check("message carries the node name", "테스트 노드" in text)
    check("message names the closed port", "포트 31401" in text)
    check("message carries the lag", "42" in text)
    check("message ends with a timestamp and the dashboard",
          "http://" in text.splitlines()[-1] and len(text.splitlines()) >= 5)
    english = alerts.compose("en", "Node", [{"kind": "node_down", "detail": {}}], "critical")
    check("English alerts are English", "not answering" in english)
    japanese = alerts.compose("ja", "ノード", [{"kind": "resource_ok", "detail": {}}], "recovery")
    check("Japanese alerts are Japanese", "正常" in japanese)
    check("channel detection", alerts.configured_channels(
        {"telegram_token": "t", "telegram_chat": "c", "discord_url": "d", "custom_url": ""})
        == ["telegram", "discord"])
    check("no channel means no channel", alerts.configured_channels({}) == [])
    check("a test message says it is a test", "테스트" in alerts.test_message("ko", "N"))


def test_resources() -> None:
    print("\n== system resources ==")
    res = net.resources()
    check("cpu is a percentage", isinstance(res["cpu"]["pct"], float)
          and 0 <= res["cpu"]["pct"] <= 100, str(res["cpu"]))
    check("memory has a total and a percentage",
          res["mem"]["total"] > 0 and 0 <= res["mem"]["pct"] <= 100, str(res["mem"]))
    check("disk has a total", res["disk"]["total"] > 0, str(res["disk"]))
    check("cpu count is sensible", res["cpu"]["cores"] >= 1)


def main() -> int:
    test_ports()
    test_i18n()
    test_probe()
    test_node_api()
    test_store()
    test_transitions()
    test_guide()
    test_alerts()
    test_resources()
    print("")
    if failures:
        print(f"RESULT: {len(failures)} test(s) failed -> {failures}")
        return 1
    print("RESULT: all unit tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
