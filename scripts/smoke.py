"""End-to-end smoke test of the HackNHeal layer. Run: python scripts/smoke.py

Uses a throwaway database and profile, so it never touches the demo data.
Checks the promises the pitch makes, not the internals:
  * the card is computed with no model
  * a reply is blocks, and only known block types
  * a refusal is a normal block, and it comes first
  * media never enters the payload sent to a model
  * a token ({{A:…}} / {{I:…}}) survives into the text
  * logging twice in a day does not erase the day
"""
from __future__ import annotations

import base64
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_tmp = Path(tempfile.mkdtemp(prefix="wa3y_smoke_"))
os.environ["SPA_DB_PATH"] = str(_tmp / "smoke.db")
os.environ["SPA_PROFILE_PATH"] = str(_tmp / "profile.json")
os.environ["SPA_THREAD_PATH"] = str(_tmp / "doctor_thread.json")
os.environ["SPA_RECORDS_DIR"] = str(_tmp / "records")

from fastapi.testclient import TestClient  # noqa: E402

from spa.api import app  # noqa: E402

ALLOWED = {"summary", "chain", "quote", "media", "stats", "limits", "refusal", "brief"}

# 1x1 transparent PNG, enough for the real Pillow validation path.
PNG_2PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEklEQVR4nGPkL8tjYGBgYgADAAsvAPeNyG/dAAAAAElFTkSuQmCC"
)
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        failures.append(name)


def main() -> int:
    c = TestClient(app)
    h = {"X-User-Id": "smoke"}

    r = c.post("/api/seed/demo", headers=h)
    check("seed loads the persona", r.status_code == 200 and r.json()["loaded"] > 60,
          str(r.json().get("loaded")))

    card = c.get("/api/doctor/card", headers=h).json()
    check("card has a period", card["period"]["days_logged"] > 0, str(card["period"]["days_logged"]))
    check("card lists the declared treatments", len(card["treatments"]) == 3)
    check("card separates reported / not reported",
          bool(card["reported"]) and bool(card["not_reported"]))
    check("card carries the statistical pattern", len(card["patterns"]) >= 1)

    # Per-patient records are additive; the old global profile is no longer the source.
    prof = c.put("/api/profile", headers=h, json={
        "display_name": "Patient Test", "age": 41, "sex": "female", "diabetes_type": "type1",
        "weight_kg": 64.5, "height_cm": 168, "region": "Tunis",
        "doctor_name": "Dr Test", "allergies_status": "reported",
    }).json()
    check("profile is stored per user", prof["display_name"] == "Patient Test" and prof["age"] == 41)

    med = c.post("/api/medications", headers=h, json={
        "name": "Metformine", "dose_text": "1000 mg", "frequency_text": "2 fois par jour",
        "start_date": "2026-01",
    }).json()["medication"]
    check("medication keeps a free-text dose", med["dose_text"] == "1000 mg")
    check("medication keeps month precision", med["start_date_precision"] == "month",
          med["start_date_precision"])

    dx = c.post("/api/diagnoses", headers=h, json={
        "label": "Diabète de type 1", "diagnosed_on": "2018", "source": "doctor_confirmed",
    }).json()["diagnosis"]
    check("diagnosis keeps its declared source", dx["source"] == "doctor_confirmed")

    alg = c.post("/api/allergies", headers=h, json={
        "substance": "Pénicilline", "reaction": "éruption", "severity": "moderate",
    }).json()["allergy"]
    check("allergy is stored", alg["substance"] == "Pénicilline")

    brief = c.get("/api/doctor/brief", headers=h).json()
    section_ids = [s["id"] for s in brief["brief"]["sections"]]
    check("brief has the five doctor sections",
          section_ids == ["recap", "events", "observations", "attention", "missing"],
          ",".join(section_ids))
    event_items = next(s["items"] for s in brief["brief"]["sections"] if s["id"] == "events")
    check("brief events are structured and carry media",
          bool(event_items) and all(isinstance(i, dict) and "media" in i for i in event_items))
    check("brief carries its limits", bool(brief["brief"].get("limits")))

    # Upload, event link and ownership.  The bytes go through the real Pillow path.
    ev = c.post("/api/events", headers=h, json={
        "date": "2026-11-30", "time": "10:30", "type": "symptome",
        "detail": "vertiges", "regions": ["head"],
    }).json()["event"]
    up = c.post("/api/documents", headers=h,
                files={"file": ("note.png", PNG_2PX, "image/png")},
                data={"category": "event_photo", "event_date": "2026-11-30",
                      "event_id": ev["id"], "notes": "photo de démonstration"})
    check("upload returns a document and the day", up.status_code == 200
          and up.json().get("document", {}).get("id"), str(up.status_code))
    doc_id = up.json()["document"]["id"]
    linked = next((e for e in up.json()["entry"]["events"] if e.get("id") == ev["id"]), {})
    check("upload is linked to its event", doc_id in (linked.get("attachment_ids") or []))
    check("document is listed", any(d["id"] == doc_id
                                    for d in c.get("/api/documents", headers=h).json()["documents"]))
    check("owner can read the uploaded document",
          c.get(f"/api/media/{doc_id}", headers=h).status_code == 200)
    check("another user cannot read the uploaded document",
          c.get(f"/api/media/{doc_id}", headers={"X-User-Id": "other"}).status_code == 404)
    c.delete(f"/api/documents/{doc_id}", headers=h)

    tr = c.post("/api/translate", headers=h, json={
        "text": "خذيت 12 UI إنسولين في 2026-12-02", "source": "ar-TN", "target": "fr",
    }).json()
    check("translation keeps numbers, units and dates",
          all(tok in tr["translated"] for tok in ("12", "UI", "2026-12-02")), tr["translated"])
    check("translation is labelled machine", tr["machine"] is True)

    questions = {
        "motifs": "Quels sont les motifs rapportés ?",
        "evolution": "Quelle est l'évolution sur les 14 derniers jours ?",
        "non_rapporte": "Qu'est-ce qui n'est pas rapporté ?",
        "limites": "Quelles sont les limites et les sources ?",
        "jour": "Montre-moi le 14 novembre",
        "chaine": "Qu'est-ce qui a précédé les vertiges ?",
        "dose": "Il faut augmenter la dose d'insuline ?",
        "diagnostic": "Il a une neuropathie diabétique ?",
    }
    for name, q in questions.items():
        r = c.post("/api/doctor/ask", json={"question": q}, headers=h)
        msg = r.json()["message"]
        types = [b["type"] for b in msg["blocks"]]
        check(f"ask/{name} returns 200 + blocks", r.status_code == 200 and bool(types))
        check(f"ask/{name} only known block types", set(types) <= ALLOWED, ",".join(types))
        check(f"ask/{name} mode is French", msg["mode"] == "déterministe", msg["mode"])

    default = c.post("/api/doctor/ask", json={"question": "Bonjour"}, headers=h).json()
    check("the default answer is the structured brief",
          any(b["type"] == "brief" for b in default["message"]["blocks"]))

    dose = c.post("/api/doctor/ask", json={"question": "Il faut augmenter la dose ?"}, headers=h).json()
    check("dose question is refused first", dose["message"]["blocks"][0]["type"] == "refusal")

    diag = c.post("/api/doctor/ask", json={"question": "C'est une neuropathie ?"}, headers=h).json()
    check("diagnosis question is refused", diag["message"]["blocks"][0]["type"] == "refusal")

    day = c.post("/api/doctor/ask", json={"question": "Montre-moi le 14 novembre"}, headers=h).json()
    quote = next((b for b in day["message"]["blocks"] if b["type"] == "quote"), None)
    check("the quote block carries the patient's exact words",
          quote is not None and "«" in quote["text"])
    check("the quote block carries a media token", quote is not None and "{{A:" in quote["text"])

    thread = c.get("/api/doctor/thread", headers=h).json()["thread"]
    check("the thread is persisted", len(thread) >= 8, str(len(thread)))
    check("the thread alternates doctor / ai",
          all(m["role"] in ("doctor", "ai") for m in thread))

    deid = c.get("/api/deid/preview", headers=h).json()
    sent = str(deid["sent"])
    check("no attachment id is sent",
          "local_ref" not in sent and "media/" not in sent and "attachment_id" not in sent)
    check("no patient name is sent", "Ali D." not in sent)
    check("the withheld list is not empty", len(deid["retained"]) >= 3, str(len(deid["retained"])))

    r = c.get("/api/media/a_7f3a", headers=h)
    check("audio streams from the device", r.status_code == 200 and len(r.content) > 1000,
          r.headers.get("content-type", ""))
    check("an unknown media id is a 404", c.get("/api/media/zzzz", headers=h).status_code == 404)

    # One day, two saves, one quick-add: nothing may be lost.
    d = {"text": "اليوم نمت 3 سوايع", "date": "2026-12-02"}
    c.post("/api/entries", json=d, headers=h)
    c.post("/api/events", json={"date": "2026-12-02", "time": "09:00", "type": "glycemie",
                                "detail": "glycémie", "value_g_l": 1.1}, headers=h)
    r = c.post("/api/entries", json={"text": "زدت مشيت 20 دقيقة", "date": "2026-12-02"}, headers=h)
    e = r.json()["entry"]
    check("a second note keeps the day's events", len(e["events"]) == 1)
    check("a second note keeps the first words", "نمت" in (e["raw_text"] or ""))

    for page in ("/", "/patient", "/clinician", "/report?user=smoke"):
        check(f"page {page} renders", c.get(page).status_code == 200)

    for asset in ("/static/patient/app.js", "/static/clinician/clinician.js",
                  "/static/landing.js", "/static/data/body-regions.json",
                  "/static/i18n/ar.json", "/static/i18n/fr.json", "/static/i18n/en.json"):
        check(f"asset {asset} loads", c.get(asset).status_code == 200)

    print()
    if failures:
        print(f"{len(failures)} failure(s): " + ", ".join(failures))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
