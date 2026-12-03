"""llmop 的用戶端 SDK：讓別的程式跟一台 llmop 伺服器講話（經通道、帶 API key、可選端對端加密）。

    pip install "localllm-outsider-provider[sdk]"      # 只裝 httpx＋cryptography

    from llmop.sdk import Client, SdkError
    with Client.from_profile("home") as c:
        reply = c.chat({"messages": [{"role": "user", "content": "你好"}]})
        print(reply["choices"][0]["message"]["content"])

Profiles are made in a terminal: ``llmop client prepare`` (makes this computer's signing
key; send its public key to the owner, who creates the key on the admin page) and then
``llmop client add`` (saves the key, checks and pins the worker fingerprint), or
``llmop client add-plain`` (a plain key only). See docs/SDK.md.

``import llmop.sdk`` 不會載入 fastapi、uvicorn、aiohttp（有測試鎖住）。
"""

from __future__ import annotations

from .client import (AsyncClient, Client, EnrollResult, ModelEntry, PinResult, add_key, add_plain, enroll,
                     prepare_key, set_link)
from .errors import KIND_HINTS, SdkError
from .profiles import Profile, list_profiles

__all__ = [
    "KIND_HINTS",
    "AsyncClient",
    "Client",
    "EnrollResult",
    "ModelEntry",
    "PinResult",
    "Profile",
    "SdkError",
    "add_key",
    "add_plain",
    "enroll",
    "list_profiles",
    "prepare_key",
    "set_link",
]
