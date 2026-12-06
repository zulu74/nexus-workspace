"""Docs service: auth, versioning (nothing is overwritten) and tenant isolation."""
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


def new_doc(token, title="Plan", content="v1 text"):
    r = client.post("/documents", json={"title": title, "content": content}, headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_health():
    assert client.get("/healthz").json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}])
def test_requires_a_valid_token(headers):
    assert client.get("/documents", headers=headers).status_code in (401, 403)


def test_forged_and_expired_tokens_are_rejected():
    for bad in (token_for("o", secret="another-secret-" + "z" * 30), token_for("o", expires_in=-60)):
        assert client.get("/documents", headers=auth(bad)).status_code == 401


def test_create_then_read_back():
    t = token_for("org-d1")
    doc_id = new_doc(t, "Budget", "first draft")
    doc = client.get(f"/documents/{doc_id}", headers=auth(t)).json()
    assert doc["title"] == "Budget"
    assert doc["content"] == "first draft"
    assert doc["version_number"] == 1


def test_each_save_is_a_new_version_and_old_ones_survive():
    t = token_for("org-d2")
    doc_id = new_doc(t, content="one")
    assert client.put(f"/documents/{doc_id}", json={"content": "two"}, headers=auth(t)).json() == {"version_number": 2}
    assert client.put(f"/documents/{doc_id}", json={"content": "three"}, headers=auth(t)).json() == {"version_number": 3}
    latest = client.get(f"/documents/{doc_id}", headers=auth(t)).json()
    assert (latest["content"], latest["version_number"]) == ("three", 3)
    versions = client.get(f"/documents/{doc_id}/versions", headers=auth(t)).json()
    assert [v["version_number"] for v in versions] == [3, 2, 1]
    old = client.get(f"/documents/{doc_id}/versions/1", headers=auth(t)).json()
    assert old["content"] == "one"


def test_missing_version_and_document_are_404():
    t = token_for("org-d3")
    doc_id = new_doc(t)
    assert client.get(f"/documents/{doc_id}/versions/99", headers=auth(t)).status_code == 404
    assert client.get("/documents/does-not-exist", headers=auth(t)).status_code == 404


def test_list_only_shows_own_orgs_documents():
    a, b = token_for("org-d4a"), token_for("org-d4b")
    new_doc(a, "A-only")
    assert "A-only" not in [d["title"] for d in client.get("/documents", headers=auth(b)).json()]


def test_other_org_cannot_read_write_or_list_versions():
    a, b = token_for("org-d5a"), token_for("org-d5b")
    doc_id = new_doc(a, content="confidential")
    assert client.get(f"/documents/{doc_id}", headers=auth(b)).status_code == 404
    assert client.put(f"/documents/{doc_id}", json={"content": "overwrite"}, headers=auth(b)).status_code == 404
    assert client.get(f"/documents/{doc_id}/versions", headers=auth(b)).status_code == 404
    assert client.get(f"/documents/{doc_id}/versions/1", headers=auth(b)).status_code == 404
    # and the owner's document is untouched
    assert client.get(f"/documents/{doc_id}", headers=auth(a)).json()["content"] == "confidential"
