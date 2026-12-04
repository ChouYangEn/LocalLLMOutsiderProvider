# Admin API (v0.4.0a3)

The admin page is a static page served at `http://127.0.0.1:8781/` that talks only to
the JSON API described here. Everything the page can do goes through these endpoints,
so a new page can be built from this document alone.

- Base path: `/admin/api`, on the **local listener only** (`127.0.0.1:<listeners.local>`,
  default 8781). The public listener (the one the tunnel points at) does not serve the
  admin page or this API at all: `/admin/...` and `/<gate>/admin/...` give 404 there.
- There is one admin (the owner). No user accounts.
- Request and response bodies are JSON (`Content-Type: application/json`). Times are
  Unix timestamps in seconds (floats). Token counts are integers. `0` in a limit means
  "no limit".
- Static files: `GET /` returns `web/static/index.html`; `GET /static/<file>` serves
  the rest of `web/static/`. Pages are sent with
  `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; ...`,
  `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`, so the page must not use
  inline scripts or external resources.

## Errors

Every error has the same body:

```json
{"error": {"code": "invalid_field", "message": "'tier' must be one of [...] or null.", "field": "tier"}}
```

`field` appears only when one input field is at fault. It is the leaf name of that field
(e.g. `slots`, not `queue.slots`; for an unknown field, the first unknown name). `message` is English text you can
show as is. Branch on `code`:

| HTTP | code | When |
|---|---|---|
| 400 | `invalid_json` | Body is not JSON, or not a JSON object |
| 400 | `invalid_field` | A field has a bad value (see `field`); also bad query parameters |
| 400 | `unknown_field` | The body has a field this endpoint does not know (see `field`) |
| 400 | `invalid_config` | A settings change would make the config file invalid |
| 401 | `not_logged_in` | No valid session cookie |
| 401 | `bad_password` | Wrong password (login, password change) |
| 403 | `csrf_failed` | A write without the right `X-CSRF-Token` header |
| 404 | `not_found` | Unknown endpoint, key id or worker id |
| 409 | `password_not_set` | No admin password yet: run `llmop set-password` |
| 409 | `key_revoked` | Changing a revoked key |
| 409 | `no_config_file` | Saving settings/password when the server runs without a config file |
| 409 | `tunnel_unavailable` / `no_api_link` | The tunnel or public path is not available |
| 409 | `no_backend` | No backend configured |
| 413 | `request_too_large` | Body over 256 KiB |
| 415 | `unsupported_media_type` | A write whose Content-Type is not `application/json` |
| 429 | `too_many_attempts` | Too many failed logins (header `Retry-After`, seconds) |
| 502 | `tunnel_failed` / `backend_error` | cloudflared or the model backend failed |

## Login flow

1. `GET /admin/api/session` (no auth). If `password_set` is false, show
   "run `llmop set-password`" (the password is never set through the web).
2. `POST /admin/api/login` with `{"password": "..."}`. The response sets the
   `llmop_admin` cookie (HttpOnly, SameSite=Strict, Path=/) and returns a `csrf_token`.
3. Every request after that sends the cookie automatically. **Every non-GET request**
   must also send the header `X-CSRF-Token: <csrf_token>` and
   `Content-Type: application/json` (even bodies that are empty: send `{}`).
4. After a page reload, call `GET /admin/api/session` again to get `csrf_token`.
5. Any `401 not_logged_in` means the session ended: show the login form.

Sessions last `server.session_minutes` (default from config). Ten failed logins from one
IP within 15 minutes block further tries for that IP (`429`, `Retry-After`).

### GET /admin/api/session

No auth.

```json
{"logged_in": true, "csrf_token": "Zk3...", "expires_at": 1764800000.0,
 "password_set": true, "version": "0.4.0a3"}
```

When logged out: `logged_in: false`, `csrf_token: null`, `expires_at: null`.

### POST /admin/api/login

Request `{"password": "hunter22"}`. Response `200`:

```json
{"logged_in": true, "csrf_token": "Zk3...", "expires_at": 1764800000.0}
```

Errors: `401 bad_password`, `409 password_not_set`, `429 too_many_attempts`.

### POST /admin/api/logout

Response `{"logged_in": false}` (also when not logged in). Needs CSRF when a session exists.

### POST /admin/api/password

Request `{"current_password": "old", "new_password": "at-least-8"}`. Response `{"ok": true}`.
The new hash is written to the config file (`admin.password_hash`). Every other admin session
is logged out; the one that made the change stays. Errors:
`400 invalid_field` (new password under 8 characters), `401 bad_password`, `409 no_config_file`.

## Status and tunnel

### GET /admin/api/status

Query: `probe=0` skips asking the backend (faster; `backend.ok` is then `null`).

```json
{
  "version": "0.4.0a3", "now": 1764790000.0, "started_at": 1764780000.0, "uptime_seconds": 10000,
  "local": {"admin_url": "http://127.0.0.1:8781/", "base_url": "http://127.0.0.1:8781",
            "v1_url": "http://127.0.0.1:8781/v1", "keyless": true, "streaming": true},
  "public": {"listener": "http://127.0.0.1:8782",
             "base_url": "http://127.0.0.1:8782/<gate>", "v1_url": "http://127.0.0.1:8782/<gate>/v1",
             "streaming": true, "requires_api_key": true},
  "tunnel": {"enabled": true, "remembered": true, "status": "ready", "mode": "quick",
             "url": "https://abc.trycloudflare.com",
             "base_url": "https://abc.trycloudflare.com/<gate>",
             "v1_url": "https://abc.trycloudflare.com/<gate>/v1",
             "e2e_url": "https://abc.trycloudflare.com/<gate>/e2e/v1",
             "last_error": null, "started_at": 1764780001.0, "ready_at": 1764780005.0, "restarts": 0,
             "rotation": {"interval_seconds": 0, "grace_seconds": 600, "enabled": false,
                          "next_rotation_at": null, "created_at": 1764780000.0,
                          "old_link_valid_until": null, "now": 1764790000.0},
             "link": {"changed_at": null, "previous_host": null, "host_changed": false,
                      "copied": true, "needs_resend": false}},
  "backend": {"type": "ollama", "base_url": "http://127.0.0.1:11434", "model": "qwen3.5:9b",
              "backends": 1, "ok": true, "models": ["qwen3.5:9b"],
              "contexts": {"qwen3.5:9b": 32768}, "error": null},
  "queue": {"slots": 1, "running": 0, "waiting": 0},
  "encrypted_mode": {"available": true, "workers_online": 1},
  "decryptor": {"...": "see GET /admin/api/decryptor"},
  "config": {"path": "/home/me/llmop/config.yaml", "reload_error": null, "warnings": [],
             "restart_needed": []}
}
```

- `local.keyless`: the local `/v1` accepts calls without a key (`server.local_keyless`).
- `public.requires_api_key` is always true.
- `tunnel.status`: `off`, `starting`, `ready`, `error`, `stopped`.
  `tunnel.enabled` = running now; `tunnel.remembered` = the last on/off choice made on
  this page or with `llmop tunnel on|off` (`null` = never chosen; then `tunnel.enabled`
  in the config decides at start). URLs are `null` while the tunnel is off.
- `tunnel.rotation` (present when the public path is available): `interval_seconds`
  (0 = no automatic rotation), `grace_seconds`, `enabled` (= `interval_seconds > 0`),
  `next_rotation_at` (`null` when off), `created_at` (when the current path was made),
  `old_link_valid_until` (`null` unless the previous path still works), `now`.
- The full public link contains the secret path (`<gate>`); show it only on demand.
- `tunnel.link` (only while the tunnel is `ready`): has the public link changed since the
  admin last copied it (`POST /admin/api/tunnel/link-copied`)? `needs_resend` = a link
  was copied before and the current one differs (new quick-tunnel host, rotation);
  `host_changed` tells which; `previous_host` and `changed_at` describe the last change.
  Only a sha256 of the link is stored (kv `api_link_seen` / `api_link_shared`).
- `backend.contexts`: `{model: context_length}` as `/v1/models` reports it (LM Studio:
  the context the model is loaded with); `null` without a probe.
- `config.restart_needed`: settings that only take effect at start (`listeners.local`,
  `listeners.public`, `server.data_dir`) whose value in the file differs from what runs:
  `[{"setting", "running", "configured"}]`.
- `encrypted_mode` is kept for older pages; `decryptor` has the details.

### POST /admin/api/tunnel

Request `{"enabled": true}` or `{"enabled": false}`. Starts or stops cloudflared (it only
ever points at the public listener) and remembers the choice for the next start.
Response `{"tunnel": { ...same shape as status.tunnel... }}`. Errors:
`502 tunnel_failed` (cloudflared did not start; `message` says why), `409 tunnel_unavailable`.

### POST /admin/api/tunnel/rotate

Changes the secret path (and optionally the quick-tunnel host).
Request (both optional) `{"change_host": false, "grace_seconds": 600}`.

```json
{"rotated": true, "host_changed": false, "old_link_valid_until": 1764790600.0, "tunnel": {"...": "..."}}
```

### POST /admin/api/tunnel/link-copied

Request `{}`. The admin copied the public link (to give it to users); from now on
`status.tunnel.link.needs_resend` says when it changes. Response `{"tunnel": {...}}`.
`409 no_public_link` while the tunnel is not ready.

### PUT /admin/api/tunnel/rotation

Automatic rotation. Request `{"interval_seconds": 86400, "grace_seconds": 600}`
(`interval_seconds: 0` turns it off). Response `{"rotation": {...}}`, same shape as
`status.tunnel.rotation`.

## API keys

### The Key object

```json
{
  "id": "key_3f9a0c1d2e4b5a69", "name": "laptop agent", "note": "", "display": "sk-llop-...wxyz",
  "state": "active", "enabled": true,
  "tier": "standard", "effective_tier": "standard",
  "custom_limits": {"requests_per_minute": 10},
  "models": [],
  "limits": {"requests_per_minute": 10, "max_concurrent": 2,
             "input_tokens_per_window": 8000000, "output_tokens_per_window": 600000,
             "requests_per_window": 0, "max_output_tokens": 0, "priority": 3},
  "encryption": "optional", "sig_public_key": null, "sig_key_id": null,
  "created_at": 1764700000.0, "last_used_at": 1764789000.0, "expires_at": null,
  "revoked_at": null, "usage_reset_at": null,
  "quota": { "...": "KeyUsage, below" },
  "usage": {"window": {"requests": 12, "input": 1180000, "output": 21000, "total": 1201000, "errors": 0},
            "24h": {"...": "..."}, "7d": {"...": "..."}, "all": {"...": "..."}}
}
```

- `id` is `key_` + 16 hex characters. `display` is `sk-llop-...` + the last 4
  characters of the secret.
- `state`: `active` | `disabled` | `expired` | `revoked`.
- `tier`: the tier set on the key, or `null` = the default tier. `effective_tier` is what applies.
- `custom_limits`: per-key overrides (any subset of the limit fields) or `null`.
  `limits` = tier limits with the overrides applied: what is enforced.
- `models` (v0.4.0a2): the models this key may use, by the id clients send / see in
  `GET /v1/models` (aliases from `model_aliases` included; `name` and `name:latest` are the
  same). `[]` = **all models** (the default; every key created before 0.4.0a2 has `[]`
  and behaves exactly as before). See "Model allowlist" below.
- `encryption`: `optional` (plain `/v1` and `/e2e/v1` both work) or `required`
  (only the end-to-end encrypted path; needs `sig_public_key`, the client's Ed25519
  public key from `llmop client prepare`).
- `quota` is `null` for revoked keys. `usage.*.input/output` are token sums.
- The secret itself is shown **once**, in the create response.

### KeyUsage (`key.quota`)

```json
{
  "tier": "standard", "custom_limits": true,
  "limits": {"...": "same as key.limits"},
  "window": {"seconds": 18000, "since": 1764772000.0},
  "usage": {
    "input_tokens":  {"used": 8000000, "limit": 8000000, "remaining": 0},
    "output_tokens": {"used": 21000,   "limit": 600000,  "remaining": 579000},
    "requests":      {"used": 80,      "limit": 0,       "remaining": null},
    "requests_last_minute": {"used": 3, "limit": 30,     "remaining": 27}
  },
  "running": 1,
  "cooldown": {"active": true, "reason": "input_tokens", "retry_after": 1260, "until": 1764791260.0},
  "next_release_at": 1764790100.0
}
```

- `remaining` is `null` when the limit is 0 (none).
- `cooldown.active`: the next request will be refused. `reason`: `input_tokens`,
  `output_tokens`, `requests_per_window` or `requests_per_minute`. `retry_after`
  (seconds) and `until` (time) say when it lifts: the moment enough old usage leaves the
  rolling window. Show this as a countdown.
- `next_release_at`: when the oldest counted request leaves the window.
- `window.since` is the start of the window (later than `now - seconds` after a usage reset).

### GET /admin/api/keys

Query `include_revoked=1` to include revoked keys. Response `{"keys": [Key, ...]}`.

### POST /admin/api/keys

```json
{"name": "laptop agent", "note": "", "tier": "standard",
 "custom_limits": {"requests_per_minute": 10}, "models": ["qwen3.5:9b"],
 "encryption": "optional", "sig_public_key": null, "enabled": true, "expires_at": null}
```

Only `name` (1–60 characters) is required. `tier` must be a tier name from
`GET /tiers` or `null`. `encryption: "required"` needs `sig_public_key`.
Response `201`:

```json
{"key": {"...": "Key"}, "secret": "sk-llop-...."}
```

### GET /admin/api/keys/{id}

`{"key": Key}`. `404 not_found` for an unknown id.

### PATCH /admin/api/keys/{id}

Any subset of the create fields. `custom_limits: null` removes the overrides;
`models: []` (or `null`) allows all models again (`models` must be a JSON list: at most
100 names, blanks dropped, duplicates removed; anything else is `400 invalid_field`, `field: "models"`);
`enabled: false` makes every call with the key fail with `403 key_disabled`;
`tier: null` = default tier. Response `{"key": Key}`. A revoked key gives `409 key_revoked`.

### DELETE /admin/api/keys/{id}

Revokes the key (permanent; it stays in the list with `include_revoked=1`).
Response `{"key": Key}` with `state: "revoked"`.

### POST /admin/api/keys/{id}/reset-usage

Body `{}`. Starts the key's window fresh (usage before now no longer counts; history is
kept for charts). Ends any cooldown. Response `{"key": Key}`.

### GET /admin/api/keys/{id}/usage

Query `hours` (1–744, default 24) and `limit` (1–500, default 50).

```json
{"key": {"...": "Key"},
 "timeline": {"bucket_seconds": 3600,
              "points": [{"start": 1764784800, "requests": 4, "input": 400000, "output": 6000}]},
 "recent": [UsageEvent, ...]}
```

Buckets are an hour for `hours <= 72`, a day above. `start` is the bucket start (integer
Unix seconds, aligned to whole UTC hours / UTC days). Only buckets with at least one
request are listed, oldest first; fill the gaps with zeros when drawing.

### UsageEvent

```json
{"ts": 1764789000.0, "key_id": "key_3f9a0c1d2e4b5a69", "key_name": "laptop agent",
 "endpoint": "chat.completions", "model": "qwen3.5:9b", "status": "ok",
 "input_tokens": 98000, "output_tokens": 1500, "usage_source": "backend", "stream": true,
 "duration_ms": 41000, "client_ip": "127.0.0.1", "error": ""}
```

`key_id: null` = a key-less call on the local `/v1`. `endpoint`: `chat.completions`,
`completions` or `embeddings`. `error` is `""` when there was none. `status`: `ok`, `error`, `cancelled`.

### GET /admin/api/tiers

```json
{"window_hours": 5.0, "window_seconds": 18000, "default_tier": "standard",
 "tiers": {"light": {"requests_per_minute": 10, "...": "..."}, "standard": {}, "vip": {}, "unlimited": {}},
 "limit_fields": ["requests_per_minute", "max_concurrent", "input_tokens_per_window",
                  "output_tokens_per_window", "requests_per_window", "max_output_tokens", "priority"]}
```

Tiers are edited in the config file (`limits.tiers`); per-key changes go through `custom_limits`.

## Dashboard and usage

### GET /admin/api/dashboard

Query `hours` (timeline length, default 24).

```json
{
  "now": 1764790000.0, "window_seconds": 18000,
  "totals": {"window": Usage, "24h": Usage, "7d": Usage, "all": Usage},
  "keys": [{"key_id": "key_...", "name": "laptop agent", "state": "active",
            "effective_tier": "standard", "custom_limits": false, "encryption": "optional",
            "last_used_at": 1764789000.0, "quota": KeyUsage,
            "usage": {"window": Usage, "24h": Usage, "7d": Usage, "all": Usage}}],
  "local": {"window": Usage, "24h": Usage, "7d": Usage, "all": Usage},
  "cooldowns": 1,
  "timeline": {"bucket_seconds": 3600, "points": [...]},
  "queue": {"slots": 1, "running": 1, "waiting": 2,
            "keys": {"key_...": {"running": 1, "waiting": 1}}},
  "recent": [UsageEvent, ...],
  "local_subject": "local"
}
```

`Usage` = `{"requests", "input", "output", "total", "errors"}`. `timeline` has the same
shape as in `GET /keys/{id}/usage` (all keys). `recent` holds the 20 most recent events;
use `GET /usage/recent` for more. `totals` include key-less
local calls, which are also shown alone in `local`. `cooldowns` = number of keys in
cooldown now. In `queue.keys` the key-less local caller appears as `local_subject`.

### GET /admin/api/usage/recent

Query `limit` (1–500, default 50), `key_id` (optional). Response `{"events": [UsageEvent, ...]}`.

## Settings

### GET /admin/api/settings

```json
{
  "backend": {"type": "ollama", "base_url": "http://127.0.0.1:11434", "has_api_key": false, "max_concurrency": 1},
  "model": "qwen3.5:9b",
  "server": {"public_stream": true, "local_keyless": true, "session_minutes": 720},
  "queue": {"slots": 1, "max_length": 50, "max_per_key": 4},
  "limits": {"window_hours": 5.0, "default_tier": "standard"},
  "tunnel": {"mode": "quick", "enabled_at_start": false, "public_url": "", "cloudflared": "cloudflared", "has_token": false},
  "listeners": {"local": 8781, "public": 8782},
  "backend_types": ["ollama", "openai", "lmstudio", "..."],
  "config_path": "/home/me/llmop/config.yaml",
  "decryptor_config_path": "/home/me/.llmop/worker/config.json"
}
```

Secrets (backend API key, tunnel token) are never returned, only `has_*`.
`backend.max_concurrency` is read-only here (edit `backends[].max_concurrency` in the file).

### PATCH /admin/api/settings

Any subset of:

```json
{"backend": {"type": "ollama", "base_url": "http://127.0.0.1:11434"},
 "model": "qwen3.5:9b",
 "server": {"public_stream": true, "local_keyless": false, "session_minutes": 720},
 "queue": {"slots": 1, "max_length": 50, "max_per_key": 4},
 "limits": {"window_hours": 5, "default_tier": "standard"},
 "tunnel": {"mode": "quick", "enabled_at_start": false, "public_url": "", "cloudflared": "cloudflared"}}
```

Written to the config file (comments kept) and applied at once. Response: the new
settings (same shape as GET). Listener ports, the tunnel token, tiers and
`backend.max_concurrency` are edited in the file (sending `backend.max_concurrency`
gives `400 unknown_field`). Errors: `400 invalid_field` / `unknown_field` / `invalid_config`, `409 no_config_file`.

### GET /admin/api/backend/models

Query `type`, `base_url` (optional; default = the configured backend). Lists the models
of a backend, for a model picker. Response:

```json
{"type": "ollama", "base_url": "http://127.0.0.1:11434",
 "models": [{"id": "qwen3.5:9b", "loaded": true, "context_length": 32768}]}
```

`loaded` and `context_length` are `null` when the backend does not say.
`400 invalid_field` for a bad `type` / `base_url`; `502 backend_error` when the backend
cannot be reached.

### POST /admin/api/backend/load

Request `{"model": "qwen3.5:9b"}`. Asks the backend to load the model (where it supports
it). Response is the backend's result object. Errors: `400 invalid_field` (missing or bad `model`), `409 no_backend`,
`502 backend_error`.

## Decryptor (encrypted mode)

The decryptor (formerly "worker") holds the decryption key: it decrypts requests of
`encryption: required` keys, calls the model and encrypts the answer. On the same computer it
is built into `llmop serve` (`roles` has `decryptor`, old spelling `worker`). The API paths
below keep the old word `workers`.

### GET /admin/api/decryptor

```json
{"decryptor": {
  "name": "decryptor", "name_zh": "解密端", "available": true,
  "built_in": {"enabled": true, "running": true, "state": "running", "problem": null, "console": null,
               "backend_source": "gateway",
               "backends": [{"kind": "openai", "base_url": "http://127.0.0.1:1234"}],
               "config_path": "/home/me/.llmop/worker/config.json",
               "key_id": "AbCdEf0123456789xyzABC", "public_key": "base64url...",
               "worker_id": "w_...", "started_at": 1764780001.0, "restarts": 0},
  "online": [{"worker_id": "w_...", "name": "this computer", "models": ["example-model"],
              "key_ids": ["AbCdEf0123456789xyzABC"], "local": true, "built_in": true}],
  "encrypted_keys": 1,
  "gateway_backends": [{"kind": "openai", "base_url": "http://127.0.0.1:1234"}],
  "problems": []}}
```

- `built_in.state`: `off`, `starting`, `running`, `no_keys`, `bad_config`, `no_secure`,
  `no_gateway`. `backend_source`: `gateway` (config.json says `"backends": "gateway"`),
  `gateway_default` (the untouched old default, following config.yaml), `own`.
  `key_id` is the fingerprint users pin.
- `problems[]`: `{"level": "crit"|"warn", "code", "title", "detail", "console", "action"}`;
  codes `no_secure`, `built_in_no_keys`, `built_in_bad_config`, `built_in_no_gateway`,
  `no_decryptor`, `zero_models`, `model_missing`, `backend_differs`, `backend_skipped`;
  `action` is a button for `POST /admin/api/decryptor` (or `null`). `title`/`detail` are
  Chinese (the page), `console` English (the same line `llmop serve` prints).

### POST /admin/api/decryptor

Request `{"action": "enable" | "disable" | "follow_gateway" | "restart"}`.
`enable` creates the decryptor keys and a config.json that follows config.yaml (when
missing) and adds `decryptor` to `roles`; `disable` removes it from `roles`;
`follow_gateway` sets the config.json backends to `"gateway"`; `restart` restarts the
built-in decryptor. The node applies it at once. Response `{"decryptor": {...}}`.
Errors: `400 invalid_field`, `409 secure_missing`, `409 no_node` (restart without
`llmop serve`), `409 no_config_file`, `400 invalid_config`.

### Worker object (decryptors on other computers)

```json
{"id": "w_...", "name": "gpu box", "created_at": 1764700000.0, "last_seen_at": 1764789000.0,
 "revoked_at": null, "registered": true, "reg_expires_at": null, "online": true,
 "models": ["qwen3.5:9b"],
 "keys": [{"key_id": "AbCdEf0123456789xyzABC", "public_key": "base64url..."}]}
```

`keys[].key_id` is the decryptor fingerprint users pin (`llmop client add --fingerprint`).

- `GET /admin/api/workers` → `{"available": true, "workers": [Worker, ...]}`
- `POST /admin/api/workers` with `{"name": "gpu box"}` → `201`
  `{"worker": Worker, "registration_token": "..."}` (shown once; the worker uses it
  to register before `reg_expires_at`).
- `DELETE /admin/api/workers/{id}` → `{"worker": Worker}` (revoked, disconnected).

## Limits and cooldown

Every key gets a tier (`limits.tiers` in the config); the admin can override any field
per key with `custom_limits`. A limit of `0` means none.

| Tier | requests/min | concurrent | input tokens / 5 h | output tokens / 5 h | priority |
|---|---|---|---|---|---|
| light | 10 | 1 | 2,000,000 | 200,000 | 4 |
| **standard** (default) | 30 | 2 | 8,000,000 | 600,000 | 3 |
| vip | 60 | 4 | 30,000,000 | 2,000,000 | 2 |
| unlimited | 0 | 0 | 0 | 0 | 1 |

Other fields: `requests_per_window` (requests per window, default none),
`max_output_tokens` (caps `max_tokens` of one request, default none).

How the numbers were chosen:

- **Agent traffic is input-heavy.** A coding agent (Claude Code, Cline, Aider…) resends
  its whole context each turn: about **100K input tokens per request**, with only
  ~1–2K output tokens. So input and output are limited separately; one combined
  token limit would either starve agents or let chat users generate for hours.
- **A busy agent session sends 30–100 requests per hour**, i.e. 3–10M input tokens per
  hour at full speed. `standard` (8M input / 5 h) allows ~80 full-context requests per
  window: a solid working session, with cooldown before one key can monopolise the GPU
  all day. `light` (~20 requests) suits trying things out; `vip` (~300) is a heavy
  daily user.
- **Output is what costs GPU time.** A local GPU decodes ~30–60 tokens/s, so 5 hours
  of non-stop generation is ~0.5–1M tokens. `standard` gets 600K, about what the GPU can
  produce in that time for one user; reading a prompt (prefill) is many times faster,
  which is why input limits are ~13× larger.
- **Requests per minute** (10/30/60) stop runaway loops; agents rarely exceed a few per
  minute because each call takes seconds to tens of seconds.
- **Concurrency** (1/2/4) keeps one key from taking every queue slot; `priority` orders
  the queue (1 first).
- **The 5-hour rolling window** (`limits.window_hours`) matches a working session, and
  is what agent users already know from hosted plans: usage leaves the window 5 hours
  after it happened, so the cooldown is short and predictable.

Enforcement: the limit is checked before a request is admitted, and its real token
usage is recorded after it finishes (so the last request may go over the limit; the
next one waits). When a key is over a limit, `/v1` answers OpenAI-style:

```
HTTP/1.1 429
Retry-After: 1260
x-ratelimit-limit-tokens: 8000000
x-ratelimit-remaining-tokens: 0
{"error": {"message": "This key used its input-token limit for the current window; retry in ~1260s.",
           "type": "rate_limit_error", "code": "tokens_limit_exceeded"}}
```

Codes: `tokens_limit_exceeded` (input or output tokens), `rate_limit_exceeded`
(requests per minute or per window), `key_disabled` (403), `queue_full` / `queue_wait`
(429, the shared queue), `gateway_busy` (503). Successful responses carry the
`x-ratelimit-*` headers too (`*-tokens` refer to input tokens). The encrypted path
(`/e2e/v1`) uses the same limits and reports them as `quota_exceeded`. A key can see its
own state with `GET /v1/me`.

## Model allowlist (per key, v0.4.0a2)

Two server modes, chosen by `model` in config.yaml (Settings page "提供的模型"):

| | **Forced single model** (`model: qwen3.5:9b`, the default setup) | **Pass-through** (`model: ""`) |
|---|---|---|
| request `model` | ignored; every request goes to `config.model` | routed as sent (backend models, `<backend>/<model>`, `model_aliases`) |
| `GET /v1/models` | that one model, if the key may use it (else an empty list) | backend models + aliases, minus what the key may not use |
| key with `models: [...]` not containing `config.model` | every chat call `404 model_not_found` (the key has no usable model) | - |
| request without `model` | uses `config.model` | the key's **first** allowed model; a key with `models: []` still gets `400` (model required) |
| model not allowed | - | `404 model_not_found` (OpenAI shape, `param: "model"`; the message names only the requested model) |

- Keys with `models: []` are unrestricted in both modes (unchanged behaviour).
- The allowlist is checked **before** the quota: a refused call uses no tokens and no request.
- `GET /v1/models` and `GET /v1/models/{id}` need a valid key on the public listener,
  count toward the key's `requests_per_minute` (429 `rate_limit_exceeded` with `Retry-After`
  when over it) but never toward tokens or `requests_per_window`. They answer with
  `Cache-Control: private, max-age=30`. The object shape is OpenAI's:
  `{"object": "list", "data": [{"id", "object": "model", "created", "owned_by", "context_length"?}]}`.
- The key-less local `/v1` (admin) sees and may use every model.
- `GET /v1/me` → `models`: the key's allowlist (pass-through), or `[config.model]` / `[]`
  in forced mode.
- Encrypted `/e2e/v1`: `GET /e2e/v1/models` is filtered the same way; a chat request for a
  model outside the allowlist is refused with the protocol error `model_unavailable`.
  (The e2e listing does not count toward `requests_per_minute`.)
