"""The decryptor (formerly "worker"): one name, config.yaml as the single source of the
backend, the built-in decryptor's reloads, and the warnings people see."""

from __future__ import annotations

import asyncio
import json
import re
import socket
from pathlib import Path

import pytest
import yaml

from llmop import decryptor, paths, terms
from llmop.config import parse_config
from llmop.worker.config import (
    FOLLOW_GATEWAY,
    FOLLOW_NEEDS_GATEWAY,
    ConfigError,
    default_config,
    parse_config as parse_decryptor_config,
)

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def gw(backends, **extra):
    raw = {"backends": backends, "listeners": {"local": free_port(), "public": free_port()}}
    raw.update(extra)
    return parse_config(raw)


LMSTUDIO = [{"name": "lmstudio", "type": "lmstudio", "base_url": "http://127.0.0.1:1235/v1"}]


# --------------------------------------------------------------------------- names
def test_the_name_is_defined_once_and_the_admin_page_uses_the_same():
    core = (ROOT / "src" / "llmop" / "web" / "static" / "core.js").read_text(encoding="utf-8")
    m = re.search(r'export const TERMS = \{decryptor: "([^"]+)", decryptorEn: "([^"]+)"\}', core)
    assert m, "core.js must define TERMS"
    assert m.group(1) == terms.DECRYPTOR_ZH and m.group(2) == terms.DECRYPTOR


def test_roles_accept_decryptor_as_the_new_name_of_worker():
    assert gw([], roles=["gateway", "decryptor"]).roles == ["gateway", "worker"]
    assert gw([], roles=["gateway", "worker"]).roles == ["gateway", "worker"]
    with pytest.raises(Exception, match="repeat"):
        gw([], roles=["worker", "decryptor"])


def test_serve_flag_has_new_and_old_name():
    from llmop.cli import build_parser

    p = build_parser()
    assert p.parse_args(["serve", "--decryptor"]).worker is True
    assert p.parse_args(["serve", "--no-decryptor"]).worker is False
    assert p.parse_args(["serve", "--worker"]).worker is True
    assert p.parse_args(["serve"]).worker is None


# --------------------------------------------------------------------------- alignment
def test_gateway_backends_map_types_and_keep_the_loopback_rule():
    cfg = gw([
        {"name": "lm", "type": "lmstudio", "base_url": "http://127.0.0.1:1235/v1", "api_key": "k"},
        {"name": "ol", "type": "ollama", "base_url": "http://localhost:11434"},
        {"name": "far", "type": "vllm", "base_url": "http://192.168.1.20:8000"},
        {"name": "dock", "type": "ollama", "base_url": "http://ollama:11434"},
    ])
    follow, skipped = decryptor.gateway_backends(cfg)
    assert follow == [{"kind": "openai", "base_url": "http://127.0.0.1:1235", "api_key": "k"},
                      {"kind": "ollama", "base_url": "http://localhost:11434"}]
    assert len(skipped) == 2 and "far" in skipped[0] and "dock" in skipped[1]


def test_gateway_backends_carry_ollama_context_and_keep_alive():
    cfg = gw([{"name": "ol", "type": "ollama", "base_url": "http://127.0.0.1:11434",
               "context_size": 16384, "keep_alive": "30m"}])
    follow, _ = decryptor.gateway_backends(cfg)
    assert follow == [{"kind": "ollama", "base_url": "http://127.0.0.1:11434",
                       "num_ctx": 16384, "keep_alive": "30m"}]
    got = parse_decryptor_config(default_config(FOLLOW_GATEWAY), follow)
    assert (got.backends[0].num_ctx, got.backends[0].keep_alive) == (16384, "30m")


def test_backends_gateway_needs_a_gateway_config():
    raw = default_config(FOLLOW_GATEWAY)
    with pytest.raises(ConfigError) as exc:
        parse_decryptor_config(raw)
    assert str(exc.value) == FOLLOW_NEEDS_GATEWAY
    with pytest.raises(ConfigError, match="沒有可以沿用的本機後端"):
        parse_decryptor_config(raw, [])
    got = parse_decryptor_config(raw, [{"kind": "openai", "base_url": "http://127.0.0.1:1235"}])
    assert got.backend_source == "gateway" and got.backends[0].kind == "openai"


def test_built_in_follows_config_yaml(tmp_path):
    path = tmp_path / "config.json"
    cfg = gw(LMSTUDIO)
    # the untouched old default (Ollama 11434) follows config.yaml's LM Studio
    paths.write_json(path, default_config())
    got = decryptor.load_for_node(path, cfg)
    assert got.backend_source == "gateway_default"
    assert [(b.kind, b.base_url) for b in got.backends] == [("openai", "http://127.0.0.1:1235")]
    # "gateway" follows
    paths.write_json(path, default_config(FOLLOW_GATEWAY))
    assert decryptor.load_for_node(path, cfg).backend_source == "gateway"
    # something the owner chose is respected
    own = [{"kind": "ollama", "base_url": "http://127.0.0.1:11500"}]
    paths.write_json(path, default_config(own))
    got = decryptor.load_for_node(path, cfg)
    assert got.backend_source == "own" and got.backends[0].base_url == "http://127.0.0.1:11500"
    # the old default stays when config.yaml also uses Ollama on 11434
    paths.write_json(path, default_config())
    got = decryptor.load_for_node(path, gw([{"name": "o", "type": "ollama",
                                             "base_url": "http://127.0.0.1:11434"}]))
    assert got.backend_source == "own"


def test_set_follow_gateway_keeps_the_other_fields(tmp_path):
    path = tmp_path / "config.json"
    raw = default_config()
    raw["max_concurrency"] = 5
    paths.write_json(path, raw)
    decryptor.set_follow_gateway(path)
    got = json.loads(path.read_text(encoding="utf-8"))
    assert got["backends"] == FOLLOW_GATEWAY and got["max_concurrency"] == 5


# --------------------------------------------------------------------------- diagnosis
def built(**kw):
    base = {"enabled": True, "state": "running", "backend_source": "own",
            "backends": [{"kind": "ollama", "base_url": "http://127.0.0.1:11434"}]}
    base.update(kw)
    return base


def codes(problems):
    return [p["code"] for p in problems]


def test_zero_models_with_a_different_backend_offers_follow_gateway():
    cfg = gw(LMSTUDIO)
    out = decryptor.diagnose(secure=True, built_in=built(), cfg=cfg, encrypted_keys=1,
                             online=[{"name": "this computer", "models": [], "built_in": True}])
    assert codes(out) == ["zero_models"]
    p = out[0]
    assert p["level"] == "crit" and p["action"] == "follow_gateway"
    assert "openai http://127.0.0.1:1235" in p["detail"] and "ollama http://127.0.0.1:11434" in p["detail"]
    assert "0 models" in p["console"] and p["console"].isascii()


def test_no_decryptor_online_with_encrypted_keys():
    cfg = gw(LMSTUDIO)
    off = {"enabled": False, "state": "off"}
    out = decryptor.diagnose(secure=True, built_in=off, online=[], cfg=cfg, encrypted_keys=2)
    assert codes(out) == ["no_decryptor"] and out[0]["action"] == "enable"
    # not before the grace period after start
    import time

    assert decryptor.diagnose(secure=True, built_in=off, online=[], cfg=cfg, encrypted_keys=2,
                              started_at=time.time()) == []
    # nothing to say without encrypted keys
    assert decryptor.diagnose(secure=True, built_in=off, online=[], cfg=cfg, encrypted_keys=0) == []


def test_model_missing_backend_differs_and_all_good():
    cfg = gw(LMSTUDIO, model="example-model")
    gateway_like = built(backend_source="gateway",
                         backends=[{"kind": "openai", "base_url": "http://127.0.0.1:1235"}])
    good = decryptor.diagnose(secure=True, built_in=gateway_like, cfg=cfg, encrypted_keys=1,
                              online=[{"name": "x", "models": ["example-model"], "built_in": True}])
    assert good == []
    out = decryptor.diagnose(secure=True, built_in=gateway_like, cfg=cfg, encrypted_keys=1,
                             online=[{"name": "x", "models": ["other"], "built_in": True}])
    assert codes(out) == ["model_missing"]
    out = decryptor.diagnose(secure=True, built_in=built(), cfg=cfg, encrypted_keys=0,
                             online=[{"name": "x", "models": ["example-model"], "built_in": True}])
    assert codes(out) == ["backend_differs"] and out[0]["action"] == "follow_gateway"


def test_no_secure_extra():
    out = decryptor.diagnose(secure=False, built_in=built(), online=[], cfg=gw([]), encrypted_keys=0)
    assert codes(out) == ["no_secure"]


# --------------------------------------------------------------------------- CLI
pytest.importorskip("cryptography")


def run_main(capsys, *argv):
    from llmop.__main__ import main

    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_old_command_name_still_works_and_says_so(capsys):
    code, out, err = run_main(capsys, "worker", "init")
    assert code == 0 and "key_id" in out
    assert "llmop decryptor" in err and "已改名" in err
    code, out, err = run_main(capsys, "decryptor", "show-key")
    assert code == 0 and "已改名" not in err


def test_init_follows_config_yaml_when_there_is_one(tmp_path, capsys):
    config_yaml = tmp_path / "config.yaml"
    config_yaml.write_text(yaml.safe_dump({"backends": LMSTUDIO}), encoding="utf-8")
    code, out, _ = run_main(capsys, "decryptor", "init", "--config", str(config_yaml))
    assert code == 0, out
    raw = paths.read_json(paths.home("worker") / "config.json")
    assert raw["backends"] == FOLLOW_GATEWAY
    assert "openai http://127.0.0.1:1235" in out


def test_init_for_another_computer_sets_backend_and_gateway(capsys):
    code, out, err = run_main(capsys, "decryptor", "init", "--backend-type", "lmstudio",
                              "--backend-url", "http://127.0.0.1:1234/v1",
                              "--gateway-url", "wss://api.example.test/secret/worker/ws")
    assert code == 0, err
    raw = paths.read_json(paths.home("worker") / "config.json")
    assert raw["backends"] == [{"kind": "openai", "base_url": "http://127.0.0.1:1234"}]
    assert raw["gateway_url"] == "wss://api.example.test/secret/worker/ws"
    assert "secret" not in out  # the gate is not printed back
    # an existing file: --follow-gateway rewrites only the backends
    code, out, _ = run_main(capsys, "decryptor", "init", "--follow-gateway")
    raw = paths.read_json(paths.home("worker") / "config.json")
    assert raw["backends"] == FOLLOW_GATEWAY and raw["gateway_url"].startswith("wss://")
    # a non-loopback backend is refused (the decryptor's rule)
    code, _, err = run_main(capsys, "decryptor", "init", "--backend-type", "ollama",
                            "--backend-url", "http://192.168.1.5:11434")
    assert code == 1 and "迴圈位址" in err


def test_run_with_gateway_backends_but_no_config_yaml(capsys, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    run_main(capsys, "decryptor", "init", "--follow-gateway")
    code, _, err = run_main(capsys, "decryptor", "run")
    assert code == 1 and "config.yaml" in err


# --------------------------------------------------------------------------- built-in reloads
async def test_built_in_decryptor_reloads_when_config_yaml_changes(tmp_path, capsys):
    from llmop.app import build_state
    from llmop.node import Node

    from test_node import FakeTunnel, make_config

    run_main(capsys, "decryptor", "init", "--follow-gateway")
    dead = free_port()  # nothing listens here: the decryptor connects with 0 models
    cfg = make_config(tmp_path, roles=["gateway", "decryptor"], backends=[
        {"name": "lm", "type": "lmstudio", "base_url": f"http://127.0.0.1:{dead}"}])
    state = build_state(cfg)
    lines: list[str] = []
    node = Node(cfg, state=state, tunnels=False, out=lines.append, tunnel_factory=FakeTunnel)
    await node.start()
    try:
        ctl = node.decryptor
        assert ctl.status()["backend_source"] == "gateway"
        assert ctl.status()["backends"] == [{"kind": "openai", "base_url": f"http://127.0.0.1:{dead}"}]
        for _ in range(200):
            if state.hub.workers:
                break
            await asyncio.sleep(0.05)
        assert len(state.hub.workers) == 1
        assert any("Decryptor  : built in" in line for line in lines)

        # config.yaml's backend changes (admin page) -> the decryptor follows, no restart
        other = free_port()
        state.holder.set(make_config(tmp_path, roles=["gateway", "decryptor"], listeners={
            "local": cfg.listeners.local, "public": cfg.listeners.public}, backends=[
            {"name": "o", "type": "ollama", "base_url": f"http://127.0.0.1:{other}"}]))
        ctl.sync()
        assert ctl.status()["backends"] == [{"kind": "ollama", "base_url": f"http://127.0.0.1:{other}"}]
        assert ctl.status()["restarts"] == 1
        assert any("reloaded" in line for line in lines)

        # the 0-model problem is printed once, in plain ASCII
        node._problems_at = -1e9
        node.check_decryptor()
        warn = [line for line in lines if "0 models" in line]
        assert len(warn) == 1 and warn[0].isascii()
        node._problems_at = -1e9
        node.check_decryptor()
        assert len([line for line in lines if "0 models" in line]) == 1

        # roles without the decryptor -> it stops
        state.holder.set(make_config(tmp_path, listeners={
            "local": cfg.listeners.local, "public": cfg.listeners.public}))
        ctl.sync()
        assert not ctl.running and ctl.status()["state"] == "off"
    finally:
        await node.stop()


def test_llmop_init_sets_up_the_built_in_decryptor(tmp_path, capsys):
    from llmop import cli
    from llmop.config import load_config

    path = tmp_path / "config.yaml"
    code = cli.main(["--config", str(path), "init", "--admin-password", "long-enough-1",
                     "--backend-type", "lmstudio", "--backend-url", "http://127.0.0.1:1235"])
    out = capsys.readouterr().out
    assert code == 0
    cfg = load_config(path)
    assert cfg.roles == ["gateway", "worker"]
    assert "roles: [gateway, decryptor]" in path.read_text(encoding="utf-8")  # comments kept
    home = paths.home("worker")
    assert paths.read_json(home / "config.json")["backends"] == FOLLOW_GATEWAY
    from llmop.worker.keystore import load_keys

    assert f"fingerprint: {load_keys(home / 'keys.json').current} " in out

    path2 = tmp_path / "plain.yaml"
    assert cli.main(["--config", str(path2), "init", "--admin-password", "long-enough-1",
                     "--no-decryptor"]) == 0
    assert load_config(path2).roles == ["gateway"]
