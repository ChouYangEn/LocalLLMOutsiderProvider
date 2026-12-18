"""The node: everything this machine runs, in one process and one event loop.

``llmop serve`` calls :func:`run_node`. Depending on ``roles``:

* two uvicorn servers, both on 127.0.0.1 and both always running: ``local`` (admin
  page + admin API + local ``/v1`` + ``/worker/ws``; ``proxy_headers`` off) and
  ``public`` (``/<gate>/v1``, ``/<gate>/e2e/v1``, ``/<gate>/worker/ws``);
* the tunnel to ``public`` - a runtime switch (:class:`~llmop.tunnelctl.TunnelControl`):
  on at start when ``--tunnel`` is given, or (without ``--tunnel``/``--no-tunnel``)
  when the admin page last left it on, or else when ``tunnel.enabled`` is true;
* when ``roles`` has the decryptor (``worker`` / ``decryptor``): the built-in decryptor
  in-process, connected to the local listener over loopback
  (``ws://127.0.0.1:<local>/worker/ws``); :class:`~llmop.decryptor.DecryptorControl`
  restarts it when config.yaml, its config.json or its keys change;
* startup checks (slots vs. the backends' parallel requests, context splitting).

Shutdown (Ctrl+C, SIGTERM or :meth:`Node.request_stop`): the servers finish their
requests, the decryptor task is cancelled, the tunnel is stopped, the database closed.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
import threading
import time
from typing import Any, Callable

from . import __version__
from .config import Config

log = logging.getLogger("llmop.node")

KEEP_ALIVE_SECONDS = 100  # > cloudflared's 90 s idle keep-alive (see cli.py)
TUNNEL_REQUEST_KV = "tunnel_request"  # written by: llmop tunnel on|off
SECURE_HINT = 'pip install "localllm-outsider-provider[secure]"'


class NodeError(Exception):
    """The node cannot start (shown to the operator without a traceback)."""


# --------------------------------------------------------------------------- checks
def startup_warnings(cfg: Config) -> list[str]:
    """TIERS 7.1: the slots must match what the backend can really run at once, and
    llama.cpp / LM Studio split their context over the parallel slots (TODO T1)."""
    out: list[str] = []
    slots = int(cfg.queue.slots)
    capacity = sum(int(b.max_concurrency or 0) for b in cfg.backends)
    if "gateway" in cfg.roles and cfg.backends and slots > capacity:
        out.append(
            f"queue.slots is {slots} but the backends accept only {capacity} request(s) at "
            "once (backends[].max_concurrency); the extra requests wait at the backend. "
            "Make queue.slots match the backend's parallel slots."
        )
    split = [b.name for b in cfg.backends if b.type in ("llamacpp", "lmstudio")]
    if "gateway" in cfg.roles and slots > 1 and split:
        out.append(
            f"backend(s) {', '.join(split)}: llama.cpp / LM Studio divide the context over "
            f"the parallel slots; with {slots} slots each request gets about 1/{slots} of "
            "it. Long prompts then fail with context_length_exceeded. Start the backend "
            "with a context of (slots x per-request context), or lower queue.slots."
        )
    ollama = [b for b in cfg.backends if b.type == "ollama"] if "gateway" in cfg.roles else []
    unset = [b.name for b in ollama if b.context_size <= 0]
    if unset:
        out.append(
            f"backend(s) {', '.join(unset)}: context_size is not set, so Ollama uses its own "
            "default context (OLLAMA_CONTEXT_LENGTH, else often 4096 tokens) and silently "
            "drops the start of longer prompts (agents' system prompts). Set "
            "backends[].context_size, e.g. 16384 (more VRAM: see config.example.yaml)."
        )
    ignored = [b.name for b in ollama if b.context_size > 0 and not b.native_chat]
    if ignored:
        out.append(
            f"backend(s) {', '.join(ignored)}: native_chat is false, so context_size and "
            "keep_alive have no effect (Ollama's /v1 ignores them). Remove native_chat: false, "
            "or set OLLAMA_CONTEXT_LENGTH on the Ollama side."
        )
    if "gateway" in cfg.roles and not cfg.model:
        out.append("model is not set in config.yaml: requests keep the model the client "
                   "asks for. Set model: <name> to use one model for everyone.")
    out.extend(cfg.warnings)
    return out


def port_free(port: int, host: str = "127.0.0.1") -> tuple[bool, str]:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError as exc:
            return False, exc.strerror or str(exc)
    return True, ""


class _RedactWebSocketPath(logging.Filter):
    """uvicorn logs every WebSocket handshake as ``"WebSocket <path>" [accepted]`` on
    ``uvicorn.error`` (not controlled by ``access_log``); on the public API listener the
    first path segment is the secret gate. Mask it like the access log does."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str) and '"WebSocket %s"' in record.msg \
                and isinstance(record.args, tuple) and len(record.args) >= 2:
            from .netguard import redact_path

            args = list(record.args)
            args[1] = redact_path(str(args[1]))
            record.args = tuple(args)
        return True


def _install_log_redaction() -> None:
    logger = logging.getLogger("uvicorn.error")
    if not any(isinstance(f, _RedactWebSocketPath) for f in logger.filters):
        logger.addFilter(_RedactWebSocketPath())


# --------------------------------------------------------------------------- the node
class _Server:
    """uvicorn.Server without its own signal handling (the node owns the signals;
    two servers capturing them would leave one running)."""

    def __init__(self, name: str, app: Any, port: int, *, proxy_headers: bool,
                 forwarded_allow_ips: str, log_level: str, access_log: bool) -> None:
        import uvicorn

        class Server(uvicorn.Server):
            def capture_signals(self):  # type: ignore[override]
                return contextlib.nullcontext()

        self.name, self.port = name, port
        self.config = uvicorn.Config(
            app, host="127.0.0.1", port=port, proxy_headers=proxy_headers,
            forwarded_allow_ips=forwarded_allow_ips, log_level=log_level,
            access_log=access_log, timeout_keep_alive=KEEP_ALIVE_SECONDS,
            server_header=False, lifespan="on", ws="auto",
        )
        self.server = Server(self.config)
        self.task: asyncio.Task | None = None
        self.exit_code: int | None = None

    async def run(self) -> None:
        try:
            await self.server.serve()
        except SystemExit as exc:  # uvicorn exits like this when it cannot start
            self.exit_code = exc.code if isinstance(exc.code, int) else 1

    @property
    def started(self) -> bool:
        return bool(self.server.started)


class Node:
    """One node. ``tunnels`` / ``worker``: None = follow the remembered switch / the
    config, True / False = force (not remembered). ``state``: an :class:`~llmop.app.AppState` to use (tests); by default
    one is built from ``config``. ``tunnel_factory`` replaces TunnelManager (tests)."""

    def __init__(
        self,
        config: Config,
        *,
        tunnels: bool | None = None,
        worker: bool | None = None,
        log_level: str = "info",
        state: Any = None,
        tunnel_factory: Callable[..., Any] | None = None,
        out: Callable[[str], None] | None = None,
    ) -> None:
        self.cfg = config
        self.want_tunnels = tunnels
        self.want_worker = worker
        self.log_level = log_level
        self.state = state
        self.out = out or _print
        if tunnel_factory is None:
            from .tunnel import TunnelManager

            tunnel_factory = TunnelManager
        self.tunnel_factory = tunnel_factory
        self.servers: list[_Server] = []
        self.worker_task: asyncio.Task | None = None  # the built-in decryptor's task
        self.decryptor: Any = None  # llmop.decryptor.DecryptorControl
        self._problems_said: set[str] = set()
        self._problems_at = 0.0
        self.watch_task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._stopped = False
        self._gate_seen: str | None = None  # current gate hash (rotation reminder)

    # ------------------------------------------------------------ helpers
    @property
    def gateway(self) -> bool:
        return "gateway" in self.cfg.roles

    @property
    def run_worker(self) -> bool:
        if self.want_worker is not None:
            return self.want_worker
        return "worker" in self.cfg.roles

    def local_url(self, name: str) -> str:
        port = {"local": self.cfg.listeners.local, "public": self.cfg.listeners.public}[name]
        return f"http://127.0.0.1:{port}"

    # ------------------------------------------------------------ start
    async def start(self) -> None:
        from .app import build_state, create_app

        cfg = self.cfg
        if self.gateway:
            for port in (cfg.listeners.local, cfg.listeners.public):
                ok, why = port_free(port)
                if not ok:
                    raise NodeError(
                        f"cannot listen on 127.0.0.1:{port} ({why}). Is llmop already running "
                        "in another window? Otherwise change listeners: in config.yaml.")
        for warning in startup_warnings(cfg):
            log.warning("%s", warning)
            self.out(f"WARNING: {warning}")
        if self.state is None:
            self.state = build_state(cfg, tunnel_factory=self.tunnel_factory)
        state = self.state
        ctl = getattr(state, "tunnel_ctl", None)
        if ctl is not None:
            ctl.factory = self.tunnel_factory
            ctl.out = self.out
        if self.gateway:
            _install_log_redaction()
            self._clear_stale_urls()
            forwarded = ",".join(dict.fromkeys(["127.0.0.1", "::1", *cfg.server.trusted_proxies]))
            access = bool(cfg.server.access_log)
            apps = [
                ("local", create_app(state=state, surface="local", port=cfg.listeners.local),
                 cfg.listeners.local, False, access),
                # the public API logs through RedactedAccessLog (the path holds the gate)
                ("public", create_app(state=state, surface="public"),
                 cfg.listeners.public, True, False),
            ]
            for name, app, port, proxy, acc in apps:
                srv = _Server(name, app, port, proxy_headers=proxy, forwarded_allow_ips=forwarded,
                              log_level=self.log_level, access_log=acc)
                srv.task = asyncio.create_task(srv.run(), name=f"llmop-{name}")
                self.servers.append(srv)
            await self._wait_started()
            self.watch_task = asyncio.create_task(self._watch(), name="llmop-watch")
            self._start_tunnel()
        self._boot_info()
        if self.gateway or self.run_worker:
            from .decryptor import DecryptorControl

            self.decryptor = DecryptorControl(
                state, local_port=lambda: self.cfg.listeners.local, gateway=self.gateway,
                forced=self.want_worker, out=self.out)
            state.decryptor = self.decryptor
            self.decryptor.sync(force=True)
            self.worker_task = self.decryptor.task
        self._banner()

    async def _wait_started(self) -> None:
        while True:
            failed = [s for s in self.servers if s.task.done() and not s.started]
            if failed:
                names = ", ".join(f"{s.name} (127.0.0.1:{s.port})" for s in failed)
                await self.stop()
                raise NodeError(f"could not start {names}; see the messages above.")
            if all(s.started for s in self.servers):
                return
            await asyncio.sleep(0.02)

    def _boot_info(self) -> None:
        """What only takes effect at start (the admin page compares it with config.yaml
        and says "restart llmop" when they differ)."""
        cfg = self.cfg
        try:
            self.state.boot = {"listeners": {"local": cfg.listeners.local,
                                             "public": cfg.listeners.public},
                               "data_dir": str(cfg.data_path)}
        except Exception:
            pass

    def check_decryptor(self, now: float | None = None) -> None:
        """Every few seconds: print each problem of the encrypted route once (again
        after it was fixed and came back). The admin page shows the same list."""
        now = time.monotonic() if now is None else now
        if now - self._problems_at < 5.0:
            return
        self._problems_at = now
        from .decryptor import summary

        try:
            problems = summary(self.state)["problems"]
        except Exception as exc:
            log.debug("decryptor check failed: %s", type(exc).__name__)
            return
        codes = set()
        for p in problems:
            key = f"{p['code']}:{p['console']}"
            codes.add(key)
            if key not in self._problems_said:
                self.out(f"WARNING: {p['console']}  (details and a fix: admin page > Connection)")
        self._problems_said = codes

    def _clear_stale_urls(self) -> None:
        from .tunnel import clear_stale_public_url

        try:
            clear_stale_public_url(self.state.store, self.cfg.data_path, "api")
        except Exception:
            pass

    def _start_tunnel(self) -> None:
        ctl = getattr(self.state, "tunnel_ctl", None)
        if ctl is None:
            return
        want = self.want_tunnels if self.want_tunnels is not None else ctl.wanted_at_start()
        if want and not ctl.start():
            self.out("WARNING: the tunnel did not start; the local API keeps working. "
                     "Fix the problem above, then switch it on from the admin page.")

    async def restart_api_tunnel(self) -> bool:
        """Replace the tunnel (new quick-tunnel host name); see TunnelControl.restart."""
        ctl = getattr(self.state, "tunnel_ctl", None)
        return False if ctl is None else await ctl.restart()

    def check_api_link(self) -> None:
        """R-08: after a rotation (here or by the CLI) remind the operator about remote
        workers, and close worker WebSockets that came in through a gate that no
        longer works (after the grace period). Also R-13: follow config reloads."""
        state = self.state
        link = getattr(state, "api_link", None)
        gates = link.gate_state() if link is not None else None
        if gates is not None and gates.current_hash:
            if self._gate_seen is None:
                self._gate_seen = gates.current_hash
            elif gates.current_hash != self._gate_seen:
                self._gate_seen = gates.current_hash
                from .apilink import REMOTE_WORKER_REMINDER

                # The new link itself is not printed here (this output often ends up in
                # a log file); it is in the local console and `llmop tunnel show-api`.
                self.out("API link changed. Clients need the new link (llmop client "
                         "set-link); decryptors on other computers need gateway_url = "
                         "wss://<new API link>/worker/ws (see the admin page or "
                         "llmop tunnel show-api).")
                self.out(f"REMINDER: {REMOTE_WORKER_REMINDER}")
        hub = getattr(state, "hub", None)
        if hub is not None and gates is not None:
            now = time.time()
            closed = hub.disconnect_stale_gates(lambda h: gates.allows_hash(h, now))
            for conn in closed:
                self.out(f"WARNING: decryptor '{conn.name}' was connected through the old API "
                         "link and has been disconnected; update its gateway_url.")
        if getattr(state, "scheduler", None) is not None:
            from .app import sync_scheduler

            sync_scheduler(state.scheduler, state.config)

    async def poll_tunnel_request(self) -> bool:
        """Carry out ``llmop tunnel on|off`` from another process (kv tunnel_request)."""
        ctl = getattr(self.state, "tunnel_ctl", None)
        if ctl is None:
            return False
        got = self.state.store.kv_get(TUNNEL_REQUEST_KV)
        if not got or got[0] not in ("on", "off"):
            return False
        self.state.store.kv_set(TUNNEL_REQUEST_KV, "")
        await ctl.set_enabled(got[0] == "on")
        self.out(f"tunnel switched {got[0]} (llmop tunnel {got[0]})")
        return True

    async def _watch(self) -> None:
        """Every second: pick up a gate / host change made by ``llmop tunnel rotate-api``,
        close worker connections of an expired gate and notice a listener that died."""
        link = getattr(self.state, "api_link", None)
        last_tick = -1e18
        while not self._stop.is_set():
            try:
                if link is not None:
                    await link.poll_requests()
            except Exception as exc:
                log.warning("api link request failed: %s", type(exc).__name__)
            try:
                await self.poll_tunnel_request()
            except Exception as exc:
                log.warning("tunnel switch request failed: %s", type(exc).__name__)
            try:
                from .apilink import ROTATION_TICK

                if link is not None and hasattr(link, "rotation_tick") \
                        and time.monotonic() - last_tick >= ROTATION_TICK:
                    last_tick = time.monotonic()
                    if await link.rotation_tick():
                        self.out("API link rotated automatically (owner's rotation timer).")
            except Exception as exc:
                log.warning("api link auto-rotation failed: %s", type(exc).__name__)
            try:
                self.check_api_link()
            except Exception as exc:
                log.warning("api link check failed: %s", type(exc).__name__)
            if self.decryptor is not None:
                try:
                    self.decryptor.sync()
                    self.worker_task = self.decryptor.task or self.worker_task
                    self.check_decryptor()
                except Exception as exc:
                    log.warning("decryptor check failed: %s", type(exc).__name__)
            if any(s.task.done() for s in self.servers):
                log.error("a listener stopped unexpectedly; shutting down")
                self._stop.set()
                return
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop.wait(), 1.0)

    # ------------------------------------------------------------ banner
    def _banner(self) -> None:
        cfg, line = self.cfg, "=" * 66
        rows = ["", line, f"  llmop {__version__} - Local LLM Outsider Provider", ""]
        if self.gateway:
            keyless = "API key optional" if cfg.server.local_keyless else "API key required"
            rows += [
                f"  Admin page : {self.local_url('local')}/   (this computer only)",
                f"  Local API  : {self.local_url('local')}/v1   ({keyless})",
            ]
            ctl = getattr(self.state, "tunnel_ctl", None)
            t = ctl.status() if ctl is not None else {"status": "off"}
            if t["status"] == "off":
                rows.append("  Tunnel     : off  (switch it on from the admin page)")
            elif t["status"] == "error":
                rows.append("  Tunnel     : NOT running - see above")
            else:
                rows.append(f"  Tunnel     : {t.get('mode')} tunnel starting; the public API "
                            "link appears below and on the admin page")
            d = self.decryptor.status() if self.decryptor is not None else {}
            if d.get("enabled") and d.get("state") in ("running", "starting"):
                src = {"gateway": "follows config.yaml", "gateway_default": "follows config.yaml",
                       "own": "own backends"}.get(d.get("backend_source"), "")
                rows.append(f"  Decryptor  : built in ({src}); encrypted keys work, no extra "
                            "program or registration token needed")
            elif d.get("enabled"):
                rows.append(f"  Decryptor  : NOT running - {d.get('console') or d.get('state')}")
            else:
                rows.append("  Decryptor  : off (only plain keys work; switch it on from the "
                            "admin page > Connection)")
        rows += [
            f"  Config     : {cfg.path}",
            f"  Data       : {cfg.data_path}",
            "  Stop       : press Ctrl+C or close this window",
            line, "",
        ]
        for r in rows:
            self.out(r)

    # ------------------------------------------------------------ run / stop
    def request_stop(self) -> None:
        self._stop.set()

    async def wait(self) -> None:
        await self._stop.wait()

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self._stop.set()
        for srv in self.servers:
            srv.server.should_exit = True
        if self.watch_task is not None:
            self.watch_task.cancel()
            with contextlib.suppress(BaseException):
                await self.watch_task
        if self.decryptor is not None:
            self.worker_task = self.decryptor.task or self.worker_task
            await self.decryptor.stop()
        if self.worker_task is not None:
            self.worker_task.cancel()
            with contextlib.suppress(BaseException):
                await self.worker_task
        tasks = [s.task for s in self.servers if s.task is not None]
        if tasks:
            done, pending = await asyncio.wait(tasks, timeout=15)
            if pending:
                for srv in self.servers:
                    srv.server.force_exit = True
                await asyncio.wait(pending, timeout=5)
        state = self.state
        if state is not None:
            for _name, tunnel in list(state.tunnels.items()):
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(tunnel.stop)
            with contextlib.suppress(Exception):
                await state.router.aclose()
            with contextlib.suppress(Exception):
                state.store.close()


def _print(text: str) -> None:
    try:
        print(text, flush=True)
    except (OSError, ValueError):
        pass


def _install_signals(node: Node) -> Callable[[], None]:
    """Ctrl+C / SIGTERM -> graceful stop; a second Ctrl+C forces the servers down."""
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    loop = asyncio.get_running_loop()
    hits = {"n": 0}

    def handler(signum, frame) -> None:
        hits["n"] += 1
        if hits["n"] > 1:
            for srv in node.servers:
                srv.server.force_exit = True
        loop.call_soon_threadsafe(node.request_stop)

    sigs = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGBREAK"):
        sigs.append(signal.SIGBREAK)  # Windows: closing the console window
    old = {}
    for sig in sigs:
        with contextlib.suppress(ValueError, OSError):
            old[sig] = signal.signal(sig, handler)

    def restore() -> None:
        for sig, h in old.items():
            with contextlib.suppress(ValueError, OSError):
                signal.signal(sig, h)

    return restore


async def run_node(config: Config, **kwargs) -> int:
    """Start the node, run until Ctrl+C / SIGTERM, stop cleanly. Returns an exit code."""
    node = Node(config, **kwargs)
    restore = _install_signals(node)
    try:
        try:
            await node.start()
        except NodeError as exc:
            log.error("%s", exc)
            _print(f"ERROR: {exc}")
            return 2
        await node.wait()
        return 0
    finally:
        await node.stop()
        restore()
