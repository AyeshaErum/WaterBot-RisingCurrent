from datetime import datetime, timezone

import llm
import worker
from config import CONFIG


def snapshot(tds):
    rows = [{"ts": "2026-11-13T09:00:00Z", "source": "esp32", "tds_mgL": tds, "tds_volt": 1.0 + i * 1e-4,
             "ph": 7.0, "ph_volt": 1.5 + i * 1e-4, "turbidity_ntu": 1.0, "turbidity_volt": 2.0 + i * 1e-4,
             "water_level_cm": 4.0, "level_volt": 1.2 + i * 1e-4, "temp_c": 25.0} for i in range(20)]
    now = datetime(2026, 11, 13, 9, 0, 1, tzinfo=timezone.utc)
    return worker.build_snapshot(rows, {}, "tomato", CONFIG, now=now)


def test_blend_numbers_match_everywhere_offline():
    s = snapshot(1285)
    assert s["verdict"]["status"] == "BLEND" and s["blend"]["mode"] == "blend"
    b, n = s["blend"], llm.template_narrative(s)
    hours = f"{b['ro_hours']:.1f}"
    pct = f"{b['ro_pct']:.0f}"
    assert n["generated_by"] == "template"
    for text in (n["dashboard_explanation"], n["nao_speech"], n["whatsapp_actions"], llm.action_plan_text(s)):
        assert hours in text and pct in text, text


def test_safe_template_mentions_only_selected_crop():
    n = llm.template_narrative(snapshot(103))
    assert "tomato" in n["dashboard_explanation"]
    assert not any(c in n["dashboard_explanation"] for c in ("barley", "date palm", "lettuce"))
