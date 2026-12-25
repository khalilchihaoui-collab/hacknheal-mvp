"""Declared treatments and patient profile -- ``data/profile.json``.

The patient (or the person helping them) declares what they take. ``dose_text`` and
``frequency_text`` are **free strings** and are never parsed, summed or reformatted: the
application must not compute, verify or correct a dose. ``since`` is month precision
(``YYYY-MM``) on purpose -- day precision would be a false-precision claim.

Nothing here ever writes to the ``facts`` table: a fact supersedes and carries provenance,
while a declared dose string must never be superseded or "corrected".
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parent.parent


def _safe_uid(user_id: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9_-]", "", (user_id or "demo").strip())[:64]
    return clean or "demo"


def profile_path(user_id: str = "demo") -> Path:
    uid = _safe_uid(user_id)
    override = os.environ.get("SPA_PROFILE_PATH")
    if override:
        p = Path(override)
        return p if uid == "demo" else p.parent / f"{p.stem}_{uid}{p.suffix}"
    target = ROOT / "data" / "profiles" / f"{uid}.json"
    if uid == "demo" and not target.exists():
        legacy = ROOT / "data" / "profile.json"
        if legacy.exists():
            return legacy
    return target


DEFAULT_PROFILE: dict[str, Any] = {
    "patient_id": "ali_demo",
    "display_name": "Ali D.",
    "age": 47,
    "diabetes_type": "type2",
    "weight_kg": 82.0,
    "height_cm": 176,
    "region": "gabes",
    "language": "ar-TN",
    "flare_definition": "fatigue >= 6",
    "allergies_text": "",
    "treatments": [
        {"id": "t1", "name": "Metformine", "dose_text": "1000 mg", "frequency_text": "2 fois par jour",
         "route": "oral", "since": "2019-03", "prescribed_by": "médecin traitant", "active": True},
        {"id": "t2", "name": "Insuline glargine", "dose_text": "18 UI", "frequency_text": "le soir",
         "route": "injection", "since": "2023-11", "prescribed_by": "médecin traitant", "active": True},
        {"id": "t3", "name": "Amlodipine", "dose_text": "5 mg", "frequency_text": "1 fois par jour",
         "route": "oral", "since": "2024-06", "prescribed_by": "médecin traitant", "active": True},
    ],
}

_SINCE_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _empty_profile(uid: str) -> dict[str, Any]:
    if uid == "demo":
        return json.loads(json.dumps(DEFAULT_PROFILE))
    return {
        "patient_id": uid,
        "display_name": "",
        "age": None,
        "diabetes_type": "",
        "weight_kg": None,
        "height_cm": None,
        "region": "",
        "language": "ar-TN",
        "flare_definition": "fatigue >= 6",
        "allergies_text": "",
        "treatments": [],
    }


def load(user_id: str = "demo", db: Any = None) -> dict[str, Any]:
    uid = _safe_uid(user_id)
    if db is not None:
        with db._lock:
            row = db._conn.execute(
                "SELECT * FROM patient_profiles WHERE patient_id=?", (uid,)
            ).fetchone()
            tx_rows = db._conn.execute(
                "SELECT id, name, dose_text, frequency_text, route, since, prescribed_by, active "
                "FROM patient_treatments WHERE patient_id=? ORDER BY sort_order, id",
                (uid,),
            ).fetchall()
        if row is not None:
            prof = {
                "patient_id": row["patient_id"],
                "display_name": row["display_name"],
                "age": row["age"],
                "diabetes_type": row["diabetes_type"],
                "weight_kg": row["weight_kg"],
                "height_cm": row["height_cm"],
                "region": row["region"],
                "language": row["language"],
                "flare_definition": row["flare_definition"],
                "allergies_text": row["allergies_text"],
                "treatments": [dict(t) | {"active": bool(t["active"])} for t in tx_rows],
            }
            return prof
        initial = _empty_profile(uid)
        save(initial, user_id=uid, db=db)
        return initial

    p = profile_path(uid)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        initial = _empty_profile(uid)
        save(initial, user_id=uid)
        return initial
    data = json.loads(p.read_text(encoding="utf-8"))
    data.setdefault("allergies_text", "")
    return data


def save(profile: dict[str, Any], user_id: str = "demo", db: Any = None) -> dict[str, Any]:
    uid = _safe_uid(user_id)
    if db is not None:
        from .db import utc_now_iso

        now = utc_now_iso()
        with db._lock:
            db._conn.execute(
                "INSERT INTO patient_profiles(patient_id, display_name, age, diabetes_type, weight_kg, height_cm, "
                "region, language, flare_definition, allergies_text, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(patient_id) DO UPDATE SET "
                "display_name=excluded.display_name, age=excluded.age, diabetes_type=excluded.diabetes_type, "
                "weight_kg=excluded.weight_kg, height_cm=excluded.height_cm, region=excluded.region, "
                "language=excluded.language, flare_definition=excluded.flare_definition, "
                "allergies_text=excluded.allergies_text, updated_at=excluded.updated_at",
                (
                    uid,
                    str(profile.get("display_name") or ""),
                    profile.get("age"),
                    profile.get("diabetes_type") or "",
                    profile.get("weight_kg"),
                    profile.get("height_cm"),
                    str(profile.get("region") or ""),
                    str(profile.get("language") or "ar-TN"),
                    str(profile.get("flare_definition") or "fatigue >= 6"),
                    str(profile.get("allergies_text") or ""),
                    now,
                ),
            )
            if "treatments" in profile:
                db._conn.execute("DELETE FROM patient_treatments WHERE patient_id=?", (uid,))
                for idx, t in enumerate(profile.get("treatments") or []):
                    db._conn.execute(
                        "INSERT INTO patient_treatments(id, patient_id, name, dose_text, frequency_text, "
                        "route, since, prescribed_by, active, sort_order, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            str(t.get("id") or f"t{idx + 1}"),
                            uid,
                            str(t.get("name") or ""),
                            str(t.get("dose_text") or ""),
                            str(t.get("frequency_text") or ""),
                            str(t.get("route") or ""),
                            str(t.get("since") or ""),
                            str(t.get("prescribed_by") or ""),
                            1 if t.get("active", True) else 0,
                            idx,
                            now,
                        ),
                    )
            db._conn.commit()
        return load(uid, db=db)

    p = profile_path(uid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    return profile


def validate_treatments(items: Any) -> list[dict[str, Any]]:
    """Validate the declared list. Free text stays free text -- only structure is checked."""
    if not isinstance(items, list):
        raise ValueError("treatments must be a list")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in items:
        if not isinstance(raw, dict):
            raise ValueError("each treatment must be an object")
        tid = str(raw.get("id") or "").strip()
        if not tid:
            raise ValueError("treatment.id is required")
        if tid in seen:
            raise ValueError(f"duplicate treatment id: {tid}")
        seen.add(tid)
        name = str(raw.get("name") or "").strip()
        if not name:
            raise ValueError(f"treatment {tid}: name is required")
        since = str(raw.get("since") or "").strip()
        if since and not _SINCE_RE.match(since):
            raise ValueError(f"treatment {tid}: since must be YYYY-MM")
        out.append({
            "id": tid,
            "name": name,
            "dose_text": str(raw.get("dose_text") or "").strip(),
            "frequency_text": str(raw.get("frequency_text") or "").strip(),
            "route": str(raw.get("route") or "").strip(),
            "since": since,
            "prescribed_by": str(raw.get("prescribed_by") or "").strip(),
            "active": bool(raw.get("active", True)),
        })
    return out


def declared_days(entries: Iterable[Any], treatment: dict[str, Any]) -> int:
    """Days on which the patient *declared* taking this treatment. Never an adherence score."""
    tid = treatment.get("id")
    name = (treatment.get("name") or "").lower()
    n = 0
    for e in entries:
        hit = any(str(m.get("treatment_id")) == str(tid) and m.get("declared") for m in (e.meds_taken or []))
        if not hit:
            hit = any(name and name in m.lower() for m in (e.meds or []))
        if hit:
            n += 1
    return n


def treatments_for_card(entries: list[Any], user_id: str = "demo", db: Any = None) -> list[dict[str, Any]]:
    prof = load(user_id, db=db)
    days_logged = len(entries)
    out = []
    for t in prof.get("treatments", []):
        if not t.get("active", True):
            continue
        out.append({
            "name": t["name"],
            "dose_text": t["dose_text"],
            "frequency_text": t["frequency_text"],
            "since": t["since"],
            "declared_taken_days": declared_days(entries, t),
            "days_logged": days_logged,
        })
    return out
