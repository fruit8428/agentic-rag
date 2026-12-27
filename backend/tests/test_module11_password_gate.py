"""模組 11：強制更改預設密碼 — 不需連線 Supabase 的單元測試。

執行方式（在 backend/ 目錄）：
    python -m pytest tests/test_module11_password_gate.py -q
"""
import asyncio
import os
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

# 設定假的必要環境變數，讓 app.config 可以在沒有真實金鑰的情況下載入
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_ANON_KEY", "sb_publishable_" + "x" * 40)
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "sb_secret_" + "x" * 40)
os.environ.setdefault("GEMINI_API_KEY", "test-key")
os.environ.setdefault("CLUB_PASSWORD_SECRET", "unit-test-secret-0123456789")
os.environ["LANGSMITH_TRACING"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import auth  # noqa: E402
from app.config import settings  # noqa: E402
from app.routers import clubs  # noqa: E402
from app.services import club_secrets  # noqa: E402


def make_user(*, default_pw: bool, role: str = "member", club_id="club-1"):
    return auth.AuthenticatedUser(
        id="u1", email="club-club-1@clubs.3523.local", access_token="t", supabase=None,
        club_id=club_id, club_name="測試社", role=role, using_default_password=default_pw,
    )


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def enforce(monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_PASSWORD_CHANGE", True)


def test_switch_off_default_password_club_is_not_blocked(monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_PASSWORD_CHANGE", False)
    user = make_user(default_pw=True)
    assert user.must_change_password is False
    assert run(auth.require_club_member(user)) is user


def test_switch_on_default_password_club_is_blocked(enforce):
    user = make_user(default_pw=True)
    assert user.must_change_password is True
    with pytest.raises(HTTPException) as exc:
        run(auth.require_club_member(user))
    assert exc.value.status_code == 403
    assert "預設密碼" in exc.value.detail


def test_switch_on_changed_password_club_passes(enforce):
    user = make_user(default_pw=False)
    assert run(auth.require_club_member(user)) is user


def test_switch_on_admin_is_never_blocked(enforce):
    user = make_user(default_pw=True, role="admin", club_id=None)
    assert user.must_change_password is False
    assert run(auth.require_club_member(user)) is user


def test_blocked_club_can_still_reach_change_password(enforce):
    """更改密碼端點使用 require_bound_account，被鎖住的社仍然進得來。"""
    user = make_user(default_pw=True)
    assert run(auth.require_bound_account(user)) is user


def test_unbound_account_still_rejected(enforce):
    user = make_user(default_pw=False, club_id=None)
    with pytest.raises(HTTPException) as exc:
        run(auth.require_bound_account(user))
    assert exc.value.status_code == 403


def test_me_reports_must_change_password(enforce):
    res = run(clubs.my_club(make_user(default_pw=True)))
    assert res.using_default_password is True and res.must_change_password is True
    res = run(clubs.my_club(make_user(default_pw=False)))
    assert res.using_default_password is False and res.must_change_password is False


def test_new_password_cannot_equal_default(enforce):
    payload = clubs.ChangeClubPasswordRequest(
        current_password=settings.CLUB_DEFAULT_PASSWORD, new_password=settings.CLUB_DEFAULT_PASSWORD
    )
    with pytest.raises(HTTPException) as exc:
        run(clubs.change_my_club_password(payload, make_user(default_pw=True)))
    assert exc.value.status_code == 400
    assert "預設密碼" in exc.value.detail


def test_default_password_detected_from_encrypted_record(monkeypatch):
    """get_current_user 用 clubs.password_enc 判斷是否仍為預設密碼。"""

    class FakeAuth:
        def get_user(self, token):
            return type("R", (), {"user": type("U", (), {"id": "u1", "email": "c@clubs.3523.local"})()})()

    monkeypatch.setattr(auth, "get_user_supabase", lambda token: type("C", (), {"auth": FakeAuth()})())
    monkeypatch.setattr(auth, "get_admin_supabase", lambda: None)
    creds = type("Cred", (), {"credentials": "tok"})()

    for password, expected in ((settings.CLUB_DEFAULT_PASSWORD, True), ("my-own-secret", False)):
        enc = club_secrets.encrypt_password(password)
        monkeypatch.setattr(
            auth, "load_profile",
            lambda admin, uid, email, enc=enc: {
                "club_id": "club-1", "role": "member", "clubs": {"name": "測試社", "password_enc": enc}
            },
        )
        user = run(auth.get_current_user(creds))
        assert user.using_default_password is expected
        assert user.club_name == "測試社"
