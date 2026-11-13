import pytest

import app as webapp
import db
import llm
import worker
from tests.test_narrative import snapshot


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    db.init()
    monkeypatch.setitem(llm.STATUS, "provider", None)   # offline: keyword answers only
    monkeypatch.setattr(worker, "STATE", snapshot(1285))
    return webapp.app.test_client()


def test_pages_and_state(client):
    for path in ("/", "/tech", "/legacy", "/api/v1/state", "/api/v1/alerts", "/api/v1/messages"):
        assert client.get(path).status_code == 200, path


def test_ask_offline(client):
    r = client.post("/api/v1/ask", json={"question": "What should I do today?"}).get_json()
    assert r["generated_by"] == "template" and "RO" in r["answer"]
    assert client.post("/api/v1/ask", json={}).status_code == 400


def test_send_text_requires_text(client):
    assert client.post("/api/v1/actions/send_text", json={}).status_code == 400
