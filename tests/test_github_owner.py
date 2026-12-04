"""GitHub 帳號改名之後：追蹤中的檔案不能再把舊帳號名當 repo owner（網址、`gh -R`、`--repo`）。

為什麼：舊帳號名現在靠 GitHub 的轉址還能用，但舊名一旦被別人註冊，轉址就失效，寫死的安裝網址（例如文件裡
的 release wheel 連結、pyproject 的 Homepage）會指到別人的 repo。允許的只有 git 作者的 noreply 信箱（以數字 ID 對應身分，不是 repo 網址）。
沒有 git（例如從 sdist 解開）時略過。
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OLD = "ChouYangEn" + "0401"          # 拆開寫，這支檔本身才不會被自己找到
NEW = "ChouYangEn"

# 把舊帳號名當 repo owner 的寫法：github.com/<舊名>/、github.com:<舊名>/、gh … -R <舊名>/、--repo <舊名>/，
# 或任何「<舊名>/<repo>」。noreply 信箱是「+<舊名>@users.noreply.github.com」，不會被這條抓到。
OWNER_USE = re.compile(r"(?i)(?<![A-Za-z0-9+_-])" + re.escape(OLD) + r"/")


def _tracked() -> list[Path]:
    if shutil.which("git") is None:
        pytest.skip("沒有 git")
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, check=True).stdout
    except (subprocess.CalledProcessError, OSError):
        pytest.skip("不在 git 工作目錄裡")
    files = [ROOT / p for p in out.decode("utf-8", "replace").split("\0") if p]
    if not files:
        pytest.skip("沒有追蹤中的檔案")
    return files


def test_no_old_github_owner_in_tracked_files():
    me = Path(__file__).resolve()
    hits = []
    for path in _tracked():
        if path.resolve() == me or not path.is_file():
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if OWNER_USE.search(line):
                hits.append(f"{path.relative_to(ROOT).as_posix()}:{n}")
    assert hits == [], f"還有把舊帳號名當 repo owner 的地方：{hits}"


def test_pattern_catches_owner_uses_but_not_noreply():
    for bad in (f"https://github.com/{OLD}/x", f"gh release view -R {OLD}/x", f"--repo {OLD}/x",
                f"git@github.com:{OLD}/x.git"):
        assert OWNER_USE.search(bad), bad
    assert not OWNER_USE.search(f"123+{OLD}@users.noreply.github.com")
    assert not OWNER_USE.search(f"https://github.com/{NEW}/x")
