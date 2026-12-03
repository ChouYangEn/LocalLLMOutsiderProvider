"""Tests for the core modules: config, security, store, quota, auth helpers."""

from __future__ import annotations

import os
import time

import pytest
import yaml

from llmop import security
from llmop.config import ConfigError, ConfigHolder, load_config, model_allowed, parse_config
from llmop.quota import QuotaDenied, QuotaManager, custom_limits, queue_tier
from llmop.store import Store, UsageEvent

FAST_HASH = security.hash_password("pw", n=2**10)
T0 = 1_800_000_000.0


def make_cfg(**tier):
    """Config whose default tier ("standard") has exactly ``tier`` (others unlimited)."""
    base = {"requests_per_minute": 0, "max_concurrent": 0,
            "input_tokens_per_window": 0, "output_tokens_per_window": 0}
    return parse_config({"admin": {"password_hash": FAST_HASH},
                         "limits": {"window_hours": 5, "tiers": {"standard": {**base, **tier}}}})


# ------------------------------------------------------------------ config
def test_example_config_parses():
    from pathlib import Path
    import llmop
    cfg = load_config(Path(llmop.__file__).parent / "examples" / "config.example.yaml")
    assert cfg.backends[0].type == "ollama"
    assert cfg.limits.default_tier == "standard"
    assert set(cfg.limits.tiers) >= {"light", "standard", "vip", "unlimited"}
    assert cfg.listeners.local == 8781 and cfg.listeners.public == 8782


def test_default_tiers_are_sized_for_agents():
    cfg = parse_config({})
    std = cfg.tier("standard")
    assert std.input_tokens_per_window == 8_000_000
    assert std.output_tokens_per_window == 600_000
    assert std.requests_per_minute == 30 and std.max_concurrent == 2
    assert cfg.tier("unlimited").input_tokens_per_window == 0
    assert cfg.limits.window_seconds == 5 * 3600
    assert cfg.tier("nope") == std  # unknown tier falls back to the default tier


def test_tiers_merge_with_defaults():
    cfg = parse_config({"limits": {"tiers": {"light": {"requests_per_minute": 3},
                                              "team": {"input_tokens_per_window": 5}}}})
    assert cfg.tier("light").requests_per_minute == 3
    assert cfg.tier("light").input_tokens_per_window == 2_000_000  # kept from default
    assert cfg.tier("team").input_tokens_per_window == 5


def test_legacy_keys_are_ignored_with_a_warning():
    cfg = parse_config({"accounts": {"admin": {"password_hash": FAST_HASH, "role": "admin"}},
                        "default_quota": {"tokens_per_day": 5},
                        "tunnels": {"api": {"enabled": True, "mode": "quick"}},
                        "listeners": {"public_api": 9000, "public_ui": 9001}})
    assert cfg.listeners.public == 9000
    assert cfg.warnings and any("accounts" in w for w in cfg.warnings)


@pytest.mark.parametrize("raw, msg", [
    ({"backends": [{"type": "nope"}]}, "type"),
    ({"server": {"bogus": 1}}, "server"),
    ({"backends": [{"type": "ollama"}, {"type": "ollama"}]}, "unique"),
    ({"limits": {"tiers": {"x": {"bogus": 1}}}}, "bogus"),
    ({"limits": {"tiers": {"x": {"priority": 9}}}}, "priority"),
    ({"limits": {"default_tier": "nope"}}, "default_tier"),
    ({"limits": {"window_hours": 0}}, "window_hours"),
    ({"bogus_top": 1}, "bogus_top"),
])
def test_config_errors(raw, msg):
    with pytest.raises(ConfigError, match=msg):
        parse_config(raw)


def test_backend_root_url_strips_v1():
    cfg = parse_config({"backends": [{"type": "vllm", "base_url": "http://h:8000/v1/"}]})
    assert cfg.backends[0].root_url == "http://h:8000"


def test_env_secret(monkeypatch):
    monkeypatch.setenv("MY_KEY", "abc")
    cfg = parse_config({"backends": [{"type": "vllm", "api_key": "env:MY_KEY"}]})
    assert cfg.backends[0].api_key == "abc"


def test_model_allowed():
    assert model_allowed("qwen3:8b", ["*"])
    assert model_allowed("qwen3:8b", ["qwen*"])
    assert model_allowed("llama3", ["llama3:latest"])
    assert model_allowed("llama3:latest", ["llama3"])
    assert not model_allowed("llama3", ["qwen*"])


def test_config_holder_reload_and_keeps_last_good(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump({"model": "a"}), encoding="utf-8")
    holder = ConfigHolder(load_config(p))
    assert holder.get().model == "a"
    p.write_text(yaml.safe_dump({"model": "b"}), encoding="utf-8")
    os.utime(p, (time.time() + 5, time.time() + 5))
    assert holder.get().model == "b"
    p.write_text("server: {bogus: 1}", encoding="utf-8")
    os.utime(p, (time.time() + 10, time.time() + 10))
    assert holder.get().model == "b"
    assert "bogus" in holder.last_error


def test_data_path_relative_to_config(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("server: {data_dir: ./d}\n", encoding="utf-8")
    assert load_config(p).data_path == tmp_path / "d"


# ------------------------------------------------------------------ security
def test_password_hash_roundtrip():
    h = security.hash_password("秘密", n=2**10)
    assert h.startswith("scrypt$1024$")
    assert security.verify_password("秘密", h)
    assert not security.verify_password("wrong", h)
    assert not security.verify_password("x", "garbage")


def test_api_key_format():
    k = security.new_api_key()
    assert k.startswith("sk-llop-") and security.looks_like_api_key(k)
    assert security.key_display(k).endswith(k[-4:])


# ------------------------------------------------------------------ store
def test_api_key_lifecycle():
    s = Store(":memory:")
    key, rec = s.create_api_key(name="laptop", note="n", tier="vip")
    assert s.find_api_key(key).id == rec.id
    assert (rec.name, rec.note, rec.tier, rec.state) == ("laptop", "n", "vip", "active")
    assert s.find_api_key(key + "x") is None
    s.update_api_key(rec.id, {"name": "desk", "disabled": True,
                              "limits": {"requests_per_minute": 3}})
    got = s.get_api_key(rec.id)
    assert (got.name, got.state, got.usable, got.limits) == (
        "desk", "disabled", False, {"requests_per_minute": 3})
    assert s.revoke_api_key(rec.id)
    assert s.find_api_key(key) is None
    assert s.get_api_key(rec.id).state == "revoked"
    assert s.list_api_keys() == []
    assert len(s.list_api_keys(include_revoked=True)) == 1


def test_expired_key_rejected():
    s = Store(":memory:")
    key, _ = s.create_api_key(expires_at=time.time() - 1)
    assert s.find_api_key(key) is None


def test_sessions():
    s = Store(":memory:")
    sid, sess = s.create_session("alice", 60)
    assert s.get_session(sid).username == "alice"
    assert s.get_session("nope") is None
    s.delete_session(sid)
    assert s.get_session(sid) is None
    sid2, _ = s.create_session("alice", -1)
    assert s.get_session(sid2) is None


def test_usage_aggregation():
    s = Store(":memory:")
    now = time.time()
    s.record_usage(UsageEvent("alice", "chat.completions", "m1", "ollama", 10, 5, ts=now))
    s.record_usage(UsageEvent("alice", "chat.completions", "m2", "ollama", 1, 1, ts=now))
    s.record_usage(UsageEvent("bob", "chat.completions", "m1", "ollama", 100, 0, ts=now))
    assert s.tokens_since("alice", now - 10) == 17
    assert s.requests_since("alice", now - 10) == 2
    assert s.usage_summary(None, now - 10)["total"] == 117
    assert s.usage_by_model("alice", now - 10)[0]["model"] == "m1"
    assert len(s.usage_by_day("alice", now - 86400)) == 1
    assert s.usage_by_user(now - 10)[0]["username"] == "bob"
    assert len(s.recent_usage("alice")) == 2


def test_kv():
    s = Store(":memory:")
    assert s.kv_get("x") is None
    s.kv_set("x", "1")
    s.kv_set("x", "2")
    assert s.kv_get("x")[0] == "2"


# ------------------------------------------------------------------ quota
def test_unlimited_without_key():
    qm = QuotaManager(Store(":memory:"), make_cfg(requests_per_minute=1))
    for _ in range(3):
        lease = qm.acquire(None)
        assert lease.max_tokens is None
        lease.release()


def test_input_token_window_and_cooldown():
    t = [T0]
    s = Store(":memory:")
    qm = QuotaManager(s, make_cfg(input_tokens_per_window=100), clock=lambda: t[0])
    _, key = s.create_api_key(name="agent")
    s.record_usage(UsageEvent(key.id, "chat.completions", "m", "b", 60, 1, key_id=key.id, ts=T0 - 3600))
    qm.acquire(key).release()  # 60 < 100
    s.record_usage(UsageEvent(key.id, "chat.completions", "m", "b", 50, 1, key_id=key.id, ts=T0))
    with pytest.raises(QuotaDenied) as e:
        qm.acquire(key)
    assert e.value.code == "tokens_limit_exceeded" and e.value.status == 429
    # The 60 tokens from an hour ago leave the 5 h window in 4 h; then 50 < 100.
    assert e.value.retry_after == 4 * 3600
    st = qm.status(key)
    assert st["cooldown"]["active"] and st["cooldown"]["reason"] == "input_tokens"
    assert st["cooldown"]["until"] == pytest.approx(T0 + 4 * 3600, abs=1)
    assert st["usage"]["input_tokens"]["used"] == 110
    assert st["usage"]["input_tokens"]["remaining"] == 0
    t[0] += 4 * 3600 + 1
    qm.acquire(key).release()
    assert not qm.status(key)["cooldown"]["active"]


def test_output_tokens_and_requests_per_window():
    s = Store(":memory:")
    qm = QuotaManager(s, make_cfg(output_tokens_per_window=10, requests_per_window=5),
                      clock=lambda: T0)
    _, key = s.create_api_key(name="a")
    s.record_usage(UsageEvent(key.id, "chat.completions", "m", "b", 1, 10, key_id=key.id, ts=T0 - 10))
    with pytest.raises(QuotaDenied) as e:
        qm.acquire(key)
    assert e.value.reason == "output_tokens"
    _, key2 = s.create_api_key(name="b")
    for _ in range(5):
        s.record_usage(UsageEvent(key2.id, "chat.completions", "m", "b", 1, 1, key_id=key2.id, ts=T0 - 10))
    with pytest.raises(QuotaDenied) as e:
        qm.acquire(key2)
    assert e.value.reason == "requests_per_window" and e.value.code == "rate_limit_exceeded"


def test_rpm_and_concurrency():
    t = [T0]
    s = Store(":memory:")
    qm = QuotaManager(s, make_cfg(requests_per_minute=2, max_concurrent=1), clock=lambda: t[0])
    _, key = s.create_api_key(name="a")
    lease = qm.acquire(key)
    assert lease.max_concurrent == 1  # passed on to the scheduler
    assert qm.status(key)["running"] == 1
    lease.release()
    lease.release()  # idempotent
    assert qm.status(key)["running"] == 0
    qm.acquire(key).release()  # 2 requests in this minute (the first lease above + this)
    with pytest.raises(QuotaDenied) as e:
        qm.acquire(key)
    assert e.value.reason == "requests_per_minute" and 1 <= e.value.retry_after <= 60
    t[0] += 61
    qm.acquire(key).release()


def test_custom_limits_override_the_tier():
    s = Store(":memory:")
    qm = QuotaManager(s, make_cfg(input_tokens_per_window=100), clock=lambda: T0)
    _, key = s.create_api_key(name="a", limits={"input_tokens_per_window": 0,
                                                 "max_output_tokens": 50})
    lim = qm.limits(key)
    assert lim.input_tokens_per_window == 0 and lim.max_output_tokens == 50
    s.record_usage(UsageEvent(key.id, "chat.completions", "m", "b", 1000, 1, key_id=key.id, ts=T0))
    lease = qm.acquire(key)
    assert lease.max_tokens == 50
    lease.release()
    _, vip = s.create_api_key(name="v", tier="vip")
    assert qm.limits(vip).input_tokens_per_window == 30_000_000
    assert qm.status(vip)["tier"] == "vip"


def test_disabled_key_and_reset_usage():
    s = Store(":memory:")
    qm = QuotaManager(s, make_cfg(requests_per_window=1), clock=lambda: T0)
    _, key = s.create_api_key(name="a", disabled=True)
    with pytest.raises(QuotaDenied) as e:
        qm.acquire(key)
    assert (e.value.code, e.value.status) == ("key_disabled", 403)
    s.update_api_key(key.id, {"disabled": False})
    key = s.get_api_key(key.id)
    s.record_usage(UsageEvent(key.id, "chat.completions", "m", "b", 1, 1, key_id=key.id, ts=T0 - 5))
    with pytest.raises(QuotaDenied):
        qm.acquire(key)
    s.update_api_key(key.id, {"usage_reset_at": T0 - 1})
    qm.acquire(s.get_api_key(key.id)).release()  # the window starts at the reset


def test_quota_headers():
    s = Store(":memory:")
    qm = QuotaManager(s, make_cfg(requests_per_minute=10, input_tokens_per_window=100),
                      clock=lambda: T0)
    _, key = s.create_api_key(name="a")
    s.record_usage(UsageEvent(key.id, "chat.completions", "m", "b", 30, 10, key_id=key.id, ts=T0))
    h = qm.headers(key)
    assert h["x-ratelimit-limit-requests"] == "10"
    assert h["x-ratelimit-remaining-tokens"] == "70"


def test_queue_tier_and_custom_limits_parsing():
    assert [queue_tier(p) for p in (1, 2, 3, 4, 5)] == ["vip3", "vip2", "vip1", "normal", "guest"]
    assert custom_limits(None) is None
    assert custom_limits({"requests_per_minute": 5}) == {"requests_per_minute": 5}
    with pytest.raises(Exception):
        custom_limits({"bogus": 1})
