import importlib
import itertools

import pyotp
import pytest
from fastapi.testclient import TestClient

from app import main
from app.throttle import FailureThrottle

client = TestClient(main.app)
_ids = itertools.count()


@pytest.fixture(autouse=True)
def fresh_throttles():
    for t in (main.login_by_email, main.login_by_ip, main.mfa_enrol_by_user):
        t._failures.clear()


def make_org(password="CorrectHorse123!"):
    n = next(_ids)
    body = {
        "org_name": f"Org {n}", "org_domain": f"org{n}.example.com",
        "admin_full_name": "Admin", "admin_email": f"admin@org{n}.example.com",
        "admin_password": password,
    }
    r = client.post("/auth/signup", json=body)
    assert r.status_code == 200, r.text
    return body["admin_email"], password, r.json()["access_token"]


# --- JWT secret ----------------------------------------------------------

@pytest.mark.parametrize("value", [None, "", "dev-secret-change-me", "x" * 31])
def test_secret_missing_or_short_refuses_to_start(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("NEXUS_JWT_SECRET", raising=False)
    else:
        monkeypatch.setenv("NEXUS_JWT_SECRET", value)
    with pytest.raises(RuntimeError, match="NEXUS_JWT_SECRET"):
        main.security._load_jwt_secret()


def test_secret_of_minimum_length_is_accepted(monkeypatch):
    monkeypatch.setenv("NEXUS_JWT_SECRET", "y" * 32)
    assert main.security._load_jwt_secret() == "y" * 32


def test_token_signed_with_old_default_secret_is_rejected():
    from jose import jwt
    forged = jwt.encode({"sub": "x", "org_id": "x", "role": "admin"},
                        "dev-secret-change-me", algorithm="HS256")
    r = client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


# --- Throttle unit -------------------------------------------------------

def test_throttle_blocks_then_releases_after_window():
    now = [1000.0]
    t = FailureThrottle(max_failures=3, window_seconds=60, clock=lambda: now[0])
    for _ in range(3):
        assert t.retry_after("k") == 0
        t.record_failure("k")
    assert 0 < t.retry_after("k") <= 61
    assert t.retry_after("other") == 0
    now[0] += 61
    assert t.retry_after("k") == 0


def test_throttle_reset_clears_failures():
    t = FailureThrottle(max_failures=2, window_seconds=60)
    t.record_failure("k"); t.record_failure("k")
    assert t.retry_after("k") > 0
    t.reset("k")
    assert t.retry_after("k") == 0


# --- Login lockout -------------------------------------------------------

def test_login_locks_after_five_bad_passwords_even_with_right_one():
    email, password, _ = make_org()
    for _ in range(5):
        r = client.post("/auth/login", json={"email": email, "password": "wrong"})
        assert r.status_code == 401
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0


def test_successful_login_resets_the_counter():
    email, password, _ = make_org()
    for _ in range(4):
        client.post("/auth/login", json={"email": email, "password": "wrong"})
    assert client.post("/auth/login", json={"email": email, "password": password}).status_code == 200
    for _ in range(4):
        assert client.post("/auth/login", json={"email": email, "password": "wrong"}).status_code == 401


def test_unknown_email_is_throttled_too_without_revealing_existence():
    for _ in range(5):
        assert client.post("/auth/login", json={"email": "nobody@nowhere.example.com",
                                                "password": "x"}).status_code == 401
    assert client.post("/auth/login", json={"email": "nobody@nowhere.example.com",
                                            "password": "x"}).status_code == 429


def test_one_users_lockout_does_not_block_another_user():
    a_email, _, _ = make_org()
    b_email, b_pass, _ = make_org()
    for _ in range(5):
        client.post("/auth/login", json={"email": a_email, "password": "wrong"})
    assert client.post("/auth/login", json={"email": b_email, "password": b_pass}).status_code == 200


def test_lockout_is_written_to_the_audit_log():
    email, password, token = make_org()
    for _ in range(5):
        client.post("/auth/login", json={"email": email, "password": "wrong"})
    main.login_by_email.reset(email.lower())
    main.login_by_ip._failures.clear()
    login = client.post("/auth/login", json={"email": email, "password": password})
    token = login.json()["access_token"]
    events = [e["event"] for e in client.get(
        "/admin/audit-log", headers={"Authorization": f"Bearer {token}"}).json()]
    assert "login_locked" in events


def test_bad_mfa_codes_count_toward_lockout():
    email, password, token = make_org()
    h = {"Authorization": f"Bearer {token}"}
    secret = client.post("/auth/mfa/enroll", headers=h).json()["secret"]
    assert client.post("/auth/mfa/verify", headers=h,
                       json={"code": pyotp.TOTP(secret).now()}).status_code == 200
    for _ in range(5):
        r = client.post("/auth/login", json={"email": email, "password": password,
                                             "mfa_code": "000000"})
        assert r.status_code == 401
    r = client.post("/auth/login", json={"email": email, "password": password,
                                         "mfa_code": pyotp.TOTP(secret).now()})
    assert r.status_code == 429


def test_mfa_verify_endpoint_is_throttled():
    _, _, token = make_org()
    h = {"Authorization": f"Bearer {token}"}
    client.post("/auth/mfa/enroll", headers=h)
    for _ in range(5):
        assert client.post("/auth/mfa/verify", headers=h, json={"code": "000000"}).status_code == 400
    assert client.post("/auth/mfa/verify", headers=h, json={"code": "000000"}).status_code == 429
