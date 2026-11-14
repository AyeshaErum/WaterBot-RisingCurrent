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


def test_listen_commands_answers_and_memory(client, monkeypatch):
    import voice
    heard = iter(["What should I do today?", "and why?", "follow me", "okay goodbye"])
    monkeypatch.setattr(voice, "transcribe", lambda wav: next(heard))
    seen = []
    real_ask = llm.ask
    monkeypatch.setattr(llm, "ask", lambda q, s, history=None: seen.append(history) or real_ask(q, s, history))
    r = client.post("/api/v1/listen?new=1", data=b"wav").get_json()
    assert r["heard"] == "What should I do today?" and "RO" in r["answer"]
    client.post("/api/v1/listen", data=b"wav")
    assert seen[1][0]["farmer"] == "What should I do today?"      # follow-up sees the earlier turn
    assert client.post("/api/v1/listen", data=b"wav").get_json()["command"] == "follow"
    assert client.post("/api/v1/listen", data=b"wav").get_json()["command"] == "bye"
