"""PiNode Guard — the monitoring loop.

One thread, one check every ``interval`` seconds:

1. who this machine is from outside (public IP, or the override from settings)
2. TCP connect to every port in the watched range, from outside first and then
   from inside, so "closed" and "the router has no NAT loopback" stay distinct
3. the local node API (Horizon on 31401 by default) and how far its ledger is
   behind the network's newest ledger
4. CPU, memory and disk of the machine
5. one sample row, an event for every state change, and an alert when something
   breaks or recovers

The alert repeats only while a fault persists and only every ``repeat_minutes``.
"""

from __future__ import annotations

import threading
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple

from . import alerts, net, store

CRITICAL_ALERT_KINDS = {
    "port_closed": "critical", "node_down": "critical", "sync_stalled": "critical",
    "port_opened": "recovery", "node_up": "recovery", "sync_recovered": "recovery",
    "cpu_high": "warning", "mem_high": "warning", "disk_high": "warning",
}
ALERT_KINDS = set(CRITICAL_ALERT_KINDS)
RESOURCE_KEYS = (("cpu", "cpu_alert", "cpu_high"), ("mem", "mem_alert", "mem_high"),
                 ("disk", "disk_alert", "disk_high"))


def _int(value: Any, fallback: int) -> int:
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return fallback


def _float(value: Any, fallback: float) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return fallback


class Monitor:
    def __init__(self) -> None:
        self.thread: Optional[threading.Thread] = None
        self.stop_event = threading.Event()
        self.run_lock = threading.Lock()
        self.started_at = 0.0
        self.checks = 0
        self.errors = 0
        self.last: Dict[str, Any] = {}
        self.last_error = ""

    # ---------- lifecycle ----------
    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.started_at = time.time()
        store.add_event("started", "info")
        self.thread = threading.Thread(target=self._loop, name="pinode-guard-monitor",
                                       daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()

    def _loop(self) -> None:
        # first check straight away, then every interval
        while not self.stop_event.is_set():
            interval = max(10, _int(store.get_settings().get("interval"), 60))
            try:
                self.run_once()
            except Exception:  # never let one bad check kill the watchdog
                self.errors += 1
                self.last_error = traceback.format_exc(limit=2)[-400:]
                traceback.print_exc()
            if self.checks and self.checks % 500 == 0:
                try:
                    store.prune()
                except Exception:
                    traceback.print_exc()
            self.stop_event.wait(interval)

    # ---------- one check ----------
    def run_once(self) -> Dict[str, Any]:
        if not self.run_lock.acquire(blocking=False):
            # a manual check is already running; hand back the current picture
            return self.last or self.snapshot()
        try:
            return self._check()
        finally:
            self.run_lock.release()

    def _check(self) -> Dict[str, Any]:
        settings = store.get_settings()
        now = int(time.time())
        interval = max(10, _int(settings.get("interval"), 60))
        try:
            ports = net.parse_port_range(settings.get("port_range", "31400-31409"))
        except ValueError:
            ports = net.parse_port_range("31400-31409")
        try:
            required = set(net.parse_port_range(settings.get("required_ports", "31400,31401")))
        except ValueError:
            required = {31400, 31401}
        required = {p for p in required if p in ports} or set(ports[:2])
        max_lag = max(0, _int(settings.get("sync_max_lag"), 5))

        # 1. address
        override = (settings.get("ip_override") or "").strip()
        if override:
            public = {"ip": override, "source": "override", "ok": net._valid_ip(override),
                      "cached": False}
        else:
            public = net.public_ip()
        local_host = (settings.get("local_probe_host") or "").strip()
        primary = public.get("ip") if public.get("ok") else ""
        hosts: List[str] = []
        if public.get("ok") and public.get("ip"):
            hosts.append(public["ip"])
        for candidate in (local_host, "127.0.0.1"):
            if candidate and candidate not in hosts:
                hosts.append(candidate)

        # 2. ports
        probed = net.probe_ports(hosts, ports)
        items: List[Dict[str, Any]] = []
        closed_required: List[int] = []
        local_only: List[int] = []
        used_host = ""
        for port in ports:
            row = probed.get(port) or {"open": False, "via": None}
            is_required = port in required
            # "external" means the address the outside world would use answered:
            # the public IP, or the override the user pinned on purpose.
            external = bool(row["open"]) and bool(primary) and row["via"] == primary
            if row["open"] and not used_host:
                used_host = row["via"] or ""
            if row["open"] and not external:
                local_only.append(port)
            if is_required and not row["open"]:
                closed_required.append(port)
            items.append({
                "port": port, "open": bool(row["open"]), "via": row["via"] or "",
                "external": external, "required": is_required,
                "state": ("open" if external else "local") if row["open"] else "closed",
            })
        external_ok = all(i["external"] for i in items if i["required"])
        local_ok = all(i["open"] for i in items if i["required"])

        # 3. node API and sync
        node = net.node_status(settings.get("node_api_url", ""))
        tip = net.ledger_tip(settings.get("network", "mainnet"),
                             settings.get("reference_url", ""))
        lag: Optional[int] = None
        if node.get("local_ledger") and tip.get("ledger"):
            lag = int(tip["ledger"]) - int(node["local_ledger"])
        sync_ok: Optional[bool] = None
        if node.get("reachable"):
            if lag is None:
                sync_ok = None
            else:
                sync_ok = lag <= max_lag
        node.update({
            "latest_ledger": tip.get("ledger"), "lag": lag, "sync_ok": sync_ok,
            "max_lag": max_lag, "network": tip.get("network"),
            "tip_error": tip.get("error") or "",
        })

        # 4. resources
        res = net.resources()
        thresholds = {key: _float(settings.get(alert_key), 90.0)
                      for key, alert_key, _ in RESOURCE_KEYS}

        # 5. verdict
        critical: List[str] = []
        warnings: List[str] = []
        for port in closed_required:
            critical.append(f"port_closed:{port}")
        if not node.get("reachable"):
            critical.append("node_down")
        elif sync_ok is False:
            critical.append("sync_stalled")
        elif sync_ok is None:
            warnings.append("sync_unknown")
        if local_only and not external_ok:
            warnings.append("probe_local")
        for key, _, kind in RESOURCE_KEYS:
            if res[key]["pct"] >= thresholds[key]:
                warnings.append(kind)
        healthy = not critical
        state = "down" if critical else ("warning" if warnings else "healthy")

        snapshot: Dict[str, Any] = {
            "ts": now,
            "state": state,
            "healthy": healthy,
            "critical": critical,
            "warnings": warnings,
            "public_ip": public,
            "probe": {
                "hosts": hosts,
                "used": used_host,
                "external": external_ok,
                "local_only": bool(local_only and not external_ok),
                "local_host": local_host,
                "note": "local_only" if (local_only and not external_ok) else "",
            },
            "ports": {
                "range": settings.get("port_range", "31400-31409"),
                "required": sorted(required),
                "open": sum(1 for i in items if i["open"]),
                "total": len(items),
                "items": items,
            },
            "node": node,
            "resources": res,
            "thresholds": thresholds,
            "interval": interval,
            "monitor": {
                "running": bool(self.thread and self.thread.is_alive()),
                "last": now, "checks": self.checks + 1, "errors": self.errors,
                "started_at": int(self.started_at),
            },
        }

        # 6. events for everything that changed
        previous = store.get_state("last")
        changes = self._transitions(previous, snapshot)
        for change in changes:
            store.add_event(change["kind"], change["severity"], change.get("target", ""),
                            change.get("detail"), ts=now)

        # 7. store + alert
        store.add_sample(
            time.time(), res["cpu"]["pct"], res["mem"]["pct"], res["disk"]["pct"],
            snapshot["ports"]["open"], snapshot["ports"]["total"],
            local_ok, bool(node.get("reachable")), bool(sync_ok), lag, healthy, state,
        )
        self.checks += 1
        self.last = snapshot
        self._notify(settings, snapshot, changes)
        store.set_state(snapshot)
        return snapshot

    # ---------- transitions ----------
    def _transitions(self, previous: Dict[str, Any], now: Dict[str, Any]) -> List[Dict[str, Any]]:
        changes: List[Dict[str, Any]] = []
        prev_ports = (previous.get("ports") or {}).get("items") or []
        prev_port_state = {int(i["port"]): i for i in prev_ports if "port" in i}
        first_run = not prev_ports

        for item in now["ports"]["items"]:
            if not item["required"]:
                continue
            port = int(item["port"])
            before = prev_port_state.get(port)
            was_open = bool(before.get("open")) if before else None
            if item["open"] and was_open is False:
                changes.append({"kind": "port_opened", "severity": "info", "target": str(port),
                                "detail": {"port": port, "via": item["via"]}})
            elif (not item["open"]) and was_open in (None, True):
                # first run with a closed required port is worth telling: it is
                # exactly what the user installed this app to find out
                changes.append({"kind": "port_closed", "severity": "critical",
                                "target": str(port),
                                "detail": {"port": port, "first": was_open is None,
                                           "tried": now["probe"]["hosts"]}})
            if item["open"] and not item["external"]:
                before_local = bool(before.get("external")) if before else True
                if before_local and not first_run:
                    changes.append({"kind": "port_local", "severity": "warning",
                                    "target": str(port),
                                    "detail": {"port": port, "via": item["via"]}})

        prev_node = bool((previous.get("node") or {}).get("reachable"))
        node_now = bool(now["node"].get("reachable"))
        if first_run:
            if not node_now:
                changes.append({"kind": "node_down", "severity": "critical", "target": "",
                                "detail": {"first": True, "error": now["node"].get("error")}})
        elif prev_node and not node_now:
            changes.append({"kind": "node_down", "severity": "critical", "target": "",
                            "detail": {"error": now["node"].get("error")}})
        elif not prev_node and node_now and not first_run:
            changes.append({"kind": "node_up", "severity": "info", "target": "",
                            "detail": {}})

        prev_sync = (previous.get("node") or {}).get("sync_ok")
        sync_now = now["node"].get("sync_ok")
        if sync_now is False and prev_sync is not False and node_now:
            changes.append({"kind": "sync_stalled", "severity": "critical", "target": "",
                            "detail": {"lag": now["node"].get("lag"),
                                       "max_lag": now["node"].get("max_lag")}})
        elif sync_now is True and prev_sync is False:
            changes.append({"kind": "sync_recovered", "severity": "info", "target": "",
                            "detail": {"lag": now["node"].get("lag")}})

        prev_res = previous.get("resources") or {}
        any_high_before = bool(previous.get("_resource_high"))
        any_high_now = False
        for key, alert_key, kind in RESOURCE_KEYS:
            threshold = now["thresholds"][key]
            pct = now["resources"][key]["pct"]
            was_high = bool((prev_res.get(key) or {}).get("high"))
            high = pct >= threshold
            any_high_now = any_high_now or high
            if high and not was_high:
                changes.append({"kind": kind, "severity": "warning", "target": key,
                                "detail": {"pct": pct, "threshold": threshold}})
            now["resources"][key]["high"] = high
            now["resources"][key]["threshold"] = threshold
        if any_high_before and not any_high_now:
            changes.append({"kind": "resource_ok", "severity": "info", "target": "",
                            "detail": {}})
        now["_resource_high"] = any_high_now
        return changes

    # ---------- alerts ----------
    def _notify(self, settings: Dict[str, str], snapshot: Dict[str, Any],
                changes: List[Dict[str, Any]]) -> None:
        previous = store.get_state("alert")
        last_ts = _int(previous.get("last_alert_ts"), 0)
        repeat = max(0, _int(settings.get("repeat_minutes"), 30))
        lang = settings.get("alert_lang", "en")
        node_name = settings.get("node_name", "My Pi Node")

        to_send = [c for c in changes if c["kind"] in ALERT_KINDS]
        if to_send:
            severity = "critical" if any(c["severity"] == "critical" for c in to_send) else (
                "warning" if any(c["severity"] == "warning" for c in to_send) else "recovery")
            text = alerts.compose(lang, node_name, to_send, severity)
            payload = {"event": "state_change", "severity": severity, "node": node_name,
                       "changes": [{"kind": c["kind"], "target": c.get("target", ""),
                                    "detail": c.get("detail", {})} for c in to_send],
                       "state": snapshot["state"]}
            results = alerts.send(settings, text, payload)
            if results:
                store.set_state({"last_alert_ts": snapshot["ts"], "text": text,
                                 "results": results}, key="alert")
            return

        # nothing changed: repeat a still-broken state, at most every repeat window
        if not snapshot["critical"] or repeat <= 0:
            return
        if last_ts and (snapshot["ts"] - last_ts) < repeat * 60:
            return
        reminders: List[Dict[str, Any]] = []
        for reason in snapshot["critical"]:
            if reason.startswith("port_closed:"):
                reminders.append({"kind": "port_closed", "target": reason.split(":", 1)[1],
                                  "detail": {}})
            elif reason == "node_down":
                reminders.append({"kind": "node_down", "target": "", "detail": {}})
            elif reason == "sync_stalled":
                reminders.append({"kind": "sync_stalled", "target": "",
                                  "detail": {"lag": snapshot["node"].get("lag")}})
        if not reminders:
            return
        text = alerts.compose(lang, node_name, reminders, "critical")
        payload = {"event": "repeat", "severity": "critical", "node": node_name,
                   "changes": reminders, "state": snapshot["state"]}
        results = alerts.send(settings, text, payload)
        if results:
            store.set_state({"last_alert_ts": snapshot["ts"], "text": text,
                             "results": results}, key="alert")

    # ---------- read-only view ----------
    def snapshot(self) -> Dict[str, Any]:
        """The last snapshot plus live bits (monitor health, uptime) for the API."""
        settings = store.get_settings()
        snap = dict(self.last) if self.last else {}
        snap.setdefault("ts", 0)
        snap.setdefault("state", "unknown")
        snap.setdefault("healthy", False)
        snap.setdefault("critical", [])
        snap.setdefault("warnings", [])
        snap["monitor"] = {
            "running": bool(self.thread and self.thread.is_alive()),
            "last": int(snap.get("ts") or 0),
            "checks": self.checks,
            "errors": self.errors,
            "started_at": int(self.started_at),
            "last_error": self.last_error,
        }
        snap["interval"] = max(10, _int(settings.get("interval"), 60))
        snap["uptime"] = {"h24": store.uptime(86400), "d7": store.uptime(7 * 86400)}
        snap["first_sample"] = store.first_sample_ts()
        snap["node_name"] = settings.get("node_name", "My Pi Node")
        return snap


MONITOR = Monitor()
