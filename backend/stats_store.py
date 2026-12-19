"""Persistent, fail-safe social proof counter store for Cloud deployments.

Uses external HTTP counters configured via environment variables so counts survive
Render Free restarts and sleep cycles without writing any local files to disk:
  1. Preferred: Upstash Redis REST API (`UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`)
  2. Optional fallback: CounterAPI (`COUNTERAPI_NAMESPACE`)

Initial base offsets (`STATS_INITIAL_VISITS`, default 0; `STATS_INITIAL_TRACKS`, default 3)
are added to the stored values so starting numbers can be customized at any time via env vars.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any, Optional

logger = logging.getLogger("tinjay.stats")

_DEFAULT_PREFIX = "tinjay_remaster_cloud"
_DEFAULT_INITIAL_VISITS = 0
_DEFAULT_INITIAL_TRACKS = 3
_DEFAULT_TIMEOUT_SEC = 2.5


def _parse_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(0, int(raw))
    except ValueError:
        logger.warning("Invalid integer env %s=%r, using default %d", name, raw, default)
        return default


def _parse_timeout_env() -> float:
    raw = os.environ.get("STATS_TIMEOUT_SEC", "").strip()
    if not raw:
        return _DEFAULT_TIMEOUT_SEC
    try:
        return max(0.5, min(10.0, float(raw)))
    except ValueError:
        return _DEFAULT_TIMEOUT_SEC


def _config() -> dict[str, Any]:
    prefix = os.environ.get("STATS_KEY_PREFIX", "").strip() or _DEFAULT_PREFIX
    return {
        "upstash_url": os.environ.get("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/"),
        "upstash_token": os.environ.get("UPSTASH_REDIS_REST_TOKEN", "").strip(),
        "counterapi_ns": os.environ.get("COUNTERAPI_NAMESPACE", "").strip().strip("/"),
        "prefix": prefix,
        "initial_visits": _parse_int_env("STATS_INITIAL_VISITS", _DEFAULT_INITIAL_VISITS),
        "initial_tracks": _parse_int_env("STATS_INITIAL_TRACKS", _DEFAULT_INITIAL_TRACKS),
        "timeout": _parse_timeout_env(),
    }


def _fail_response(provider: str) -> dict[str, Any]:
    return {
        "ok": False,
        "provider": provider,
        "visits": None,
        "tracks": None,
    }


def _safe_int_result(raw: Any) -> int:
    if raw is None or raw == "":
        return 0
    return max(0, int(raw))


def _upstash_pipeline(cfg: dict[str, Any], commands: list[list[str]]) -> dict[str, Any]:
    url = f"{cfg['upstash_url']}/pipeline"
    body = json.dumps(commands).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {cfg['upstash_token']}",
            "Content-Type": "application/json",
            "User-Agent": "TinJay-Remaster-Cloud/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=cfg["timeout"]) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    if not isinstance(data, list) or len(data) != 2:
        raise ValueError(f"Unexpected Upstash pipeline response: {data!r}")

    for item in data:
        if isinstance(item, dict) and item.get("error"):
            raise RuntimeError(f"Upstash error: {item['error']}")

    raw_visits = _safe_int_result(data[0].get("result") if isinstance(data[0], dict) else data[0])
    raw_tracks = _safe_int_result(data[1].get("result") if isinstance(data[1], dict) else data[1])
    return {
        "ok": True,
        "provider": "upstash",
        "visits": cfg["initial_visits"] + raw_visits,
        "tracks": cfg["initial_tracks"] + raw_tracks,
    }


def _counterapi_get(ns: str, key: str, inc: bool, timeout: float) -> Optional[int]:
    suffix = "up" if inc else ""
    url = f"https://api.counterapi.dev/v1/{ns}/{key}/{suffix}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "TinJay-Remaster-Cloud/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return _safe_int_result(data.get("count"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and not inc:
            return 0
        raise


def _counterapi_op(cfg: dict[str, Any], inc_visits: bool, inc_tracks: bool) -> dict[str, Any]:
    ns = cfg["counterapi_ns"]
    prefix = cfg["prefix"]
    timeout = cfg["timeout"]
    raw_visits = _counterapi_get(ns, f"{prefix}-visits", inc_visits, timeout)
    raw_tracks = _counterapi_get(ns, f"{prefix}-tracks", inc_tracks, timeout)
    if raw_visits is None or raw_tracks is None:
        return _fail_response("counterapi")
    return {
        "ok": True,
        "provider": "counterapi",
        "visits": cfg["initial_visits"] + raw_visits,
        "tracks": cfg["initial_tracks"] + raw_tracks,
    }


def _execute(op: str) -> dict[str, Any]:
    cfg = _config()
    inc_visits = op == "visit"
    inc_tracks = op == "track"

    if cfg["upstash_url"] and cfg["upstash_token"]:
        provider = "upstash"
        v_key = f"{cfg['prefix']}:visits"
        t_key = f"{cfg['prefix']}:tracks"
        commands = [
            ["INCR" if inc_visits else "GET", v_key],
            ["INCR" if inc_tracks else "GET", t_key],
        ]
        try:
            return _upstash_pipeline(cfg, commands)
        except Exception as exc:
            logger.warning("Social proof stats (%s/%s) failed: %s", provider, op, exc)
            return _fail_response(provider)

    if cfg["counterapi_ns"]:
        provider = "counterapi"
        try:
            return _counterapi_op(cfg, inc_visits=inc_visits, inc_tracks=inc_tracks)
        except Exception as exc:
            logger.warning("Social proof stats (%s/%s) failed: %s", provider, op, exc)
            return _fail_response(provider)

    return _fail_response("unconfigured")


def get_stats() -> dict[str, Any]:
    """Read current visits and processed track counts without incrementing."""
    return _execute("get")


def increment_visit() -> dict[str, Any]:
    """Atomically increment the visits counter by 1 and return updated totals."""
    return _execute("visit")


def increment_tracks() -> dict[str, Any]:
    """Atomically increment the processed tracks counter by 1 and return updated totals."""
    return _execute("track")
