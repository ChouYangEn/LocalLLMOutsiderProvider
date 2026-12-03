"""Tests for the v0.2 config sections (T-1): roles, model, usage, tiers, queue,
listeners, tunnels, accounts.*.tier / max_api_keys, local_account, and configedit."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from llmop import configedit
from llmop.config import ConfigError, TunnelSettings, default_tiers, load_config, parse_config

ROOT = Path(__file__).resolve().parents[1]

# A's config.example.yaml as it was before v0.2 (must keep loading unchanged).
OLD_EXAMPLE = """# LocalLLMOutsiderProvider (llmop) - example config
# Copy to config.yaml and edit:   copy config.example.yaml config.yaml   (Windows)
# The file is re-read automatically when it changes; no restart needed for
# accounts / quotas / backends.
# config.yaml is in .gitignore - never commit real password hashes.

server:
  host: 127.0.0.1          # keep 127.0.0.1; the tunnel connects locally. Docker sets 0.0.0.0.
  port: 8780
  data_dir: ./data         # SQLite file (keys, sessions, usage records) lives here
  public_url: ""           # fixed public URL (named tunnel / own domain). Empty = use quick tunnel URL
  session_minutes: 720     # web login lasts 12 hours
  cookie_secure: auto      # auto | always | never
  title: "Local LLM Outsider Provider"

# Local LLM servers behind the gateway. type: ollama | vllm | lmstudio | llamacpp | openai
# All are reached through their OpenAI-compatible /v1 API; Ollama also gets
# native extras (model listing from /api/tags, context length from /api/show).
backends:
  - name: ollama
    type: ollama
    base_url: http://127.0.0.1:11434   # in Docker compose: http://ollama:11434
    models: ["*"]                      # expose all models, or list e.g. ["qwen3.5:9b"]
    max_concurrency: 2                 # requests sent to this server at once (protect the GPU)
    timeout: 600                       # seconds without progress before giving up
    # Ollama's default context is small (4096 on many builds) and it SILENTLY drops
    # the start of long prompts. Ollama's /v1 API ignores per-request num_ctx, so set
    # it on the Ollama side: env OLLAMA_CONTEXT_LENGTH=8192 (or Modelfile num_ctx).
    context_size: 0                    # sent as options.num_ctx (best effort; see above)
  # - name: vllm
  #   type: vllm
  #   base_url: http://127.0.0.1:8000
  #   api_key: env:VLLM_API_KEY        # if vLLM was started with --api-key
  #   models: ["*"]

# Optional friendly names:  "model": "fast"  ->  qwen3.5:9b
model_aliases:
  # fast: qwen3.5:9b

# Applied to every account unless the account overrides a value. 0 = unlimited.
default_quota:
  tokens_per_day: 200000
  tokens_per_month: 3000000
  requests_per_minute: 20
  requests_per_day: 0
  max_concurrent: 2
  max_tokens_per_request: 4096

# Accounts. max_api_keys: 0 = this account cannot create API keys (web playground only).
# Create a password hash with:   llmop hash-password
# (or: python -m llmop hash-password)
accounts:
  admin:
    role: admin
    display_name: Owner
    password_hash: "REPLACE_ME_run_llmop_hash-password"
    quota:
      tokens_per_day: 0        # unlimited for the owner
      tokens_per_month: 0
  # friend1:
  #   role: user
  #   display_name: Friend
  #   password_hash: "scrypt$32768$8$1$...."
  #   models: ["qwen3.5:9b"]   # which models this account may use ("*" = all)
  #   max_api_keys: 3
  #   quota:
  #     tokens_per_day: 50000

# Cloudflare tunnel (needs cloudflared: winget install --id Cloudflare.cloudflared)
tunnel:
  enabled: false
  mode: quick              # quick = random https://xxx.trycloudflare.com (changes every start)
                           # named = your own domain, stable URL (needs token)
  cloudflared: cloudflared # path to cloudflared(.exe) if not on PATH
  token: ""                # mode: named -> env:CLOUDFLARE_TUNNEL_TOKEN
"""

HASH = "scrypt$x"


def acc(**extra):
    return {"password_hash": HASH, **extra}


def cfg_with(**raw):
    return parse_config(raw)


# ------------------------------------------------------------------ old files still load
def test_old_example_still_loads_with_defaults():
    cfg = parse_config(yaml.safe_load(OLD_EXAMPLE))
    assert cfg.tunnel.mode == "quick" and cfg.tunnel.enabled is False
    assert cfg.roles == ["gateway"]
    assert cfg.model == ""
    assert cfg.queue.slots == 6
    assert (cfg.listeners.local, cfg.listeners.public) == (8781, 8782)
    assert cfg.limits.tiers == default_tiers()
    # The old accounts / default_quota are ignored with one warning; the admin hash is
    # picked up from the old admin account so the owner can still log in.
    assert len(cfg.warnings) == 1 and "accounts" in cfg.warnings[0]
    assert cfg.admin.password_hash == "REPLACE_ME_run_llmop_hash-password"


def test_v02_config_still_loads():
    cfg = parse_config({
        "accounts": {"root": acc(role="admin"), "alice": acc(tier="vip1")},
        "local_account": "root",
        "usage": {"window_seconds": 5400},
        "tiers": {"normal": {"bucket": 1}},
        "listeners": {"local": 9001, "public_ui": 9002, "public_api": 9003},
        "tunnels": {"ui": {"enabled": True}, "api": {"enabled": True, "mode": "quick"}},
    })
    assert (cfg.listeners.local, cfg.listeners.public) == (9001, 9003)
    assert cfg.tunnel.enabled is True  # tunnels.api became the tunnel
    assert cfg.admin.password_hash == HASH  # from the first admin account
    assert cfg.limits.tiers == default_tiers()  # the v0.2 "tiers" are not per-key tiers


def test_empty_config_has_every_default():
    cfg = parse_config({})
    assert cfg.roles == ["gateway"] and cfg.model == "" and cfg.warnings == []
    q = cfg.queue
    assert (q.slots, q.max_length, q.max_per_account, q.fair_share_every) == (6, 30, 4, 6)
    assert q.max_wait_seconds == {"public": 300, "local": 600}
    lim = cfg.limits
    assert (lim.window_hours, lim.default_tier) == (5.0, "standard")
    assert list(lim.tiers) == ["light", "standard", "vip", "unlimited"]
    assert [lim.tiers[n].priority for n in lim.tiers] == [4, 3, 2, 1]
    assert cfg.server.local_keyless is True and cfg.admin.password_hash == ""


def test_new_example_loads_and_matches_the_defaults():
    cfg = load_config(ROOT / "config.example.yaml")
    assert cfg.limits == parse_config({}).limits
    assert cfg.queue == parse_config({}).queue
    assert cfg.listeners == parse_config({}).listeners
    assert cfg.tunnel == TunnelSettings()
    assert cfg.warnings == []


# ------------------------------------------------------------------ roles / model
def test_roles_load():
    assert cfg_with(roles=["gateway", "worker"]).roles == ["gateway", "worker"]
    assert cfg_with(roles="worker").roles == ["worker"]


@pytest.mark.parametrize("bad", [[], ["gateway", "gateway"], ["router"], {"a": 1}])
def test_roles_errors(bad):
    with pytest.raises(ConfigError, match="roles"):
        cfg_with(roles=bad)


def test_model_loads_and_errors():
    assert cfg_with(model=" qwen3.5:9b ").model == "qwen3.5:9b"
    with pytest.raises(ConfigError, match="model"):
        cfg_with(model=["a", "b"])


# ------------------------------------------------------------------ limits
def test_limits_load():
    lim = cfg_with(limits={"window_hours": 2.5, "default_tier": "team",
                           "tiers": {"team": {"requests_per_minute": 5, "priority": 2}}}).limits
    assert lim.window_seconds == 9000 and lim.default_tier == "team"
    assert lim.tiers["team"].requests_per_minute == 5 and lim.tiers["team"].input_tokens_per_window == 0
    assert "standard" in lim.tiers  # the defaults stay


@pytest.mark.parametrize("bad", [
    {"window_hours": -1},
    {"window_hours": "x"},
    {"default_tier": "nope"},
    {"tiers": {"x": {"requests_per_minute": -1}}},
    {"tiers": {"x": {"priority": 0}}},
    {"tiers": {"x": "fast"}},
    {"tiers": {"bad name!": {}}},
    {"bogus": 1},
])
def test_limits_errors(bad):
    with pytest.raises(ConfigError):
        cfg_with(limits=bad)


# ------------------------------------------------------------------ queue
def test_queue_loads():
    q = cfg_with(queue={"slots": 2, "max_length": 10, "max_per_account": 1,
                        "max_wait_seconds": {"public": 30}, "fair_share_every": 4}).queue
    assert (q.slots, q.max_length, q.max_per_account, q.fair_share_every) == (2, 10, 1, 4)
    assert q.max_wait_seconds == {"public": 30, "local": 600}


@pytest.mark.parametrize("bad", [
    {"slots": 0},
    {"max_length": "x"},
    {"max_per_account": 1.5},
    {"max_wait_seconds": {"lan": 10}},
    {"max_wait_seconds": {"public": 0}},
    {"max_wait_seconds": 60},
    {"priority": 1},
])
def test_queue_errors(bad):
    with pytest.raises(ConfigError, match="queue"):
        cfg_with(queue=bad)


# ------------------------------------------------------------------ listeners
def test_listeners_load():
    lst = cfg_with(listeners={"local": 9001, "public": 9003}).listeners
    assert (lst.local, lst.public) == (9001, 9003)
    assert cfg_with(listeners={"local": 9001}).listeners.public == 8782


@pytest.mark.parametrize("bad", [
    {"local": 0},
    {"local": 70000},
    {"local": "http"},
    {"local": 8782},  # same port as public
    {"lan": 8783},
    [8781],
])
def test_listeners_errors(bad):
    with pytest.raises(ConfigError, match="listeners"):
        cfg_with(listeners=bad)


# ------------------------------------------------------------------ tunnel
def test_tunnel_loads(monkeypatch):
    monkeypatch.setenv("LLMOP_TEST_TUNNEL_TOKEN", "tok")
    cfg = cfg_with(tunnel={"enabled": True, "mode": "named", "token": "env:LLMOP_TEST_TUNNEL_TOKEN",
                           "public_url": "https://llm.example.com/"})
    assert cfg.tunnel.mode == "named" and cfg.tunnel.token == "tok"
    assert cfg.tunnel.public_url.rstrip("/") == "https://llm.example.com"


@pytest.mark.parametrize("bad", [{"mode": "fast"}, {"port": 1}, "quick"])
def test_tunnel_errors(bad):
    with pytest.raises(ConfigError, match="tunnel"):
        cfg_with(tunnel=bad)


# ------------------------------------------------------------------ configedit (copied from cli.py)
def test_configedit_keeps_comments_and_validates(tmp_path):
    text = (ROOT / "config.example.yaml").read_text(encoding="utf-8")
    new, kept = configedit.set_values(text, {("limits", "window_hours"): 3,
                                             ("server", "local_keyless"): False,
                                             ("model",): "qwen3.5:9b"})
    assert kept and "# Per-key limits." in new
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    cfg = configedit.save_values(path, {("limits", "window_hours"): 3, ("model",): "m1"})
    assert cfg.limits.window_hours == 3 and cfg.model == "m1"
    again = load_config(path)
    assert again.limits.window_hours == 3 and again.model == "m1"
    assert "# Per-key limits." in path.read_text(encoding="utf-8")


def test_configedit_errors_are_config_errors(tmp_path):
    with pytest.raises(ConfigError, match="invalid config"):
        configedit._validate_text("queue: {slots: 0}\n", tmp_path / "config.yaml")
    with pytest.raises(ConfigError, match="top level"):
        configedit.edit_config_text("- a\n", lambda t: None, lambda raw: raw)


def test_configedit_set_llm_backend_and_model_keep_comments(tmp_path):
    text = (ROOT / "config.example.yaml").read_text(encoding="utf-8")
    new, kept = configedit.set_llm_backend(text, "lmstudio", "http://localhost:1235", "qwen3.5-9b@q6_k")
    assert kept and "# Per-key limits." in new and "model: qwen3.5-9b@q6_k" in new
    cfg = configedit._validate_text(new, tmp_path / "config.yaml")
    b = cfg.backends[0]
    assert (b.type, b.name, b.base_url, cfg.model) == ("lmstudio", "lmstudio", "http://localhost:1235",
                                                       "qwen3.5-9b@q6_k")
    # model=None leaves the model alone; a model with a slash is quoted
    again, kept = configedit.set_llm_backend(new, "vllm", "http://127.0.0.1:8000")
    assert kept and "model: qwen3.5-9b@q6_k" in again
    again, kept = configedit.set_llm_backend(again, "vllm", "http://127.0.0.1:8000", "qwen/qwen3.8-27b")
    assert configedit._validate_text(again, tmp_path / "c.yaml").model == "qwen/qwen3.8-27b"


def test_configedit_set_model_appends_when_missing():
    new, kept = configedit.edit_config_text("backends: []\n", lambda t: configedit._text_set_model(t, "m1"),
                                            lambda r: configedit._raw_set_model(r, "m1"))
    assert kept and new == "backends: []\nmodel: m1\n"
