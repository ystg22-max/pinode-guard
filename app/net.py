"""PiNode Guard — the probes themselves (standard library only).

public_ip()      who this machine looks like from outside (3 providers, cached)
probe_ports()    TCP connect to each port, first answering host wins
http_json()      one GET with a timeout, parsed as JSON
resources()      CPU / memory / disk of the machine (cgroup-aware)
ledger_tip()     the network's latest ledger from the public Pi Horizon
"""

from __future__ import annotations

import ipaddress
import json
import os
import shutil
import socket
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Iterable, List, Optional, Tuple

USER_AGENT = "PiNodeGuard/1.0 (+solohost; stdlib)"

HORIZON = {
    "mainnet": "https://api.mainnet.minepi.com",
    "testnet": "https://api.testnet.minepi.com",
}

_ip_lock = threading.Lock()
_ip_cache: Dict[str, Any] = {"ip": "", "source": "", "ts": 0.0, "checked": 0.0}
IP_TTL = 600  # a public IP rarely changes; re-ask every 10 minutes

_tip_lock = threading.Lock()
_tip_cache: Dict[str, Dict[str, Any]] = {}
TIP_TTL = float(os.environ.get("LEDGER_TIP_TTL", "45"))


def _valid_ip(text: str) -> bool:
    try:
        ipaddress.ip_address(text.strip())
        return True
    except ValueError:
        return False


def _get(url: str, timeout: float = 5.0) -> Tuple[int, bytes]:
    req = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/plain;q=0.9, */*;q=0.5",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read(256 * 1024)


def public_ip(timeout: float = 4.0, force: bool = False) -> Dict[str, Any]:
    """Public IPv4/IPv6 as seen from the internet. Cached for 10 minutes."""
    with _ip_lock:
        fresh = (time.time() - _ip_cache["checked"]) < IP_TTL
        if _ip_cache["ip"] and fresh and not force:
            return {"ip": _ip_cache["ip"], "source": _ip_cache["source"], "ok": True,
                    "cached": True}
    attempts = (
        ("api.ipify.org", "https://api.ipify.org?format=json"),
        ("ifconfig.me", "https://ifconfig.me/ip"),
        ("ipinfo.io", "https://ipinfo.io/ip"),
    )
    for name, url in attempts:
        try:
            status, raw = _get(url, timeout=timeout)
            if status != 200:
                continue
            text = raw.decode("utf-8", "ignore").strip()
            ip = text
            if text.startswith("{"):
                ip = str(json.loads(text).get("ip", "")).strip()
            if _valid_ip(ip):
                with _ip_lock:
                    _ip_cache.update({"ip": ip, "source": name, "ts": time.time(),
                                      "checked": time.time()})
                return {"ip": ip, "source": name, "ok": True, "cached": False}
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            continue
    with _ip_lock:
        _ip_cache["checked"] = time.time()
        if _ip_cache["ip"]:
            return {"ip": _ip_cache["ip"], "source": _ip_cache["source"], "ok": True,
                    "cached": True, "stale": True}
    return {"ip": "", "source": "", "ok": False}


def tcp_open(host: str, port: int, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def probe_ports(hosts: Iterable[str], ports: Iterable[int], timeout: float = 3.0,
                workers: int = 12) -> Dict[int, Dict[str, Any]]:
    """Ask every (host, port); the first host that answers wins.

    Returns {port: {"open": bool, "via": host|None, "tried": [hosts]} }. ``via``
    tells the caller whether the port was reachable from outside or only from
    inside, which is the difference between "working" and "NAT loopback missing".
    """
    host_list = [h for h in dict.fromkeys(hosts) if h]
    port_list = [int(p) for p in ports]
    results: Dict[int, Dict[str, Any]] = {p: {"open": False, "via": None, "tried": []} for p in port_list}

    def one(port: int) -> None:
        for host in host_list:
            if tcp_open(host, port, timeout):
                results[port] = {"open": True, "via": host, "tried": host_list}
                return
        results[port]["tried"] = host_list

    if not port_list or not host_list:
        return results
    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(port_list)))) as pool:
        list(pool.map(one, port_list))
    return results


def http_json(url: str, timeout: float = 5.0) -> Dict[str, Any]:
    """GET a URL and parse JSON; never raises, always reports what happened."""
    started = time.time()
    try:
        status, raw = _get(url, timeout=timeout)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "error": "http_error",
                "ms": int((time.time() - started) * 1000)}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "status": 0, "error": str(getattr(exc, "reason", exc))[:160],
                "ms": int((time.time() - started) * 1000)}
    try:
        data = json.loads(raw.decode("utf-8", "ignore") or "{}")
    except ValueError:
        return {"ok": False, "status": status, "error": "not_json",
                "ms": int((time.time() - started) * 1000)}
    return {"ok": True, "status": status, "data": data if isinstance(data, dict) else {},
            "ms": int((time.time() - started) * 1000)}


def node_status(base_url: str, timeout: float = 5.0) -> Dict[str, Any]:
    """Ask a local Horizon (or compatible) endpoint for its root document.

    Root gives horizon_version / core_version / history_latest_ledger. If the
    endpoint does not expose that, /ledgers?order=desc&limit=1 is tried, so a
    plain Stellar core HTTP endpoint still yields a ledger height.
    """
    base = (base_url or "").rstrip("/")
    result: Dict[str, Any] = {
        "url": base, "reachable": False, "horizon_version": "", "core_version": "",
        "local_ledger": None, "latest_ledger": None, "closed_at": None,
        "error": "", "ms": None,
    }
    if not base:
        result["error"] = "no_url"
        return result
    root = http_json(base + "/", timeout=timeout)
    result["ms"] = root.get("ms")
    if not root.get("ok"):
        result["error"] = str(root.get("error") or f"http_{root.get('status')}")
        return result
    data = root.get("data") or {}
    result["reachable"] = True
    result["horizon_version"] = str(data.get("horizon_version") or "")
    result["core_version"] = str(data.get("core_version") or "")
    for key in ("history_latest_ledger", "latest_ledger", "core_latest_ledger", "ledger"):
        value = data.get(key)
        if isinstance(value, (int, str)) and str(value).isdigit():
            result["local_ledger"] = int(value)
            break
    if result["local_ledger"] is None:
        recent = http_json(base + "/ledgers?order=desc&limit=1", timeout=timeout)
        if recent.get("ok"):
            records = ((recent.get("data") or {}).get("_embedded") or {}).get("records") or []
            if records:
                seq = records[0].get("sequence")
                if isinstance(seq, (int, str)) and str(seq).isdigit():
                    result["local_ledger"] = int(seq)
                result["closed_at"] = records[0].get("closed_at")
    return result


def ledger_tip(network: str, base: str = "", timeout: float = 5.0) -> Dict[str, Any]:
    """The network's newest ledger (cached 45 s so a 30 s check is not rude).

    ``base`` overrides the public Horizon host, for a private or test network.
    """
    net = network if network in HORIZON else "mainnet"
    root = (base or HORIZON[net]).rstrip("/")
    cache_key = f"{net}|{root}"
    now = time.time()
    with _tip_lock:
        cached = _tip_cache.get(cache_key)
        if cached and (now - cached["ts"]) < TIP_TTL:
            return dict(cached["value"])
    url = root + "/ledgers?order=desc&limit=1"
    got = http_json(url, timeout=timeout)
    value: Dict[str, Any] = {"ok": False, "network": net, "ledger": None, "closed_at": None,
                             "error": "", "source": root}
    if got.get("ok"):
        records = ((got.get("data") or {}).get("_embedded") or {}).get("records") or []
        if records:
            seq = records[0].get("sequence")
            if isinstance(seq, (int, str)) and str(seq).isdigit():
                value.update({"ok": True, "ledger": int(seq),
                              "closed_at": records[0].get("closed_at")})
        if not value["ok"]:
            value["error"] = "no_records"
    else:
        value["error"] = str(got.get("error") or f"http_{got.get('status')}")
    with _tip_lock:
        _tip_cache[cache_key] = {"ts": now, "value": value}
    return dict(value)


# ---------- system resources ----------

_cpu_lock = threading.Lock()
_cpu_prev: Dict[str, float] = {"total": 0.0, "idle": 0.0}


def _read_cpu_times() -> Tuple[float, float]:
    try:
        with open("/proc/stat", encoding="ascii", errors="ignore") as fh:
            parts = fh.readline().split()
        values = [float(v) for v in parts[1:9]]
        idle = values[3] + (values[4] if len(values) > 4 else 0.0)
        return sum(values), idle
    except (OSError, ValueError, IndexError):
        return 0.0, 0.0


def cpu_percent() -> float:
    """CPU busy share since the previous call (0.0 on the first call)."""
    total, idle = _read_cpu_times()
    with _cpu_lock:
        prev_total, prev_idle = _cpu_prev["total"], _cpu_prev["idle"]
        _cpu_prev["total"], _cpu_prev["idle"] = total, idle
    if not total or total <= prev_total:
        return 0.0
    busy = (total - prev_total) - (idle - prev_idle)
    return round(max(0.0, min(100.0, busy / (total - prev_total) * 100.0)), 1)


def memory() -> Dict[str, Any]:
    """Used memory in bytes/percent, honouring a cgroup v2/v1 memory limit."""
    total = available = 0
    try:
        info: Dict[str, int] = {}
        with open("/proc/meminfo", encoding="ascii", errors="ignore") as fh:
            for line in fh:
                key, _, rest = line.partition(":")
                if rest:
                    info[key.strip()] = int(rest.strip().split()[0]) * 1024
        total = info.get("MemTotal", 0)
        available = info.get("MemAvailable", info.get("MemFree", 0))
    except (OSError, ValueError):
        pass
    limit = _cgroup_memory_limit()
    if limit and (not total or limit < total):
        total = limit
        current = _cgroup_memory_current()
        if current:
            available = max(0, limit - current)
    used = max(0, total - available)
    pct = round(used / total * 100, 1) if total else 0.0
    return {"total": total, "used": used, "pct": pct}


def _cgroup_memory_limit() -> int:
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            with open(path, encoding="ascii", errors="ignore") as fh:
                text = fh.read().strip()
            if text.isdigit():
                value = int(text)
                if 0 < value < (1 << 60):
                    return value
        except OSError:
            continue
    return 0


def _cgroup_memory_current() -> int:
    for path in ("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.usage_in_bytes"):
        try:
            with open(path, encoding="ascii", errors="ignore") as fh:
                text = fh.read().strip()
            if text.isdigit():
                return int(text)
        except OSError:
            continue
    return 0


def disk(path: str = "/") -> Dict[str, Any]:
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return {"total": 0, "used": 0, "pct": 0.0}
    pct = round(usage.used / usage.total * 100, 1) if usage.total else 0.0
    return {"total": usage.total, "used": usage.used, "pct": pct}


def cores() -> int:
    return os.cpu_count() or 1


def load_average() -> List[float]:
    try:
        return [round(v, 2) for v in os.getloadavg()]
    except (OSError, AttributeError):
        return []


def resources() -> Dict[str, Any]:
    mem = memory()
    dsk = disk()
    return {
        "cpu": {"pct": cpu_percent(), "cores": cores(), "load": load_average()},
        "mem": mem,
        "disk": dsk,
    }


# ---------- helpers used by the server when saving settings ----------

def parse_port_range(text: str) -> List[int]:
    """'31400-31409' or '31400,31401,31405' -> sorted unique list. Raises ValueError."""
    text = (text or "").strip()
    if not text:
        raise ValueError("bad_port_range")
    ports: List[int] = []
    for chunk in text.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            head, _, tail = chunk.partition("-")
            if not (head.strip().isdigit() and tail.strip().isdigit()):
                raise ValueError("bad_port_range")
            start, end = int(head), int(tail)
            if not (1 <= start <= end <= 65535) or (end - start) > 1000:
                raise ValueError("bad_port_range")
            ports.extend(range(start, end + 1))
        else:
            if not chunk.isdigit():
                raise ValueError("bad_port_range")
            port = int(chunk)
            if not 1 <= port <= 65535:
                raise ValueError("bad_port_range")
            ports.append(port)
    if not ports:
        raise ValueError("bad_port_range")
    return sorted(dict.fromkeys(ports))


def parse_ports(text: str) -> List[int]:
    return parse_port_range(text)
