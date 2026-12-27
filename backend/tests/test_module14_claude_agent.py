"""模組 14：用 Claude 回答 — 以模擬的 Claude 回應測試工具迴圈（不會真的呼叫 API、不花錢）。

執行方式（在 backend/ 目錄）：
    python -m pytest tests/test_module14_claude_agent.py -q
"""
import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import anthropic
import httpx
import pytest

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_ANON_KEY", "sb_publishable_" + "x" * 40)
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "sb_secret_" + "x" * 40)
os.environ.setdefault("GEMINI_API_KEY", "test-key")
os.environ["LANGSMITH_TRACING"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import auth  # noqa: E402
from app.config import settings  # noqa: E402
from app.services import claude_agent as ca  # noqa: E402


def text_block(t):
    return NS(type="text", text=t)


def tool_block(name, input, id="toolu_1"):
    return NS(type="tool_use", name=name, input=input, id=id)


class FakeStream:
    def __init__(self, turn):
        self.turn = turn

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        async def gen():
            for b in self.turn["content"]:
                if b.type == "text":
                    for piece in (b.text[: len(b.text) // 2], b.text[len(b.text) // 2 :]):
                        if piece:
                            yield NS(type="text", text=piece)
                else:
                    yield NS(type="input_json", partial_json="{}")
        return gen()

    async def get_final_message(self):
        return NS(stop_reason=self.turn["stop"], content=self.turn["content"])


class FakeClient:
    """依序回放預先寫好的 Claude 回應，並記下每次送出的請求。"""

    def __init__(self, turns):
        self.turns, self.calls = list(turns), []
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **kwargs):
        # 記下當下的訊息快照（之後 list 會被繼續 append）
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return FakeStream(self.turns.pop(0))


USER = auth.AuthenticatedUser(id="u", email="e", access_token="t", supabase=None, club_id="club-a", club_name="甲社")
HISTORY = [{"role": "system", "content": "舊的系統提示"}, {"role": "user", "content": "松青社有誰得獎？"}]


@pytest.fixture
def harness(monkeypatch):
    searched = []

    async def fake_search(user, query, document_id_filter=None, category_filter=None, use_llm_rerank=True, **kw):
        searched.append({"user": user, "query": query, "use_llm_rerank": use_llm_rerank, "doc": document_id_filter})
        if query == "查無此事":
            return []
        return [{"filename": "頒獎名單.pdf", "scope": "district", "chunk_index": 2,
                 "content": "04-4 松青 楊富中 國際扶輪服務獎", "similarity": 0.97, "match_type": "keyword"}]

    monkeypatch.setattr(ca, "execute_hybrid_rerank_search", fake_search)
    monkeypatch.setattr(settings, "CLAUDE_MODEL", "claude-opus-5-6")
    monkeypatch.setattr(settings, "CLAUDE_EFFORT", "medium")

    def run(turns, history=HISTORY, **kw):
        client = FakeClient(turns)
        monkeypatch.setattr(ca, "get_client", lambda: client)

        async def collect():
            return [e async for e in ca.run_claude_turn(USER, history, has_documents=True, **kw)]

        return asyncio.run(collect()), client, searched

    return run


def answer_of(events):
    return "".join(e["content"] for e in events if e["type"] == "delta")


def test_direct_answer_streams_without_any_tool(harness):
    events, client, searched = harness([{"stop": "end_turn", "content": [text_block("您好，有什麼可以幫忙的？")]}])
    assert answer_of(events) == "您好，有什麼可以幫忙的？"
    assert len([e for e in events if e["type"] == "delta"]) == 2, "文字應分段串流"
    assert len(client.calls) == 1 and searched == []


def test_search_then_answer(harness):
    events, client, searched = harness([
        {"stop": "tool_use", "content": [tool_block("search_knowledge_base", {"query": "松青"})]},
        {"stop": "end_turn", "content": [text_block("楊富中獲得國際扶輪服務獎。\n資料來源：頒獎名單")]},
    ])
    assert [e["type"] for e in events if e["type"] != "delta"] == ["tool_start", "tool_end"]
    assert searched[0]["query"] == "松青" and searched[0]["user"] is USER
    assert searched[0]["use_llm_rerank"] is False, "Claude 自己判讀，不需要額外的重排序呼叫"
    assert "楊富中" in answer_of(events)
    tool_end = next(e for e in events if e["type"] == "tool_end")
    assert tool_end["sources"][0]["filename"] == "頒獎名單.pdf"
    # 第二次請求要帶回完整的 assistant 內容與對應的 tool_result
    second = client.calls[1]["messages"]
    assert second[-2]["role"] == "assistant" and second[-2]["content"][0].type == "tool_use"
    result = second[-1]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "toolu_1"
    assert "04-4 松青 楊富中" in result["content"] and "地區公開" in result["content"]


def test_can_search_again_when_first_search_finds_nothing(harness):
    events, client, searched = harness([
        {"stop": "tool_use", "content": [tool_block("search_knowledge_base", {"query": "查無此事"})]},
        {"stop": "tool_use", "content": [tool_block("search_knowledge_base", {"query": "松青"}, id="toolu_2")]},
        {"stop": "end_turn", "content": [text_block("找到了。")]},
    ])
    assert [s["query"] for s in searched] == ["查無此事", "松青"]
    first_result = client.calls[1]["messages"][-1]["content"][0]["content"]
    assert "找不到" in first_result and "換個關鍵字" in first_result
    assert answer_of(events) == "找到了。"


def test_parallel_tool_calls_return_all_results_in_one_message(harness):
    events, client, searched = harness([
        {"stop": "tool_use", "content": [
            tool_block("search_knowledge_base", {"query": "松青"}, id="a"),
            tool_block("search_knowledge_base", {"query": "民生"}, id="b"),
        ]},
        {"stop": "end_turn", "content": [text_block("完成")]},
    ])
    results = client.calls[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"]
    assert len(searched) == 2


def test_tool_rounds_are_capped(harness):
    turns = [{"stop": "tool_use", "content": [tool_block("search_knowledge_base", {"query": "查無此事"}, id=f"t{i}")]}
             for i in range(ca.MAX_TOOL_ROUNDS)]
    turns.append({"stop": "end_turn", "content": [text_block("知識庫裡沒有這項資料。")]})
    events, client, searched = harness(turns)
    assert len(searched) == ca.MAX_TOOL_ROUNDS
    last_user = client.calls[-1]["messages"][-1]["content"]
    assert last_user[-1]["type"] == "text" and "上限" in last_user[-1]["text"]
    assert "沒有這項資料" in answer_of(events)


def test_invalid_tool_input_is_reported_as_error_not_executed(harness):
    events, client, searched = harness([
        {"stop": "tool_use", "content": [tool_block("search_knowledge_base", {"query": 123})]},
        {"stop": "end_turn", "content": [text_block("好")]},
    ])
    assert searched == []
    result = client.calls[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True


def test_tool_failure_does_not_crash_the_turn(harness, monkeypatch):
    async def boom(**kw):
        raise RuntimeError("db down")

    monkeypatch.setattr(ca, "execute_hybrid_rerank_search", boom)
    events, client, _ = harness([
        {"stop": "tool_use", "content": [tool_block("search_knowledge_base", {"query": "松青"})]},
        {"stop": "end_turn", "content": [text_block("目前查不到資料。")]},
    ])
    assert client.calls[1]["messages"][-1]["content"][0]["is_error"] is True
    assert answer_of(events) == "目前查不到資料。"


def test_refusal_and_truncation_are_explained_to_the_user(harness):
    events, _, _ = harness([{"stop": "refusal", "content": []}])
    assert "沒辦法回答" in answer_of(events)
    events, _, _ = harness([{"stop": "max_tokens", "content": [text_block("很長的回答")]}])
    assert "截斷" in answer_of(events)


def test_refusal_mid_tool_call_never_runs_the_tool(harness):
    events, client, searched = harness([
        {"stop": "refusal", "content": [tool_block("search_knowledge_base", {"query": "松青"})]},
    ])
    assert searched == [] and len(client.calls) == 1


def test_schema_failure_is_retried_once_without_running_tools(harness):
    events, client, searched = harness([
        {"stop": "schema_enforcement_failed", "content": [tool_block("search_knowledge_base", {"query": "x"})]},
        {"stop": "end_turn", "content": [text_block("好")]},
    ])
    assert searched == [] and len(client.calls) == 2 and answer_of(events) == "好"


def test_request_shape(harness):
    _, client, _ = harness([{"stop": "end_turn", "content": [text_block("好")]}])
    req = client.calls[0]
    assert req["model"] == "claude-opus-5-6"
    assert req["output_config"] == {"effort": "medium"}
    assert req["fallbacks"] == "default" and req["betas"] == [ca.FALLBACK_BETA]
    assert "thinking" not in req and "temperature" not in req and "tool_choice" not in req
    assert req["messages"][0] == {"role": "user", "content": "松青社有誰得獎？"}, "舊的 system 訊息不可混入"
    assert req["system"][0]["text"] == ca.SYSTEM_PROMPT, "固定的說明必須放最前面且不含時間"
    assert "台灣時間" in req["system"][1]["text"] and "甲社" in req["system"][1]["text"]
    assert all(t["strict"] and t["input_schema"]["additionalProperties"] is False for t in req["tools"])


def test_haiku_request_omits_server_fallback(harness, monkeypatch):
    monkeypatch.setattr(settings, "CLAUDE_MODEL", "claude-haiku-5-5")
    _, client, _ = harness([{"stop": "end_turn", "content": [text_block("好")]}])
    assert "fallbacks" not in client.calls[0] and "betas" not in client.calls[0]


def test_history_must_start_with_user_message():
    msgs = ca.to_claude_messages([
        {"role": "system", "content": "s"}, {"role": "assistant", "content": "孤兒回覆"},
        {"role": "user", "content": "問題"}, {"role": "assistant", "content": ""}, {"role": "assistant", "content": "答"},
    ])
    assert msgs == [{"role": "user", "content": "問題"}, {"role": "assistant", "content": "答"}]


def test_enabled_only_when_key_is_set(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "")
    assert ca.is_enabled() is False
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "sk-test")
    assert ca.is_enabled() is True


def test_errors_become_plain_language():
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    def status_error(cls, code, msg="x"):
        return cls(msg, response=httpx.Response(code, request=req), body=None)

    assert "金鑰無效" in ca.friendly_error(status_error(anthropic.AuthenticationError, 401))
    assert "稍等" in ca.friendly_error(status_error(anthropic.RateLimitError, 429))
    assert "額度已用完" in ca.friendly_error(
        status_error(anthropic.BadRequestError, 400, "Your credit balance is too low to access the Anthropic API"))
    assert "型號" in ca.friendly_error(status_error(anthropic.NotFoundError, 404))
    assert "稍後再試" in ca.friendly_error(status_error(anthropic.InternalServerError, 500))
    assert "連不上" in ca.friendly_error(anthropic.APIConnectionError(request=req))
    assert "未預期" in ca.friendly_error(RuntimeError("boom"))


def test_statistics_tool_uses_claude_keywords_without_extra_llm_call(harness, monkeypatch):
    """統計工具的關鍵字由 Claude 直接提供，不再另外呼叫一次 LLM 做規劃（實測那一步曾花 25 秒）。"""
    from app.services import additional_tools as at

    async def no_llm(*a, **kw):
        raise AssertionError("不應該再呼叫 LLM 規劃")

    class Q:
        def __getattr__(self, name):
            return lambda *a, **kw: self

        def execute(self):
            return NS(data=[])

    monkeypatch.setattr(at, "generate_sql_plan", no_llm)
    monkeypatch.setattr(at, "get_admin_supabase", lambda: NS(table=lambda *_: Q()))
    monkeypatch.setattr(at, "visible_documents_query", lambda *a, **kw: Q())
    events, client, _ = harness([
        {"stop": "tool_use", "content": [tool_block("query_structured_database",
                                                    {"natural_query": "松青社共有幾筆", "keywords": ["松青社"]})]},
        {"stop": "end_turn", "content": [text_block("好")]},
    ])
    result = client.calls[1]["messages"][-1]["content"][0]
    assert not result.get("is_error") and "松青" in result["content"]

    events, client, _ = harness([
        {"stop": "tool_use", "content": [tool_block("query_structured_database", {"natural_query": "x"})]},
        {"stop": "end_turn", "content": [text_block("好")]},
    ])
    assert client.calls[1]["messages"][-1]["content"][0]["is_error"] is True


def test_model_compare_measures_each_model_independently(monkeypatch):
    """模組 15：同一題交給兩個型號，各自計時、計費；一個失敗不影響另一個。"""
    from app.services import model_compare as mc

    def usage(i, o, cr=0):
        return NS(input_tokens=i, output_tokens=o, cache_creation_input_tokens=0, cache_read_input_tokens=cr)

    class PerModelClient:
        def __init__(self):
            self.calls = []
            self.beta = NS(messages=NS(stream=self._stream))

        def _stream(self, **kw):
            self.calls.append(kw)
            if kw["model"] == "claude-opus-5-6":
                raise RuntimeError("boom")
            turn = {"stop": "end_turn", "content": [text_block("答案")]}
            s = FakeStream(turn)

            async def final():
                return NS(stop_reason="end_turn", content=turn["content"], usage=usage(1000, 200, 4000), model=kw["model"])

            s.get_final_message = final
            return s

    client = PerModelClient()
    monkeypatch.setattr(ca, "get_client", lambda: client)
    results = asyncio.run(mc.compare(USER, "問題", ["claude-sonnet-5-6", "claude-opus-5-6"], "low", True))
    sonnet, opus = results
    assert sonnet["answer"] == "答案" and sonnet["error"] is None
    assert sonnet["first_text_seconds"] is not None and sonnet["total_seconds"] >= sonnet["first_text_seconds"]
    assert sonnet["input_tokens"] == 5000 and sonnet["output_tokens"] == 200 and sonnet["api_calls"] == 1
    # 1000 × $2 + 4000 × $2 × 0.05 + 200 × $10，除以一百萬
    assert sonnet["cost_usd"] == pytest.approx(0.0044)
    assert opus["error"] and opus["answer"] == ""
    assert {c["model"] for c in client.calls} == {"claude-sonnet-5-6", "claude-opus-5-6"}
    assert all(c["output_config"] == {"effort": "low"} for c in client.calls)


def test_compare_endpoint_is_admin_only_and_validates_input(monkeypatch):
    from fastapi import HTTPException
    from app.routers import admin as admin_router

    non_admin = auth.AuthenticatedUser(id="u", email="e", access_token="t", supabase=None, club_id="c", club_name="甲社")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(auth.require_admin(non_admin))
    assert exc.value.status_code == 403

    admin_user = auth.AuthenticatedUser(id="a", email="e", access_token="t", supabase=None, role="admin")
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "sk-test")
    for bad in (
        admin_router.CompareRequest(question="  "),
        admin_router.CompareRequest(question="x", effort="max"),
        admin_router.CompareRequest(question="x", models=["gpt-4"]),
        admin_router.CompareRequest(question="x" * 2001),
    ):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(admin_router.admin_compare_models(bad, admin_user))
        assert exc.value.status_code == 400


def test_subagent_tool_skips_gemini_synthesis(monkeypatch):
    """由 Claude 回答時，整份文件分析不再額外呼叫 Gemini 潤飾摘要（曾造成單題超過 60 秒）。"""
    seen = {}

    async def fake_subagent(**kw):
        seen.update(kw)
        return {"distilled_report": "報告", "source_card": None}

    monkeypatch.setattr(ca, "execute_isolated_subagent", fake_subagent)
    text, _, _, is_error = asyncio.run(
        ca.run_tool(USER, "delegate_to_document_subagent", {"task_description": "統計第六分區", "focus_scope": "06-"}, True, None, None)
    )
    assert text == "報告" and not is_error
    assert seen["use_llm_synthesis"] is False

