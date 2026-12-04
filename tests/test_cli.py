"""llmop command line: init / hash-password / set-password / serve pre-flight / check /
usage / keys / create-key / set-key / revoke-key / tunnel. ``serve`` is tested with
mocks (no real node, no real tunnel)."""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from llmop import __version__, cli
from llmop.config import load_config, parse_config
from llmop.security import verify_password
from llmop.store import Store, UsageEvent

ROOT = Path(__file__).resolve().parents[1]
ADMIN_PW = "admin-pass-123"


def run(capsys, *argv) -> tuple[int, str, str]:
    code = cli.main([str(a) for a in argv])
    out, err = capsys.readouterr()
    return code, out, err


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for var in ("LLMOP_CONFIG", "LLMOP_DATA_DIR", "LLMOP_ADMIN_PASSWORD", "LLMOP_IN_CONTAINER"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def no_prompt(monkeypatch):
    """Fail loudly if a test would wait for a hidden password prompt."""

    def boom(prompt=""):
        raise EOFError

    monkeypatch.setattr(cli.getpass, "getpass", boom)


@pytest.fixture
def config_file(tmp_path, capsys, no_prompt) -> Path:
    path = tmp_path / "config.yaml"
    code, _, err = run(capsys, "--config", path, "init", "--admin-password", ADMIN_PW)
    assert code == 0, err
    return path


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ------------------------------------------------------------------ the packaged example
def test_example_config_is_packaged_and_identical_to_the_root_copy():
    root = (ROOT / "config.example.yaml").read_bytes().replace(b"\r\n", b"\n")
    packaged = (ROOT / "src" / "llmop" / "examples" / "config.example.yaml").read_bytes().replace(b"\r\n", b"\n")
    assert root == packaged, "copy config.example.yaml to src/llmop/examples/ after editing it"


def test_example_config_is_valid_and_has_the_placeholder():
    cfg = parse_config(yaml.safe_load(cli._example_text()))
    errors, _ = cli.preflight(cfg)
    assert errors and "no admin password" in errors[0]


# ------------------------------------------------------------------ init
def test_init_creates_a_working_config(config_file):
    cfg = load_config(config_file)
    assert verify_password(ADMIN_PW, cfg.admin.password_hash)
    assert cli.preflight(cfg)[0] == []
    text = config_file.read_text(encoding="utf-8")
    assert "# Cloudflare tunnel" in text  # comments survive
    assert "REPLACE_ME" not in text


def test_init_refuses_to_overwrite_without_force(config_file, capsys):
    before = config_file.read_text(encoding="utf-8")
    code, _, err = run(capsys, "--config", config_file, "init", "--admin-password", "other-pass-1")
    assert code == 1
    assert "already exists" in err and "--force" in err
    assert config_file.read_text(encoding="utf-8") == before

    code, _, _ = run(capsys, "--config", config_file, "init", "--force", "--admin-password", "other-pass-1")
    assert code == 0
    assert verify_password("other-pass-1", load_config(config_file).admin.password_hash)
    assert config_file.with_name("config.yaml.bak").read_text(encoding="utf-8") == before


def test_init_takes_the_password_from_the_environment(tmp_path, capsys, monkeypatch, no_prompt):
    monkeypatch.setenv("LLMOP_ADMIN_PASSWORD", "from-env-pass")
    path = tmp_path / "c.yaml"
    assert run(capsys, "init", "--config", path)[0] == 0
    assert verify_password("from-env-pass", load_config(path).admin.password_hash)


def test_init_asks_twice_and_rejects_short_passwords(tmp_path, capsys, monkeypatch):
    answers = iter(["short", "long-enough-1", "different-12", "long-enough-1", "long-enough-1"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    path = tmp_path / "config.yaml"
    code, _, err = run(capsys, "--config", path, "init")
    assert code == 0
    assert "too short" in err and "different" in err
    assert verify_password("long-enough-1", load_config(path).admin.password_hash)


def test_init_without_a_terminal_fails_cleanly(tmp_path, capsys, no_prompt):
    path = tmp_path / "config.yaml"
    code, _, err = run(capsys, "--config", path, "init")
    assert code == 2
    assert "--password" in err
    assert not path.exists()


def test_init_rejects_a_short_password_option(tmp_path, capsys):
    code, _, err = run(capsys, "--config", tmp_path / "c.yaml", "init", "--admin-password", "123")
    assert code == 2 and "at least 8" in err


def test_init_backend_options(tmp_path, capsys, no_prompt):
    path = tmp_path / "config.yaml"
    code, _, err = run(capsys, "--config", path, "init", "--admin-password", ADMIN_PW,
                       "--backend-type", "vllm", "--backend-url", "http://192.168.1.20:8000/v1")
    assert code == 0, err
    b = load_config(path).backends[0]
    assert (b.name, b.type, b.base_url) == ("vllm", "vllm", "http://192.168.1.20:8000/v1")
    assert "# Per-key limits." in path.read_text(encoding="utf-8")
    assert "comments were removed" not in err

    path2 = tmp_path / "c2.yaml"
    assert run(capsys, "--config", path2, "init", "--admin-password", ADMIN_PW,
               "--backend-type", "lmstudio")[0] == 0
    assert load_config(path2).backends[0].base_url == "http://127.0.0.1:1234"


# ------------------------------------------------------------------ hash-password
def test_hash_password_prints_a_verifiable_hash(capsys, no_prompt):
    code, out, _ = run(capsys, "hash-password", "--password", "my-secret-pw")
    assert code == 0
    line = out.strip().splitlines()[-1]
    assert line.startswith("scrypt$")
    assert verify_password("my-secret-pw", line)


def test_hash_password_prompts(capsys, monkeypatch):
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "typed-pass-1")
    code, out, _ = run(capsys, "hash-password")
    assert code == 0 and verify_password("typed-pass-1", out.strip())


# ------------------------------------------------------------------ set-password
def test_set_password_changes_the_hash_and_logs_out_sessions(config_file, capsys, no_prompt):
    before = load_config(config_file)
    store = Store(before.data_path / "llmop.sqlite3")
    sid, _ = store.create_session("admin", 3600)
    store.close()
    code, out, _ = run(capsys, "--config", config_file, "set-password", "--password", "new-pass-456")
    assert code == 0
    after = load_config(config_file)
    assert verify_password("new-pass-456", after.admin.password_hash)
    assert "logged out 1" in out
    store = Store(before.data_path / "llmop.sqlite3")
    assert store.get_session(sid) is None
    store.close()
    # the old "set-password admin" form still works
    assert run(capsys, "--config", config_file, "set-password", "admin", "--password", "pass-789x")[0] == 0
    assert verify_password("pass-789x", load_config(config_file).admin.password_hash)


def test_set_password_replaces_the_placeholder(tmp_path, capsys, no_prompt):
    path = tmp_path / "config.yaml"
    path.write_text(cli._example_text(), encoding="utf-8")
    assert run(capsys, "--config", path, "set-password", "--password", "pass-word-1")[0] == 0
    assert cli.preflight(load_config(path))[0] == []
    assert "# Per-key limits." in path.read_text(encoding="utf-8")


def test_add_user_is_gone(capsys):
    assert cli.main(["add-user", "bob"]) == 2


# ------------------------------------------------------------------ parsing
def test_config_option_before_or_after_the_command(monkeypatch):
    p = cli.build_parser()
    assert p.parse_args(["serve"]).config == "config.yaml"
    assert p.parse_args(["--config", "a.yaml", "serve"]).config == "a.yaml"
    assert p.parse_args(["serve", "--config", "b.yaml"]).config == "b.yaml"
    assert p.parse_args(["-c", "a.yaml", "check", "-c", "b.yaml"]).config == "b.yaml"
    monkeypatch.setenv("LLMOP_CONFIG", "/etc/llmop.yaml")
    assert cli.build_parser().parse_args(["check"]).config == "/etc/llmop.yaml"


def test_serve_arguments():
    p = cli.build_parser()
    a = p.parse_args(["serve"])
    assert (a.tunnel, a.worker, a.open, a.log_level) == (None, None, False, "info")
    assert p.parse_args(["serve", "--tunnel"]).tunnel is True
    assert p.parse_args(["serve", "--no-tunnel"]).tunnel is False
    assert p.parse_args(["serve", "--open"]).open is True


def test_help_version_and_usage_errors_return_codes(capsys):
    assert cli.main(["--version"]) == 0
    assert __version__ in capsys.readouterr().out
    assert cli.main(["--help"]) == 0
    assert cli.main([]) == 1
    assert cli.main(["no-such-command"]) == 2
    assert cli.main(["serve", "--port", "9000"]) == 2  # one start command, fixed listeners


def test_missing_config_points_to_init(tmp_path, capsys):
    code, _, err = run(capsys, "--config", tmp_path / "nope.yaml", "check")
    assert code == 2 and "llmop init" in err


def test_broken_yaml_is_reported(tmp_path, capsys):
    path = tmp_path / "config.yaml"
    path.write_text("server: [unclosed\n", encoding="utf-8")
    code, _, err = run(capsys, "--config", path, "serve")
    assert code == 2 and "YAML" in err


def test_python_dash_m_llmop():
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    r = subprocess.run([sys.executable, "-m", "llmop", "--version"], capture_output=True, text=True,
                       env=env, timeout=60)
    assert r.returncode == 0 and __version__ in r.stdout


# ------------------------------------------------------------------ helpers
def test_local_url_helpers():
    assert cli.local_base_url("0.0.0.0", 8780) == "http://127.0.0.1:8780"
    assert cli.local_base_url("::1", 8780) == "http://[::1]:8780"
    assert cli.local_base_url("192.168.1.5", 80) == "http://192.168.1.5:80"
    assert cli.is_loopback_host("127.0.0.1") and cli.is_loopback_host("localhost")
    assert cli.is_loopback_host("::1") and cli.is_loopback_host("[::1]")
    assert not cli.is_loopback_host("0.0.0.0") and not cli.is_loopback_host("192.168.1.5")


# ------------------------------------------------------------------ tunnel switch
def test_tunnel_on_off_without_a_node_is_remembered(config_file, capsys):
    code, out, _ = run(capsys, "--config", config_file, "tunnel", "on", "--wait", "0.1")
    assert code == 0 and "next start" in out
    store = Store(config_file.parent / "data" / "llmop.sqlite3")
    try:
        assert store.kv_get("tunnel_enabled")[0] == "1"
        assert store.kv_get("tunnel_request")[0] == ""  # not left for a node to pick up later
    finally:
        store.close()
    code, out, _ = run(capsys, "--config", config_file, "tunnel", "status")
    assert code == 0 and "tunnel at start : on" in out
    assert run(capsys, "--config", config_file, "tunnel", "off", "--wait", "0.1")[0] == 0
    assert "tunnel at start : off" in run(capsys, "--config", config_file, "tunnel")[1]


# ------------------------------------------------------------------ check
def test_check_lists_tiers_without_hashes(config_file, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_backend_health", lambda cfg: [
        {"name": "ollama", "type": "ollama", "base_url": "http://127.0.0.1:11434", "reachable": True,
         "model_count": 7, "models": ["m1", "m2", "m3", "m4", "m5", "m6", "m7"], "error": None,
         "latency_ms": 12}])
    monkeypatch.setattr(cli, "conflicting_config_files", lambda *a: [])
    code, out, err = run(capsys, "--config", config_file, "check")
    assert code == 0, out + err
    assert "standard" in out and "8,000,000" in out and "unlimited" in out
    assert "scrypt$" not in out + err
    assert "[OK] ollama" in out and "models: 7" in out and "m1, m2" in out and "(+2)" in out
    assert "All good." in out


def test_backend_health_uses_the_router(config_file):
    """The real BackendRouter (work line A) against a port where nothing listens."""
    cfg = load_config(config_file)
    cfg.backends[0].base_url = f"http://127.0.0.1:{free_port()}"
    cfg.backends[0].connect_timeout = 2
    health = cli._backend_health(cfg)
    assert [h["name"] for h in health] == ["ollama"]
    assert health[0]["reachable"] is False and health[0]["error"]


def test_check_reports_unreachable_backends_and_placeholders(tmp_path, capsys, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text(cli._example_text(), encoding="utf-8")
    monkeypatch.setattr(cli, "_backend_health", lambda cfg: [
        {"name": "ollama", "type": "ollama", "reachable": False, "models": 0, "error": "connection refused"}])
    code, out, err = run(capsys, "--config", path, "check")
    assert code == 1
    assert "NOT reachable: connection refused" in out
    assert "no admin password" in err


def test_check_degrades_when_backend_testing_is_unavailable(config_file, capsys, monkeypatch):
    def broken(cfg):
        raise ImportError("no backends package")

    monkeypatch.setattr(cli, "_backend_health", broken)
    code, out, err = run(capsys, "--config", config_file, "check")
    assert code == 1
    assert "could not test the backends" in err
    assert "http://127.0.0.1:11434" in out


# ------------------------------------------------------------------ usage / keys
def test_usage_keys_and_revoke(config_file, capsys):
    cfg = load_config(config_file)
    assert run(capsys, "--config", config_file, "usage")[1].startswith("No usage")
    assert run(capsys, "--config", config_file, "keys")[1].startswith("No API keys")

    store = Store(cfg.data_path / "llmop.sqlite3")
    _, rec = store.create_api_key(name="laptop")
    store.record_usage(UsageEvent(username=rec.id, endpoint="chat.completions", model="m",
                                  backend="ollama", prompt_tokens=1200, completion_tokens=34,
                                  key_id=rec.id))
    store.record_usage(UsageEvent(username="local", endpoint="chat.completions", model="m",
                                  backend="ollama", prompt_tokens=5, completion_tokens=5))
    store.close()

    code, out, _ = run(capsys, "--config", config_file, "usage")
    assert code == 0
    assert "laptop" in out and "1,200 / 8,000,000" in out and "1,234" in out
    assert "(local, no key)" in out

    code, out, _ = run(capsys, "--config", config_file, "keys")
    assert code == 0 and rec.id in out and "laptop" in out and rec.display in out and "active" in out
    assert "sk-llop-" in out and len(rec.display) < 20  # only the short display form

    assert run(capsys, "--config", config_file, "revoke-key", rec.id)[0] == 0
    assert run(capsys, "--config", config_file, "keys")[1].startswith("No API keys")
    code, out, _ = run(capsys, "--config", config_file, "keys", "--all")
    assert "revoked" in out
    code, _, err = run(capsys, "--config", config_file, "revoke-key", rec.id)
    assert code == 1 and "no active API key" in err


def test_create_and_set_key(config_file, capsys):
    code, out, err = run(capsys, "--config", config_file, "create-key", "agent", "--tier", "light",
                         "--note", "for the build bot")
    assert code == 0, err
    secret = re.search(r"API key: (sk-llop-\S+)", out).group(1)
    store = Store(config_file.parent / "data" / "llmop.sqlite3")
    try:
        rec = store.find_api_key(secret)
        assert (rec.name, rec.tier, rec.note) == ("agent", "light", "for the build bot")
    finally:
        store.close()
    assert run(capsys, "--config", config_file, "create-key", "x", "--tier", "nope")[0] == 2
    code, _, err = run(capsys, "--config", config_file, "create-key", "x", "--encryption", "required")
    assert code == 2 and "llmop client prepare" in err and "keygen" not in err

    code, out, _ = run(capsys, "--config", config_file, "set-key", rec.id, "--name", "bot",
                       "--disable", "--reset-usage")
    assert code == 0 and "disabled" in out
    store = Store(config_file.parent / "data" / "llmop.sqlite3")
    try:
        rec2 = store.get_api_key(rec.id)
        assert rec2.name == "bot" and rec2.disabled and rec2.usage_reset_at
    finally:
        store.close()
    code, out, _ = run(capsys, "--config", config_file, "set-key", rec.id, "--enable", "--default-tier")
    assert code == 0 and "active" in out and "standard" in out
    assert run(capsys, "--config", config_file, "set-key", "key_nope", "--enable")[0] == 1


# ------------------------------------------------------------------ serve (the node, mocked)
@pytest.fixture
def node_run(monkeypatch):
    rec: dict = {}

    def run_node(cfg, **kw):
        rec["cfg"], rec["kw"] = cfg, kw
        return 0

    monkeypatch.setattr(cli, "_run_node", run_node)
    return rec


def test_serve_starts_the_node(config_file, capsys, node_run):
    code, out, err = run(capsys, "--config", config_file, "serve")
    assert code == 0, err
    assert node_run["kw"] == {"tunnels": None, "worker": None, "log_level": "info"}
    assert run(capsys, "--config", config_file, "serve", "--no-tunnel", "--worker")[0] == 0
    assert node_run["kw"]["tunnels"] is False and node_run["kw"]["worker"] is True
    assert run(capsys, "--config", config_file, "serve", "--tunnel")[0] == 0
    assert node_run["kw"]["tunnels"] is True


def test_serve_refuses_the_placeholder_password(tmp_path, capsys, node_run):
    path = tmp_path / "config.yaml"
    path.write_text(cli._example_text(), encoding="utf-8")
    code, _, err = run(capsys, "--config", path, "serve")
    assert code == 2 and "no admin password" in err and "cfg" not in node_run


def test_serve_placeholder_message_in_a_container(tmp_path, capsys, node_run, monkeypatch):
    monkeypatch.setenv("LLMOP_IN_CONTAINER", "1")
    path = tmp_path / "config.yaml"
    path.write_text(cli._example_text(), encoding="utf-8")
    code, _, err = run(capsys, "--config", path, "serve")
    assert code == 2 and "docker compose run" in err


def test_data_dir_environment_override(config_file, capsys, node_run, monkeypatch, tmp_path):
    monkeypatch.setenv("LLMOP_DATA_DIR", str(tmp_path / "elsewhere"))
    assert run(capsys, "--config", config_file, "serve")[0] == 0
    assert node_run["cfg"].data_path == tmp_path / "elsewhere"


def test_gateway_aliases(config_file, capsys, node_run, tmp_path, no_prompt):
    from llmop.__main__ import main as llmop_main

    assert llmop_main(["gateway", "run", "--config", str(config_file), "--no-tunnel"]) == 0
    assert node_run["kw"]["tunnels"] is False
    path = tmp_path / "g.yaml"
    assert llmop_main(["gateway", "init", "--config", str(path), "--admin-password", ADMIN_PW]) == 0
    assert verify_password(ADMIN_PW, load_config(path).admin.password_hash)
    assert llmop_main(["gateway"]) == 2
    assert llmop_main(["gateway", "nope"]) == 2
    assert "gateway {run,init}" in capsys.readouterr().err


def test_role_cli_without_the_secure_extra_prints_a_hint(monkeypatch, capsys):
    import importlib

    from llmop import __main__ as entry

    real = importlib.import_module

    def fake_import(name, *a, **kw):
        if name == "llmop.worker.cli":
            raise ModuleNotFoundError("No module named 'cryptography'", name="cryptography")
        return real(name, *a, **kw)

    monkeypatch.setattr(entry.importlib, "import_module", fake_import)
    assert entry.main(["worker", "run"]) == 2
    err = capsys.readouterr().err
    assert 'pip install "localllm-outsider-provider[secure]"' in err
    assert "Traceback" not in err


def test_init_model_option(tmp_path, capsys, no_prompt):
    path = tmp_path / "config.yaml"
    code, _, err = run(capsys, "--config", path, "init", "--admin-password", ADMIN_PW,
                       "--model", "qwen3.5:9b")
    assert code == 0, err
    cfg = load_config(path)
    assert cfg.model == "qwen3.5:9b"
    assert cfg.listeners.local == 8781 and cfg.tunnel.mode == "quick"
    assert "# Ports (both on 127.0.0.1)." in path.read_text(encoding="utf-8")


def test_tunnel_rotate_and_show_api(config_file, capsys):
    data = config_file.parent / "data"
    code, out, _ = run(capsys, "--config", config_file, "tunnel", "show-api")
    assert code == 0
    first = re.search(r"API link : (\S+)/v1", out).group(1)
    assert first.startswith("http://127.0.0.1:8782/")
    code, out, _ = run(capsys, "--config", config_file, "tunnel", "rotate-api", "--reason", "leak")
    assert code == 0 and "old link stopped working" in out
    second = re.search(r"(http://127\.0\.0\.1:8782/\S+)/v1", out).group(1)
    assert second != first
    code, out, _ = run(capsys, "--config", config_file, "tunnel", "show-api")
    assert second in out
    code, out, _ = run(capsys, "--config", config_file, "tunnel", "rotate-api", "--grace", "600")
    assert code == 0 and "600 more seconds" in out
    audit = (data / "api_link_audit.jsonl").read_text(encoding="utf-8")
    assert '"reason": "leak"' in audit
    assert first.rsplit("/", 1)[1] not in audit and second.rsplit("/", 1)[1] not in audit


def test_tunnel_rotate_api_change_host_without_a_node(config_file, capsys):
    code, out, err = run(capsys, "--config", config_file, "tunnel", "rotate-api", "--change-host",
                         "--wait", "0.2")
    assert code == 0
    assert "no running node answered" in err and "[OK] new API link" in out
    store = Store(config_file.parent / "data" / "llmop.sqlite3")
    try:
        assert store.kv_get("api_tunnel_restart")[0] == ""  # not left for a later start
    finally:
        store.close()
