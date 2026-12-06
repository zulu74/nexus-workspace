"""Chat service: auth, tenant isolation, persistence and WebSocket delivery."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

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


def test_health():
    assert client.get("/healthz").json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-token"}])
def test_rest_requires_a_valid_token(headers):
    assert client.get("/channels", headers=headers).status_code in (401, 403)


def test_token_signed_with_another_secret_is_rejected():
    forged = token_for("org-a", secret="some-other-secret-" + "y" * 30)
    assert client.get("/channels", headers=auth(forged)).status_code == 401


def test_expired_token_is_rejected():
    expired = token_for("org-a", expires_in=-60)
    assert client.get("/channels", headers=auth(expired)).status_code == 401


def test_general_channel_is_created_once_per_org():
    t = token_for("org-general")
    first = client.get("/channels", headers=auth(t)).json()
    second = client.get("/channels", headers=auth(t)).json()
    assert [c["name"] for c in first] == ["general"]
    assert first == second


def test_channels_are_scoped_to_the_org():
    a, b = token_for("org-scope-a"), token_for("org-scope-b")
    client.post("/channels", json={"name": "secret-plans"}, headers=auth(a))
    names_b = [c["name"] for c in client.get("/channels", headers=auth(b)).json()]
    assert "secret-plans" not in names_b


def test_other_orgs_channel_id_is_a_404():
    a, b = token_for("org-guess-a"), token_for("org-guess-b")
    chan = client.post("/channels", json={"name": "private"}, headers=auth(a)).json()
    r = client.get(f"/channels/{chan['id']}/messages", headers=auth(b))
    assert r.status_code == 404


def test_websocket_message_is_delivered_and_persisted():
    t = token_for("org-ws", "alice@org-ws.example.com")
    chan = client.post("/channels", json={"name": "ops"}, headers=auth(t)).json()
    with client.websocket_connect(f"/ws/{chan['id']}?token={t}") as ws:
        assert ws.receive_json()["type"] == "system"  # "joined"
        ws.send_text("hello team")
        msg = ws.receive_json()
    assert msg["type"] == "message"
    assert msg["content"] == "hello team"
    assert msg["user_email"] == "alice@org-ws.example.com"
    stored = client.get(f"/channels/{chan['id']}/messages", headers=auth(t)).json()
    assert [m["content"] for m in stored] == ["hello team"]


def test_websocket_with_bad_token_is_closed_4401():
    with pytest.raises(WebSocketDisconnect) as err:
        with client.websocket_connect("/ws/whatever?token=garbage"):
            pass
    assert err.value.code == 4401


def test_websocket_to_another_orgs_channel_is_closed_4404():
    a, b = token_for("org-wsx-a"), token_for("org-wsx-b")
    chan = client.post("/channels", json={"name": "private"}, headers=auth(a)).json()
    with pytest.raises(WebSocketDisconnect) as err:
        with client.websocket_connect(f"/ws/{chan['id']}?token={b}"):
            pass
    assert err.value.code == 4404
