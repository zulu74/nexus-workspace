"""Mail service: auth, inbox/sent/read behaviour and tenant isolation."""
import pytest
from fastapi.testclient import TestClient

from app import main

import itertools
import time

from jose import jwt

SECRET = "test-secret-" + "x" * 40
_n = itertools.count()


def token_for(org_id, email=None, secret=SECRET, expires_in=3600):
    n = next(_n)
    claims = {"sub": f"user-{n}", "org_id": org_id, "email": email or f"user{n}@{org_id}.example.com",
              "exp": int(time.time()) + expires_in}
    return jwt.encode(claims, secret, algorithm="HS256")


def auth(token):
    return {"Authorization": f"Bearer {token}"}


client = TestClient(main.app)


def send(token, to, subject="Hi", body="hello"):
    r = client.post("/mail/send", json={"to_email": to, "subject": subject, "body": body}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_health():
    assert client.get("/healthz").json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}])
def test_requires_a_valid_token(headers):
    assert client.get("/mail/inbox", headers=headers).status_code in (401, 403)


def test_forged_and_expired_tokens_are_rejected():
    for bad in (token_for("o", secret="another-secret-" + "z" * 30), token_for("o", expires_in=-60)):
        assert client.get("/mail/inbox", headers=auth(bad)).status_code == 401


def test_send_then_recipient_sees_it_and_sender_has_it_in_sent():
    alice = token_for("org-m1", "alice@org-m1.example.com")
    bob = token_for("org-m1", "bob@org-m1.example.com")
    send(alice, "bob@org-m1.example.com", "Standup", "10 am")
    inbox = client.get("/mail/inbox", headers=auth(bob)).json()
    assert [(m["subject"], m["from_email"], m["is_read"]) for m in inbox] == [
        ("Standup", "alice@org-m1.example.com", False)
    ]
    sent = client.get("/mail/sent", headers=auth(alice)).json()
    assert [m["subject"] for m in sent] == ["Standup"]
    assert client.get("/mail/inbox", headers=auth(alice)).json() == []


def test_mark_read():
    alice = token_for("org-m2", "alice@org-m2.example.com")
    bob = token_for("org-m2", "bob@org-m2.example.com")
    mail_id = send(alice, "bob@org-m2.example.com")
    assert client.post(f"/mail/{mail_id}/read", headers=auth(bob)).json() == {"read": True}
    assert client.get("/mail/inbox", headers=auth(bob)).json()[0]["is_read"] is True


def test_only_the_recipient_can_mark_a_message_read():
    alice = token_for("org-m3", "alice@org-m3.example.com")
    carol = token_for("org-m3", "carol@org-m3.example.com")
    mail_id = send(alice, "bob@org-m3.example.com")
    assert client.post(f"/mail/{mail_id}/read", headers=auth(carol)).status_code == 404
    assert client.post(f"/mail/{mail_id}/read", headers=auth(alice)).status_code == 404


def test_other_orgs_cannot_see_the_message_even_with_the_same_address():
    alice = token_for("org-m4a", "alice@org-m4a.example.com")
    send(alice, "bob@example.com", "Secret")
    outsider = token_for("org-m4b", "bob@example.com")  # same address, different org
    assert client.get("/mail/inbox", headers=auth(outsider)).json() == []
    assert client.get("/mail/sent", headers=auth(outsider)).json() == []


def test_invalid_recipient_address_is_rejected():
    t = token_for("org-m5")
    r = client.post("/mail/send", json={"to_email": "not-an-email", "subject": "s", "body": "b"}, headers=auth(t))
    assert r.status_code == 422
