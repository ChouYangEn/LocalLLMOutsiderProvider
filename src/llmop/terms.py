"""Names shown to people, in one place.

The machine that holds the decryption key and calls the local model used to be called
"worker". People read that as an AI agent, so everything a person sees now says
"decryptor" (Chinese: 解密端). Change the name here (and ``TERMS`` in
``web/static/core.js``; a test keeps the two in step) and the CLI, the console output,
the admin API messages and the admin page follow.

Not renamed on purpose (old installations and other programs depend on them): the wire
protocol (frames, ``/worker/ws``), ``roles: [worker]`` (``decryptor`` is accepted too),
the state folder ``$LLMOP_HOME/worker/``, the admin API paths ``/admin/api/workers``,
and ``llmop worker ...`` (kept as an alias that prints one line about the new name).
"""

from __future__ import annotations

#: English name (console output, CLI help, log lines)
DECRYPTOR = "decryptor"
#: Chinese name (Chinese messages)
DECRYPTOR_ZH = "解密端"
#: the command: ``llmop decryptor ...``
DECRYPTOR_COMMAND = "decryptor"
#: the old command and role name, still accepted
LEGACY_NAME = "worker"
#: the role name in config.yaml ``roles`` that the code uses internally
ROLE = "worker"
#: role names accepted in config.yaml for the decryptor
ROLE_ALIASES = ("worker", "decryptor")
#: the in-process decryptor's registration name (shown in the admin page)
BUILT_IN_NAME = "this computer"


def renamed_notice() -> str:
    """One line printed when someone uses ``llmop worker ...``."""
    return (f"（`llmop {LEGACY_NAME}` 已改名為 `llmop {DECRYPTOR_COMMAND}`（{DECRYPTOR_ZH}），"
            "舊名稱仍可使用。）")
