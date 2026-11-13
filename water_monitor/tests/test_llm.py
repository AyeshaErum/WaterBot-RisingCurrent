import json
import time

import pytest

import llm
from tests.test_narrative import snapshot

REPLY = json.dumps({"dashboard_explanation": "Too salty for tomato.", "nao_speech": "Too salty.",
                    "whatsapp_actions": "1. Mix 25% RO"})


@pytest.fixture
def fake_llm(monkeypatch):
    calls = []

    def fake(system, user):
        calls.append(system)
        return REPLY if "Return JSON" in system else "The water is too salty for tomato."
    monkeypatch.setitem(llm.PROVIDERS, "openrouter", fake)
    monkeypatch.setitem(llm.STATUS, "provider", "openrouter")
    llm.ANALYSIS.clear()
    llm.ANALYSIS["status"] = "none"
    return calls


def wait_ready():
    for _ in range(100):
        if llm.ANALYSIS.get("status") == "ready":
            return
        time.sleep(0.01)
    raise AssertionError("analysis never finished")


def test_analysis_runs_once_per_request_and_notifies(fake_llm):
    got = []
    assert llm.request_analysis(snapshot(1285), "alert", [7], on_ready=got.append)
    wait_ready()
    assert len(fake_llm) == 1
    assert llm.ANALYSIS["generated_by"] == "llm" and llm.ANALYSIS["alert_ids"] == [7]
    assert got and got[0]["nao_speech"] == "Too salty."


def test_analysis_falls_back_to_template_when_llm_fails(fake_llm, monkeypatch):
    monkeypatch.setitem(llm.PROVIDERS, "openrouter", lambda s, u: (_ for _ in ()).throw(RuntimeError("429")))
    llm.request_analysis(snapshot(1285), "asked")
    wait_ready()
    assert llm.ANALYSIS["generated_by"] == "template" and "429" in llm.ANALYSIS["llm_error"]


def test_ask_uses_llm_then_keyword_fallback(fake_llm, monkeypatch):
    r = llm.ask("Is it safe?", snapshot(1285))
    assert r["generated_by"] == "llm" and r["status_color"] == "yellow"
    monkeypatch.setitem(llm.STATUS, "provider", None)          # LLM off
    r = llm.ask("what should I do?", snapshot(1285))
    assert r["generated_by"] == "template" and "RO" in r["answer"]


def test_keyword_answers_other_crop_only_when_asked():
    s = snapshot(1285)
    assert "date palm" in llm.keyword_answer("can I use it for date palm?", s)
    assert "date palm" not in llm.keyword_answer("is the water safe?", s)


def test_template_narrative_needs_no_llm(fake_llm):
    llm.template_narrative(snapshot(1285))
    assert fake_llm == []


def test_alert_during_running_analysis_is_queued_not_lost(fake_llm, monkeypatch):
    import threading
    gate = threading.Event()
    def slow(system, user):
        gate.wait(2); fake_llm.append(system); return REPLY
    monkeypatch.setitem(llm.PROVIDERS, "openrouter", slow)
    llm.request_analysis(snapshot(1285), "alert", [1])
    assert llm.request_analysis(snapshot(1285), "alert", [2]) is False   # busy -> queued
    gate.set()
    for _ in range(200):
        if llm.ANALYSIS.get("alert_ids") == [2] and llm.ANALYSIS.get("status") == "ready":
            break
        time.sleep(0.01)
    assert llm.ANALYSIS["alert_ids"] == [2] and len(fake_llm) == 2
