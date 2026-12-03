"""Static checks on the admin page (src/llmop/web/static).

The page is served with ``script-src 'self'`` and no build step, and the package ships
``web/static/*`` (one flat folder). These tests keep the files inside those limits.
"""
from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "src" / "llmop" / "web" / "static"
INDEX = (STATIC / "index.html").read_text(encoding="utf-8")
JS_FILES = sorted(STATIC.glob("*.js"))


def test_static_folder_is_flat():
    """pyproject packages web/static/* only: a sub-folder would be left out of the wheel."""
    assert [p.name for p in STATIC.iterdir() if p.is_dir()] == []


def test_index_references_only_local_files_that_exist():
    refs = re.findall(r'(?:src|href)="([^"#][^"]*)"', INDEX)
    assert refs, "index.html should load its script and stylesheet"
    for ref in refs:
        assert ref.startswith("/static/"), f"external or relative resource in index.html: {ref}"
        assert (STATIC / ref.removeprefix("/static/")).is_file(), ref
    assert "/static/admin.js" in refs and "/static/app.css" in refs


def test_index_has_no_inline_script_or_event_handlers():
    """The Content-Security-Policy (script-src 'self') would block them."""
    for tag in re.findall(r"<script\b[^>]*>(.*?)</script>", INDEX, flags=re.S):
        assert tag.strip() == "", "inline <script> in index.html"
    assert not re.search(r"<[^>]+\son[a-z]+\s*=", INDEX), "inline event handler in index.html"
    assert "javascript:" not in INDEX.lower()


def test_module_imports_resolve():
    for js in JS_FILES:
        text = js.read_text(encoding="utf-8")
        for target in re.findall(r'from\s+"([^"]+)"', text):
            assert target.startswith("./"), (js.name, target)
            assert (STATIC / target[2:]).is_file(), (js.name, target)


def test_no_external_urls_are_loaded():
    """No CDN, fonts or other outside resources (also blocked by default-src 'self')."""
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    assert "@import" not in css and not re.search(r"url\(\s*['\"]?(?:https?:)?//", css)
    for js in JS_FILES:
        text = js.read_text(encoding="utf-8")
        assert not re.search(r"""(?:fetch|import)\(\s*['"`]https?://""", text), js.name


def test_icons_used_in_scripts_exist_in_the_sprite():
    ids = set(re.findall(r'<symbol id="i-([a-z-]+)"', INDEX))
    used = set(re.findall(r'<use href="#i-([a-z-]+)"', INDEX))
    for js in JS_FILES:
        text = js.read_text(encoding="utf-8")
        used |= set(re.findall(r'\bicon\("([a-z-]+)"', text))
        used |= set(re.findall(r'iconName: "([a-z-]+)"', text))
        used |= set(re.findall(r'iconButton\("([a-z-]+)"', text))
        used |= set(re.findall(r'emptyState\("([a-z-]+)"', text))
        used |= set(re.findall(r'"#i-([a-z-]+)"', text))
    assert used and used <= ids, sorted(used - ids)


def test_both_themes_define_the_same_colour_tokens():
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    light = css[css.index(":root {"):css.index(':root[data-theme="dark"]')]
    dark_start = css.index(':root[data-theme="dark"]')
    dark = css[dark_start:css.index("}", dark_start)]
    colour = re.compile(r"--([a-z0-9-]+):\s*(?:#|rgba?\(|none|0 )")
    light_tokens, dark_tokens = set(colour.findall(light)), set(colour.findall(dark))
    assert dark_tokens and dark_tokens == light_tokens, sorted(light_tokens ^ dark_tokens)
