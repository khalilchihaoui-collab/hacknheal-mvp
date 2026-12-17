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


def load(user_id: str = "demo") -> dict[str, Any]:
    p = profile_path(user_id)
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        uid = _safe_uid(user_id)
        initial = json.loads(json.dumps(DEFAULT_PROFILE))
        if uid != "demo":
            initial["patient_id"] = uid
            initial["display_name"] = ""
            initial["treatments"] = []
        save(initial, user_id=uid)
        return initial
    return json.loads(p.read_text(encoding="utf-8"))


def save(profile: dict[str, Any], user_id: str = "demo") -> dict[str, Any]:
    p = profile_path(user_id)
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


def treatments_for_card(entries: list[Any], user_id: str = "demo") -> list[dict[str, Any]]:
    prof = load(user_id)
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
