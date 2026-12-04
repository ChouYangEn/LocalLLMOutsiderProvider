"""LM Studio's own model list: which models are loaded and with what context.

LM Studio's OpenAI-compatible ``/v1/models`` only gives ids. Its native REST API knows
more; this module asks it (short timeout, never fatal) for:

* ``GET /api/v1/models`` (newer LM Studio): ``models[].loaded_instances[].config.context_length``
  - the context the model was *loaded* with;
* else ``GET /api/v0/models`` (older): ``data[]`` with ``state == "loaded"`` and
  ``loaded_context_length``.

Used by the ``lmstudio`` backend adapter (so ``/v1/models`` can report ``context_length``)
and by the admin page's model list (:mod:`llmop.backends.probe`). Field names are as
documented by LM Studio; checked against real servers only through the admin page so
far (see docs/design/20261204-decryptor-config-and-ui.md, section 9).
"""

from __future__ import annotations

from typing import Any

import httpx

NATIVE_TIMEOUT = httpx.Timeout(2.0, connect=1.0)


def _pos_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def parse_v1(data: Any) -> list[dict]:
    """``/api/v1/models`` → ``[{"id", "loaded", "context_length", "max_context_length"}]``
    (``context_length`` = the loaded context, None when not loaded)."""
    out: list[dict] = []
    models = data.get("models") if isinstance(data, dict) else None
    for m in models if isinstance(models, list) else []:
        if not isinstance(m, dict) or m.get("type") == "embedding":
            continue
        key = m.get("key") if isinstance(m.get("key"), str) else m.get("id")
        instances = [i for i in m.get("loaded_instances") or [] if isinstance(i, dict)]
        ctx = None
        ids = [key] if isinstance(key, str) and key else []
        for inst in instances:
            config = inst.get("config") if isinstance(inst.get("config"), dict) else {}
            ctx = ctx or _pos_int(config.get("context_length"))
            if isinstance(inst.get("id"), str) and inst["id"] and inst["id"] not in ids:
                ids.append(inst["id"])
        for mid in ids:
            out.append({"id": mid, "loaded": bool(instances), "context_length": ctx,
                        "max_context_length": _pos_int(m.get("max_context_length"))})
    return out


def parse_v0(data: Any) -> list[dict]:
    """``/api/v0/models`` → same shape as :func:`parse_v1`."""
    out: list[dict] = []
    items = data.get("data") if isinstance(data, dict) else None
    for m in items if isinstance(items, list) else []:
        if not isinstance(m, dict) or m.get("type") in ("embeddings", "embedding"):
            continue
        if not isinstance(m.get("id"), str) or not m["id"]:
            continue
        loaded = m.get("state") == "loaded"
        out.append({"id": m["id"], "loaded": loaded,
                    "context_length": _pos_int(m.get("loaded_context_length")) if loaded else None,
                    "max_context_length": _pos_int(m.get("max_context_length"))})
    return out


async def native_models(client: httpx.AsyncClient, root: str, headers: dict | None = None,
                        timeout: httpx.Timeout | float = NATIVE_TIMEOUT) -> list[dict] | None:
    """Ask ``/api/v1/models``, then ``/api/v0/models``. None when neither answers
    usefully (older LM Studio, not LM Studio, timeout): the caller keeps what it has."""
    for path, parse in (("/api/v1/models", parse_v1), ("/api/v0/models", parse_v0)):
        try:
            resp = await client.get(root.rstrip("/") + path, headers=headers or {}, timeout=timeout)
            if resp.status_code >= 400:
                continue
            rows = parse(resp.json())
        except (httpx.HTTPError, ValueError):
            continue
        if rows:
            return rows
    return None


def loaded_contexts(rows: list[dict] | None) -> dict[str, int]:
    """``{model id: loaded context}`` (only loaded models with a known context)."""
    return {r["id"]: r["context_length"] for r in rows or [] if r.get("context_length")}
