"""模組 15：型號比較 — 同一個問題同時交給多個 Claude 型號回答，量測速度與費用（僅管理員使用）。

不會寫入對話紀錄。每個型號各自跑完整的問答流程（含查資料），所以每按一次會產生實際的 API 費用。
"""
import asyncio
import logging
import time
from typing import Optional

from app.auth import AuthenticatedUser
from app.services import claude_agent

logger = logging.getLogger(__name__)

# 每 100 萬 token 的美元價格（輸入, 輸出）。價格會調整，畫面上標示為估計值。
PRICES_PER_MTOK = {
    "claude-opus-5-6": (4.00, 20.00),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}
MODEL_LABELS = {
    "claude-opus-5-6": "Opus 5.6",
    "claude-sonnet-5-6": "Sonnet 5.6",
    "claude-haiku-5-5": "Haiku 5.5",
}
ALLOWED_EFFORTS = ("low", "medium", "high")
CACHE_WRITE_MULTIPLIER = 1.25
CACHE_READ_MULTIPLIER = 0.05


def estimate_cost_usd(model: str, stats: dict) -> Optional[float]:
    price = PRICES_PER_MTOK.get(model)
    if not price:
        return None
    p_in, p_out = price
    cost = (
        stats.get("input_tokens", 0) * p_in
        + stats.get("cache_creation_input_tokens", 0) * p_in * CACHE_WRITE_MULTIPLIER
        + stats.get("cache_read_input_tokens", 0) * p_in * CACHE_READ_MULTIPLIER
        + stats.get("output_tokens", 0) * p_out
    ) / 1_000_000
    return round(cost, 5)


async def run_one(user: AuthenticatedUser, question: str, model: str, effort: str, has_documents: bool) -> dict:
    stats: dict = {}
    parts: list[str] = []
    tools: list[dict] = []
    first_text: Optional[float] = None
    error: Optional[str] = None
    started = time.perf_counter()
    try:
        async for event in claude_agent.run_claude_turn(
            user=user,
            history_messages=[{"role": "user", "content": question}],
            has_documents=has_documents,
            model=model,
            effort=effort,
            stats=stats,
        ):
            if event["type"] == "delta" and event["content"].strip():
                if first_text is None:
                    first_text = time.perf_counter() - started
                parts.append(event["content"])
            elif event["type"] == "delta":
                parts.append(event["content"])
            elif event["type"] == "tool_start":
                tools.append({"tool": event["tool"], "query": event.get("query") or ""})
    except Exception as e:  # 一個型號失敗不影響另一個
        logger.exception("型號比較：%s 失敗", model)
        error = claude_agent.friendly_error(e)
    total = time.perf_counter() - started
    return {
        "model": model,
        "label": MODEL_LABELS.get(model, model),
        "answer": "".join(parts).strip(),
        "error": error,
        "first_text_seconds": round(first_text, 1) if first_text is not None else None,
        "total_seconds": round(total, 1),
        "tool_calls": tools,
        "api_calls": stats.get("api_calls", 0),
        "input_tokens": stats.get("input_tokens", 0)
        + stats.get("cache_creation_input_tokens", 0)
        + stats.get("cache_read_input_tokens", 0),
        "output_tokens": stats.get("output_tokens", 0),
        "cost_usd": estimate_cost_usd(model, stats),
        "served_model": stats.get("served_model"),
    }


async def compare(
    user: AuthenticatedUser, question: str, models: list[str], effort: str, has_documents: bool
) -> list[dict]:
    return list(await asyncio.gather(*(run_one(user, question, m, effort, has_documents) for m in models)))
