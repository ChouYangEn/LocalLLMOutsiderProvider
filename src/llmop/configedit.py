"""Comment-preserving edits of ``config.yaml``.

Used by the admin API (settings, admin password) and the CLI (``init``,
``set-password``). :func:`save_values` is the one-call entry point: set a few
``section.key`` values, keep the operator's comments when possible, validate the
result and write it atomically.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import shutil
from pathlib import Path
from typing import Callable

import yaml

from .config import Config, ConfigError, parse_config

log = logging.getLogger(__name__)


# PyYAML drops comments when it writes a file, and config.yaml is mostly comments for
# the operator. So edits are done on the text, then verified by parsing the result:
# the edit is kept only if the parsed YAML equals the parsed original with the
# intended change applied. Otherwise we fall back to a plain YAML dump (comments lost).


def _split_lines(text: str) -> tuple[list[str], str, bool]:
    bom = text.startswith("﻿")
    if bom:
        text = text[1:]
    nl = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n").split("\n"), nl, bom


def _join_lines(lines: list[str], nl: str, bom: bool) -> str:
    return ("﻿" if bom else "") + nl.join(lines)


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_content(line: str) -> bool:
    s = line.strip()
    return bool(s) and not s.startswith("#")


def _find_top_section(lines: list[str], key: str) -> tuple[int, int, str] | None:
    """``(header_index, end_index_exclusive, rest_of_header_line)`` of ``key:``."""
    pat = re.compile(rf"^{re.escape(key)}\s*:(.*)$")
    for i, line in enumerate(lines):
        m = pat.match(line)
        if not m:
            continue
        end = len(lines)
        for j in range(i + 1, len(lines)):
            s = lines[j]
            if s and not s[0].isspace() and not s.startswith("#"):
                end = j
                break
        return i, end, m.group(1)
    return None


def _yaml_scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_yaml_scalar(v) for v in value) + "]"
    s = str(value)
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.@-]*", s):
        try:
            if yaml.safe_load(s) == s:
                return s
        except yaml.YAMLError:
            pass
    return json.dumps(s, ensure_ascii=False)


def _entry_lines(entry: dict, indent: int) -> list[str]:
    pad = " " * indent
    out: list[str] = []
    for key, val in entry.items():
        if isinstance(val, dict):
            out.append(f"{pad}{key}:")
            out.extend(_entry_lines(val, indent + 2))
        elif key == "password_hash":
            out.append(f"{pad}{key}: {json.dumps(str(val))}")
        else:
            out.append(f"{pad}{key}: {_yaml_scalar(val)}")
    return out


_SCALAR_RE = r"(\"[^\"]*\"|'[^']*'|[^#\s][^#]*?|)"


def _text_set_value(text: str, path: tuple[str, ...], value) -> str | None:
    """Set ``key: value`` (``path`` of 1) or ``section:`` / ``  key: value`` (2) in the
    text, keeping comments. None = cannot do it safely (the YAML fallback is used)."""
    lines, nl, bom = _split_lines(text)
    if isinstance(value, dict):
        return None
    scalar = json.dumps(value) if path[-1] == "password_hash" else _yaml_scalar(value)
    if len(path) == 1:
        pat = re.compile(rf"^({re.escape(path[0])}\s*:\s*){_SCALAR_RE}(\s*(?:#.*)?)$")
        for k, line in enumerate(lines):
            m = pat.match(line)
            if m:
                lines[k] = m.group(1) + scalar + m.group(3)
                return _join_lines(lines, nl, bom)
        while lines and not lines[-1].strip():
            lines.pop()
        lines += [f"{path[0]}: {scalar}", ""]
        return _join_lines(lines, nl, bom)
    if len(path) != 2:
        return None
    section, key = path
    sec = _find_top_section(lines, section)
    if sec is None:
        while lines and not lines[-1].strip():
            lines.pop()
        lines += ["", f"{section}:", f"  {key}: {scalar}", ""]
        return _join_lines(lines, nl, bom)
    start, end, rest = sec
    rest_val = rest.split(" #", 1)[0].strip()
    if rest_val in ("{}", "null", "~"):
        lines[start] = f"{section}:"
    elif rest_val:
        return None  # flow style on one line
    indent = next((_indent_of(lines[j]) for j in range(start + 1, end) if _is_content(lines[j])), 2)
    if indent <= 0:
        return None
    pat = re.compile(rf"^( {{{indent}}}{re.escape(key)}\s*:\s*){_SCALAR_RE}(\s*(?:#.*)?)$")
    last = start
    for j in range(start + 1, end):
        m = pat.match(lines[j])
        if m:
            if not m.group(2):  # "key:" followed by a nested block
                return None
            lines[j] = m.group(1) + scalar + m.group(3)
            return _join_lines(lines, nl, bom)
        if _is_content(lines[j]):
            last = j
    lines.insert(last + 1, f"{' ' * indent}{key}: {scalar}")
    return _join_lines(lines, nl, bom)


def _raw_set_value(raw: dict, path: tuple[str, ...], value) -> dict:
    node = raw
    for part in path[:-1]:
        if not isinstance(node.get(part), dict):
            node[part] = {}
        node = node[part]
    node[path[-1]] = copy.deepcopy(value)
    return raw


def set_values(text: str, changes: dict) -> tuple[str, bool]:
    """Apply ``{("section", "key"): value, ("model",): value, ...}``; returns
    ``(new_text, comments_kept)``."""
    kept = True
    for path, value in changes.items():
        path = tuple(path)
        text, ok = edit_config_text(text, lambda t, p=path, v=value: _text_set_value(t, p, v),
                                    lambda r, p=path, v=value: _raw_set_value(r, p, v))
        kept = kept and ok
    return text, kept


def save_values(path: str | os.PathLike, changes: dict) -> Config:
    """Edit ``path`` (see :func:`set_values`), validate, write. Returns the new Config.
    Raises :class:`ConfigError` (and changes nothing) when the result is invalid."""
    path = Path(path)
    text = _read_text(path) if path.exists() else ""
    new_text, kept = set_values(text, changes)
    cfg = _validate_text(new_text, path)
    _save_edit(path, new_text, kept)
    return cfg


def save_backend(path: str | os.PathLike, btype: str, base_url: str,
                 model: str | None = None) -> Config:
    """:func:`set_llm_backend` on the file, validated and written atomically."""
    path = Path(path)
    new_text, kept = set_llm_backend(_read_text(path), btype, base_url, model)
    cfg = _validate_text(new_text, path)
    _save_edit(path, new_text, kept)
    return cfg


def _text_set_first_backend(text: str, values: dict[str, str]) -> str | None:
    lines, nl, bom = _split_lines(text)
    sec = _find_top_section(lines, "backends")
    if sec is None:
        return None
    start, end, _ = sec
    first = next((j for j in range(start + 1, end)
                  if _is_content(lines[j]) and lines[j].lstrip().startswith("- ")), None)
    if first is None:
        return None
    dash = _indent_of(lines[first])
    item_end = end
    for k in range(first + 1, end):
        if _is_content(lines[k]) and _indent_of(lines[k]) <= dash:
            item_end = k
            break
    seen: set[str] = set()
    pat = re.compile(r"^(\s*(?:-\s+)?)([a-z_]+)(\s*:\s*)([^#\s]+)(\s*(?:#.*)?)$")
    for k in range(first, item_end):
        m = pat.match(lines[k])
        if m and m.group(2) in values and m.group(2) not in seen:
            seen.add(m.group(2))
            lines[k] = m.group(1) + m.group(2) + m.group(3) + _yaml_scalar(values[m.group(2)]) + m.group(5)
    if seen != set(values):
        return None
    return _join_lines(lines, nl, bom)


_MODEL_RE = re.compile(r"^(model\s*:\s*)(\"[^\"]*\"|'[^']*'|[^#\s]*)(\s*(?:#.*)?)$")


def _text_set_model(text: str, model: str) -> str | None:
    """Set the top-level ``model:`` line (appended when there is none)."""
    lines, nl, bom = _split_lines(text)
    for k, line in enumerate(lines):
        m = _MODEL_RE.match(line)
        if m:
            lines[k] = m.group(1) + _yaml_scalar(model) + m.group(3)
            return _join_lines(lines, nl, bom)
    while lines and not lines[-1].strip():
        lines.pop()
    lines += [f"model: {_yaml_scalar(model)}", ""]
    return _join_lines(lines, nl, bom)


def edit_config_text(
    text: str, text_edit: Callable[[str], str | None], raw_edit: Callable[[dict], dict]
) -> tuple[str, bool]:
    """Apply an edit; returns ``(new_text, comments_kept)``."""
    old_raw = yaml.safe_load(text) or {}
    if not isinstance(old_raw, dict):
        raise ConfigError("the config file's top level must be a mapping")
    expected = raw_edit(copy.deepcopy(old_raw))
    try:
        candidate = text_edit(text)
    except Exception:  # a text edit must never be fatal; the fallback is always correct
        candidate = None
    if candidate is not None:
        try:
            if yaml.safe_load(candidate) == expected:
                return candidate, True
        except yaml.YAMLError:
            pass
    dumped = yaml.safe_dump(expected, sort_keys=False, allow_unicode=True, default_flow_style=False)
    return dumped, False


def _raw_set_first_backend(raw: dict, values: dict[str, str]) -> dict:
    backends = raw.get("backends")
    if not isinstance(backends, list) or not backends or not isinstance(backends[0], dict):
        raw["backends"] = [dict(values, models=["*"])]
    else:
        backends[0].update(values)
    return raw


def _raw_set_model(raw: dict, model: str) -> dict:
    raw["model"] = model
    return raw


def set_llm_backend(text: str, btype: str, base_url: str, model: str | None = None) -> tuple[str, bool]:
    """Point the first backend at ``btype``/``base_url`` and optionally set the top-level
    ``model``; comments are kept when possible. Returns ``(new_text, comments_kept)``.
    The backend's ``name`` follows the type only while it was just the old type's name."""
    raw = yaml.safe_load(text) or {}
    first = (raw.get("backends") or [None])[0] if isinstance(raw, dict) else None
    values = {"type": btype, "base_url": base_url}
    if isinstance(first, dict) and first.get("name") == first.get("type") and first.get("name"):
        values = {"name": btype, **values}
    text, kept = edit_config_text(text, lambda t: _text_set_first_backend(t, values),
                                  lambda r: _raw_set_first_backend(r, values))
    if model is not None:
        text, kept2 = edit_config_text(text, lambda t: _text_set_model(t, model),
                                       lambda r: _raw_set_model(r, model))
        kept = kept and kept2
    return text, kept


def _read_text(path: Path) -> str:
    with open(path, "r", encoding="utf-8", newline="") as fh:  # keep CRLF / BOM as they are
        return fh.read()


def _write_text(path: Path, text: str) -> None:
    """Atomic replace, so the running server never reads a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.encode("utf-8")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    try:
        if path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except OSError:  # e.g. Windows: file held open by an editor
        path.write_bytes(data)
        try:
            tmp.unlink()
        except OSError:
            pass


def _validate_text(text: str, path: Path) -> Config:
    try:
        return parse_config(yaml.safe_load(text), path=path.resolve())
    except (ConfigError, yaml.YAMLError, ValueError, TypeError) as exc:
        raise ConfigError(f"the result would be an invalid config ({exc}); nothing was changed") from exc


def _save_edit(path: Path, text: str, kept: bool) -> None:
    _write_text(path, text)
    if not kept:
        log.warning("could not edit %s in place; it was rewritten and its comments were removed", path.name)
