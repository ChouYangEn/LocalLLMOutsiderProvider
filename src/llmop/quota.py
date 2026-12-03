"""Per-key limits and cooldown (v0.4).

Every API key has a tier (``limits.tiers`` in config.yaml, built-in defaults in
:func:`llmop.config.default_tiers`) and may carry custom limits that override single
values of its tier. The effective limits (:class:`~llmop.config.TierLimits`):

* ``input_tokens_per_window`` / ``output_tokens_per_window`` / ``requests_per_window``:
  counted over a **rolling** window (``limits.window_hours``, default 5 h) from the
  ``usage_events`` table, so they survive restarts. Usage older than the window - or
  older than the key's ``usage_reset_at`` (admin "reset usage") - does not count.
* ``requests_per_minute``: rolling 60 s, counted in memory.
* ``max_concurrent``: running requests of the key, enforced by the scheduler (the
  lease carries the number); ``priority`` picks the key's place in the queue.
* ``max_output_tokens``: ``max_tokens`` of one request is clamped to it.

Enforcement is "soft" (like OpenAI / LiteLLM): the check happens before the call and
the real usage is recorded afterwards, so one request can overshoot by its own size.
When a limit is reached the key is in **cooldown**: requests get 429 with
``Retry-After`` = the seconds until enough old usage leaves the window (rolling
windows have no fixed reset time; :meth:`QuotaManager.status` reports it).

``key=None`` is the admin on the key-less local ``/v1``: never limited.
"""

from __future__ import annotations

import math
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any, Callable

from .config import Config, ConfigError, TierLimits, parse_tier_limits
from .store import ApiKey, Store

#: scheduler tier names in priority order (llmop.scheduler.TIERS without "low")
QUEUE_TIERS = ("vip3", "vip2", "vip1", "normal", "guest")
LOCAL_SUBJECT = "local"  # usage_events.username / scheduler identity of key-less requests


class QuotaDenied(Exception):
    """``code``: ``rate_limit_exceeded`` (requests per minute / per window) or
    ``tokens_limit_exceeded`` (input or output tokens per window), or
    ``key_disabled``. ``reason`` names the limit that was hit."""

    def __init__(self, code: str, message: str, retry_after: int | None = None,
                 status: int = 429, reason: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.status = status
        self.reason = reason


@dataclass
class Lease:
    """What a request may do; :meth:`release` exactly once when it is over."""

    subject: str
    max_tokens: int | None = None  # cap for max_tokens (None = no cap)
    max_concurrent: int | None = None  # per-key running limit for the scheduler
    queue_tier: str = "normal"
    _release: Callable[[], None] | None = None

    def release(self) -> None:
        fn, self._release = self._release, None
        if fn is not None:
            fn()


def queue_tier(priority: int) -> str:
    """Priority 1..5 -> the scheduler's tier names (1 = served first)."""
    idx = min(max(int(priority or 3), 1), len(QUEUE_TIERS)) - 1
    return QUEUE_TIERS[idx]


def effective_limits(cfg: Config, key: ApiKey | None) -> TierLimits:
    """The key's tier with its custom limits applied (``key=None``: unlimited)."""
    if key is None:
        return TierLimits(priority=1)
    base = cfg.tier(key.tier)
    if key.limits:
        try:
            return parse_tier_limits(key.limits, "limits", base)
        except ConfigError:
            return base
    return base


def subject_of(key: ApiKey | None) -> str:
    return key.id if key is not None else LOCAL_SUBJECT


def _meter(used: int, limit: int) -> dict:
    return {"used": int(used), "limit": int(limit),
            "remaining": None if not limit else max(0, int(limit) - int(used))}


class QuotaManager:
    """``config`` is a :class:`Config`, a callable returning the current one, or a
    :class:`~llmop.config.ConfigHolder` (whose ``get`` is used)."""

    def __init__(self, store: Store, config: Any, *, clock: Callable[[], float] = time.time):
        self.store = store
        if isinstance(config, Config):
            self._config = lambda: config
        else:
            self._config = config.get if hasattr(config, "get") else config
        self._clock = clock
        self._lock = threading.Lock()
        self._minute: dict[str, deque] = defaultdict(deque)
        self._running: dict[str, int] = defaultdict(int)

    @property
    def config(self) -> Config:
        return self._config()

    # ------------------------------------------------------------ evaluation
    def _window_since(self, key: ApiKey, now: float) -> float:
        since = now - self.config.limits.window_seconds
        if key.usage_reset_at:
            since = max(since, float(key.usage_reset_at))
        return since

    def _evaluate(self, key: ApiKey, limits: TierLimits, now: float) -> dict:
        """Usage and cooldown of ``key`` at ``now`` (no side effects)."""
        window = self.config.limits.window_seconds
        since = self._window_since(key, now)
        events = self.store.key_events(key.id, since)
        used_in = sum(e[1] for e in events)
        used_out = sum(e[2] for e in events)
        with self._lock:
            minute = self._minute.get(key.id) or deque()
            recent = [t for t in minute if t > now - 60]
            running = self._running.get(key.id, 0)

        blocks: list[tuple[str, float]] = []  # (reason, seconds until it lifts)

        def tokens_wait(limit: int, index: int) -> float | None:
            used = sum(e[index] for e in events)
            if not limit or used < limit:
                return None
            for ts, *vals in events:  # oldest first: when enough has left the window
                used -= vals[index - 1]
                if used < limit:
                    return max(0.0, ts + window - now)
            return 0.0

        for reason, limit, idx in (("input_tokens", limits.input_tokens_per_window, 1),
                                   ("output_tokens", limits.output_tokens_per_window, 2)):
            wait = tokens_wait(limit, idx)
            if wait is not None:
                blocks.append((reason, wait))
        rpw = limits.requests_per_window
        if rpw and len(events) >= rpw:
            ts = events[len(events) - rpw][0]
            blocks.append(("requests_per_window", max(0.0, ts + window - now)))
        rpm = limits.requests_per_minute
        if rpm and len(recent) >= rpm:
            blocks.append(("requests_per_minute", max(0.0, recent[len(recent) - rpm] + 60 - now)))

        cooldown = {"active": False, "reason": None, "retry_after": 0, "until": None}
        if blocks:
            reason, wait = max(blocks, key=lambda b: b[1])
            secs = max(1, math.ceil(wait))
            cooldown = {"active": True, "reason": reason, "retry_after": secs,
                        "until": round(now + secs, 3)}
        oldest = events[0][0] if events else None
        return {
            "limits": limits.as_dict(),
            "window": {"seconds": window, "since": round(since, 3)},
            "usage": {
                "input_tokens": _meter(used_in, limits.input_tokens_per_window),
                "output_tokens": _meter(used_out, limits.output_tokens_per_window),
                "requests": _meter(len(events), limits.requests_per_window),
                "requests_last_minute": _meter(len(recent), rpm),
            },
            "running": running,
            "cooldown": cooldown,
            # rolling window: the oldest counted request leaves the window at this time
            "next_release_at": None if oldest is None else round(oldest + window, 3),
        }

    # ------------------------------------------------------------ public API
    def limits(self, key: ApiKey | None) -> TierLimits:
        return effective_limits(self.config, key)

    def status(self, key: ApiKey | None) -> dict:
        """Usage, limits and cooldown of ``key`` (the shape is documented in
        docs/ADMIN_API.md, "KeyUsage"). ``key=None``: the unlimited local admin."""
        cfg = self.config
        now = self._clock()
        if key is None:
            unlimited = TierLimits(priority=1)
            return {"tier": None, "custom_limits": False, "limits": unlimited.as_dict(),
                    "window": {"seconds": cfg.limits.window_seconds, "since": None},
                    "usage": None, "running": self._running.get(LOCAL_SUBJECT, 0),
                    "cooldown": {"active": False, "reason": None, "retry_after": 0,
                                 "until": None},
                    "next_release_at": None}
        out = {"tier": cfg.tier_name(key.tier), "custom_limits": bool(key.limits)}
        out.update(self._evaluate(key, self.limits(key), now))
        return out

    def acquire(self, key: ApiKey | None) -> Lease:
        """Check the key's limits; on success count the request and return a lease.
        Raises :class:`QuotaDenied`."""
        if key is not None and key.disabled:
            raise QuotaDenied("key_disabled", "This API key is disabled.", status=403)
        limits = self.limits(key)
        subject = subject_of(key)
        if key is not None:
            now = self._clock()
            ev = self._evaluate(key, limits, now)
            cd = ev["cooldown"]
            if cd["active"]:
                raise QuotaDenied(*_denial(cd["reason"], cd["retry_after"]),
                                  retry_after=cd["retry_after"], reason=cd["reason"])
        with self._lock:
            if key is not None:
                dq = self._minute[subject]
                now = self._clock()
                while dq and dq[0] <= now - 60:
                    dq.popleft()
                dq.append(now)
            self._running[subject] += 1

        def release() -> None:
            with self._lock:
                self._running[subject] = max(0, self._running[subject] - 1)

        return Lease(subject=subject,
                     max_tokens=limits.max_output_tokens or None,
                     max_concurrent=limits.max_concurrent or None,
                     queue_tier=queue_tier(limits.priority), _release=release)

    def headers(self, key: ApiKey | None) -> dict[str, str]:
        """OpenAI-style ``x-ratelimit-*`` headers (only for limits that exist)."""
        if key is None:
            return {}
        st = self.status(key)
        h: dict[str, str] = {}
        rpm = st["usage"]["requests_last_minute"]
        if rpm["limit"]:
            h["x-ratelimit-limit-requests"] = str(rpm["limit"])
            h["x-ratelimit-remaining-requests"] = str(rpm["remaining"])
        tin = st["usage"]["input_tokens"]
        if tin["limit"]:
            h["x-ratelimit-limit-tokens"] = str(tin["limit"])
            h["x-ratelimit-remaining-tokens"] = str(tin["remaining"])
        if st["cooldown"]["active"]:
            h["x-ratelimit-reset"] = f"{st['cooldown']['retry_after']}s"
        return h

    def forget(self, key_id: str) -> None:
        """Clear the in-memory per-minute counter of a key (admin "reset usage")."""
        with self._lock:
            self._minute.pop(key_id, None)


    def count_listing(self, key: ApiKey | None) -> None:
        """Count a model-listing call (``GET /v1/models``) toward the key's
        ``requests_per_minute`` only: no tokens, no window request, no lease. Raises
        :class:`QuotaDenied` when the key is disabled or over its per-minute limit."""
        if key is None:
            return
        if key.disabled:
            raise QuotaDenied("key_disabled", "This API key is disabled.", status=403)
        rpm = self.limits(key).requests_per_minute
        with self._lock:
            dq = self._minute[key.id]
            now = self._clock()
            while dq and dq[0] <= now - 60:
                dq.popleft()
            if rpm and len(dq) >= rpm:
                wait = max(1, math.ceil(dq[len(dq) - rpm] + 60 - now))
                raise QuotaDenied(*_denial("requests_per_minute", wait), retry_after=wait,
                                  reason="requests_per_minute")
            dq.append(now)


MAX_KEY_MODELS = 100


def _same_model(a: str, b: str) -> bool:
    if a == b:
        return True
    return a.removesuffix(":latest") == b.removesuffix(":latest")


def model_allowed(key: ApiKey | None, model: str) -> bool:
    """Whether ``key`` may use ``model`` (client-facing id). ``key=None`` (key-less
    local admin) and keys without a model list may use every model. ``name`` and
    ``name:latest`` are the same model."""
    if key is None or not key.models:
        return True
    return any(_same_model(model, m) for m in key.models)


def default_model(key: ApiKey | None) -> str | None:
    """The model a request without ``model`` gets in pass-through mode: the key's first
    allowed model (None = no default)."""
    return key.models[0] if key is not None and key.models else None


def clean_models(data: Any) -> list[str] | None:
    """Validate a key's model list (list of non-empty strings, or a comma-separated
    string); returns the deduplicated list, or None for "all models". Raises
    :class:`ConfigError`."""
    if data is None:
        return None
    if isinstance(data, str):
        data = data.split(",")
    if not isinstance(data, (list, tuple)):
        raise ConfigError("'models' must be a list of model names or null (= all models).")
    out: list[str] = []
    for item in data:
        if not isinstance(item, str):
            raise ConfigError("'models' must contain only strings.")
        name = item.strip()
        if not name:
            continue
        if len(name) > 200:
            raise ConfigError("a model name in 'models' is longer than 200 characters.")
        if name not in out:
            out.append(name)
    if len(out) > MAX_KEY_MODELS:
        raise ConfigError(f"'models' may list at most {MAX_KEY_MODELS} models.")
    return out or None


def _denial(reason: str, retry_after: int) -> tuple[str, str]:
    wait = f"retry in ~{retry_after}s"
    if reason == "input_tokens":
        return ("tokens_limit_exceeded",
                f"This key used its input-token limit for the current window; {wait}.")
    if reason == "output_tokens":
        return ("tokens_limit_exceeded",
                f"This key used its output-token limit for the current window; {wait}.")
    if reason == "requests_per_window":
        return ("rate_limit_exceeded",
                f"This key used its request limit for the current window; {wait}.")
    return ("rate_limit_exceeded", f"Too many requests per minute for this key; {wait}.")


def custom_limits(data: Any) -> dict | None:
    """Validate a key's custom limits (a mapping of TierLimits keys); returns the
    cleaned dict, or None for "use the tier". Raises :class:`ConfigError`."""
    if data in (None, {}):
        return None
    parsed = parse_tier_limits(data, "limits")
    return {k: getattr(parsed, k) for k in data}


__all__ = ["QuotaDenied", "QuotaManager", "Lease", "effective_limits", "custom_limits",
           "queue_tier", "subject_of", "LOCAL_SUBJECT", "model_allowed", "default_model",
           "clean_models"]
