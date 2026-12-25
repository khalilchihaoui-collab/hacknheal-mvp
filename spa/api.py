"""FastAPI backend + static web UI.  Run:  uvicorn spa.api:app --reload

The user is identified by an unauthenticated X-User-Id header (default "demo"). That is fine for a local
demo and for the public *synthetic-data* demo (SPA_PUBLIC_DEMO=1), where each browser gets a random id,
the mock LLM is forced, inactive users are purged and requests are rate-limited. It is not authentication:
never put real health data behind this server."""
from __future__ import annotations

import datetime as dt
import hashlib
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analysis, auth, doctor_llm, report, safety, synth
from .agent import Agent, make_llm
from .db import AppDatabase, utc_now_iso
from .extraction import extract_entry
from .memory import MemoryStore
from .models import Entry, FactCategory

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
MEDIA_ROOT = (ROOT / "media").resolve()

PUBLIC_DEMO = os.environ.get("SPA_PUBLIC_DEMO", "").lower() in ("1", "true", "yes")
REQUIRE_AUTH = (not PUBLIC_DEMO) and os.environ.get("SPA_REQUIRE_AUTH", "1").lower() not in ("0", "false", "no")
ENABLE_DEMO_ACCOUNTS = (not PUBLIC_DEMO) and os.environ.get("SPA_ENABLE_DEMO_ACCOUNTS", "1").lower() not in ("0", "false", "no")
PURGE_HOURS = float(os.environ.get("SPA_PURGE_HOURS", "24"))
RATE_PER_MIN = int(os.environ.get("SPA_RATE_PER_MIN", "120"))
COOKIE_NAME = "wa3y_session"
UPLOAD_MAX_BYTES = 8 * 1024 * 1024
_ALLOWED_UPLOAD_MIMES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/webm": ".webm",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
}

DB_PATH = os.environ.get("SPA_DB_PATH", str(ROOT / "data" / "spa.db"))
app = FastAPI(title="symptom-pattern-agent", version="0.2.0")
store = MemoryStore(DB_PATH)
app_db = AppDatabase(DB_PATH)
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


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def _extract_token(request: Request) -> Optional[str]:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        tok = header[7:].strip()
        if tok:
            return tok
    return request.cookies.get(COOKIE_NAME)


def _current_user(request: Request) -> Optional[auth.AuthUser]:
    return auth.get_session_user(app_db, _extract_token(request))


def _require_user(request: Request, role: Optional[str] = None) -> auth.AuthUser:
    user = _current_user(request)
    if user is None:
        raise HTTPException(401, "Authentification requise.")
    if role and user.role != role:
        raise HTTPException(403, f"Accès réservé au rôle {role}.")
    return user


def _resolve_scope(
    request: Request,
    x_user_id: Optional[str] = None,
    x_patient_id: Optional[str] = None,
    *,
    patient_param: Optional[str] = None,
    allow_roles: tuple[str, ...] = ("patient", "doctor"),
) -> tuple[str, Optional[auth.AuthUser]]:
    user = _current_user(request)
    if user is not None:
        if user.role not in allow_roles:
            raise HTTPException(403, "Accès refusé pour ce rôle.")
        if user.role == "patient":
            requested = (patient_param or x_patient_id or "").strip()
            if requested and requested != user.id:
                raise HTTPException(403, "Un patient ne peut consulter que son propre dossier.")
            return user.id, user
        target = (patient_param or x_patient_id or "").strip()
        if not target:
            raise HTTPException(400, "Identifiant patient requis (X-Patient-Id).")
        if not auth.has_active_link(app_db, user.id, target):
            raise HTTPException(403, "Aucun consentement patient actif pour ce dossier.")
        return target, user
    if REQUIRE_AUTH:
        raise HTTPException(401, "Authentification requise.")
    return _uid(patient_param or x_patient_id or x_user_id), None


def _audit(
    request: Request,
    user: Optional[auth.AuthUser],
    action: str,
    target_patient_id: Optional[str] = None,
    detail: Optional[dict[str, Any]] = None,
) -> None:
    if user is None:
        return
    app_db.log_audit(
        user.id,
        user.role,
        action,
        target_patient_id=target_patient_id,
        detail=detail,
        ip_address=_client_ip(request),
    )


def _doctor_key(user: Optional[auth.AuthUser]) -> str:
    return user.id if (user is not None and user.role == "doctor") else "default"


class RegisterIn(BaseModel):
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=8, max_length=128)
    role: auth.Role
    display_name: str = Field("", max_length=80)


class LoginIn(BaseModel):
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=1, max_length=128)


class ShareLinkIn(BaseModel):
    code: str = Field(..., min_length=4, max_length=32)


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
    return {
        "ok": True,
        "llm": llm.name,
        "public_demo": PUBLIC_DEMO,
        "require_auth": REQUIRE_AUTH,
        "demo_accounts_enabled": ENABLE_DEMO_ACCOUNTS,
    }


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        max_age=auth.SESSION_DAYS * 86400,
        path="/",
    )


@app.post("/api/auth/register")
def register(body: RegisterIn, response: Response, request: Request) -> dict:
    try:
        user = auth.register_user(app_db, body.email, body.password, body.role, body.display_name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    token, expires_at = auth.create_session(app_db, user.id)
    _set_session_cookie(response, token)
    _audit(request, user, "auth_register", target_patient_id=user.id if user.role == "patient" else None)
    return {
        "user": {"id": user.id, "email": user.email, "role": user.role, "display_name": user.display_name},
        "token": token,
        "expires_at": expires_at,
    }


@app.post("/api/auth/login")
def login(body: LoginIn, response: Response, request: Request) -> dict:
    user = auth.authenticate(app_db, body.email, body.password)
    if user is None:
        raise HTTPException(401, "Courriel ou mot de passe incorrect.")
    token, expires_at = auth.create_session(app_db, user.id)
    _set_session_cookie(response, token)
    _audit(request, user, "auth_login", target_patient_id=user.id if user.role == "patient" else None)
    return {
        "user": {"id": user.id, "email": user.email, "role": user.role, "display_name": user.display_name},
        "token": token,
        "expires_at": expires_at,
    }


@app.post("/api/auth/logout")
def logout(request: Request, response: Response) -> dict:
    token = _extract_token(request)
    user = _current_user(request)
    auth.revoke_session(app_db, token)
    response.delete_cookie(COOKIE_NAME, path="/")
    _audit(request, user, "auth_logout")
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(request: Request) -> dict:
    user = _require_user(request)
    return {
        "user": {"id": user.id, "email": user.email, "role": user.role, "display_name": user.display_name}
    }


@app.post("/api/patient/share-code")
def patient_share_code(request: Request) -> dict:
    user = _require_user(request, role="patient")
    res = auth.create_share_code(app_db, user.id)
    _audit(request, user, "create_share_code", target_patient_id=user.id)
    return res


@app.get("/api/patient/doctors")
def patient_doctors(request: Request) -> dict:
    user = _require_user(request, role="patient")
    return {"doctors": auth.list_patient_doctors(app_db, user.id)}


@app.delete("/api/patient/doctors/{doctor_id}")
def patient_revoke_doctor(doctor_id: str, request: Request) -> dict:
    user = _require_user(request, role="patient")
    if not auth.revoke_doctor_access(app_db, user.id, doctor_id):
        raise HTTPException(404, "Lien médecin introuvable.")
    _audit(request, user, "revoke_doctor", target_patient_id=user.id, detail={"doctor_id": doctor_id})
    return {"ok": True}


@app.post("/api/doctor/link")
def doctor_link_patient(body: ShareLinkIn, request: Request) -> dict:
    user = _require_user(request, role="doctor")
    try:
        patient_id = auth.redeem_share_code(app_db, user.id, body.code)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    _audit(request, user, "link_patient", target_patient_id=patient_id)
    return {"patient_id": patient_id, "patients": doctor_patients(request)["patients"]}


@app.get("/api/doctor/patients")
def doctor_patients(request: Request) -> dict:
    user = _require_user(request, role="doctor")
    patients = auth.list_doctor_patients(app_db, user.id)
    for p in patients:
        entries = store.get_entries(p["patient_id"])
        p["days_logged"] = len(entries)
        p["last_date"] = entries[-1].date.isoformat() if entries else None
    return {"patients": patients}


@app.get("/api/audit")
def get_audit(request: Request, limit: int = 50) -> dict:
    user = _require_user(request)
    if user.role == "patient":
        return {"logs": app_db.get_audit_logs(target_patient_id=user.id, limit=limit)}
    return {"logs": app_db.get_audit_logs(actor_user_id=user.id, limit=limit)}


@app.get("/api/personas")
def personas() -> dict:
    return {"personas": synth.PERSONAS}


@app.post("/api/demo/{persona}")
def load_demo(
    persona: str,
    request: Request,
    seed: int = 1,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    if persona not in synth.PERSONAS:
        raise HTTPException(404, f"unknown persona; choose from {list(synth.PERSONAS)}")
    uid, user = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
    store.clear_user(uid)
    n = store.add_entries(uid, synth.generate(persona, seed))
    _audit(request, user, "load_demo", target_patient_id=uid, detail={"persona": persona})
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
def add_entry(
    body: LogIn,
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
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
    _audit(request, user, "add_entry", target_patient_id=uid, detail={"date": entry.date.isoformat()})
    flags = safety.red_flags(body.text or entry.notes)
    return {
        "entry": entry.model_dump(mode="json"),
        "extraction": meta,
        "red_flags": flags,
        "care_notice": safety.care_notice(flags) if flags else None,
    }


@app.get("/api/entries")
def list_entries(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    if user and user.role == "doctor":
        _audit(request, user, "view_entries", target_patient_id=uid)
    return {"entries": [e.model_dump(mode="json") for e in store.get_entries(uid)]}


@app.post("/api/chat")
def chat(
    body: ChatIn,
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    if user and user.role == "doctor":
        _audit(request, user, "chat_agent", target_patient_id=uid)
    res = agent.run(uid, body.message, body.history)
    return res.model_dump(mode="json")


@app.get("/api/memory")
def get_memory(
    request: Request,
    include_inactive: bool = False,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    if user and user.role == "doctor":
        _audit(request, user, "view_memory", target_patient_id=uid)
    return {
        "facts": [f.model_dump() for f in store.facts(uid, include_inactive=include_inactive)],
        "events": store.events(uid)[-50:],
    }


@app.post("/api/memory")
def add_fact(
    body: FactIn,
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    """User edits memory directly from the UI (source=user, provenance=ui)."""
    from .agent import valid_threshold

    uid, user = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
    if body.subject == "flare_definition" and valid_threshold(body.value.get("threshold")) is None:
        raise HTTPException(422, "flare_definition needs value.threshold as an integer 1-10")
    f = store.remember(uid, body.category, body.subject, body.statement, "user", {"via": "ui"}, body.value)
    _audit(request, user, "add_fact", target_patient_id=uid, detail={"subject": body.subject})
    return {"fact": f.model_dump()}


@app.delete("/api/memory/{fact_id}")
def retract_fact(
    fact_id: int,
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
    f = store.retract(uid, fact_id, "user removed in UI")
    if f is None:
        raise HTTPException(404, "no such active fact")
    _audit(request, user, "retract_fact", target_patient_id=uid, detail={"fact_id": fact_id})
    return {"fact": f.model_dump()}


@app.get("/api/chart")
def chart(
    request: Request,
    exposure: Optional[str] = None,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, _ = _resolve_scope(request, x_user_id, x_patient_id)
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
def list_flags(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, _ = _resolve_scope(request, x_user_id, x_patient_id)
    return {"flags": store.flags(uid)}


@app.post("/api/flags")
def add_flag(
    body: FlagIn,
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, _ = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
    return {"flag": store.set_flag(uid, body.date.isoformat(), body.note)}


@app.delete("/api/flags/{date}")
def remove_flag(
    date: dt.date,
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, _ = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
    if not store.clear_flag(uid, date.isoformat()):
        raise HTTPException(404, "day is not flagged")
    return {"ok": True}


@app.get("/api/progress")
def progress(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, _ = _resolve_scope(request, x_user_id, x_patient_id)
    return analysis.logging_progress(store.get_entries(uid))


def _report(uid: str) -> dict:
    fd, _ = agent._flare_def(uid)
    ignore, _ = agent._ignored(uid)
    return report.build(store.get_entries(uid), store.facts(uid), store.flags(uid), fd, ignore)


@app.get("/api/report")
def report_json(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    if user and user.role == "doctor":
        _audit(request, user, "view_report", target_patient_id=uid)
    return _report(uid)


@app.get("/report", response_class=HTMLResponse)
def report_page(request: Request, user: Optional[str] = None, patient_id: Optional[str] = None) -> str:
    """Printable doctor-visit report."""
    uid, actor = _resolve_scope(request, user, patient_id, patient_param=patient_id or user)
    if actor and actor.role == "doctor":
        _audit(request, actor, "view_report_html", target_patient_id=uid)
    return report.to_html(_report(uid))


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
        store.get_entries(uid), store.facts(uid), store.flags(uid), treatments.load(uid, db=app_db), fd, user_id=uid, db=app_db
    )


@app.get("/api/brand")
def brand() -> dict:
    name_file = ROOT / "design" / "brand" / "name.txt"
    logo = ROOT / "design" / "brand" / "logo.svg"
    name = name_file.read_text(encoding="utf-8").strip() if name_file.exists() else "Wa3y"
    return {"name": name, "logo": "/design/brand/logo.svg" if logo.exists() else None,
            "placeholder": True}


@app.get("/api/profile")
def get_profile(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    if user and user.role == "doctor":
        _audit(request, user, "view_profile", target_patient_id=uid)
    return treatments.load(uid, db=app_db)


@app.put("/api/profile")
def put_profile(
    body: dict[str, Any],
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
    prof = treatments.load(uid, db=app_db)
    prof.update({
        k: v for k, v in body.items()
        if k in ("display_name", "age", "diabetes_type", "weight_kg", "height_cm", "region", "allergies_text")
    })
    saved = treatments.save(prof, uid, db=app_db)
    if user is not None and "display_name" in body:
        clean_name = str(body.get("display_name") or "").strip()[:80]
        if clean_name:
            with app_db._lock:
                app_db._conn.execute("UPDATE users SET display_name=? WHERE id=?", (clean_name, uid))
                app_db._conn.commit()
    _audit(request, user, "update_profile", target_patient_id=uid)
    return saved


@app.get("/api/treatments")
def get_treatments(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    if user and user.role == "doctor":
        _audit(request, user, "view_treatments", target_patient_id=uid)
    prof = treatments.load(uid, db=app_db)
    return {"treatments": prof.get("treatments", [])}


@app.put("/api/treatments")
def put_treatments(
    body: TreatmentsIn,
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    try:
        clean = treatments.validate_treatments(body.treatments)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    uid, user = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
    prof = treatments.load(uid, db=app_db)
    prof["treatments"] = clean
    treatments.save(prof, uid, db=app_db)
    _audit(request, user, "update_treatments", target_patient_id=uid, detail={"count": len(clean)})
    return {"treatments": clean}


@app.post("/api/seed/demo")
def seed_demo(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
    n = seed_ali.seed(store, uid, db=app_db)
    doctor.clear_thread(uid, doctor_id=_doctor_key(user), db=app_db)
    _audit(request, user, "seed_demo", target_patient_id=uid)
    return {"loaded": n, "persona": "ali_diabetes"}


@app.post("/api/seed/demo-accounts")
def seed_demo_accounts() -> dict:
    if not ENABLE_DEMO_ACCOUNTS:
        raise HTTPException(404, "demo accounts disabled")
    return seed_ali.seed_multi_user_demo(store, app_db)


@app.get("/api/doctor/card")
def doctor_card(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    if user and user.role == "doctor":
        _audit(request, user, "view_card", target_patient_id=uid)
    return _card(uid)


@app.post("/api/doctor/ask")
def doctor_ask(
    body: AskIn,
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    entries = store.get_entries(uid)
    card = _card(uid)
    reply = doctor.ask(body.question, entries, card, treatments.load(uid, db=app_db))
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
    doc_key = _doctor_key(user)
    thread = doctor.append_thread(uid, body.question, reply, doctor_id=doc_key, db=app_db)
    _audit(request, user, "doctor_ask", target_patient_id=uid, detail={"mode": reply.get("mode")})
    return {"message": thread[-1] if thread else reply, "thread": thread}


@app.get("/api/doctor/thread")
def doctor_thread(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    return {"thread": doctor.load_thread(uid, doctor_id=_doctor_key(user), db=app_db)}


@app.delete("/api/doctor/thread")
def doctor_thread_clear(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    doctor.clear_thread(uid, doctor_id=_doctor_key(user), db=app_db)
    _audit(request, user, "clear_thread", target_patient_id=uid)
    return {"ok": True}


_ATT_RE = re.compile(r"^[A-Za-z0-9_]{1,32}$")


@app.post("/api/media/upload")
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    date: Optional[str] = Form(None),
    time: Optional[str] = Form(None),
    note: str = Form(""),
    category: str = Form("autre"),
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    uid, user = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
    mime = (file.content_type or "").split(";")[0].strip().lower()
    if mime not in _ALLOWED_UPLOAD_MIMES:
        raise HTTPException(422, "Type de média non pris en charge.")
    raw = await file.read(UPLOAD_MAX_BYTES + 1)
    if not raw:
        raise HTTPException(422, "Fichier vide.")
    if len(raw) > UPLOAD_MAX_BYTES:
        raise HTTPException(413, "Fichier trop volumineux (8 Mo maximum).")

    try:
        day = dt.date.fromisoformat(date) if date else dt.date.today()
    except ValueError as exc:
        raise HTTPException(422, "date must be YYYY-MM-DD") from exc

    kind = "audio" if mime.startswith("audio/") else "photo"
    prefix = "a_" if kind == "audio" else "i_"
    att_id = prefix + secrets.token_hex(6)
    ext = _ALLOWED_UPLOAD_MIMES[mime]
    rel_path = f"media/uploads/{uid}/{att_id}{ext}"
    abs_path = (ROOT / rel_path).resolve()
    if not abs_path.is_relative_to(MEDIA_ROOT):
        raise HTTPException(422, "invalid upload path")
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(raw)

    digest = hashlib.sha256(raw).hexdigest()
    now = utc_now_iso()
    clean_note = (note or "").strip()[:160]
    clean_cat = (category or "autre").strip()[:40]
    with app_db._lock:
        app_db._conn.execute(
            "INSERT INTO media_files(id, patient_id, kind, category, label_fr, mime, size_bytes, sha256, local_ref, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (att_id, uid, kind, clean_cat, clean_note or ("Note vocale" if kind == "audio" else "Photo"), mime, len(raw), digest, rel_path, now),
        )
        app_db._conn.commit()

    attachment = {
        "id": att_id,
        "kind": kind,
        "category": clean_cat,
        "label_fr": clean_note or ("Note vocale" if kind == "audio" else "Photo"),
        "local_ref": rel_path,
        "mime": mime,
        "duration_s": None,
        "created_at": now,
    }
    entries = {e.date: e for e in store.get_entries(uid)}
    entry = entries.get(day) or Entry(date=day)
    entry.attachments = [*entry.attachments, attachment]
    ev_time = (time or dt.datetime.now().strftime("%H:%M"))[:5]
    entry.events = sorted(
        [
            *entry.events,
            {
                "time": ev_time,
                "type": "mesure",
                "detail": clean_note or ("note vocale" if kind == "audio" else "photo"),
                "severity": None,
                "value_g_l": None,
                "attachment_id": att_id,
                "site": None,
                "regions": [],
            },
        ],
        key=lambda e: e.get("time") or "99:99",
    )
    store.upsert_entry(uid, entry)
    _audit(request, user, "upload_media", target_patient_id=uid, detail={"attachment_id": att_id, "kind": kind})
    return {"attachment": attachment, "entry": entry.model_dump(mode="json")}


@app.get("/api/media/{attachment_id}")
def media(
    attachment_id: str,
    request: Request,
    patient_id: Optional[str] = None,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> FileResponse:
    """Stream a stored file. Media never goes through a model; the UI turns a token into a button."""
    if not _ATT_RE.match(attachment_id):
        raise HTTPException(400, "invalid attachment id")
    uid, user = _resolve_scope(request, x_user_id, x_patient_id, patient_param=patient_id)

    with app_db._lock:
        row = app_db._conn.execute(
            "SELECT local_ref, mime FROM media_files WHERE id=? AND patient_id=?",
            (attachment_id, uid),
        ).fetchone()
    if row is not None:
        p = (ROOT / row["local_ref"]).resolve()
        if p.is_relative_to(MEDIA_ROOT) and p.is_file():
            if user and user.role == "doctor":
                _audit(request, user, "view_media", target_patient_id=uid, detail={"attachment_id": attachment_id})
            return FileResponse(p, media_type=row["mime"] or "application/octet-stream")

    for e in store.get_entries(uid):
        for a in e.attachments or []:
            if str(a.get("id")) == attachment_id:
                raw_ref = str(a.get("local_ref") or "").strip()
                if not raw_ref:
                    raise HTTPException(404, "média indisponible")
                p = (ROOT / raw_ref).resolve()
                if not p.is_relative_to(MEDIA_ROOT) or not p.is_file():
                    raise HTTPException(404, "média indisponible")
                if user and user.role == "doctor":
                    _audit(request, user, "view_media", target_patient_id=uid, detail={"attachment_id": attachment_id})
                return FileResponse(p, media_type=a.get("mime") or "application/octet-stream")
    raise HTTPException(404, "média indisponible")


@app.get("/api/deid/preview")
def deid_preview(
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    """The proof panel: what the model would receive, next to what stayed on the device."""
    uid, user = _resolve_scope(request, x_user_id, x_patient_id)
    if user and user.role == "doctor":
        _audit(request, user, "view_deid", target_patient_id=uid)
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
        "treatments": treatments.load(uid, db=app_db).get("treatments", []),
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
def add_event(
    body: dict[str, Any],
    request: Request,
    x_user_id: Optional[str] = Header(None),
    x_patient_id: Optional[str] = Header(None),
) -> dict:
    """Append one event to a day's context chain. One entry per day -- the key never changes."""
    uid, user = _resolve_scope(request, x_user_id, x_patient_id, allow_roles=("patient",))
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
        prof = treatments.load(uid, db=app_db)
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
    _audit(request, user, "add_event", target_patient_id=uid, detail={"type": ev_type, "date": day.isoformat()})
    return {"entry": entry.model_dump(mode="json")}


app.mount("/static", StaticFiles(directory=WEB), name="static")
app.mount("/design", StaticFiles(directory=ROOT / "design"), name="design")


@app.get("/login", response_class=HTMLResponse)
def login_page() -> FileResponse:
    return FileResponse(WEB / "login.html")


@app.get("/patient", response_class=HTMLResponse)
def patient_page() -> FileResponse:
    return FileResponse(WEB / "patient" / "index.html")


@app.get("/clinician", response_class=HTMLResponse)
def clinician_page() -> FileResponse:
    return FileResponse(WEB / "clinician" / "index.html")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "landing.html")
