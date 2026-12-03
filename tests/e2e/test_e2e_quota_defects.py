"""配額的兩個性質（取代 B 原本「保留中的 max_tokens 也要算進每日上限」的測試）。

v0.2 的決策 D5 是**事後記帳**：准入時只看「已經結算的用量」，進行中的請求不預扣。所以同時送出
好幾筆時，合計可以超過上限一點；這裡驗證超出的幅度有上界：

    used input tokens <= (limit - 1) + max_concurrent x input tokens per request

The concurrency bound is the key's ``max_concurrent`` (custom limit); with
a queue limit of 0 waiting per key extra requests are refused at once instead of waiting.
Once over the limit, the next request is always refused.

另一個性質沿用 B：一筆請求不能要求後端回好幾份答案（n／best_of），否則單筆用量沒有上界；
worker 在呼叫後端之前就擋下（src/llmop/worker/handler.py）。
"""

from __future__ import annotations

import asyncio

import pytest

from .harness import FAKE_USAGE, MODELS, wait_until

LIMIT = 20  # input tokens per window: more than one request (11), less than two (22)
MAX_CONCURRENT = 2
PER_REQUEST = FAKE_USAGE["ollama"][0]  # the fake backend reports 11 input + 5 output tokens
SENT = 6


async def test_one_request_cannot_ask_the_backend_for_several_completions(make_stack):
    """n=8 的請求在到達後端之前就被 worker 擋下，後端完全沒被呼叫到，用量數字不會失真。

    worker 把這個拒絕封裝回來（它是從 worker 那端回的 sealed bad_request，不是用戶端本機就
    擋下的請求），本機代理照 sdk.ClientError 的規則把「sealed 的後端錯誤」一律對映成 502。
    """
    # R-09: a two-model worker, so no single config.model (it would reject the other one)
    stack = await make_stack(model="")
    status, data, _ = await stack.chat(MODELS["openai"], max_tokens=60, n=8)
    assert status == 502, f"應該被擋下卻放行了（HTTP {status}）：{data}"
    assert data["error"]["code"] == "bad_request"
    assert stack.backends["openai"].calls == [], "後端不該被呼叫到：n 不是 1 的請求要在 worker 這端就擋下"

    # best_of 是舊版參數，但一樣可以讓後端多算；也要擋。n／best_of 給 1 或完全不給都要正常放行。
    status, data, _ = await stack.chat(MODELS["openai"], max_tokens=60, best_of=4)
    assert status == 502 and data["error"]["code"] == "bad_request"
    status, data, _ = await stack.chat(MODELS["openai"], max_tokens=60, n=1)
    assert status == 200, f"n=1 應該正常放行，卻是 HTTP {status}：{data}"
    (call,) = stack.backends["openai"].calls
    assert call["max_tokens"] == 60


@pytest.mark.parametrize("path", ["encrypted", "plaintext"], ids=["加密面e2e", "明文v1"])
async def test_concurrent_overshoot_of_the_daily_token_limit_is_bounded(make_stack, path):
    # The key may run 2 at once (passed to the scheduler); nobody may wait in the queue.
    limits = {"input_tokens_per_window": LIMIT, "max_concurrent": MAX_CONCURRENT}
    stack = await make_stack(key_extra={"custom_limits": limits})
    stack.state.scheduler.max_per_account = 0  # (the config allows >= 1; tests may go lower)
    backend = stack.backends["ollama"]
    backend.delay = 30  # 前幾筆卡在後端，直到測試放行

    if path == "encrypted":
        async def one() -> tuple[int, dict]:
            status, data, _ = await stack.chat(MODELS["ollama"], max_tokens=60)
            return status, data
    else:
        _, plain_key = await stack.console.create_key("plain key", custom_limits=limits)

        async def one() -> tuple[int, dict]:
            return await stack.plain("POST", "/v1/chat/completions", api_key=plain_key, json_body={
                "model": "anything", "max_tokens": 60, "messages": [{"role": "user", "content": "嗨"}]})

    tasks = [asyncio.create_task(one()) for _ in range(SENT)]
    try:
        # 同時進行的上限之內的請求到達後端；其餘的立刻被拒絕（不必等前面的結束）。
        await wait_until(lambda: len(backend.calls) == MAX_CONCURRENT
                         and sum(t.done() for t in tasks) == SENT - MAX_CONCURRENT,
                         what=" 前兩筆到達後端、其餘被拒絕")
        refused = [t.result() for t in tasks if t.done()]
        for status, data in refused:
            assert status == 429, data
            assert data["error"]["code"] in ("queue_wait", "queue_full"), data
    finally:
        backend.release.set()
    results = await asyncio.gather(*tasks)
    assert sorted(status for status, _ in results) == [200] * MAX_CONCURRENT + [429] * (SENT - MAX_CONCURRENT)

    # 事後記帳：兩筆都放行了，合計超過上限，但超出的幅度不超過上界。
    used = sum(row["prompt_tokens"] for row in stack.state.store.recent_usage(None, 100))
    assert used == MAX_CONCURRENT * PER_REQUEST
    assert used <= (LIMIT - 1) + MAX_CONCURRENT * PER_REQUEST
    assert len(backend.calls) == MAX_CONCURRENT

    # 已經超過上限：下一筆一定被擋，後端不會再被呼叫。
    backend.delay = 0
    status, data = await one()
    assert status == 429, data
    assert data["error"]["code"] in ("quota_exceeded", "tokens_limit_exceeded"), data
    assert len(backend.calls) == MAX_CONCURRENT
