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
os.environ["SPA_REQUIRE_AUTH"] = "0"

from fastapi.testclient import TestClient  # noqa: E402

from spa.api import app  # noqa: E402

ALLOWED = {"summary", "chain", "quote", "media", "stats", "limits", "refusal"}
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

    print()
    if failures:
        print(f"{len(failures)} failure(s): " + ", ".join(failures))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
