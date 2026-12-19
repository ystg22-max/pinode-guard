"""PiNode Guard — the one-click quick-fix guide shown when something is down.

When a required port (31400/31401 by default) is closed or the node API does not
answer, the dashboard's status card shows a collapsible three-step self-check
guide written for a first-time node operator:

1. is Pi Desktop / the Pi Node Docker container running?
2. router TCP 31400-31409 port forwarding + Windows firewall inbound rule
3. in SoloHost's Docker environment NODE_API_URL must be
   http://host.docker.internal:31401

The same analysis and localised text are returned by /api/status (as "guide"),
/api/check and /api/settings, so other clients and the tests see the same thing.
"""

from __future__ import annotations

from typing import Any, Dict, List

from . import i18n

STEP_COUNT = 3
GUIDE_KEYS = (
    "guide.title",
    "guide.subtitle",
    "guide.detected",
    "guide.issuePorts",
    "guide.issueNode",
    "guide.step1Title", "guide.step1Body",
    "guide.step2Title", "guide.step2Body",
    "guide.step3Title", "guide.step3Body",
    "guide.copy",
    "guide.collapse",
)


def analyze(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Which guided issues a monitor snapshot contains."""
    snapshot = snapshot or {}
    critical = [str(reason) for reason in (snapshot.get("critical") or [])]

    ports: List[int] = []
    for reason in critical:
        if not reason.startswith("port_closed:"):
            continue
        try:
            port = int(reason.split(":", 1)[1])
        except ValueError:
            continue
        if port not in ports:
            ports.append(port)
    ports.sort()

    node = snapshot.get("node") or {}
    node_down = ("node_down" in critical) or (
        bool(node.get("url")) and node.get("reachable") is False
    )

    codes: List[str] = []
    if ports:
        codes.append("port_closed")
    if node_down:
        codes.append("node_down")
    return {
        "needed": bool(codes),
        "codes": codes,
        "closed_ports": ports,
        "node_down": bool(node_down),
    }


def payload(snapshot: Dict[str, Any], lang: str = i18n.DEFAULT_LANG) -> Dict[str, Any]:
    """The guide in one language, ready for the dashboard and the API."""
    info = analyze(snapshot)
    node = (snapshot or {}).get("node") or {}

    issues: List[str] = []
    if info["closed_ports"]:
        ports = ", ".join(str(port) for port in info["closed_ports"])
        issues.append(i18n.t(lang, "guide.issuePorts", ports=ports))
    if info["node_down"]:
        url = str(node.get("url") or "—")
        issues.append(i18n.t(lang, "guide.issueNode", url=url))

    steps = [
        {
            "n": n,
            "title": i18n.t(lang, f"guide.step{n}Title"),
            "body": i18n.t(lang, f"guide.step{n}Body"),
        }
        for n in range(1, STEP_COUNT + 1)
    ]
    return {
        "needed": info["needed"],
        "codes": info["codes"],
        "closed_ports": info["closed_ports"],
        "node_down": info["node_down"],
        "title": i18n.t(lang, "guide.title"),
        "subtitle": i18n.t(lang, "guide.subtitle"),
        "issues": issues,
        "steps": steps,
    }
