#!/usr/bin/env python3
"""End-to-end local verification for PiNode Guard.

Starts the app exactly as the SoloHost install would (same environment variable
names, fresh data directory) together with three local fakes — a Pi node Horizon
on 31401, a network reference Horizon and a webhook sink — then walks the whole
watchdog: port detection, port recovery, sync stall and recovery, alerts,
one-click test, five languages, settings and the uptime timeline.

Needs only python3. No Docker, no internet (the reference Horizon is faked).

    python3 scripts/verify_local.py            # app on port 8099
    PORT=8098 python3 scripts/verify_local.py
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
DATA = EVIDENCE / "data"
PORT = os.environ.get("PORT", "8099")
BASE = f"http://127.0.0.1:{PORT}"
NODE_PORT = 31401
PORT_A = 31400
PORTS = "31400-31403"
REF_PORT = 18775
SINK_PORT = 18774
NODE_NAME = "Studio Lim Node"

lines: list[str] = []
failures: list[str] = []


def say(message: str = "") -> None:
    print(message)
    lines.append(message)


def check(name: str, condition, detail: str = "") -> None:
    if condition:
        say(f"  ok    {name}")
    else:
        failures.append(name)
        say(f"  FAIL  {name} {detail}")


class Client:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method: str, path: str, body=None, headers=None):
        data = None
        hdrs = dict(headers or {})
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode()
            hdrs["content-type"] = "application/json"
        elif isinstance(body, bytes):
            data = body
        req = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
        try:
            with self.opener.open(req, timeout=25) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    def json(self, method: str, path: str, body=None, headers=None):
        status, raw, _ = self.call(method, path, body, headers)
        try:
            return status, json.loads(raw.decode("utf-8"))
        except Exception:
            return status, {"raw": raw[:200].decode("utf-8", "ignore")}

    def cookie(self, name: str) -> str:
        for item in self.jar:
            if item.name == name:
                return item.value
        return ""


# ---------- fakes ----------

class FakeHorizon:
    """A minimal Horizon: root document and /ledgers?order=desc&limit=1."""

    def __init__(self, port: int, ledger: int) -> None:
        self.ledger = ledger
        self.port = port
        self.calls = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_GET(self):  # noqa: N802
                outer.calls += 1
                path = self.path.split("?")[0]
                if path.startswith("/ledgers"):
                    body = {"_embedded": {"records": [{
                        "sequence": outer.ledger,
                        "closed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    }]}}
                else:
                    body = {
                        "horizon_version": "22.0.1",
                        "core_version": "stellar-core 19.6.0",
                        "history_latest_ledger": outer.ledger,
                        "network_passphrase": "Pi Network",
                    }
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class Sink:
    """Collects every alert the guard sends to the custom webhook."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.bodies: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_POST(self):  # noqa: N802
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    raw = self.rfile.read(length) if length else b"{}"
                    outer.bodies.append(json.loads(raw.decode("utf-8") or "{}"))
                except Exception:
                    outer.bodies.append({"__unparsed": True})
                payload = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def wait_for(self, predicate, timeout: float = 8.0, since: int = 0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            for body in self.bodies[since:]:
                if predicate(body):
                    return body
            time.sleep(0.1)
        return None


class PortListener:
    """A real TCP listener, so a port is genuinely open or closed."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.sock: socket.socket | None = None
        self.thread: threading.Thread | None = None
        self.running = False

    def open(self):
        if self.running:
            return
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", self.port))
        self.sock.listen(8)
        self.sock.settimeout(0.3)
        self.running = True

        def accept():
            while self.running:
                try:
                    conn, _ = self.sock.accept()
                    conn.close()
                except socket.timeout:
                    continue
                except OSError:
                    return

        self.thread = threading.Thread(target=accept, daemon=True)
        self.thread.start()

    def close(self):
        self.running = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2)
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


def wait_health(client: Client, tries: int = 80) -> bool:
    for _ in range(tries):
        try:
            status, body = client.json("GET", "/health")
            if status == 200 and body.get("status") == "ok":
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


def main() -> int:
    EVIDENCE.mkdir(exist_ok=True)
    shutil.rmtree(DATA, ignore_errors=True)
    DATA.mkdir(parents=True, exist_ok=True)

    node = FakeHorizon(NODE_PORT, 1000).start()
    reference = FakeHorizon(REF_PORT, 1000).start()
    sink = Sink(SINK_PORT).start()
    listener = PortListener(PORT_A)

    env = dict(os.environ)
    env.update({
        "DATA_DIR": str(DATA),
        "PORT": PORT,
        "LEDGER_TIP_TTL": "1",
        "NODE_NAME": NODE_NAME,
        "NODE_API_URL": f"http://127.0.0.1:{NODE_PORT}",
        "PORT_RANGE": PORTS,
        "REQUIRED_PORTS": "31400,31401",
        "CHECK_INTERVAL": "3600",
        "NETWORK": "mainnet",
        "REFERENCE_URL": f"http://127.0.0.1:{REF_PORT}",
        "PUBLIC_IP_OVERRIDE": "127.0.0.1",
        "SYNC_MAX_LAG": "5",
        "CPU_ALERT": "99",
        "MEM_ALERT": "99",
        "DISK_ALERT": "99",
        "TELEGRAM_BOT_TOKEN": "",
        "TELEGRAM_CHAT_ID": "",
        "DISCORD_WEBHOOK_URL": "",
        "CUSTOM_WEBHOOK_URL": f"http://127.0.0.1:{SINK_PORT}/hook",
        "ALERT_REPEAT_MINUTES": "30",
        "ALERT_LANG": "ko",
        "SHOP_URL": "https://github.com/ystg22-max/zerofee-local-shop",
        "TIP_URL": "https://ko-fi.com/studiolimai",
        "BANNER_URL": "https://www.fiverr.com/s/p3lgwDR",
        "PI_OPERATOR": "limtaesun5",
    })
    log = open(EVIDENCE / "server.log", "w")
    proc = subprocess.Popen([sys.executable, "-u", "-m", "app.server"], cwd=str(ROOT),
                            env=env, stdout=log, stderr=subprocess.STDOUT)
    buyer = Client()
    try:
        say("PiNode Guard — end-to-end verification")
        say(f"when:   {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}  (UTC)")
        say(f"python: {sys.version.split()[0]}   app port: {PORT}")
        say(f"fakes:  node Horizon :{NODE_PORT} · reference :{REF_PORT} · webhook sink :{SINK_PORT}")
        say(f"data:   {DATA}")
        if not wait_health(buyer):
            say("server did not become healthy")
            return 1
        say("")

        say("== static routes ==")
        for path in ("/", "/static/style.css", "/static/app.js", "/static/i18n.js",
                     "/favicon.svg"):
            status, raw, _ = buyer.call("GET", path)
            say(f"  {status}  {len(raw):>7} bytes  {path}")
            check(f"GET {path} is 200", status == 200, f"({status})")
        status, _, _ = buyer.call("GET", "/nope")
        check("unknown path is 404", status == 404, f"({status})")
        status, raw, _ = buyer.call("GET", "/")
        home = raw.decode("utf-8", "ignore")
        check("dashboard ships the quick fix guide panel",
              'id="quickGuide"' in home and 'id="guideSteps"' in home
              and 'id="guideCopy"' in home and 'id="guideRecheck"' in home)
        check("the guide panel is hidden until a check finds trouble",
              'class="guide" id="quickGuide" hidden' in home)

        say("")
        say("== health ==")
        status, health = buyer.json("GET", "/health")
        say("  " + json.dumps(health, ensure_ascii=False)[:400])
        check("health ok", health.get("status") == "ok")
        check("version is 1.0.1", health.get("version") == "1.0.1")
        check("monitor thread is running", (health.get("monitor") or {}).get("running") is True)
        check("node name came from the install form", health.get("node_name") == NODE_NAME)
        check("five languages advertised", health.get("i18n") == ["ko", "en", "ja", "zh", "es"])
        features = health.get("features") or []
        check("health lists the features",
              "alerts:telegram,discord,webhook" in features and "uptime:24h,7d" in features
              and "guide:quick-fix" in features,
              str(features))

        say("")
        say("== first check: a required port is closed ==")
        status, status_body = buyer.json("GET", "/api/status")
        snap = status_body.get("snapshot") or {}
        say(f"  state={snap.get('state')} critical={snap.get('critical')} "
            f"open={snap.get('ports', {}).get('open')}/{snap.get('ports', {}).get('total')}")
        check("dashboard state is 'down'", snap.get("state") == "down", str(snap.get("state")))
        check("closed required port is named",
              "port_closed:31400" in (snap.get("critical") or []), str(snap.get("critical")))
        check("every port in the range is listed",
              [item["port"] for item in snap["ports"]["items"]] == [31400, 31401, 31402, 31403])
        check("the open port is detected", snap["ports"]["items"][1]["open"] is True)
        check("required ports come from settings", snap["ports"]["required"] == [31400, 31401])
        check("public IP override is used",
              (snap.get("public_ip") or {}).get("ip") == "127.0.0.1")
        node_info = snap.get("node") or {}
        check("node API answered", node_info.get("reachable") is True, str(node_info)[:160])
        check("Horizon version read", node_info.get("horizon_version") == "22.0.1")
        check("local ledger read", node_info.get("local_ledger") == 1000)
        check("network ledger read", node_info.get("latest_ledger") == 1000)
        check("sync is considered healthy", node_info.get("sync_ok") is True)
        check("uptime sample was stored",
              ((snap.get("uptime") or {}).get("h24") or {}).get("samples", 0) >= 1)
        check("resources were measured",
              isinstance((snap.get("resources") or {}).get("mem", {}).get("pct"), (int, float)))

        say("")
        say("== one-click quick fix guide: closed port, five languages ==")
        status, st_ko = buyer.json("GET", "/api/status?lang=ko")
        gko = st_ko.get("guide") or {}
        say(f"  ko guide: needed={gko.get('needed')} codes={gko.get('codes')} "
            f"title={gko.get('title')}")
        check("guide is shown when a required port is closed",
              gko.get("needed") is True and gko.get("codes") == ["port_closed"]
              and gko.get("closed_ports") == [31400], str(gko)[:200])
        check("guide has three self-check steps", len(gko.get("steps") or []) == 3,
              str(len(gko.get("steps") or [])))
        check("Korean guide is localised", "해결 가이드" in gko.get("title", ""),
              gko.get("title", ""))
        check("step 1 covers Pi Desktop / Docker containers",
              "Pi Desktop" in (gko.get("steps") or [{}])[0].get("title", "")
              and "Docker" in gko["steps"][0]["body"], gko["steps"][0]["title"])
        check("step 2 covers TCP 31400-31409 forwarding + firewall",
              "31400-31409" in gko["steps"][1]["body"]
              and "방화벽" in gko["steps"][1]["body"], gko["steps"][1]["title"])
        check("step 3 covers NODE_API_URL=http://host.docker.internal:31401",
              "NODE_API_URL" in gko["steps"][2]["title"]
              and "http://host.docker.internal:31401" in gko["steps"][2]["body"],
              gko["steps"][2]["title"])
        check("the issue line names the closed port",
              "31400" in (gko.get("issues") or [""])[0], str(gko.get("issues")))
        guides = {}
        for code, marker in (("en", "quick fix guide"), ("ja", "ガイド"),
                             ("zh", "指南"), ("es", "Guía")):
            status, st = buyer.json("GET", f"/api/status?lang={code}")
            g = st.get("guide") or {}
            guides[code] = g
            check(f"{code} guide is localised",
                  g.get("needed") is True
                  and marker.lower() in g.get("title", "").lower(),
                  g.get("title", ""))
        check("every language carries the same three steps",
              all(len(g.get("steps") or []) == 3 for g in guides.values()),
              str({k: len(v.get("steps") or []) for k, v in guides.items()}))

        say("")
        say("== the closed port was alerted to the custom webhook ==")
        alert = sink.wait_for(lambda body: body.get("event") == "state_change"
                              and any(c.get("kind") == "port_closed" for c in body.get("changes", [])))
        check("webhook received the failure alert", alert is not None,
              json.dumps(sink.bodies[-1], ensure_ascii=False)[:240] if sink.bodies else "no POST")
        if alert:
            say("  " + alert.get("text", "").replace("\n", " | ")[:260])
            check("alert names the node", alert.get("node") == NODE_NAME)
            check("alert is in the configured language (ko)",
                  "포트" in alert.get("text", ""), alert.get("text", "")[:120])
            check("alert carries source and version",
                  alert.get("source") == "pinode-guard" and alert.get("version") == "1.0.1")

        say("")
        say("== languages: ko / en / ja / zh / es ==")
        status, table = buyer.json("GET", "/api/i18n")
        check("string table served", status == 200 and bool(table.get("strings")))
        check("five languages offered", table.get("langs") == ["ko", "en", "ja", "zh", "es"])
        counts = {code: len(table["strings"][code]) for code in table["langs"]}
        say(f"  keys per language: {counts}")
        check("every language carries the full table",
              len(set(counts.values())) == 1 and counts["en"] > 90, str(counts))
        probes = {"ko": "포트", "ja": "ポート", "zh": "端口", "es": "puerto"}
        for code, probe in probes.items():
            joined = " ".join(table["strings"][code].values()).lower()
            check(f"{code} is translated (not English)", probe.lower() in joined)
        check("switcher labels are KO / EN / JA / ZH / ES",
              [table["labels"][c] for c in table["langs"]] == ["KO", "EN", "JA", "ZH", "ES"])

        say("")
        say("-- Accept-Language picks the language and is remembered --")
        fresh = Client()
        status, raw, headers = fresh.call("GET", "/", None,
                                         {"Accept-Language": "ko-KR,ko;q=0.9,en;q=0.5"})
        page = raw.decode("utf-8", "ignore")
        check("Accept-Language: ko-KR pins png_lang=ko",
              "png_lang=ko" in headers.get("Set-Cookie", ""), headers.get("Set-Cookie", ""))
        check("page is rendered with <html lang=\"ko\">", '<html lang="ko"' in page)
        check("page ships the 🌐 switcher", 'class="langSwitch"' in page and "🌐" in page)
        check("page carries translatable keys", 'data-i18n="ports.subtitle"' in page)
        status, raw, headers = fresh.call("GET", "/?lang=ja")
        check("?lang=ja overrides and persists", "png_lang=ja" in headers.get("Set-Cookie", ""))
        status, err = fresh.json("GET", "/nope")
        check("the cookie decides the next request (Japanese 404)",
              "見つかりません" in err.get("message", ""), str(err))
        status, err = fresh.json("GET", "/nope?lang=zh")
        check("?lang=zh overrides the cookie", "找不到" in err.get("message", ""), str(err))
        status, err = fresh.json("GET", "/nope?lang=es")
        check("?lang=es overrides again", "No encontrado" in err.get("message", ""), str(err))

        say("")
        say("== a closed port reopens: recovery is detected and alerted ==")
        listener.open()
        time.sleep(0.3)
        status, checked = buyer.json("POST", "/api/check", {})
        snap2 = checked.get("snapshot") or {}
        say(f"  state={snap2.get('state')} critical={snap2.get('critical')}")
        check("check endpoint answers", status == 200 and bool(snap2))
        check("port 31400 is now open",
              snap2["ports"]["items"][0]["open"] is True, str(snap2["ports"]["items"][0]))
        check("node is healthy again", snap2.get("state") == "healthy", str(snap2.get("state")))
        status, st_open = buyer.json("GET", "/api/status")
        check("the quick fix guide hides itself once the port is open again",
              (st_open.get("guide") or {}).get("needed") is False,
              str(st_open.get("guide"))[:160])
        recovery = sink.wait_for(lambda body: any(
            c.get("kind") == "port_opened" for c in body.get("changes", [])))
        check("recovery alert was delivered", recovery is not None)

        say("")
        say("== the node falls behind the network: sync stall ==")
        reference.ledger = 1100
        time.sleep(1.4)  # the reference ledger is cached briefly
        status, stalled = buyer.json("POST", "/api/check", {})
        snap3 = stalled.get("snapshot") or {}
        node3 = snap3.get("node") or {}
        say(f"  lag={node3.get('lag')} sync_ok={node3.get('sync_ok')} state={snap3.get('state')}")
        check("lag is measured", node3.get("lag") == 100, str(node3.get("lag")))
        check("sync is marked stalled", node3.get("sync_ok") is False)
        check("state drops to 'down'", snap3.get("state") == "down")
        check("sync_stalled is a critical reason", "sync_stalled" in (snap3.get("critical") or []))
        stall_alert = sink.wait_for(lambda body: any(
            c.get("kind") == "sync_stalled" for c in body.get("changes", [])))
        check("sync stall alert was delivered", stall_alert is not None)

        say("")
        say("== the node catches up: sync recovery ==")
        reference.ledger = 1000
        time.sleep(1.4)
        status, back = buyer.json("POST", "/api/check", {})
        snap4 = back.get("snapshot") or {}
        check("sync is healthy again", (snap4.get("node") or {}).get("sync_ok") is True)
        check("state returns to healthy", snap4.get("state") == "healthy", str(snap4.get("state")))
        check("sync recovery alert was delivered", sink.wait_for(lambda body: any(
            c.get("kind") == "sync_recovered" for c in body.get("changes", []))) is not None)

        say("")
        say("== the node API stops answering: guide points at NODE_API_URL ==")
        status, _ = buyer.json("POST", "/api/settings", {"node_api_url": "http://127.0.0.1:1/"})
        check("a wrong node API address saves", status == 200, f"({status})")
        status, down_resp = buyer.json("POST", "/api/check", {})
        snap_nd = down_resp.get("snapshot") or {}
        check("an unanswered node API drops the state to down",
              snap_nd.get("state") == "down"
              and "node_down" in (snap_nd.get("critical") or []),
              str(snap_nd.get("critical")))
        gnd = down_resp.get("guide") or {}
        say(f"  guide: needed={gnd.get('needed')} codes={gnd.get('codes')} "
            f"issues={gnd.get('issues')}")
        check("the check response carries the guide",
              gnd.get("needed") is True and "node_down" in (gnd.get("codes") or []),
              str(gnd)[:200])
        check("the guide issue names the endpoint that failed",
              "127.0.0.1:1" in " ".join(gnd.get("issues") or []),
              str(gnd.get("issues")))
        check("step 3 still points at host.docker.internal:31401",
              "http://host.docker.internal:31401" in (gnd.get("steps") or [{}] * 3)[2]["body"])
        check("node-down alert was delivered", sink.wait_for(lambda body: any(
            c.get("kind") == "node_down" for c in body.get("changes", []))) is not None)
        status, _ = buyer.json("POST", "/api/settings",
                               {"node_api_url": f"http://127.0.0.1:{NODE_PORT}"})
        status, up_resp = buyer.json("POST", "/api/check", {})
        snap_up = up_resp.get("snapshot") or {}
        check("the node API answering again returns to healthy",
              snap_up.get("state") == "healthy", str(snap_up.get("state")))
        check("the guide hides again after node recovery",
              (up_resp.get("guide") or {}).get("needed") is False,
              str(up_resp.get("guide"))[:160])
        check("node recovery alert was delivered", sink.wait_for(lambda body: any(
            c.get("kind") == "node_up" for c in body.get("changes", []))) is not None)

        say("")
        say("== the port closes again while the app runs ==")
        listener.close()
        time.sleep(0.6)
        mark = len(sink.bodies)
        status, closed = buyer.json("POST", "/api/check", {})
        snap5 = closed.get("snapshot") or {}
        check("closed port is caught again",
              snap5["ports"]["items"][0]["open"] is False,
              str(snap5["ports"]["items"][0]))
        check("state is down again", snap5.get("state") == "down", str(snap5.get("state")))
        check("second failure alert was delivered", sink.wait_for(lambda body: any(
            c.get("kind") == "port_closed" and c.get("target") == "31400"
            for c in body.get("changes", [])), since=mark) is not None)

        say("")
        say("== one-click alert test ==")
        before = len(sink.bodies)
        status, tested = buyer.json("POST", "/api/alerts/test", {"channel": "custom"})
        say("  " + json.dumps(tested, ensure_ascii=False)[:300])
        check("test endpoint reports success", status == 200 and tested.get("ok") is True,
              json.dumps(tested, ensure_ascii=False)[:200])
        check("test message reached the webhook", len(sink.bodies) > before)
        check("test payload is labelled as a test",
              sink.bodies[-1].get("event") == "test", str(sink.bodies[-1])[:160])

        say("")
        say("== settings ==")
        status, bad = buyer.json("POST", "/api/settings?lang=ko", {"port_range": "nonsense"})
        check("a bad port range is refused (400)", status == 400, f"({status})")
        check("the refusal is localised", "포트" in bad.get("message", ""), str(bad)[:160])
        status, bad_url = buyer.json("POST", "/api/settings", {"shop_url": "javascript:alert(1)"})
        check("a non-http link is refused", status == 400, f"({status})")
        status, saved = buyer.json("POST", "/api/settings",
                                   {"node_name": "Renamed Node", "interval": "30"})
        check("valid settings save", status == 200 and saved["settings"]["node_name"] == "Renamed Node",
              str(saved)[:180])
        status, after = buyer.json("GET", "/api/status")
        check("dashboard shows the saved name",
              (after.get("snapshot") or {}).get("node_name") == "Renamed Node")
        check("check interval updated", (after.get("snapshot") or {}).get("interval") == 30)
        status, note = buyer.json("POST", "/api/settings", {
            "telegram_token": "123456789:AAF-not-a-real-token-xyz", "telegram_chat": "987654"})
        check("telegram settings accepted", status == 200 and note["settings"]["telegram_configured"])
        raw_status = buyer.call("GET", "/api/status")[1].decode("utf-8", "ignore")
        check("the bot token is never sent to the browser",
              "AAF-not-a-real-token" not in raw_status)
        check("only a hint of the token is shown",
              note["settings"]["telegram_token_hint"] == "…-xyz"
              or note["settings"]["telegram_token_hint"].endswith("xyz"),
              note["settings"]["telegram_token_hint"])
        status, cleared = buyer.json("POST", "/api/settings", {"clear": ["telegram_token"]})
        check("a saved secret can be cleared", cleared["settings"]["telegram_configured"] is False)
        status, empty_test = buyer.json("POST", "/api/alerts/test", {"channel": "telegram"})
        check("testing an unset channel is a clean error", status == 400, f"({status})")

        say("")
        say("== uptime timeline ==")
        buyer.json("POST", "/api/check", {})
        status, day = buyer.json("GET", "/api/timeline?range=24h")
        check("24 h timeline has 288 five-minute buckets",
              status == 200 and len(day.get("buckets", [])) == 288, str(len(day.get("buckets", []))))
        check("buckets carry the sample count",
              any(b.get("samples", 0) > 0 for b in day.get("buckets", [])))
        status, week = buyer.json("GET", "/api/timeline?range=7d")
        check("7 d timeline has 168 hourly buckets", len(week.get("buckets", [])) == 168)
        check("bucket width is an hour", week.get("bucket_seconds") == 3600)
        status, st = buyer.json("GET", "/api/status")
        up = (st.get("snapshot") or {}).get("uptime") or {}
        say(f"  uptime: 24h={up.get('h24')}")
        check("24 h uptime has a percentage", up.get("h24", {}).get("pct") is not None)
        check("samples only counted inside the window",
              up.get("h24", {}).get("samples", 0) >= 5, str(up.get("h24")))

        say("")
        say("== event log ==")
        status, events = buyer.json("GET", "/api/events?limit=50")
        kinds = [event["kind"] for event in events.get("events", [])]
        say("  " + ", ".join(kinds[:14]))
        for kind in ("started", "port_closed", "port_opened", "sync_stalled",
                     "sync_recovered", "test"):
            check(f"log contains {kind}", kind in kinds, str(kinds[:14]))

        say("")
        say("== health after everything ==")
        status, health2 = buyer.json("GET", "/health")
        check("health still ok", health2.get("status") == "ok")
        check("monitor ran several checks", (health2.get("monitor") or {}).get("checks", 0) >= 5,
              str(health2.get("monitor")))
        check("no monitor errors", (health2.get("monitor") or {}).get("errors", 0) == 0,
              str(health2.get("monitor")))

        say("")
        say("== server log (method + path only) ==")
        tail = (EVIDENCE / "server.log").read_text(encoding="utf-8", errors="ignore").splitlines()[-6:]
        for line in tail:
            say("  " + line)

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        listener.close()
        node.stop()
        reference.stop()
        sink.stop()

    say("")
    if failures:
        say(f"RESULT: {len(failures)} check(s) failed -> {failures}")
        result = 1
    else:
        say("RESULT: all checks passed — ports, sync, resources, alerts, five languages, "
            "uptime and settings all answer over HTTP.")
        result = 0
    (EVIDENCE / "verification.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nwrote {EVIDENCE / 'verification.log'}")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
