"""模組 12：各社可上傳地區公開文件 — 不需連線 Supabase 的單元測試。

執行方式（在 backend/ 目錄）：
    python -m pytest tests/test_module12_club_publish.py -q
"""
import os
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_ANON_KEY", "sb_publishable_" + "x" * 40)
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "sb_secret_" + "x" * 40)
os.environ.setdefault("GEMINI_API_KEY", "test-key")
os.environ["LANGSMITH_TRACING"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import auth  # noqa: E402
from app.routers import documents  # noqa: E402
from app.services import visibility  # noqa: E402


def make_user(uid="club-a-user", club_id="club-a", role="member"):
    return auth.AuthenticatedUser(
        id=uid, email="x@clubs.3523.local", access_token="t", supabase=None,
        club_id=club_id, club_name="甲社", role=role,
    )


def test_club_account_can_publish_district_document():
    assert documents.resolve_upload_scope(make_user(), "district") == ("district", None)


def test_club_account_defaults_to_club_scope_when_unspecified():
    """沒指定範圍時一律社內，避免誤把社內資料公開。"""
    assert documents.resolve_upload_scope(make_user(), None) == ("club", "club-a")
    assert documents.resolve_upload_scope(make_user(), "") == ("club", "club-a")


def test_club_scope_still_bound_to_own_club():
    assert documents.resolve_upload_scope(make_user(), "club") == ("club", "club-a")


def test_unknown_scope_rejected():
    with pytest.raises(HTTPException) as exc:
        documents.resolve_upload_scope(make_user(), "division")
    assert exc.value.status_code == 400


def test_admin_without_club_defaults_to_district():
    admin = make_user(uid="admin", club_id=None, role="admin")
    assert documents.resolve_upload_scope(admin, None) == ("district", None)


def test_club_cannot_overwrite_other_uploaders_document_by_same_filename():
    docs = [
        {"id": "d1", "user_id": "club-b-user", "filename": "公告.pdf"},
        {"id": "d2", "user_id": "admin", "filename": "公告.pdf"},
        {"id": "d3", "user_id": "club-a-user", "filename": "公告.pdf"},
    ]
    assert [d["id"] for d in documents.owned_or_all(make_user(), docs)] == ["d3"]


def test_admin_can_still_revise_any_document():
    docs = [{"id": "d1", "user_id": "club-b-user"}, {"id": "d2", "user_id": "admin"}]
    admin = make_user(uid="admin", club_id=None, role="admin")
    assert len(documents.owned_or_all(admin, docs)) == 2


class _FakeClubs:
    def __init__(self, rows):
        self.rows, self.asked = rows, None

    def table(self, name):
        assert name == "clubs"
        return self

    def select(self, cols):
        return self

    def in_(self, col, values):
        self.asked = set(values)
        return self

    def execute(self):
        return type("R", (), {"data": [r for r in self.rows if r["auth_user_id"] in self.asked]})()


def test_publisher_name_shown_only_for_district_documents_uploaded_by_a_club():
    fake = _FakeClubs([{"auth_user_id": "club-a-user", "name": "甲社"}])
    docs = [
        {"id": "d1", "scope": "district", "user_id": "club-a-user"},
        {"id": "d2", "scope": "district", "user_id": "admin"},
        {"id": "d3", "scope": "club", "user_id": "club-a-user"},
    ]
    out = documents.attach_publisher_names(fake, docs)
    assert out[0]["published_by"] == "甲社"
    assert out[1]["published_by"] is None
    assert "published_by" not in out[2]
    assert fake.asked == {"club-a-user", "admin"}


def test_other_club_still_cannot_see_club_scope_document():
    """開放上傳公開文件不影響社內文件的隔離。"""
    other = make_user(uid="club-b-user", club_id="club-b")
    assert visibility.can_view(other, {"scope": "club", "club_id": "club-a"}) is False
    assert visibility.can_view(other, {"scope": "district", "club_id": None}) is True
