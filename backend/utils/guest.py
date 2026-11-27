"""
Guest ("try without an account") support.

Guest work never touches Supabase. While a guest run is in progress its
progress and finished result live only in this process's memory, keyed by the
run id, and are dropped as soon as the browser confirms it saved the result
(or after GUEST_RUN_TTL_SECONDS, whichever comes first). Usage is limited per
browser (guest id) and per client IP so the free path can't run up LLM costs.

Note: this store is per-process. It assumes guest polls reach the same backend
instance that started the run (true for a single gunicorn worker). If the
backend is ever scaled out, move this to a shared store or stream progress.
"""

import os
import threading
import time
from collections import defaultdict, deque
from typing import Any, Deque, Dict, Optional


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


GUEST_MAX_RUNS_PER_GUEST = _env_int("GUEST_MAX_RUNS_PER_GUEST", 3)
GUEST_MAX_RUNS_PER_IP_PER_DAY = _env_int("GUEST_MAX_RUNS_PER_IP_PER_DAY", 3)
GUEST_MAX_CONCURRENT_RUNS_PER_IP = _env_int("GUEST_MAX_CONCURRENT_RUNS_PER_IP", 1)
GUEST_MAX_SAMPLES = _env_int("GUEST_MAX_SAMPLES", 10)
GUEST_MAX_STEPS = _env_int("GUEST_MAX_STEPS", 15)
GUEST_AI_CALLS_PER_IP_PER_HOUR = _env_int("GUEST_AI_CALLS_PER_IP_PER_HOUR", 5)
GUEST_RUN_TTL_SECONDS = _env_int("GUEST_RUN_TTL_SECONDS", 30 * 60)
# How many proxies sit in front of the app and append to X-Forwarded-For
# (Cloud Run's front end appends exactly one entry: the real client IP).
TRUSTED_PROXY_HOPS = _env_int("TRUSTED_PROXY_HOPS", 1)

DAY = 24 * 60 * 60
HOUR = 60 * 60


def client_ip(request) -> str:
    """Best-effort client IP. Uses the entry our own proxy appended to
    X-Forwarded-For (client-supplied entries to its left are ignored)."""
    xff = request.headers.get("X-Forwarded-For", "")
    parts = [p.strip() for p in xff.split(",") if p.strip()]
    if parts and TRUSTED_PROXY_HOPS > 0:
        return parts[-min(TRUSTED_PROXY_HOPS, len(parts))]
    return request.remote_addr or "unknown"


class SlidingWindowLimiter:
    """Counts events per key inside a rolling time window. Thread-safe."""

    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self._events: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> Deque[float]:
        q = self._events[key]
        while q and now - q[0] >= self.window:
            q.popleft()
        return q

    def remaining(self, key: str) -> int:
        with self._lock:
            return max(0, self.limit - len(self._prune(key, time.time())))

    def try_acquire(self, key: str) -> bool:
        """Record one event if under the limit. Returns False when limited."""
        with self._lock:
            now = time.time()
            q = self._prune(key, now)
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True

    def release(self, key: str) -> None:
        """Undo the most recent event for key (e.g. the run failed to start)."""
        with self._lock:
            q = self._events.get(key)
            if q:
                q.pop()


# Runs: per browser (lifetime of the server process, effectively per session)
# and per IP per rolling day. AI helpers (generate steps / parse PDF): per IP per hour.
runs_per_guest = SlidingWindowLimiter(GUEST_MAX_RUNS_PER_GUEST, 7 * DAY)
runs_per_ip = SlidingWindowLimiter(GUEST_MAX_RUNS_PER_IP_PER_DAY, DAY)
ai_calls_per_ip = SlidingWindowLimiter(GUEST_AI_CALLS_PER_IP_PER_HOUR, HOUR)


class GuestRunStore:
    """In-memory state for in-flight guest runs. Thread-safe, TTL-bounded."""

    def __init__(self, ttl_seconds: int):
        self.ttl = ttl_seconds
        self._runs: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    def _sweep(self, now: float) -> None:
        expired = [k for k, v in self._runs.items() if now - v["created"] > self.ttl]
        for k in expired:
            self._runs.pop(k, None)

    def create(self, run_id: str, guest_id: str, ip: str) -> bool:
        """Register a new run. Returns False if this IP already has the maximum
        number of runs in flight."""
        with self._lock:
            now = time.time()
            self._sweep(now)
            running = sum(
                1 for v in self._runs.values()
                if v["ip"] == ip and v["status"] == "Started"
            )
            if running >= GUEST_MAX_CONCURRENT_RUNS_PER_IP or run_id in self._runs:
                return False
            self._runs[run_id] = {
                "created": now,
                "guest_id": guest_id,
                "ip": ip,
                "progress": 0,
                "status": "Started",
                "result_data_url": None,
                "personas": None,
                "error": None,
            }
            return True

    def update(self, run_id: str, **fields: Any) -> None:
        with self._lock:
            run = self._runs.get(run_id)
            if run is not None:
                run.update(fields)

    def get(self, run_id: str, guest_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._sweep(time.time())
            run = self._runs.get(run_id)
            if run is None or run["guest_id"] != guest_id:
                return None
            return dict(run)

    def discard(self, run_id: str, guest_id: str) -> bool:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None or run["guest_id"] != guest_id:
                return False
            del self._runs[run_id]
            return True


guest_runs = GuestRunStore(GUEST_RUN_TTL_SECONDS)


class GuestRunSink:
    """Where run_evaluation sends its progress and results for a guest run:
    memory only, nothing persisted."""

    def __init__(self, run_id: str):
        self.run_id = run_id

    def progress(self, pct: int) -> None:
        guest_runs.update(self.run_id, progress=pct)

    def load_cached_personas(self, sample: Dict[str, Any]):
        # The browser sends the personas it cached on its (local) sample.
        return sample.get("persona")

    def cache_personas(self, sample: Dict[str, Any], personas) -> None:
        # Returned to the browser with the result so it can cache them locally.
        guest_runs.update(self.run_id, personas=personas)

    def record_tokens(self, row: Dict[str, Any]) -> None:
        pass  # caller logs aggregate cost; nothing is stored

    def store_result(self, path: str) -> str:
        import base64
        with open(path, "rb") as f:
            encoded = base64.b64encode(f.read()).decode("ascii")
        return (
            "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,"
            + encoded
        )

    def complete(self, result_url: str) -> None:
        guest_runs.update(self.run_id, progress=100, status="Completed", result_data_url=result_url)

    def fail(self, message: str = "") -> None:
        guest_runs.update(self.run_id, status="Failed", error=message or None)

    def charge(self, amount_usd: float) -> None:
        pass  # guest runs are free (and capped)
