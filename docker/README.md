# llmop in Docker

On Windows the simplest way is **without Docker**: `scripts\windows\Setup.bat`, then
`Start.bat` (admin page with the tunnel switch). Use Docker when you want Ollama / vLLM
in containers too, or run on a Linux server.

## Pick one compose file

| File | What runs in Docker | Backend URL in `config/config.yaml` |
|---|---|---|
| `compose.host-ollama.yml` | llmop only; Ollama is installed on Windows | `http://host.docker.internal:11434` |
| `compose.ollama.yml` | llmop + Ollama | `http://ollama:11434` |
| `compose.vllm.yml` | llmop + vLLM (NVIDIA GPU required) | `http://vllm:8000` |

## How it runs

The container runs the same single `llmop serve` as on Windows: the admin page + local
`/v1` on `127.0.0.1:8781` and the public API on `127.0.0.1:8782`, **inside the
container**. Both listeners only ever bind 127.0.0.1 (the admin listener also refuses
anything that is not a direct loopback connection), so no port is published and the
admin page cannot be opened from outside the container. The image contains
`cloudflared`; when you switch the tunnel on, llmop starts it and it points at the
public API only (which always needs an API key). Everything the admin page does is
also an `llmop` command, run in the container with `docker compose exec`.

## First time (run inside this `docker` folder)

```bat
copy config.docker.example.yaml config\config.yaml
docker compose -f compose.ollama.yml run --rm --no-deps llmop hash-password
```

Paste the printed hash into `config\config.yaml` as the admin `password_hash`
(and pick the matching `backends:` entry, and `model:`), then:

```bat
docker compose -f compose.ollama.yml up -d --build
docker compose -f compose.ollama.yml exec ollama ollama pull qwen3.5:9b
```

## Every day

```bat
set C=docker compose -f compose.ollama.yml exec llmop llmop
%C% create-key "laptop agent"     the key is printed once - give it to the user
%C% keys                          list keys (set-key / revoke-key change them)
%C% tunnel on                     public https address on (tunnel off: off; remembered)
%C% tunnel show-api               the public base URL to give the user (with the key)
%C% usage                         usage per key and cooldowns
```

(Linux shell: `C="docker compose -f compose.ollama.yml exec llmop llmop"; $C keys`.)

## Good to know

- Nothing is published; Ollama / vLLM are not published either. The internet reaches
  llmop only through the tunnel, and only the public API.
- `config\config.yaml` is mounted read-only and re-read automatically when you edit it
  (backends, model, limits, queue). Tunnel mode/token: the `tunnel:` section.
- Keys, sessions and usage live in the `llmop-data` volume; models in `ollama-models` /
  `hf-cache`. `docker compose ... down` keeps them; `down -v` deletes them.
- Settings such as `TZ`, `VLLM_MODEL`, `HF_TOKEN`, `VLLM_API_KEY` go in `docker\.env`.
- GPU: Docker Desktop with the WSL 2 backend and a current NVIDIA driver; uncomment the
  `deploy:` block in `compose.ollama.yml`.
- Any llmop command works through the container, e.g.
  `docker compose -f compose.ollama.yml run --rm --no-deps llmop check`.
