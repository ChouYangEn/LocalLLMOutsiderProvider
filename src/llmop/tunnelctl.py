"""The tunnel as a runtime switch (v0.4).

The public API listener (``listeners.public``, 127.0.0.1 only) always runs; the
Cloudflare tunnel in front of it can be switched on and off while the node runs (admin
page, ``llmop serve --tunnel / --no-tunnel``). Switching never touches the local
listener, so the local API and the public API are the same API reached two ways.

The admin page's choice is remembered in the database (``kv tunnel_enabled``) and
used at the next start; without one, ``tunnel.enabled`` in config.yaml decides.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from typing import Any, Callable

from .config import TunnelSettings

log = logging.getLogger("llmop.tunnel")

ENABLED_KV = "tunnel_enabled"
NAME = "api"  # store key / file names of the tunnel (llmop.tunnel._names_for)
URL_WAIT = 60.0


def effective_settings(settings: TunnelSettings) -> TunnelSettings:
    """``mode: off`` only means "not at start": a manual switch-on uses a quick tunnel."""
    return settings if settings.mode != "off" else replace(settings, mode="quick")


class TunnelControl:
    """One switchable tunnel to the public listener. ``factory`` builds a
    :class:`~llmop.tunnel.TunnelManager` (tests pass a fake)."""

    def __init__(self, state: Any, factory: Callable[..., Any] | None = None,
                 out: Callable[[str], None] | None = None) -> None:
        self.state = state
        if factory is None:
            from .tunnel import TunnelManager

            factory = TunnelManager
        self.factory = factory
        self.out = out
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ reading
    @property
    def manager(self) -> Any:
        return self.state.tunnels.get(NAME)

    def remembered(self) -> bool | None:
        """The admin page's last choice (None = never switched there)."""
        try:
            got = self.state.store.kv_get(ENABLED_KV)
        except Exception:
            return None
        if not got or got[0] not in ("0", "1"):
            return None
        return got[0] == "1"

    def wanted_at_start(self) -> bool:
        cfg = self.state.config
        got = self.remembered()
        if got is not None:
            return got
        return bool(cfg.tunnel.enabled and cfg.tunnel.mode != "off")

    @property
    def running(self) -> bool:
        m = self.manager
        return m is not None and getattr(m, "status", "off") not in ("off", "stopped", "error")

    def status(self) -> dict:
        cfg = self.state.config
        m = self.manager
        link = getattr(self.state, "api_link", None)
        info = m.as_dict() if m is not None and hasattr(m, "as_dict") else {}
        if m is not None:
            info.setdefault("url", getattr(m, "url", None))
            info.setdefault("status", getattr(m, "status", None))
        url = info.get("url") or (cfg.tunnel.public_url.rstrip("/") if self.running and
                                  cfg.tunnel.public_url else None)
        api_url = None
        if url and link is not None and link.gate:
            api_url = f"{url}/{link.gate}"
        return {
            "enabled": self.running,
            "remembered": self.remembered(),
            "status": info.get("status") or "off",
            "mode": effective_settings(cfg.tunnel).mode,
            "url": url,
            "api_base_url": api_url,
            "last_error": info.get("last_error"),
            "started_at": info.get("started_at"),
            "ready_at": info.get("ready_at"),
            "restarts": info.get("restarts", 0),
        }

    # ------------------------------------------------------------ switching
    def _make(self) -> Any:
        from .tunnel import forbidden_tunnel_ports

        cfg = self.state.config
        settings = effective_settings(cfg.tunnel)
        link = getattr(self.state, "api_link", None)
        out = self.out

        def on_url(_url: str) -> None:
            if out is not None and link is not None:
                from .apilink import mask_api_link

                url = link.current_url()
                if url:
                    out(f"  API (public): {mask_api_link(url)}/v1   (full link: admin page or "
                        "llmop tunnel show-api)")
                    if settings.mode == "quick":
                        out("  Quick tunnel: this host name is new at every start (and after a "
                            "reconnect); the secret path stays. If clients had an older link: "
                            "copy the new one on the admin page, they run llmop client set-link.")

        kwargs = {"on_url": on_url, "public_url": settings.public_url, "name": NAME,
                  "forbidden_ports": forbidden_tunnel_ports(cfg), "single_instance": False}
        if out is not None:
            kwargs["out"] = out
        return self.factory(settings, f"http://127.0.0.1:{cfg.listeners.public}",
                            self.state.store, cfg.data_path, **kwargs)

    def start(self) -> bool:
        """Start the tunnel (no-op if running). False when it cannot start; the
        reason is in ``status()["last_error"]``."""
        m = self.manager
        if m is not None and self.running:
            return True
        m = self._make()
        self.state.tunnels[NAME] = m
        return bool(m.start())

    def stop(self) -> None:
        m = self.state.tunnels.get(NAME)
        if m is not None:
            m.stop()

    async def set_enabled(self, on: bool, *, remember: bool = True) -> dict:
        """Switch the tunnel on or off; ``remember`` saves the choice for the next
        start. Returns :meth:`status`."""
        async with self._lock:
            if remember:
                self.state.store.kv_set(ENABLED_KV, "1" if on else "0")
            if on:
                await asyncio.to_thread(self.start)
            else:
                await asyncio.to_thread(self.stop)
            return self.status()

    async def restart(self) -> bool:
        """Replace the tunnel to get a new host name (quick tunnels): start a new
        cloudflared, wait for its URL, then stop the old one. False when the tunnel
        is off or named (its host name never changes)."""
        async with self._lock:
            cfg = self.state.config
            if not self.running or effective_settings(cfg.tunnel).mode == "named":
                return False
            old = self.manager
            new = self._make()
            if not new.start():
                raise RuntimeError("the new tunnel could not start")
            loop = asyncio.get_running_loop()
            deadline = loop.time() + URL_WAIT
            while not getattr(new, "url", None):
                if loop.time() > deadline or getattr(new, "status", "") == "error":
                    await asyncio.to_thread(new.stop)
                    raise RuntimeError("the new tunnel got no URL in time")
                await asyncio.sleep(0.2)
            self.state.tunnels[NAME] = new
            if old is not None:
                await asyncio.to_thread(old.stop)
            log.info("tunnel replaced")
            return True
