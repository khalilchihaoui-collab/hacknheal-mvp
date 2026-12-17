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
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analysis, doctor_llm, report, safety, synth
from .agent import Agent, make_llm
from .extraction import extract_entry
from .memory import MemoryStore
from .models import Entry, FactCategory

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
MEDIA_ROOT = (ROOT / "media").resolve()

PUBLIC_DEMO = os.environ.get("SPA_PUBLIC_DEMO", "").lower() in ("1", "true", "yes")
PURGE_HOURS = float(os.environ.get("SPA_PURGE_HOURS", "24"))
RATE_PER_MIN = int(os.environ.get("SPA_RATE_PER_MIN", "120"))

app = FastAPI(title="symptom-pattern-agent", version="0.1.0")
store = MemoryStore(os.environ.get("SPA_DB_PATH", str(ROOT / "data" / "spa.db")))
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
    return await call_next(request)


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
        for a in entry.attachments or []:
            raw_ref = str(a.get("local_ref") or "").strip()
            if raw_ref and not (ROOT / raw_ref).resolve().is_relative_to(MEDIA_ROOT):
                raise HTTPException(422, "invalid attachment path")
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
    return doctor.build_card(
        store.get_entries(uid), store.facts(uid), store.flags(uid), treatments.load(uid), fd, user_id=uid
    )


@app.get("/api/brand")
def brand() -> dict:
    name_file = ROOT / "design" / "brand" / "name.txt"
    logo = ROOT / "design" / "brand" / "logo.svg"
    name = name_file.read_text(encoding="utf-8").strip() if name_file.exists() else "Wa3y"
    return {"name": name, "logo": "/design/brand/logo.svg" if logo.exists() else None,
            "placeholder": True}


@app.get("/api/profile")
def get_profile(x_user_id: Optional[str] = Header(None)) -> dict:
    return treatments.load(_uid(x_user_id))


@app.put("/api/profile")
def put_profile(body: dict[str, Any], x_user_id: Optional[str] = Header(None)) -> dict:
    uid = _uid(x_user_id)
    prof = treatments.load(uid)
    prof.update({k: v for k, v in body.items() if k in ("display_name", "age", "diabetes_type",
                                                        "weight_kg", "height_cm", "region")})
    return treatments.save(prof, uid)


@app.get("/api/treatments")
def get_treatments(x_user_id: Optional[str] = Header(None)) -> dict:
    prof = treatments.load(_uid(x_user_id))
    return {"treatments": prof.get("treatments", [])}


@app.put("/api/treatments")
def put_treatments(body: TreatmentsIn, x_user_id: Optional[str] = Header(None)) -> dict:
    try:
        clean = treatments.validate_treatments(body.treatments)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    uid = _uid(x_user_id)
    prof = treatments.load(uid)
    prof["treatments"] = clean
    treatments.save(prof, uid)
    return {"treatments": clean}


@app.post("/api/seed/demo")
def seed_demo(x_user_id: Optional[str] = Header(None)) -> dict:
    n = seed_ali.seed(store, _uid(x_user_id))
    doctor.clear_thread(_uid(x_user_id))
    return {"loaded": n, "persona": "ali_diabetes"}


@app.get("/api/doctor/card")
def doctor_card(x_user_id: Optional[str] = Header(None)) -> dict:
    return _card(_uid(x_user_id))


@app.post("/api/doctor/ask")
def doctor_ask(body: AskIn, x_user_id: Optional[str] = Header(None)) -> dict:
    uid = _uid(x_user_id)
    entries = store.get_entries(uid)
    card = _card(uid)
    reply = doctor.ask(body.question, entries, card, treatments.load(uid))
    # Deterministic first.  A real model may only polish the summary block; every
    # failure (network, provider, safety, grounding) leaves this reply untouched.
    if getattr(llm, "name", "mock") != "mock":
        try:
            reply = doctor_llm.enhance_reply(body.question, reply, entries, card, llm)
        except Exception:
            pass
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
    """Stream a stored file. Media never goes through a model; the UI turns a token into a button."""
    if not _ATT_RE.match(attachment_id):
        raise HTTPException(400, "invalid attachment id")
    for e in store.get_entries(_uid(x_user_id)):
        for a in e.attachments or []:
            if str(a.get("id")) == attachment_id:
                raw_ref = str(a.get("local_ref") or "").strip()
                if not raw_ref:
                    raise HTTPException(404, "média indisponible")
                p = (ROOT / raw_ref).resolve()
                if not p.is_relative_to(MEDIA_ROOT) or not p.is_file():
                    raise HTTPException(404, "média indisponible")
                return FileResponse(p, media_type=a.get("mime") or "application/octet-stream")
    raise HTTPException(404, "média indisponible")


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
        "treatments": treatments.load(uid).get("treatments", []),
    }
    return deid.scrub(payload)


_EVENT_SYMPTOM_MAP = (
    (re.compile(r"vertig|dizz|دوخة|دايخ", re.I), "dizziness"),
    (re.compile(r"fatigu|tired|exhaust|تعب|عيا|مڨطوع", re.I), "fatigue"),
    (re.compile(r"maux de t[êe]te|headache|migraine|t[êe]te|راس|راسي", re.I), "headache"),
    (re.compile(r"brouillard|brain.?fog|fog|تشويش|تركيز", re.I), "brain_fog"),
    (re.compile(r"naus[ée]|nausea|غثيان|تقي", re.I), "nausea"),
    (re.compile(r"soif|thirst|عطش", re.I), "thirst"),
    (re.compile(r"vision|flou|blur|شوفة|عيني", re.I), "blurred_vision"),
    (re.compile(r"picotement|tingl|pied|تنميل|ساق", re.I), "tingling_feet"),
)


def _event_symptom_key(detail: str) -> str:
    for rx, canonical in _EVENT_SYMPTOM_MAP:
        if rx.search(detail):
            return canonical
    return "pain"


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

    ev_type = str(body.get("type") or "autre")[:32]
    detail = str(body.get("detail") or "")[:200]
    severity = body.get("severity")
    if severity is not None:
        try:
            severity = int(severity)
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, "severity must be an integer 0-10") from exc
        if not 0 <= severity <= 10:
            raise HTTPException(422, "severity must be 0-10")

    value_g_l = body.get("value_g_l")
    if value_g_l is not None:
        try:
            value_g_l = float(value_g_l)
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, "value_g_l must be numeric") from exc
        if not 0 <= value_g_l <= 10:
            raise HTTPException(422, "value_g_l must be 0-10")

    event = {
        "time": str(body.get("time") or "")[:5],
        "type": ev_type,
        "detail": detail,
        "severity": severity,
        "value_g_l": value_g_l,
        "attachment_id": body.get("attachment_id"),
        "site": body.get("site"),
        "regions": [str(r)[:24] for r in (body.get("regions") or []) if isinstance(r, str)][:38],
    }
    entry.events = sorted([*entry.events, event], key=lambda e: e.get("time") or "99:99")
    if event["regions"]:
        entry.body_regions = sorted({*entry.body_regions, *event["regions"]})

    # Sync structured Entry summary fields so card, analysis and report reflect quick-adds.
    if ev_type == "symptome" and severity is not None:
        sym_key = _event_symptom_key(detail)
        entry.symptoms[sym_key] = max(severity, int(entry.symptoms.get(sym_key, 0)))
    elif ev_type == "glycemie" and value_g_l is not None:
        entry.glycemie_g_l = value_g_l
    elif ev_type == "insuline":
        prof = treatments.load(uid)
        insulin_tx = next(
            (tx for tx in prof.get("treatments", [])
             if tx.get("active", True) and ("insulin" in str(tx.get("name", "")).lower() or tx.get("route") == "injection")),
            None,
        )
        tid = str(body.get("treatment_id") or (insulin_tx.get("id") if insulin_tx else "insuline"))
        entry.meds_taken = [*entry.meds_taken, {"treatment_id": tid, "time": event["time"], "declared": True}]
        if event.get("site"):
            entry.insulin_site = str(event["site"])[:40]
        med_name = str(insulin_tx.get("name") if insulin_tx else "insuline").lower()
        if med_name not in entry.meds:
            entry.meds = sorted({*entry.meds, med_name})
    elif ev_type == "repas" and detail:
        entry.meals = [
            *entry.meals,
            {
                "time": event["time"],
                "type": str(body.get("meal_type") or "autre")[:32],
                "description": detail,
                "attachment_id": event.get("attachment_id"),
            },
        ]

    store.upsert_entry(uid, entry)
    return {"entry": entry.model_dump(mode="json")}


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
