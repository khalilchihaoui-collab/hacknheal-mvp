"""Phase 2: per-patient records, uploads, translation guards, brief and shared assets.

These tests deliberately exercise the boundary the demo promises: one browser id cannot
read another patient's uploaded file, a partial date stays partial, and a translation
never silently loses a dose or a date.
"""
import importlib
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from spa import uploads
from spa.translation import translate

ROOT = Path(__file__).resolve().parent.parent


def png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), (15, 118, 110)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SPA_DB_PATH", str(tmp_path / "api.db"))
    monkeypatch.setenv("SPA_PROFILE_PATH", str(tmp_path / "profile.json"))
    monkeypatch.setenv("SPA_THREAD_PATH", str(tmp_path / "thread.json"))
    monkeypatch.setenv("SPA_RECORDS_DIR", str(tmp_path / "records"))
    # Keep uploads inside the test directory instead of the real media folder.
    monkeypatch.setattr(uploads, "ROOT", tmp_path)
    monkeypatch.setattr(uploads, "MEDIA_ROOT", tmp_path / "media")
    monkeypatch.setattr(uploads, "UPLOAD_ROOT", tmp_path / "media" / "uploads")
    import spa.api as api

    importlib.reload(api)
    return TestClient(api.app)


def test_profile_medicines_and_diagnoses_are_per_patient(client):
    h = {"X-User-Id": "phase2_a"}
    prof = client.put("/api/profile", headers=h, json={
        "display_name": "Nour", "age": 34, "sex": "female", "diabetes_type": "type1",
        "weight_kg": 61.2, "height_cm": 165, "region": "Sousse",
        "doctor_name": "Dr Ben Ali", "allergies_status": "none_known",
    }).json()
    assert prof["display_name"] == "Nour" and prof["age"] == 34
    assert prof["allergies_status"] == "none_known"

    other = client.get("/api/profile", headers={"X-User-Id": "phase2_b"}).json()
    assert other["display_name"] == "" and other["age"] is None

    med = client.post("/api/medications", headers=h, json={
        "name": "Metformine", "dose_text": "1000 mg", "frequency_text": "2 fois par jour",
        "start_date": "2026-01",
    }).json()["medication"]
    assert med["dose_text"] == "1000 mg"
    assert med["start_date"] == "2026-01" and med["start_date_precision"] == "month"

    dx = client.post("/api/diagnoses", headers=h, json={
        "label": "Diabète de type 1", "diagnosed_on": "2018", "source": "doctor_confirmed",
    }).json()["diagnosis"]
    assert dx["diagnosed_on"] == "2018" and dx["date_precision"] == "year"
    assert dx["source"] == "doctor_confirmed"

    # A patient-reported diagnosis is never promoted to confirmed.
    dx2 = client.post("/api/diagnoses", headers=h, json={
        "label": "Neuropathie", "source": "patient_reported",
    }).json()["diagnosis"]
    assert dx2["source"] == "patient_reported"

    assert len(client.get("/api/medications", headers=h).json()["medications"]) == 1
    assert client.get("/api/medications", headers={"X-User-Id": "phase2_b"}).json()["medications"] == []


def test_upload_is_validated_linked_and_owner_scoped(client):
    h = {"X-User-Id": "phase2_upload"}
    client.post("/api/seed/demo", headers=h)
    ev = client.post("/api/events", headers=h, json={
        "date": "2026-11-30", "time": "10:30", "type": "symptome",
        "detail": "vertiges", "regions": ["head"],
    }).json()["event"]

    r = client.post(
        "/api/documents", headers=h,
        files={"file": ("scan.png", png_bytes(), "image/png")},
        data={"category": "event_photo", "event_date": "2026-11-30",
              "event_id": ev["id"], "notes": "photo"},
    )
    assert r.status_code == 200
    doc = r.json()["document"]
    assert doc["mime"] == "image/jpeg"  # re-encoded, EXIF stripped
    assert doc["original_name"] == "scan.png"

    linked = next(e for e in r.json()["entry"]["events"] if e.get("id") == ev["id"])
    assert doc["id"] in linked["attachment_ids"]
    assert any(d["id"] == doc["id"] for d in client.get("/api/documents", headers=h).json()["documents"])
    assert client.get(f"/api/media/{doc['id']}", headers=h).status_code == 200
    assert client.get(f"/api/media/{doc['id']}", headers={"X-User-Id": "someone_else"}).status_code == 404

    bad_type = client.post(
        "/api/documents", headers=h,
        files={"file": ("notes.txt", b"hello", "text/plain")},
        data={"category": "other_pdf"},
    )
    assert bad_type.status_code == 422
    bad_category = client.post(
        "/api/documents", headers=h,
        files={"file": ("scan.png", png_bytes(), "image/png")},
        data={"category": "not-a-category"},
    )
    assert bad_category.status_code == 422

    assert client.delete(f"/api/documents/{doc['id']}", headers=h).status_code == 200
    assert client.get(f"/api/media/{doc['id']}", headers=h).status_code == 404


def test_media_resolution_rejects_path_escape(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, "ROOT", tmp_path)
    monkeypatch.setattr(uploads, "MEDIA_ROOT", tmp_path / "media")
    with pytest.raises(uploads.UploadError):
        uploads.resolve_media("../outside.txt")
    with pytest.raises(uploads.UploadError):
        uploads.resolve_media("media/../../outside.txt")


def test_translation_never_drops_numbers_units_or_dates():
    text = "خذيت 12 UI إنسولين في 2026-12-02"
    out = translate(text, "ar-TN", "fr")
    assert out["machine"] is True
    assert out["low_confidence"] is False
    assert "12 UI" in out["translated"] and "2026-12-02" in out["translated"]

    # A provider that loses a placeholder must not be trusted: original + flag.
    broken = translate(text, "ar-TN", "fr", provider=lambda *_: "aucune dose")
    assert broken["translated"] == text
    assert broken["low_confidence"] is True
    assert broken["changed_protected"]


def test_brief_is_structured_and_carries_media(client):
    h = {"X-User-Id": "phase2_brief"}
    client.post("/api/seed/demo", headers=h)
    ev = client.post("/api/events", headers=h, json={
        "date": "2026-12-02", "time": "07:00", "type": "symptome", "detail": "vertiges",
    }).json()["event"]
    up = client.post(
        "/api/documents", headers=h,
        files={"file": ("scan.png", png_bytes(), "image/png")},
        data={"category": "event_photo", "event_date": "2026-12-02", "event_id": ev["id"]},
    ).json()
    doc_id = up["document"]["id"]

    brief = client.get("/api/doctor/brief", headers=h).json()["brief"]
    assert [s["id"] for s in brief["sections"]] == [
        "recap", "events", "observations", "attention", "missing",
    ]
    events = next(s["items"] for s in brief["sections"] if s["id"] == "events")
    assert events and all("media" in item for item in events)
    assert any(doc_id in item["media"] for item in events)
    assert "dose" in brief["limits"].lower() and "non causal" in brief["limits"].lower()

    default = client.post("/api/doctor/ask", headers=h, json={"question": "Bonjour"}).json()["message"]
    assert any(b["type"] == "brief" for b in default["blocks"])


def test_i18n_dictionaries_cover_the_three_languages():
    dictionaries = {
        name: json.loads((ROOT / "web/i18n" / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("ar", "fr", "en")
    }
    ar, fr, en = dictionaries["ar"], dictionaries["fr"], dictionaries["en"]
    assert set(ar) == set(en)
    assert set(ar) <= set(fr)
    # The clinician workspace is French-only by product decision; every other key exists
    # in all three languages.
    assert {k for k in fr if k not in ar} <= {k for k in fr if k.startswith("clin_")}
    assert all(ar[k] and fr[k] and en[k] for k in ar)


def test_body_map_has_complete_front_and_back_with_three_labels():
    data = json.loads((ROOT / "web/data/body-regions.json").read_text(encoding="utf-8"))
    for view in ("front", "back"):
        assert len(data[view]) >= 15
        ids = [r["id"] for r in data[view]]
        assert len(ids) == len(set(ids))
        for region in data[view]:
            assert region["shape"]["tag"] in {"ellipse", "rect", "path", "polygon", "circle"}
            assert {"ar", "fr", "en"} <= set(region["labels"])


def test_security_headers_and_shared_assets(client):
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["x-content-type-options"] == "nosniff"
    assert page.headers["x-frame-options"] == "SAMEORIGIN"
    assert page.headers["referrer-policy"] == "same-origin"

    landing = page.text
    assert "/static/landing.js" in landing and "/static/landing.css" in landing
    patient = client.get("/patient").text
    assert "/static/patient/app.js" in patient and "/static/shared/app.css" in patient
    clinician = client.get("/clinician").text
    assert "/static/clinician/clinician.js" in clinician and "/static/shared/app.css" in clinician
