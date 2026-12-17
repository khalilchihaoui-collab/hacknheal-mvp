"""Regression tests for stabilization fixes: isolation, media guard, deid, events sync, and multilingual safety."""
import importlib

from fastapi.testclient import TestClient

from spa import deid, doctor, safety
from spa.extraction import rule_extract


def _fresh_client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setenv("SPA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("SPA_PROFILE_PATH", str(tmp_path / "profile.json"))
    monkeypatch.setenv("SPA_THREAD_PATH", str(tmp_path / "thread.json"))
    import spa.api as api

    importlib.reload(api)
    return TestClient(api.app)


def test_profile_and_treatments_are_isolated_per_user(tmp_path, monkeypatch):
    client = _fresh_client(tmp_path, monkeypatch)
    r1 = client.put(
        "/api/profile",
        headers={"X-User-Id": "alice"},
        json={"display_name": "Alice A.", "age": 34},
    )
    assert r1.status_code == 200
    t1 = client.put(
        "/api/treatments",
        headers={"X-User-Id": "alice"},
        json={"treatments": [{"id": "a1", "name": "Metformine", "dose_text": "500 mg"}]},
    )
    assert t1.status_code == 200

    bob_prof = client.get("/api/profile", headers={"X-User-Id": "bob"}).json()
    bob_tx = client.get("/api/treatments", headers={"X-User-Id": "bob"}).json()["treatments"]
    assert bob_prof.get("display_name") != "Alice A."
    assert bob_tx == []


def test_media_path_traversal_is_blocked(tmp_path, monkeypatch):
    client = _fresh_client(tmp_path, monkeypatch)
    bad_entry = client.post(
        "/api/entries",
        headers={"X-User-Id": "u1"},
        json={
            "entry": {
                "date": "2026-12-01",
                "attachments": [{"id": "evil", "local_ref": "spa/api.py", "mime": "text/plain"}],
            }
        },
    )
    assert bad_entry.status_code == 422

    # Even if an entry row already had a bad local_ref, /api/media refuses to serve outside media/.
    import spa.api as api
    from spa.models import Entry

    api.store.upsert_entry(
        "u2",
        Entry(
            date="2026-12-01",
            attachments=[{"id": "leak1", "local_ref": "../hacknheal-mvp/spa/api.py", "mime": "text/plain"}],
        ),
    )
    res = client.get("/api/media/leak1", headers={"X-User-Id": "u2"})
    assert res.status_code == 404


def test_deid_scrubs_phones_and_nested_fields():
    out = deid.scrub({
        "card": {"patient": "Ali Ben Salah", "flags": [{"date": "2026-11-14", "note": "Appeler +216 20 123 456"}]},
        "entries": [{
            "date": "2026-11-14",
            "events": [{"time": "09:00", "detail": "Visite chez Karim Mansour, tel 21 654 321"}],
            "meals": [{"time": "12:00", "description": "Déjeuner avec Sami Trabelsi"}],
        }],
        "raw_text": "Mon email est ali@example.tn",
    })
    sent_str = str(out["sent"])
    assert "Ali Ben Salah" not in sent_str
    assert "20 123 456" not in sent_str
    assert "21 654 321" not in sent_str
    assert "Karim Mansour" not in sent_str
    assert "Sami Trabelsi" not in sent_str
    assert "ali@example.tn" not in sent_str


def test_events_sync_into_entry_and_clinician_card(tmp_path, monkeypatch):
    client = _fresh_client(tmp_path, monkeypatch)
    h = {"X-User-Id": "demo"}
    client.put(
        "/api/treatments",
        headers=h,
        json={"treatments": [{"id": "t2", "name": "Insuline glargine", "route": "injection"}]},
    )
    client.post("/api/events", headers=h, json={
        "date": "2026-12-05", "time": "08:00", "type": "insuline", "detail": "abdomen_l", "site": "abdomen_l",
    })
    client.post("/api/events", headers=h, json={
        "date": "2026-12-05", "time": "08:15", "type": "glycemie", "detail": "glycémie", "value_g_l": 1.35,
    })
    client.post("/api/events", headers=h, json={
        "date": "2026-12-05", "time": "09:00", "type": "symptome", "detail": "vertiges", "severity": 6,
    })
    ev_meal = client.post("/api/events", headers=h, json={
        "date": "2026-12-05", "time": "12:30", "type": "repas", "meal_type": "dejeuner", "detail": "couscous",
    })
    entry = ev_meal.json()["entry"]
    assert entry["symptoms"]["dizziness"] == 6
    assert entry["glycemie_g_l"] == 1.35
    assert entry["meds_taken"][0]["treatment_id"] == "t2"
    assert entry["meals"][0]["type"] == "dejeuner"

    card = client.get("/api/doctor/card", headers=h).json()
    assert card["reported"][0]["symptom"] == "dizziness"
    assert card["treatments"][0]["declared_taken_days"] == 1
    assert card["meals_summary"]["days_with_meal_logged"] == 1


def test_doctor_english_refusal_and_preceded_with_date(tmp_path, monkeypatch):
    client = _fresh_client(tmp_path, monkeypatch)
    h = {"X-User-Id": "doc_test"}
    client.post("/api/seed/demo", headers=h)

    dose_en = client.post("/api/doctor/ask", headers=h, json={"question": "Should I increase the dose?"}).json()
    assert dose_en["message"]["blocks"][0]["type"] == "refusal"

    diag_en = client.post("/api/doctor/ask", headers=h, json={"question": "Does he have diabetic neuropathy?"}).json()
    assert diag_en["message"]["blocks"][0]["type"] == "refusal"

    chain_14 = client.post("/api/doctor/ask", headers=h, json={"question": "Qu'est-ce qui a précédé les vertiges du 14 ?"}).json()
    block_types = [b["type"] for b in chain_14["message"]["blocks"]]
    assert "chain" in block_types and "quote" in block_types and "stats" in block_types
    stats_block = next(b for b in chain_14["message"]["blocks"] if b["type"] == "stats")
    assert any("sommeil court" in item["label"] for item in stats_block["items"])


def test_thread_ids_remain_unique_past_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("SPA_THREAD_PATH", str(tmp_path / "thread.json"))
    reply = {"blocks": [{"type": "summary", "text": "ok"}], "sources": [], "safety": {}, "mode": "déterministe"}
    for i in range(25):
        thread = doctor.append_thread("u", f"Q{i}", reply, limit=10)
    ids = [m["id"] for m in thread]
    assert len(ids) == len(set(ids)) == 10


def test_derja_and_french_offline_extraction_and_red_flags():
    ex = rule_extract("نمت 3 سوايع، خذيت إنسولين، و بعدها حسيت بدوخة")
    assert ex.sleep_hours == 3.0
    assert ex.symptoms["dizziness"] == 5
    assert "insuline" in ex.meds

    assert "chest pain" in safety.red_flags("J'ai une douleur thoracique")
    assert "trouble breathing" in safety.red_flags("ما نجمش نتنفس")
