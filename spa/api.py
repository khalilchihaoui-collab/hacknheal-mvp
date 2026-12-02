"""FastAPI backend + static web UI.  Run:  uvicorn spa.api:app --reload

The user is identified by an unauthenticated X-User-Id header (default "demo"). That is fine for a local
demo and for the public *synthetic-data* demo (SPA_PUBLIC_DEMO=1), where each browser gets a random id,
the mock LLM is forced, inactive users are purged and requests are rate-limited. It is not authentication:
never put real health data behind this server."""
from __future__ import annotations

import datetime as dt
import os
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analysis, report, safety, synth, translation, uploads
from .agent import Agent, make_llm
from .extraction import extract_entry
from .memory import MemoryStore
from .models import Entry, FactCategory
from .records import DOCUMENT_CATEGORIES, RecordStore

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"

PUBLIC_DEMO = os.environ.get("SPA_PUBLIC_DEMO", "").lower() in ("1", "true", "yes")
PURGE_HOURS = float(os.environ.get("SPA_PURGE_HOURS", "24"))
RATE_PER_MIN = int(os.environ.get("SPA_RATE_PER_MIN", "120"))

app = FastAPI(title="symptom-pattern-agent", version="0.1.0")
store = MemoryStore(os.environ.get("SPA_DB_PATH", str(ROOT / "data" / "spa.db")))
records = RecordStore()
if PUBLIC_DEMO:
    from .llm import MockLLM

    llm = MockLLM()  # never spend an API key on anonymous traffic
    store.purge_inactive(PURGE_HOURS)
else:
    llm = make_llm()
agent = Agent(store, llm)

_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()
_last_purge = [time.time()]


@app.middleware("http")
async def public_demo_guard(request: Request, call_next):
    if PUBLIC_DEMO and request.url.path.startswith("/api/"):
        ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0]
        now = time.time()
        with _hits_lock:
            q = _hits[ip]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= RATE_PER_MIN:
                return JSONResponse({"detail": "Too many requests; slow down a little."}, status_code=429)
            q.append(now)
            if now - _last_purge[0] > 3600:
                _last_purge[0] = now
                store.purge_inactive(PURGE_HOURS)
    response = await call_next(request)
    # Conservative defaults.  SAMEORIGIN (not DENY) keeps the same-origin PDF viewer usable.
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=()")
    return response


_UID_RE = re.compile(r"[^A-Za-z0-9_-]")


def _uid(x_user_id: Optional[str]) -> str:
    uid = _UID_RE.sub("", (x_user_id or "demo").strip())[:64]
    return uid or "demo"


class LogIn(BaseModel):
    date: Optional[dt.date] = None
    text: Optional[str] = Field(None, max_length=4000)
    entry: Optional[Entry] = None


class ChatIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    history: list[dict[str, Any]] = Field(default_factory=list)


class FlagIn(BaseModel):
    date: dt.date
    note: str = Field("", max_length=300)


class FactIn(BaseModel):
    category: FactCategory
    subject: str = Field(..., min_length=1, max_length=80)
    statement: str = Field(..., min_length=1, max_length=400)
    value: dict[str, Any] = Field(default_factory=dict)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "llm": llm.name, "public_demo": PUBLIC_DEMO}


@app.get("/api/personas")
def personas() -> dict:
    return {"personas": synth.PERSONAS}


@app.post("/api/demo/{persona}")
def load_demo(persona: str, seed: int = 1, x_user_id: Optional[str] = Header(None)) -> dict:
    if persona not in synth.PERSONAS:
        raise HTTPException(404, f"unknown persona; choose from {list(synth.PERSONAS)}")
    uid = _uid(x_user_id)
    store.clear_user(uid)
    n = store.add_entries(uid, synth.generate(persona, seed))
    return {"loaded": n, "persona": persona, "description": synth.PERSONAS[persona]}


# A day is one row. Logging twice must ADD to it, never replace what is already there --
# otherwise a second note silently erases the events the patient quick-added a minute before.
_CARRY_OVER = (
    "events", "attachments", "meds_taken", "meals", "body_regions", "insulin_site",
    "glycemie_g_l", "occurred_at", "recorded_at", "recall_delay_hours", "steps", "weight_kg",
)


def _merge_entry(old: Entry, new: Entry) -> Entry:
    data = new.model_dump()
    for field in _CARRY_OVER:
        if not data.get(field) and getattr(old, field, None):
            data[field] = getattr(old, field)
    symptoms = dict(old.symptoms)
    for k, v in new.symptoms.items():
        symptoms[k] = max(int(v), int(symptoms.get(k, 0)))
    data["symptoms"] = symptoms
    if old.sleep_hours is not None and new.sleep_hours is None:
        data["sleep_hours"] = old.sleep_hours
    if old.exertion is not None and new.exertion is None:
        data["exertion"] = old.exertion
    data["foods"] = sorted({*old.foods, *new.foods})
    data["meds"] = sorted({*old.meds, *new.meds})

    # Never lose a previously uploaded file or a quick-added event when a second note
    # arrives for the same day.  De-duplicate by stable id, not by list position.
    def _union(key: str, id_key: str) -> list:
        merged: dict[str, Any] = {}
        for item in [*(getattr(old, key) or []), *(getattr(new, key) or [])]:
            if isinstance(item, dict):
                ident = str(item.get(id_key) or "") or repr(sorted(item.items()))
                merged[ident] = item
            else:
                merged[str(item)] = item
        return list(merged.values())

    data["attachments"] = _union("attachments", "id")
    data["events"] = sorted(_union("events", "id"), key=lambda e: str(e.get("time") or "99:99"))
    data["meds_taken"] = _union("meds_taken", "treatment_id")
    data["meals"] = _union("meals", "time")
    data["body_regions"] = sorted({*(old.body_regions or []), *(new.body_regions or [])})

    old_text, new_text = (old.raw_text or "").strip(), (new.raw_text or "").strip()
    if old_text and new_text and old_text != new_text:
        data["raw_text"] = f"{old_text}\n{new_text}"
    elif old_text and not new_text:
        data["raw_text"] = old_text
    old_notes, new_notes = (old.notes or "").strip(), (new.notes or "").strip()
    if old_notes and new_notes and old_notes not in new_notes:
        data["notes"] = f"{old_notes}\n{new_notes}"
    elif old_notes and not new_notes:
        data["notes"] = old_notes
    return Entry(**data)


@app.post("/api/entries")
def add_entry(body: LogIn, x_user_id: Optional[str] = Header(None)) -> dict:
    uid = _uid(x_user_id)
    if body.entry is not None:
        entry, meta = body.entry, {"backend": "structured"}
    elif body.text:
        entries = store.get_entries(uid)
        default_date = (entries[-1].date + dt.timedelta(days=1)) if entries else dt.date.today()
        entry, meta = extract_entry(body.text, body.date or default_date, llm)
    else:
        raise HTTPException(422, "provide text or entry")
    previous = next((e for e in store.get_entries(uid) if e.date == entry.date), None)
    if previous is not None:
        entry = _merge_entry(previous, entry)
    store.upsert_entry(uid, entry)
    flags = safety.red_flags(body.text or entry.notes)
    return {
        "entry": entry.model_dump(mode="json"),
        "extraction": meta,
        "red_flags": flags,
        "care_notice": safety.care_notice(flags) if flags else None,
    }


@app.get("/api/entries")
def list_entries(x_user_id: Optional[str] = Header(None)) -> dict:
    return {"entries": [e.model_dump(mode="json") for e in store.get_entries(_uid(x_user_id))]}


@app.post("/api/chat")
def chat(body: ChatIn, x_user_id: Optional[str] = Header(None)) -> dict:
    res = agent.run(_uid(x_user_id), body.message, body.history)
    return res.model_dump(mode="json")


@app.get("/api/memory")
def get_memory(include_inactive: bool = False, x_user_id: Optional[str] = Header(None)) -> dict:
    uid = _uid(x_user_id)
    return {
        "facts": [f.model_dump() for f in store.facts(uid, include_inactive=include_inactive)],
        "events": store.events(uid)[-50:],
    }


@app.post("/api/memory")
def add_fact(body: FactIn, x_user_id: Optional[str] = Header(None)) -> dict:
    """User edits memory directly from the UI (source=user, provenance=ui)."""
    from .agent import valid_threshold

    if body.subject == "flare_definition" and valid_threshold(body.value.get("threshold")) is None:
        raise HTTPException(422, "flare_definition needs value.threshold as an integer 1-10")
    f = store.remember(_uid(x_user_id), body.category, body.subject, body.statement, "user", {"via": "ui"}, body.value)
    return {"fact": f.model_dump()}


@app.delete("/api/memory/{fact_id}")
def retract_fact(fact_id: int, x_user_id: Optional[str] = Header(None)) -> dict:
    f = store.retract(_uid(x_user_id), fact_id, "user removed in UI")
    if f is None:
        raise HTTPException(404, "no such active fact")
    return {"fact": f.model_dump()}


@app.get("/api/chart")
def chart(exposure: Optional[str] = None, x_user_id: Optional[str] = Header(None)) -> dict:
    uid = _uid(x_user_id)
    entries = store.get_entries(uid)
    fd, _ = agent._flare_def(uid)
    data = analysis.chart_series(entries, fd.get("symptom"), fd)
    data["flare_definition"] = analysis.flare_label(fd)
    if exposure:
        ser = analysis.exposure_series(entries).get(exposure, {})
        for p in data["points"]:
            p["exposed"] = ser.get(dt.date.fromisoformat(p["date"]), False)
        data["exposure"] = exposure
        data["exposure_label"] = analysis.exposure_label(exposure)
    return data


@app.get("/api/flags")
def list_flags(x_user_id: Optional[str] = Header(None)) -> dict:
    return {"flags": store.flags(_uid(x_user_id))}


@app.post("/api/flags")
def add_flag(body: FlagIn, x_user_id: Optional[str] = Header(None)) -> dict:
    return {"flag": store.set_flag(_uid(x_user_id), body.date.isoformat(), body.note)}


@app.delete("/api/flags/{date}")
def remove_flag(date: dt.date, x_user_id: Optional[str] = Header(None)) -> dict:
    if not store.clear_flag(_uid(x_user_id), date.isoformat()):
        raise HTTPException(404, "day is not flagged")
    return {"ok": True}


@app.get("/api/progress")
def progress(x_user_id: Optional[str] = Header(None)) -> dict:
    return analysis.logging_progress(store.get_entries(_uid(x_user_id)))


def _report(uid: str) -> dict:
    fd, _ = agent._flare_def(uid)
    ignore, _ = agent._ignored(uid)
    return report.build(store.get_entries(uid), store.facts(uid), store.flags(uid), fd, ignore)


@app.get("/api/report")
def report_json(x_user_id: Optional[str] = Header(None)) -> dict:
    return _report(_uid(x_user_id))


@app.get("/report", response_class=HTMLResponse)
def report_page(user: Optional[str] = None) -> str:
    """Printable doctor-visit report. A plain link can't send headers, so the demo user comes from ?user=."""
    return report.to_html(_report(_uid(user)))


# ============================================================================  HackNHeal
# Track 02 · Area A. New endpoints. The existing ones above are untouched.
from . import deid, doctor, seed_ali, treatments  # noqa: E402


class AskIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    focus_date: Optional[dt.date] = None


class TreatmentsIn(BaseModel):
    treatments: list[dict[str, Any]]


def _card(uid: str) -> dict:
    fd, _ = agent._flare_def(uid)
    profile = records.as_card_profile(uid)
    return doctor.build_card(
        store.get_entries(uid), store.facts(uid), store.flags(uid), profile, fd,
        medications=profile.get("treatments", []),
    )


def _brief(uid: str) -> dict:
    card = _card(uid)
    return doctor.build_brief(store.get_entries(uid), card,
                              records.as_card_profile(uid), records.documents(uid))


@app.get("/api/brand")
def brand() -> dict:
    name_file = ROOT / "design" / "brand" / "name.txt"
    logo = ROOT / "design" / "brand" / "logo.svg"
    name = name_file.read_text(encoding="utf-8").strip() if name_file.exists() else "Wa3y"
    return {"name": name, "logo": "/design/brand/logo.svg" if logo.exists() else None,
            "placeholder": True}


@app.get("/api/profile")
def get_profile(x_user_id: Optional[str] = Header(None)) -> dict:
    return records.get(_uid(x_user_id))["profile"]


@app.put("/api/profile")
def put_profile(body: dict[str, Any], x_user_id: Optional[str] = Header(None)) -> dict:
    try:
        return records.update_profile(_uid(x_user_id), body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/treatments")
def get_treatments(x_user_id: Optional[str] = Header(None)) -> dict:
    return {"treatments": records.medications(_uid(x_user_id))}


@app.put("/api/treatments")
def put_treatments(body: TreatmentsIn, x_user_id: Optional[str] = Header(None)) -> dict:
    try:
        clean = records.replace_medications(_uid(x_user_id), body.treatments)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"treatments": clean}


# --------------------------------------------------------------------------- records CRUD
@app.get("/api/medications")
def list_medications(x_user_id: Optional[str] = Header(None)) -> dict:
    return {"medications": records.medications(_uid(x_user_id))}


@app.post("/api/medications")
def create_medication(body: dict[str, Any], x_user_id: Optional[str] = Header(None)) -> dict:
    try:
        return {"medication": records.add_medication(_uid(x_user_id), body)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.put("/api/medications/{med_id}")
def edit_medication(med_id: str, body: dict[str, Any], x_user_id: Optional[str] = Header(None)) -> dict:
    try:
        return {"medication": records.update_medication(_uid(x_user_id), med_id, body)}
    except KeyError as exc:
        raise HTTPException(404, "medicine not found") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.delete("/api/medications/{med_id}")
def remove_medication(med_id: str, x_user_id: Optional[str] = Header(None)) -> dict:
    if not records.delete_medication(_uid(x_user_id), med_id):
        raise HTTPException(404, "medicine not found")
    return {"ok": True}


@app.get("/api/diagnoses")
def list_diagnoses(x_user_id: Optional[str] = Header(None)) -> dict:
    return {"diagnoses": records.diagnoses(_uid(x_user_id))}


@app.post("/api/diagnoses")
def create_diagnosis(body: dict[str, Any], x_user_id: Optional[str] = Header(None)) -> dict:
    try:
        return {"diagnosis": records.add_diagnosis(_uid(x_user_id), body)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.put("/api/diagnoses/{item_id}")
def edit_diagnosis(item_id: str, body: dict[str, Any], x_user_id: Optional[str] = Header(None)) -> dict:
    try:
        return {"diagnosis": records.update_diagnosis(_uid(x_user_id), item_id, body)}
    except KeyError as exc:
        raise HTTPException(404, "diagnosis not found") from exc


@app.delete("/api/diagnoses/{item_id}")
def remove_diagnosis(item_id: str, x_user_id: Optional[str] = Header(None)) -> dict:
    if not records.delete_diagnosis(_uid(x_user_id), item_id):
        raise HTTPException(404, "diagnosis not found")
    return {"ok": True}


@app.get("/api/allergies")
def list_allergies(x_user_id: Optional[str] = Header(None)) -> dict:
    return {"allergies": records.allergies(_uid(x_user_id))}


@app.post("/api/allergies")
def create_allergy(body: dict[str, Any], x_user_id: Optional[str] = Header(None)) -> dict:
    try:
        return {"allergy": records.add_allergy(_uid(x_user_id), body)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.put("/api/allergies/{item_id}")
def edit_allergy(item_id: str, body: dict[str, Any], x_user_id: Optional[str] = Header(None)) -> dict:
    try:
        return {"allergy": records.update_allergy(_uid(x_user_id), item_id, body)}
    except KeyError as exc:
        raise HTTPException(404, "allergy not found") from exc


@app.delete("/api/allergies/{item_id}")
def remove_allergy(item_id: str, x_user_id: Optional[str] = Header(None)) -> dict:
    if not records.delete_allergy(_uid(x_user_id), item_id):
        raise HTTPException(404, "allergy not found")
    return {"ok": True}


@app.post("/api/seed/demo")
def seed_demo(x_user_id: Optional[str] = Header(None)) -> dict:
    uid = _uid(x_user_id)
    n = seed_ali.seed(store, uid, records=records)
    doctor.clear_thread(uid)
    return {"loaded": n, "persona": "ali_diabetes"}


@app.get("/api/doctor/card")
def doctor_card(x_user_id: Optional[str] = Header(None)) -> dict:
    return _card(_uid(x_user_id))


@app.get("/api/doctor/brief")
def doctor_brief(x_user_id: Optional[str] = Header(None)) -> dict:
    return {"brief": _brief(_uid(x_user_id)), "card": _card(_uid(x_user_id))}


@app.post("/api/doctor/ask")
def doctor_ask(body: AskIn, x_user_id: Optional[str] = Header(None)) -> dict:
    uid = _uid(x_user_id)
    entries = store.get_entries(uid)
    card = _card(uid)
    profile = records.as_card_profile(uid)
    reply = doctor.ask(body.question, entries, card, profile, records.documents(uid))
    reply["blocks"] = [
        {**b, "text": doctor.resolve_tokens(b["text"], entries)} if b.get("text") else b
        for b in reply["blocks"]
    ]
    thread = doctor.append_thread(uid, body.question, reply)
    return {"message": thread[-1] if thread else reply, "thread": thread}


@app.get("/api/doctor/thread")
def doctor_thread(x_user_id: Optional[str] = Header(None)) -> dict:
    return {"thread": doctor.load_thread(_uid(x_user_id))}


@app.delete("/api/doctor/thread")
def doctor_thread_clear(x_user_id: Optional[str] = Header(None)) -> dict:
    doctor.clear_thread(_uid(x_user_id))
    return {"ok": True}


_ATT_RE = re.compile(r"^[A-Za-z0-9_]{1,32}$")


@app.get("/api/media/{attachment_id}")
def media(attachment_id: str, x_user_id: Optional[str] = Header(None)) -> FileResponse:
    """Stream a stored file owned by this user.

    The path is always resolved against ``media/``; a client-supplied ``local_ref`` can
    never escape it.  Media never goes through a model.
    """
    if not _ATT_RE.match(attachment_id):
        raise HTTPException(400, "invalid attachment id")
    uid = _uid(x_user_id)
    candidates: list[dict[str, Any]] = []
    for e in store.get_entries(uid):
        for a in e.attachments or []:
            if str(a.get("id")) == attachment_id:
                candidates.append(a)
    for d in records.documents(uid):
        if str(d.get("id")) == attachment_id:
            candidates.append(d)
    for meta in candidates:
        try:
            p = uploads.resolve_media(str(meta.get("local_ref") or ""))
        except uploads.UploadError:
            continue
        if not p.exists() or not p.is_file():
            continue
        return FileResponse(
            p,
            media_type=meta.get("mime") or "application/octet-stream",
            filename=meta.get("original_name") or p.name,
            content_disposition_type="inline",
        )
    raise HTTPException(404, "média indisponible")


# --------------------------------------------------------------------------- documents
@app.get("/api/documents")
def list_documents(x_user_id: Optional[str] = Header(None)) -> dict:
    docs = records.documents(_uid(x_user_id))
    return {"documents": [{**d, "url": f"/api/media/{d['id']}"} for d in docs]}


@app.post("/api/documents")
async def upload_document(
    file: UploadFile = File(...),
    category: str = Form("other_pdf"),
    document_date: str = Form(""),
    event_date: str = Form(""),
    event_id: str = Form(""),
    notes: str = Form(""),
    label_fr: str = Form(""),
    x_user_id: Optional[str] = Header(None),
) -> dict:
    uid = _uid(x_user_id)
    if category not in DOCUMENT_CATEGORIES:
        raise HTTPException(422, "unknown document category")
    for value, name in ((document_date, "document_date"), (event_date, "event_date")):
        if value and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise HTTPException(422, f"{name} must be YYYY-MM-DD")
    data = await file.read()
    try:
        meta = uploads.save_upload(
            uid, data, file.filename or "fichier", file.content_type or "", category,
            document_date or None, event_date or None, notes, label_fr,
        )
    except uploads.UploadError as exc:
        raise HTTPException(422, str(exc)) from exc
    meta["event_id"] = event_id or None
    records.add_document(uid, meta)

    # Link the upload to the day (and optionally one event) so it appears beside the
    # event on both sides.  The file itself is served only by /api/media/{id}.
    entry_out = None
    if event_date:
        day = dt.date.fromisoformat(event_date)
        entry = next((e for e in store.get_entries(uid) if e.date == day), None) or Entry(date=day)
        attachment = {
            "id": meta["id"], "kind": "document" if meta["mime"] == "application/pdf" else "photo",
            "category": category, "label_fr": meta.get("label_fr") or meta["original_name"],
            "local_ref": meta["local_ref"], "mime": meta["mime"], "duration_s": None,
            "created_at": meta["created_at"], "document_id": meta["id"],
        }
        entry.attachments = [a for a in entry.attachments if a.get("id") != meta["id"]] + [attachment]
        if event_id:
            for ev in entry.events:
                if ev.get("id") == event_id:
                    ev["attachment_ids"] = list(dict.fromkeys([*(ev.get("attachment_ids") or []), meta["id"]]))
                    break
        store.upsert_entry(uid, entry)
        entry_out = entry.model_dump(mode="json")
    return {"document": {**meta, "url": f"/api/media/{meta['id']}"}, "entry": entry_out}


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str, x_user_id: Optional[str] = Header(None)) -> dict:
    uid = _uid(x_user_id)
    meta = records.delete_document(uid, doc_id)
    if not meta:
        raise HTTPException(404, "document not found")
    uploads.delete_file(str(meta.get("local_ref") or ""))
    for entry in store.get_entries(uid):
        kept = [a for a in entry.attachments if str(a.get("id")) != doc_id]
        changed = len(kept) != len(entry.attachments)
        if changed:
            entry.attachments = kept
            for ev in entry.events:
                if ev.get("attachment_ids"):
                    ev["attachment_ids"] = [a for a in ev["attachment_ids"] if str(a) != doc_id]
            store.upsert_entry(uid, entry)
    return {"ok": True}


# --------------------------------------------------------------------------- translation
class TranslateIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    source: str = Field("ar-TN", max_length=10)
    target: str = Field("fr", max_length=10)


@app.post("/api/translate")
def translate_text(body: TranslateIn, x_user_id: Optional[str] = Header(None)) -> dict:
    uid = _uid(x_user_id)
    text = body.text.strip()
    source = body.source if body.source in ("ar-TN", "fr", "en") else "ar-TN"
    target = body.target if body.target in ("ar-TN", "fr", "en") else "fr"
    key = translation.cache_key(text, source, target)
    cached = records.cached_translation(uid, key)
    if cached:
        return {**cached, "cached": True}

    prof = records.profile(uid)
    names = [n for n in (prof.get("display_name"), prof.get("doctor_name")) if n and len(n) > 2]
    safe = text
    for i, name in enumerate(names):
        safe = safe.replace(name, f"⟦NAME{i}⟧")
    drug_names = [m.get("name", "") for m in records.medications(uid)]
    provider = None
    if not PUBLIC_DEMO and os.environ.get("SPA_TRANSLATION_LLM", "").lower() in ("1", "true", "yes") \
            and getattr(llm, "name", "mock") != "mock":
        provider = translation.llm_provider(llm)
    result = translation.translate(safe, source, target, drug_names, provider)
    for i, name in enumerate(names):
        result["translated"] = result["translated"].replace(f"⟦NAME{i}⟧", name)
        result["original"] = result["original"].replace(f"⟦NAME{i}⟧", name)
    result["source"], result["target"] = source, target
    result["cached"] = False
    records.cache_translation(uid, key, result)
    return result


@app.get("/api/deid/preview")
def deid_preview(x_user_id: Optional[str] = Header(None)) -> dict:
    """The proof panel: what the model would receive, next to what stayed on the device."""
    uid = _uid(x_user_id)
    entries = sorted(store.get_entries(uid), key=lambda e: e.date)
    card = _card(uid)
    recent = entries[-8:]
    payload = {
        "patient": card.get("patient"),
        "card": card,
        "entries": [
            {"date": e.date.isoformat(), "symptoms": e.symptoms, "sleep_hours": e.sleep_hours,
             "exertion": e.exertion, "glycemie_g_l": e.glycemie_g_l}
            for e in recent
        ],
        "raw_text": recent[-1].raw_text if recent and recent[-1].raw_text else "",
        "attachments": [a for e in recent for a in (e.attachments or [])],
        "meals": [m for e in recent for m in (e.meals or [])],
        "treatments": records.medications(uid),
        "documents": records.documents(uid),
    }
    return deid.scrub(payload)


@app.post("/api/events")
def add_event(body: dict[str, Any], x_user_id: Optional[str] = Header(None)) -> dict:
    """Append one event to a day's context chain. One entry per day -- the key never changes."""
    uid = _uid(x_user_id)
    raw_date = body.get("date")
    try:
        day = dt.date.fromisoformat(str(raw_date))
    except ValueError as exc:
        raise HTTPException(422, "date must be YYYY-MM-DD") from exc
    entries = {e.date: e for e in store.get_entries(uid)}
    entry = entries.get(day)
    if entry is None:
        entry = Entry(date=day)
    event = {
        "id": f"ev_{uuid.uuid4().hex[:12]}",
        "time": str(body.get("time") or "")[:5],
        "type": str(body.get("type") or "autre"),
        "detail": str(body.get("detail") or "")[:200],
        "severity": body.get("severity"),
        "value_g_l": body.get("value_g_l"),
        "attachment_id": body.get("attachment_id"),
        "attachment_ids": [str(a)[:64] for a in (body.get("attachment_ids") or []) if isinstance(a, str)][:5],
        "site": body.get("site"),
        "regions": [str(r)[:24] for r in (body.get("regions") or []) if isinstance(r, str)][:36],
    }
    entry.events = sorted([*entry.events, event], key=lambda e: e.get("time") or "99:99")
    # Keep the structured day fields in sync with the quick-add action, so exports,
    # the card and the report do not miss a glucose reading or an injection site.
    if event["type"] == "glycemie" and event.get("value_g_l") is not None:
        try:
            entry.glycemie_g_l = float(event["value_g_l"])
        except (TypeError, ValueError):
            pass
    if event["type"] == "insuline" and event.get("site"):
        entry.insulin_site = str(event["site"])
    if event["type"] == "repas" and event.get("detail"):
        entry.meals = [*entry.meals, {"time": event["time"], "type": "repas",
                                      "description": event["detail"], "attachment_id": None}]
    if event["regions"]:
        entry.body_regions = sorted({*entry.body_regions, *event["regions"]})
    store.upsert_entry(uid, entry)
    return {"entry": entry.model_dump(mode="json"), "event": event}


app.mount("/static", StaticFiles(directory=WEB), name="static")
app.mount("/design", StaticFiles(directory=ROOT / "design"), name="design")


@app.get("/patient", response_class=HTMLResponse)
def patient_page() -> FileResponse:
    return FileResponse(WEB / "patient" / "index.html")


@app.get("/clinician", response_class=HTMLResponse)
def clinician_page() -> FileResponse:
    return FileResponse(WEB / "clinician" / "index.html")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "landing.html")
