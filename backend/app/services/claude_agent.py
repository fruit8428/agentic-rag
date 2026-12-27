"""模組 14：用 Claude 回答問題（Anthropic 官方 SDK，自行管理的工具迴圈 + 逐字串流）。

與舊版 Gemini 流程的差別：
  1. 從第一次呼叫就串流：不需要工具的問題立刻開始輸出，不必先問一次再問一次。
  2. 可以多查幾次：第一次沒查到，Claude 可以換關鍵字再查或改用其他工具（最多 MAX_TOOL_ROUNDS 輪）。
  3. 查不到就說查不到，不會自動拿網路上的資料頂替內部公告。

檢索工具本身（混合檢索、統計、網路搜尋、全文件分析）沿用既有服務，並一律以登入者身分套用可見性規則。
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator, Optional

import anthropic
from langsmith import traceable

from app.auth import AuthenticatedUser
from app.config import settings
from app.services.additional_tools import execute_structured_sql_tool, execute_web_search_tool
from app.services.hybrid_search import execute_hybrid_rerank_search
from app.services.subagent import execute_isolated_subagent

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 4          # 最多幾輪工具呼叫，避免無止盡地查
MAX_OUTPUT_TOKENS = 16000
FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM_PROMPT = """你是國際扶輪 3523 地區的知識庫助理，協助社友查詢地區與各社的公告、活動通知、會議紀錄、名單與規章。

使用者是扶輪社友，多半不是技術人員。請用繁體中文回答，語氣親切、直接、簡潔。

回答的依據：
- 關於地區或各社事務的問題，一律先用 search_knowledge_base 查知識庫，根據查到的內容回答，不要憑印象作答。
- 查到的段落可能不完整或不相關。只採用真正能回答問題的部分；第一次沒查到時，換個說法或更核心的關鍵字再查一次。
- 查了仍然找不到，就明白告訴使用者知識庫裡沒有這項資料，並建議可以向誰確認（例如本社執行秘書或地區辦公室）。不要用猜的，也不要拿網路上的資料冒充內部公告。
- 使用者只看得到地區公開文件和自己社的社內文件，工具回傳的內容已經依權限過濾。

工具的選擇：
- search_knowledge_base：查公告內容、活動時間地點、特定的人或社、名單、辦法。最常用。
- query_structured_database：需要「全部算一遍」的問題，例如知識庫有幾份文件、某個社在所有文件中出現幾筆。
- search_web：使用者明確問的是外部公開資訊（天氣、新聞、國際扶輪官方消息）時才用。
- delegate_to_document_subagent：使用者要求對整份年會頒獎名單做全貌分析（各時段、各獎項、某分區各社的分布）時使用。

回答的寫法：
- 先講答案，再補必要的細節。日期、時間、地點、金額、人名要照文件原樣寫，不要改寫或推算。
- 名單類的問題要把查到的每一筆都列出來，同一人同一項目重複出現時只列一次。
- 內容超過三項時用條列或表格。
- 在回答最後用一行註明資料來自哪份文件，例如「資料來源：2026 地區年會頒獎名單」。來自網路搜尋時要註明是外部資訊。
- 直接開始查，不要先說「我來幫您查詢」之類的開場白。"""

TOOLS = [
    {
        "name": "search_knowledge_base",
        "description": (
            "在 3523 地區知識庫中搜尋文件段落（地區公開文件與使用者本社的社內文件）。"
            "同時用關鍵字與語意比對，回傳最相關的幾個段落與所屬文件名稱。"
            "查詢公告、活動、會議、名單、規章時使用。沒有結果時可以換關鍵字再查。"
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": (
                        "要搜尋的核心詞語，越精簡越好。查社名時去掉「社」「扶輪社」"
                        "（文件中多半寫成「04-4 松青」），例如問「松青社有誰得獎」就填「松青」。"
                    ),
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "query_structured_database",
        "description": (
            "對使用者看得到的所有文件做完整統計，不受單次搜尋只回傳幾個段落的限制。"
            "用於「知識庫有幾份文件」「各類別有幾份」「某社在所有文件中出現幾筆」這類需要全部算一遍的問題。"
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "natural_query": {"type": "string", "description": "要統計的問題，用自然語言完整描述"},
                "keywords": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "要在所有文件中逐行比對並計數的核心詞語，例如 [\"松青\"] 或 [\"保羅哈里斯\"]。"
                        "社名去掉「社」「扶輪社」。只是要盤點知識庫有哪些文件時填空陣列。"
                    ),
                },
            },
            "required": ["natural_query", "keywords"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_web",
        "description": "搜尋外部公開網路資訊（新聞、天氣、百科）。只在使用者問的是外部資訊時使用，結果不是地區內部公告。",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "網路搜尋的關鍵字"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "delegate_to_document_subagent",
        "description": (
            "對整份年會頒獎名單做逐行掃描與彙整，回傳各全會時段、各獎項與各分區的統計報告。"
            "只在使用者要求整份名單的全貌分析時使用；一般查某個人或某個社請用 search_knowledge_base。"
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "task_description": {"type": "string", "description": "要分析的完整任務描述"},
                "focus_scope": {
                    "type": "string",
                    "description": "要特別聚焦的分區或社，例如「第四分區」；不需要聚焦時填空字串",
                },
            },
            "required": ["task_description", "focus_scope"],
            "additionalProperties": False,
        },
    },
]

_client: Optional[anthropic.AsyncAnthropic] = None


def is_enabled() -> bool:
    """有設定 ANTHROPIC_API_KEY 才用 Claude 回答；否則沿用原本的 Gemini 流程。"""
    return bool(settings.ANTHROPIC_API_KEY)


def get_client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
    return _client


def supports_server_fallback(model: str) -> bool:
    """Opus／Sonnet／Fable 被安全分類器婉拒時可由伺服器自動改用備援模型；Haiku 不支援這個參數。"""
    return not model.startswith("claude-haiku")


def now_in_taiwan() -> str:
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    now = datetime.now(timezone(timedelta(hours=8)))
    return f"{now.strftime('%Y年%m月%d日 %H:%M')}（{weekdays[now.weekday()]}）"


def build_system(user: AuthenticatedUser) -> list[dict]:
    """固定不變的說明放前面；會變動的（時間、登入身分）放後面，才不會讓前面的快取失效。"""
    identity = "地區管理員" if user.is_admin else (user.club_name or "社友")
    return [
        {"type": "text", "text": SYSTEM_PROMPT},
        {"type": "text", "text": f"目前台灣時間：{now_in_taiwan()}。目前登入的是：{identity}。"},
    ]


def to_claude_messages(history_messages: list[dict]) -> list[dict]:
    """把資料庫裡的對話紀錄轉成 Claude 的格式：去掉 system，且必須以使用者訊息開頭。"""
    msgs = [
        {"role": m["role"], "content": m["content"]}
        for m in history_messages
        if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()
    ]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return msgs


def _source_card(m: dict) -> dict:
    return {
        "filename": m.get("filename", "未知文件"),
        "category": m.get("category"),
        "event_or_year": m.get("event_or_year"),
        "chunk_index": m.get("chunk_index", 0),
        "content": m.get("content", ""),
        "similarity": round(float(m.get("similarity", 0.0)), 3),
        "match_type": m.get("match_type", "vector"),
        "keyword_rank": m.get("keyword_rank"),
        "vector_rank": m.get("vector_rank"),
        "vector_similarity": m.get("vector_similarity"),
        "rrf_score": m.get("rrf_score"),
        "rerank_score": m.get("rerank_score"),
        "rerank_reason": m.get("rerank_reason"),
    }


def _valid_input(args, required: tuple[str, ...]) -> bool:
    return isinstance(args, dict) and all(isinstance(args.get(k), str) for k in required)


async def run_tool(
    user: AuthenticatedUser,
    name: str,
    args: dict,
    has_documents: bool,
    document_id_filter: Optional[str],
    category_filter: Optional[str],
) -> tuple[str, list[dict], str, bool]:
    """執行一個工具。回傳（給 Claude 看的文字, 給前端的來源卡片, 顯示用的查詢字串, 是否為錯誤）。"""
    if name == "search_knowledge_base":
        if not _valid_input(args, ("query",)) or not args["query"].strip():
            return "工具輸入無效：需要非空的 query 字串。", [], "", True
        query = args["query"].strip()
        if not has_documents:
            return "知識庫目前沒有任何已完成導入的文件。", [], query, False
        matches = await execute_hybrid_rerank_search(
            user=user,
            query=query,
            document_id_filter=document_id_filter,
            category_filter=category_filter,
            use_llm_rerank=False,
        )
        if not matches:
            return f"知識庫中找不到與「{query}」相符的段落。可以換個關鍵字再查一次。", [], query, False
        body = "\n\n---\n\n".join(
            f"【文件：{m.get('filename')}｜範圍：{'地區公開' if m.get('scope') == 'district' else '本社社內'}"
            f"｜段落 #{int(m.get('chunk_index', 0)) + 1}】\n{m.get('content')}"
            for m in matches
        )
        return f"找到 {len(matches)} 個相關段落：\n\n{body}", [_source_card(m) for m in matches], query, False

    if name == "query_structured_database":
        kws = args.get("keywords") if isinstance(args, dict) else None
        if not _valid_input(args, ("natural_query",)) or not (
            isinstance(kws, list) and all(isinstance(k, str) for k in kws)
        ):
            return "工具輸入無效：需要 natural_query 字串與 keywords 字串陣列。", [], "", True
        res = await execute_structured_sql_tool(
            user=user,
            natural_query=args["natural_query"],
            document_id_filter=document_id_filter,
            category_filter=category_filter,
            keywords=kws,
        )
        cards = [res["source_card"]] if res.get("source_card") else []
        return res.get("summary_markdown") or "沒有統計結果。", cards, args["natural_query"], False

    if name == "search_web":
        if not _valid_input(args, ("query",)) or not args["query"].strip():
            return "工具輸入無效：需要非空的 query 字串。", [], "", True
        res = await execute_web_search_tool(query=args["query"], max_results=6, fallback_reason="外部網路搜尋")
        text = res.get("formatted_context") or "沒有找到外部資訊。"
        return f"以下是外部網路搜尋結果（不是地區內部公告）：\n\n{text}", res.get("source_cards", []), args["query"], False

    if name == "delegate_to_document_subagent":
        if not _valid_input(args, ("task_description",)):
            return "工具輸入無效：需要 task_description 字串。", [], "", True
        focus = (args.get("focus_scope") or "").strip() or None
        res = await execute_isolated_subagent(
            user=user,
            task_description=args["task_description"],
            focus_scope=focus,
            document_id_filter=document_id_filter,
            category_filter=category_filter,
            use_llm_synthesis=False,
        )
        cards = [res["source_card"]] if res.get("source_card") else []
        return res.get("distilled_report") or "沒有分析結果。", cards, args["task_description"][:60], False

    return f"沒有名為 {name} 的工具。", [], "", True


# 前端沿用舊的工具代號來顯示圖示與標題
_FRONTEND_TOOL_NAME = {"search_web": "search_web_fallback"}


def friendly_error(err: Exception) -> str:
    """把 API 錯誤轉成社友看得懂的說明（由最具體的類型開始判斷）。"""
    if isinstance(err, anthropic.AuthenticationError):
        return "AI 服務的金鑰無效，請聯絡地區管理員檢查設定。"
    if isinstance(err, anthropic.PermissionDeniedError):
        return "AI 服務的金鑰沒有使用這個模型的權限，請聯絡地區管理員。"
    if isinstance(err, anthropic.NotFoundError):
        return f"找不到設定的 AI 模型（{settings.CLAUDE_MODEL}），可能已停用，請聯絡地區管理員更新型號。"
    if isinstance(err, anthropic.RateLimitError):
        return "目前使用人數較多，請稍等一分鐘後再試。"
    if isinstance(err, anthropic.BadRequestError):
        if "credit balance" in str(err).lower():
            return "本月的 AI 使用額度已用完，請聯絡地區管理員。"
        return "這個問題無法送出給 AI 處理，請換個方式描述後再試一次。"
    if isinstance(err, anthropic.APIStatusError):
        return "AI 服務暫時無法回應，請稍後再試。"
    if isinstance(err, anthropic.APIConnectionError):
        return "連不上 AI 服務，請檢查網路後再試一次。"
    return "回答時發生未預期的錯誤，請稍後再試。"


@traceable(name="claude_agentic_rag_turn", run_type="chain")
async def run_claude_turn(
    user: AuthenticatedUser,
    history_messages: list[dict],
    has_documents: bool,
    document_id_filter: Optional[str] = None,
    category_filter: Optional[str] = None,
    model: Optional[str] = None,
    effort: Optional[str] = None,
    stats: Optional[dict] = None,
) -> AsyncIterator[dict]:
    """
    model／effort 未指定時使用環境變數的設定；stats 有給時會累加用量（供型號比較頁使用）。

    執行一輪問答並產生給前端的事件：
      {"type": "tool_start"|"tool_end", ...}、{"type": "delta", "content": "..."}
    """
    client = get_client()
    model = model or settings.CLAUDE_MODEL
    messages = to_claude_messages(history_messages)
    if not messages:
        return

    request = {
        "model": model,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "system": build_system(user),
        "tools": TOOLS,
        "output_config": {"effort": effort or settings.CLAUDE_EFFORT},
        "cache_control": {"type": "ephemeral"},
    }
    if supports_server_fallback(model):
        request["betas"] = [FALLBACK_BETA]
        request["fallbacks"] = "default"

    sources: list[dict] = []
    schema_retries = 0
    rounds = 0

    while True:
        produced_text = False
        async with client.beta.messages.stream(messages=messages, **request) as stream:
            async for event in stream:
                if event.type == "text" and event.text:
                    produced_text = True
                    yield {"type": "delta", "content": event.text}
            response = await stream.get_final_message()

        if stats is not None:
            usage = getattr(response, "usage", None)
            stats["api_calls"] = stats.get("api_calls", 0) + 1
            for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
                stats[key] = stats.get(key, 0) + int(getattr(usage, key, 0) or 0)
            served = getattr(response, "model", None)
            if served:
                stats["served_model"] = served

        stop = response.stop_reason

        if stop == "schema_enforcement_failed":
            # 輸出不符合工具格式：這一輪作廢、不執行任何工具，重送一次通常就會成功
            schema_retries += 1
            if schema_retries > 1:
                yield {"type": "delta", "content": "\n\n（處理這個問題時發生格式錯誤，請再問一次。）"}
                return
            continue

        if stop == "refusal":
            if not produced_text:
                yield {"type": "delta", "content": "抱歉，這個問題我沒辦法回答。請換個方式描述，或聯絡地區辦公室。"}
            return

        if stop == "pause_turn":
            messages.append({"role": "assistant", "content": response.content})
            continue

        tool_uses = [b for b in response.content if b.type == "tool_use"]
        if stop != "tool_use" or not tool_uses:
            if stop == "max_tokens":
                yield {"type": "delta", "content": "\n\n（回答內容過長，已在此截斷。請縮小問題範圍再問一次。）"}
            return

        rounds += 1
        if produced_text:
            # 工具呼叫前若有文字，與後續回答之間留一個空行
            yield {"type": "delta", "content": "\n\n"}

        async def run_one(block):
            try:
                return await run_tool(user, block.name, block.input, has_documents, document_id_filter, category_filter)
            except Exception:
                logger.exception("工具 %s 執行失敗", block.name)
                return "工具執行時發生錯誤，這次沒有取得資料。", [], "", True

        for block in tool_uses:
            args = block.input if isinstance(block.input, dict) else {}
            yield {
                "type": "tool_start",
                "tool": _FRONTEND_TOOL_NAME.get(block.name, block.name),
                "query": args.get("query") or args.get("natural_query") or (args.get("task_description") or "")[:60],
                "category_filter": category_filter,
                "document_id_filter": document_id_filter,
            }

        # 同一輪的多個工具同時執行；結果必須放在同一則 user 訊息裡回傳
        outcomes = await asyncio.gather(*(run_one(b) for b in tool_uses))
        tool_results = []
        for block, (text, cards, shown_query, is_error) in zip(tool_uses, outcomes):
            sources.extend(cards)
            yield {
                "type": "tool_end",
                "tool": _FRONTEND_TOOL_NAME.get(block.name, block.name),
                "query": shown_query,
                "sources": list(sources),
            }
            result = {"type": "tool_result", "tool_use_id": block.id, "content": text}
            if is_error:
                result["is_error"] = True
            tool_results.append(result)

        if rounds >= MAX_TOOL_ROUNDS:
            tool_results.append(
                {"type": "text", "text": "已達到查詢次數上限。請根據目前已取得的資料直接回答；資料不足就如實說明。"}
            )

        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": tool_results})
