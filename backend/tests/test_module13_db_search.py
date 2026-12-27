"""模組 13：資料庫端混合檢索 — 需要一個裝有 pgvector 的 PostgreSQL 才會執行。

這組測試直接對真正的資料庫執行 013 遷移檔裡的 SQL 函數，驗證：
  1. 社內文件不會被其他社搜到（權限隔離）
  2. 超過 1000 個分塊時不會漏資料
  3. 關鍵字裡的萬用字元不會被當成萬用字元

執行方式（在 backend/ 目錄；資料庫需已建立 documents / document_chunks 並執行過 013 遷移檔）：
    TEST_DATABASE_URL=postgresql://service_role:test@127.0.0.1:54329/ragtest \\
        python -m pytest tests/test_module13_db_search.py -q
未設定 TEST_DATABASE_URL 時自動略過。
"""
import asyncio
import math
import os
import random
import sys
import uuid
from pathlib import Path

import pytest

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="未設定 TEST_DATABASE_URL")

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_ANON_KEY", "sb_publishable_" + "x" * 40)
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "sb_secret_" + "x" * 40)
os.environ.setdefault("GEMINI_API_KEY", "test-key")
os.environ["LANGSMITH_TRACING"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import auth  # noqa: E402
from app.services import hybrid_search as hs  # noqa: E402

DIM = 768
CLUB_A, CLUB_B = str(uuid.uuid4()), str(uuid.uuid4())


def unit_vec(seed: int) -> list[float]:
    rnd = random.Random(seed)
    v = [rnd.gauss(0, 1) for _ in range(DIM)]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def near(base: list[float], seed: int, noise: float = 0.05) -> list[float]:
    rnd = random.Random(seed)
    v = [b + rnd.gauss(0, noise / math.sqrt(DIM)) for b in base]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def vec_literal(v) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


QUERY_VEC = unit_vec(1)


class _Rpc:
    def __init__(self, conn, name, params):
        self.conn, self.name, self.params = conn, name, params

    def execute(self):
        import psycopg
        from psycopg.rows import dict_row

        p = dict(self.params)
        if "query_embedding" in p:
            p["query_embedding"] = vec_literal(p["query_embedding"])
        args = ", ".join(f"{k} => %({k})s" for k in p)
        with self.conn.cursor(row_factory=dict_row) as cur:
            try:
                cur.execute(f"select * from public.{self.name}({args})", p)
                rows = cur.fetchall()
            except psycopg.Error:
                self.conn.rollback()
                raise
        self.conn.commit()
        for r in rows:
            for k, v in list(r.items()):
                if isinstance(v, uuid.UUID):
                    r[k] = str(v)
        return type("Res", (), {"data": rows})()


class FakeSupabase:
    """只實作 rpc()，把呼叫轉成對測試資料庫的 SQL 函數呼叫。"""

    def __init__(self, conn):
        self.conn = conn

    def rpc(self, name, params):
        return _Rpc(self.conn, name, params)


@pytest.fixture(scope="module")
def conn():
    import psycopg

    c = psycopg.connect(DB_URL)
    with c.cursor() as cur:
        cur.execute("truncate public.document_chunks, public.documents, public.clubs cascade")
        cur.execute("insert into public.clubs (id, name) values (%s, '甲社'), (%s, '乙社')", (CLUB_A, CLUB_B))

        def add_doc(name, scope, club, status="completed", category=None):
            did = str(uuid.uuid4())
            cur.execute(
                "insert into public.documents (id, filename, scope, club_id, status) values (%s,%s,%s,%s,%s)",
                (did, name, scope, club, status),
            )
            return did, category

        def add_chunk(doc, idx, content, vec):
            did, category = doc
            meta = {"extracted_metadata": {"category": category}} if (idx == 0 and category) else {}
            cur.execute(
                "insert into public.document_chunks (document_id, chunk_index, content, metadata, embedding) "
                "values (%s,%s,%s,%s::jsonb,%s::vector)",
                (did, idx, content, __import__("json").dumps(meta), vec_literal(vec)),
            )

        district = add_doc("地區公告.pdf", "district", None, category="會議與活動通知")
        add_chunk(district, 0, "地區年會將於四月舉行，請各社踴躍報名。", near(QUERY_VEC, 10))
        add_chunk(district, 1, "保齡球聯誼賽報名表", unit_vec(11))

        a_doc = add_doc("甲社理事會紀錄.pdf", "club", CLUB_A, category="規章與財務文件")
        add_chunk(a_doc, 0, "甲社機密：本月理事會決議調整社費。", near(QUERY_VEC, 20))

        b_doc = add_doc("乙社理事會紀錄.pdf", "club", CLUB_B)
        add_chunk(b_doc, 0, "乙社機密：本月理事會決議更換會議地點。", near(QUERY_VEC, 30))

        pending = add_doc("處理中.pdf", "district", None, status="processing")
        add_chunk(pending, 0, "尚未完成的地區公告，理事會", near(QUERY_VEC, 40))

        wild = add_doc("折扣說明.txt", "district", None)
        add_chunk(wild, 0, "會費享有 50% 優惠", unit_vec(50))
        add_chunk(wild, 1, "會費享有 500 元優惠", unit_vec(51))

        # 1500 個無關分塊（超過 PostgREST 單次 1000 筆上限），最後才放入一筆目標
        bulk = add_doc("大量文件.txt", "district", None)
        for i in range(1500):
            add_chunk(bulk, i, f"一般內容第 {i} 段", unit_vec(1000 + i))
        add_chunk(bulk, 1500, "壓軸段落：扶輪基金捐獻辦法", near(QUERY_VEC, 99, noise=0.02))
    c.commit()
    yield c
    c.close()


@pytest.fixture
def search(conn, monkeypatch):
    fake = FakeSupabase(conn)
    monkeypatch.setattr(hs, "get_admin_supabase", lambda: fake)

    async def fake_embed(q):
        return QUERY_VEC

    monkeypatch.setattr(hs, "embed_query", fake_embed)

    async def no_llm_rerank(query, candidates, top_k=8):
        return candidates[:top_k]

    monkeypatch.setattr(hs, "rerank_candidates", no_llm_rerank)

    def run(user, query, **kw):
        return asyncio.run(hs.execute_hybrid_rerank_search(user=user, query=query, **kw))

    return run


def user_of(club_id=None, role="member"):
    return auth.AuthenticatedUser(id="u", email="e", access_token="t", supabase=None, club_id=club_id, role=role)


def filenames(results):
    return {r["filename"] for r in results}


def test_club_a_sees_district_and_own_but_never_club_b(search):
    res = search(user_of(CLUB_A), "理事會", top_k=20)
    names = filenames(res)
    assert "甲社理事會紀錄.pdf" in names
    assert "乙社理事會紀錄.pdf" not in names
    assert all("乙社機密" not in r["content"] for r in res)


def test_club_b_sees_own_but_never_club_a(search):
    res = search(user_of(CLUB_B), "理事會", top_k=20)
    names = filenames(res)
    assert "乙社理事會紀錄.pdf" in names and "甲社理事會紀錄.pdf" not in names


def test_vector_only_query_also_respects_isolation(search):
    """沒有任何關鍵字命中時（純語意），也不能把別社文件帶出來。"""
    res = search(user_of(CLUB_A), "zzzz qqqq", top_k=20)
    assert res, "向量檢索應該有結果"
    assert "乙社理事會紀錄.pdf" not in filenames(res)
    assert "甲社理事會紀錄.pdf" in filenames(res)


def test_account_without_club_sees_only_district(search):
    names = filenames(search(user_of(None), "理事會 zzzz", top_k=30))
    assert "甲社理事會紀錄.pdf" not in names and "乙社理事會紀錄.pdf" not in names
    assert "地區公告.pdf" in names


def test_admin_sees_everything(search):
    names = filenames(search(user_of(None, role="admin"), "理事會", top_k=20))
    assert {"甲社理事會紀錄.pdf", "乙社理事會紀錄.pdf"} <= names


def test_documents_still_processing_are_not_searched(search):
    assert "處理中.pdf" not in filenames(search(user_of(None, role="admin"), "理事會", top_k=30))


def test_document_filter_cannot_reach_other_clubs_document(search, conn):
    with conn.cursor() as cur:
        cur.execute("select id from public.documents where filename = '乙社理事會紀錄.pdf'")
        b_id = str(cur.fetchone()[0])
    conn.commit()
    assert search(user_of(CLUB_A), "理事會", document_id_filter=b_id, top_k=20) == []
    assert filenames(search(user_of(CLUB_B), "理事會", document_id_filter=b_id, top_k=20)) == {"乙社理事會紀錄.pdf"}


def test_nothing_is_dropped_beyond_1000_chunks(search):
    """目標分塊排在第 1501 筆；舊做法整批抓回時會被 1000 筆上限截掉。"""
    res = search(user_of(CLUB_A), "扶輪基金捐獻", top_k=8)
    assert any("壓軸段落" in r["content"] for r in res)
    res = search(user_of(CLUB_A), "zzzz qqqq", top_k=8)
    assert any("壓軸段落" in r["content"] for r in res), "純向量檢索也應找到最相近的第 1501 筆"


def test_like_wildcards_in_keywords_are_literal(search):
    res = search(user_of(CLUB_A), "50%", top_k=20)
    kw_hits = [r for r in res if r.get("match_type") in ("keyword", "hybrid")]
    assert [r["raw_content"] for r in kw_hits] == ["會費享有 50% 優惠"]


def test_category_filter_and_fallback(search):
    res = search(user_of(CLUB_A), "理事會 年會", category_filter="會議與活動通知", top_k=30)
    assert filenames(res) == {"地區公告.pdf"}
    # 沒有任何文件屬於該類別時不過濾（與原行為一致）
    res = search(user_of(CLUB_A), "理事會", category_filter="不存在的類別", top_k=30)
    assert "甲社理事會紀錄.pdf" in filenames(res)


def test_results_carry_scope_and_match_type(search):
    res = search(user_of(CLUB_A), "理事會", top_k=20)
    own = next(r for r in res if r["filename"] == "甲社理事會紀錄.pdf")
    assert own["scope"] == "club" and own["match_type"] == "hybrid"
    assert own["content"].startswith("【⚡關鍵字「理事會」精準命中行")


def test_functions_not_callable_by_logged_in_users(conn):
    """函數的『所屬社』由呼叫端傳入，所以一般登入者（authenticated）不可直接呼叫。"""
    import psycopg

    with conn.cursor() as cur:
        for fn in (
            "public.searchable_documents(uuid, boolean, uuid, text)",
            "public.search_chunks_by_vector(vector, uuid, boolean, uuid, text, float, int)",
            "public.search_chunks_by_keywords(text[], uuid, boolean, uuid, text, int)",
        ):
            for role in ("authenticated", "anon"):
                cur.execute("select has_function_privilege(%s, %s, 'execute')", (role, fn))
                assert cur.fetchone()[0] is False, f"{role} 不應能呼叫 {fn}"
            cur.execute("select has_function_privilege('service_role', %s, 'execute')", (fn,))
            assert cur.fetchone()[0] is True
    conn.commit()
