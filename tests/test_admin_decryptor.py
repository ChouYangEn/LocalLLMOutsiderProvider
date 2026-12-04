"""Admin API for the decryptor card and the public link card (docs/ADMIN_API.md)."""

from __future__ import annotations

import time

import pytest
import yaml
from conftest import FakeLLM, FakeNetwork
from fastapi.testclient import TestClient
from test_admin_api import API, FakeTunnel, _raw, err, login

from llmop import crypto, paths
from llmop.app import build_state, create_app
from llmop.config import load_config
from llmop.protocol import b64u_encode
from llmop.store import Store

pytest.importorskip("cryptography")


@pytest.fixture
def stack(tmp_path):
    net = FakeNetwork({"ollama.test": FakeLLM("ollama")})
    path = tmp_path / "config.yaml"
    raw = _raw()
    raw["server"] = {"data_dir": str(tmp_path / "data")}
    raw["backends"] = [{"type": "lmstudio", "base_url": "http://127.0.0.1:1235"}]
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    st = build_state(load_config(path), store=Store(":memory:"), transport=net.transport,
                     tunnel_factory=FakeTunnel)
    return st, TestClient(create_app(state=st)), path


def sig_key() -> str:
    return b64u_encode(crypto.public_raw(crypto.generate_signing_key()))


def test_status_has_the_decryptor_card_and_problems(stack):
    st, c, _ = stack
    h = login(c)
    d = c.get(API + "/status?probe=0").json()["decryptor"]
    assert d["name"] == "decryptor" and d["name_zh"] == "解密端"
    assert d["available"] is True and d["online"] == [] and d["problems"] == []
    assert d["built_in"]["enabled"] is False
    assert d["gateway_backends"] == [{"kind": "openai", "base_url": "http://127.0.0.1:1235"}]

    r = c.post(API + "/keys", headers=h, json={"name": "enc", "encryption": "required",
                                                "sig_public_key": sig_key()})
    assert r.status_code == 201, r.text
    st.started_at = time.time() - 120  # past the "just started" grace
    d = c.get(API + "/decryptor").json()["decryptor"]
    assert d["encrypted_keys"] == 1
    [p] = d["problems"]
    assert p["code"] == "no_decryptor" and p["level"] == "crit" and p["action"] == "enable"


def test_enable_follow_and_disable_the_built_in_decryptor(stack):
    st, c, path = stack
    h = login(c)
    err(c.post(API + "/decryptor", json={"action": "enable"}), 403, "csrf_failed")
    err(c.post(API + "/decryptor", headers=h, json={"action": "explode"}), 400, "invalid_field")
    err(c.post(API + "/decryptor", headers=h, json={"action": "restart"}), 409, "no_node")

    r = c.post(API + "/decryptor", headers=h, json={"action": "enable"})
    assert r.status_code == 200, r.text
    assert r.json()["decryptor"]["built_in"]["enabled"] is True
    assert "decryptor" in yaml.safe_load(path.read_text(encoding="utf-8"))["roles"]
    assert st.config.roles == ["gateway", "worker"]
    home = paths.home("worker")
    assert (home / "keys.json").exists()
    assert paths.read_json(home / "config.json")["backends"] == "gateway"

    # a hand-edited backend list -> one click back to "follow config.yaml"
    raw = paths.read_json(home / "config.json")
    raw["backends"] = [{"kind": "ollama", "base_url": "http://127.0.0.1:11434"}]
    paths.write_json(home / "config.json", raw)
    assert c.post(API + "/decryptor", headers=h, json={"action": "follow_gateway"}).status_code == 200
    assert paths.read_json(home / "config.json")["backends"] == "gateway"

    r = c.post(API + "/decryptor", headers=h, json={"action": "disable"})
    assert r.status_code == 200 and st.config.roles == ["gateway"]
    assert r.json()["decryptor"]["built_in"]["enabled"] is False


def test_restart_needed_lists_start_only_settings(stack):
    st, c, _ = stack
    login(c)
    assert c.get(API + "/status?probe=0").json()["config"]["restart_needed"] == []
    st.boot = {"listeners": {"local": 1111, "public": st.config.listeners.public},
               "data_dir": str(st.config.data_path)}
    need = c.get(API + "/status?probe=0").json()["config"]["restart_needed"]
    assert need == [{"setting": "listeners.local", "running": 1111,
                     "configured": st.config.listeners.local}]


def test_public_link_changes_are_flagged_until_copied(stack):
    st, c, _ = stack
    h = login(c)
    err(c.post(API + "/tunnel/link-copied", headers=h, json={}), 409, "no_public_link")
    t = c.post(API + "/tunnel", json={"enabled": True}, headers=h).json()["tunnel"]
    assert t["link"] == {"changed_at": None, "previous_host": None, "host_changed": False,
                         "copied": False, "needs_resend": False}
    t = c.post(API + "/tunnel/link-copied", headers=h, json={}).json()["tunnel"]
    assert t["link"]["copied"] is True

    # the quick tunnel came back with another host name (cloudflared restarted)
    st.tunnels["api"].url = "https://fake-2.trycloudflare.com"
    t = c.get(API + "/status?probe=0").json()["tunnel"]
    assert t["link"]["needs_resend"] is True and t["link"]["host_changed"] is True
    assert t["link"]["previous_host"] == "fake-1.trycloudflare.com" and t["link"]["changed_at"]
    t = c.post(API + "/tunnel/link-copied", headers=h, json={}).json()["tunnel"]
    assert t["link"]["needs_resend"] is False and t["link"]["copied"] is True

    # a path rotation also counts; the store never keeps the link itself
    c.post(API + "/tunnel/rotate", headers=h, json={})
    t = c.get(API + "/status?probe=0").json()["tunnel"]
    assert t["link"]["needs_resend"] is True and t["link"]["host_changed"] is False
    for key in ("api_link_seen", "api_link_shared"):
        assert st.api_link.gate not in (st.store.kv_get(key) or [""])[0]


def test_settings_tell_where_the_decryptor_config_is(stack):
    _, c, _ = stack
    login(c)
    s = c.get(API + "/settings").json()
    assert s["decryptor_config_path"].replace("\\", "/").endswith("worker/config.json")


def test_admin_page_uses_the_new_endpoints_and_name():
    from pathlib import Path

    static = Path(__file__).resolve().parents[1] / "src" / "llmop" / "web" / "static"
    conn = (static / "page-connection.js").read_text(encoding="utf-8")
    keys = (static / "page-keys.js").read_text(encoding="utf-8")
    settings = (static / "page-settings.js").read_text(encoding="utf-8")
    assert '"/tunnel/link-copied"' in conn and '"/decryptor"' in conn and "TERMS" in conn
    assert '"/decryptor"' in keys and "sigProblem" in keys
    import re

    for text in (conn, keys, settings):  # people never see the old vague name
        literals = re.findall(r'"([^"\n]*)"|`([^`]*)`', text)
        shown = [re.sub(r"\$\{[^}]*\}", "", a or b) for a, b in literals]  # drop ${code}
        visible = [t for t in shown if re.search(r"worker", t, re.I)
                   and not re.fullmatch(r"(#/settings)?/workers(/.*)?|workers", t)]
        assert visible == [], visible
