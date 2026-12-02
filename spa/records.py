"""Per-patient profile, medicines, diagnoses, allergies and document metadata.

The original MVP kept one global ``data/profile.json``.  That is fine for a single
synthetic demo but it is not a patient record.  This module stores one JSON document
per user under ``data/records/<user>.json`` (override with ``SPA_RECORDS_DIR``) and
writes atomically.  The frozen ``entries`` table in ``memory.py`` is untouched: daily
entries stay there, keyed by ``(user_id, date)``.

Design rules that matter clinically:

* doses and frequencies are free text -- never parsed, summed or "corrected";
* partial dates keep their precision instead of inventing a day;
* a patient-reported diagnosis is never upgraded to "confirmed";
* "not reported" is a distinct state from "none known";
* uploads are metadata here and bytes in ``media/uploads/<user>/``.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent

PROFILE_FIELDS = {
    "display_name", "age", "sex", "diabetes_type", "weight_kg", "height_cm", "region",
    "language", "doctor_name", "doctor_contact", "doctor_notes", "allergies_status",
    "onboarding_completed_at", "consent_version",
}
DIABETES_TYPES = {"type1", "type2", "other", "unknown"}
SEXES = {"female", "male", "intersex", "unknown", "prefer_not_to_say"}
LANGUAGES = {"ar-TN", "fr", "en"}
ALLERGY_STATUSES = {"none_known", "reported", "not_reported"}
DOCUMENT_CATEGORIES = {"lab_test", "prescription", "event_photo", "other_pdf"}
DATE_PRECISIONS = {"day", "month", "year", "unknown"}
DIAGNOSIS_SOURCES = {"patient_reported", "doctor_confirmed", "document", "unknown"}

_UID_RE = re.compile(r"[^A-Za-z0-9_-]")
_LOCK = threading.RLock()


def clean_uid(value: str) -> str:
    return _UID_RE.sub("", str(value or "").strip())[:64] or "demo"


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _empty_profile(uid: str) -> dict[str, Any]:
    return {
        "patient_id": uid,
        "display_name": "",
        "age": None,
        "sex": "unknown",
        "diabetes_type": "unknown",
        "weight_kg": None,
        "height_cm": None,
        "region": "",
        "language": "ar-TN",
        "doctor_name": "",
        "doctor_contact": "",
        "doctor_notes": "",
        "allergies_status": "not_reported",
        "onboarding_completed_at": None,
        "consent_version": None,
        "created_at": _now(),
        "updated_at": _now(),
    }


def _empty_record(uid: str) -> dict[str, Any]:
    return {
        "profile": _empty_profile(uid),
        "medications": [],
        "diagnoses": [],
        "allergies": [],
        "documents": [],
        "translations": {},
    }


def _clean_text(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())[:limit]


def _clean_date(value: Any) -> tuple[Optional[str], str]:
    """Return (iso-ish date, precision).  Accepts day, month or year only."""
    raw = str(value or "").strip()
    if not raw:
        return None, "unknown"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        try:
            return dt.date.fromisoformat(raw).isoformat(), "day"
        except ValueError:
            return None, "unknown"
    if re.fullmatch(r"\d{4}-\d{2}", raw):
        return raw, "month"
    if re.fullmatch(r"\d{4}", raw):
        return raw, "year"
    return None, "unknown"


def _number(value: Any, low: float, high: float) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if not low <= n <= high:
        return None
    return n


class RecordStore:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or os.environ.get("SPA_RECORDS_DIR", str(ROOT / "data" / "records")))
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, uid: str) -> Path:
        return self.root / f"{clean_uid(uid)}.json"

    def _read(self, uid: str) -> dict[str, Any]:
        p = self._path(uid)
        if not p.exists():
            return _empty_record(clean_uid(uid))
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return _empty_record(clean_uid(uid))
        base = _empty_record(clean_uid(uid))
        base.update({k: v for k, v in data.items() if k in base})
        base["profile"] = {**base["profile"], **(data.get("profile") or {})}
        for key in ("medications", "diagnoses", "allergies", "documents"):
            if not isinstance(base.get(key), list):
                base[key] = []
        if not isinstance(base.get("translations"), dict):
            base["translations"] = {}
        return base

    def _write(self, uid: str, data: dict[str, Any]) -> dict[str, Any]:
        p = self._path(uid)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
        return data

    # ------------------------------------------------------------------ profile
    def get(self, uid: str) -> dict[str, Any]:
        with _LOCK:
            return self._read(uid)

    def reset(self, uid: str) -> dict[str, Any]:
        with _LOCK:
            return self._write(uid, _empty_record(clean_uid(uid)))

    def profile(self, uid: str) -> dict[str, Any]:
        return self.get(uid)["profile"]

    def update_profile(self, uid: str, patch: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            rec = self._read(uid)
            prof = rec["profile"]
            for key, raw in (patch or {}).items():
                if key not in PROFILE_FIELDS:
                    continue
                if key == "age":
                    prof[key] = int(_number(raw, 0, 120)) if _number(raw, 0, 120) is not None else None
                elif key in ("weight_kg", "height_cm"):
                    prof[key] = _number(raw, 1, 400) if key == "weight_kg" else _number(raw, 30, 250)
                elif key == "sex":
                    prof[key] = raw if raw in SEXES else "unknown"
                elif key == "diabetes_type":
                    prof[key] = raw if raw in DIABETES_TYPES else "unknown"
                elif key == "language":
                    prof[key] = raw if raw in LANGUAGES else "ar-TN"
                elif key == "allergies_status":
                    prof[key] = raw if raw in ALLERGY_STATUSES else "not_reported"
                elif key in ("display_name", "region", "doctor_name", "doctor_contact"):
                    prof[key] = _clean_text(raw, 80 if key != "doctor_contact" else 120)
                elif key == "doctor_notes":
                    prof[key] = _clean_text(raw, 300)
                elif key == "onboarding_completed_at":
                    prof[key] = _clean_text(raw, 40) or None
                elif key == "consent_version":
                    prof[key] = _clean_text(raw, 40) or None
            prof["updated_at"] = _now()
            return self._write(uid, rec)["profile"]

    # ------------------------------------------------------------------ medicines
    def medications(self, uid: str, active_only: bool = False) -> list[dict[str, Any]]:
        meds = self.get(uid)["medications"]
        return [m for m in meds if m.get("active", True) or not active_only]

    def add_medication(self, uid: str, payload: dict[str, Any]) -> dict[str, Any]:
        name = _clean_text(payload.get("name"), 120)
        if not name:
            raise ValueError("medicine name is required")
        start, precision = _clean_date(payload.get("start_date"))
        med = {
            "id": _new_id("med"),
            "name": name,
            "dose_text": _clean_text(payload.get("dose_text"), 80),
            "frequency_text": _clean_text(payload.get("frequency_text"), 120),
            "start_date": start,
            "start_date_precision": precision,
            "notes": _clean_text(payload.get("notes"), 500),
            "prescription_document_id": _clean_text(payload.get("prescription_document_id"), 64) or None,
            "active": bool(payload.get("active", True)),
            "route": _clean_text(payload.get("route"), 40) or "unknown",
            "prescribed_by": _clean_text(payload.get("prescribed_by"), 80),
            "created_at": _now(),
            "updated_at": _now(),
        }
        with _LOCK:
            rec = self._read(uid)
            rec["medications"].append(med)
            self._write(uid, rec)
        return med

    def update_medication(self, uid: str, med_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            rec = self._read(uid)
            for med in rec["medications"]:
                if med.get("id") != med_id:
                    continue
                if "name" in payload:
                    name = _clean_text(payload.get("name"), 120)
                    if not name:
                        raise ValueError("medicine name is required")
                    med["name"] = name
                for key, limit in (("dose_text", 80), ("frequency_text", 120), ("notes", 500),
                                   ("route", 40), ("prescribed_by", 80)):
                    if key in payload:
                        med[key] = _clean_text(payload.get(key), limit)
                if "start_date" in payload:
                    med["start_date"], med["start_date_precision"] = _clean_date(payload.get("start_date"))
                if "active" in payload:
                    med["active"] = bool(payload.get("active"))
                med["updated_at"] = _now()
                self._write(uid, rec)
                return med
        raise KeyError("medicine not found")

    def replace_medications(self, uid: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Compatibility path for the old ``PUT /api/treatments`` list endpoint."""
        with _LOCK:
            rec = self._read(uid)
            existing = {m.get("id"): m for m in rec["medications"]}
            out: list[dict[str, Any]] = []
            for raw in items:
                med_id = _clean_text(raw.get("id"), 64) or _new_id("med")
                base = dict(existing.get(med_id, {}))
                name = _clean_text(raw.get("name"), 120)
                if not name:
                    raise ValueError("medicine name is required")
                start, precision = _clean_date(raw.get("start_date") or raw.get("since"))
                base.update({
                    "id": med_id, "name": name,
                    "dose_text": _clean_text(raw.get("dose_text"), 80),
                    "frequency_text": _clean_text(raw.get("frequency_text"), 120),
                    "start_date": start, "start_date_precision": precision,
                    "notes": _clean_text(raw.get("notes"), 500),
                    "prescription_document_id": _clean_text(raw.get("prescription_document_id"), 64) or None,
                    "active": bool(raw.get("active", True)),
                    "route": _clean_text(raw.get("route"), 40) or "unknown",
                    "prescribed_by": _clean_text(raw.get("prescribed_by"), 80),
                    "created_at": base.get("created_at", _now()), "updated_at": _now(),
                })
                out.append(base)
            rec["medications"] = out
            self._write(uid, rec)
            return out

    def delete_medication(self, uid: str, med_id: str) -> bool:
        with _LOCK:
            rec = self._read(uid)
            before = len(rec["medications"])
            rec["medications"] = [m for m in rec["medications"] if m.get("id") != med_id]
            if len(rec["medications"]) == before:
                return False
            self._write(uid, rec)
            return True

    # ------------------------------------------------------------------ diagnoses
    def diagnoses(self, uid: str) -> list[dict[str, Any]]:
        return self.get(uid)["diagnoses"]

    def add_diagnosis(self, uid: str, payload: dict[str, Any]) -> dict[str, Any]:
        label = _clean_text(payload.get("label"), 120)
        if not label:
            raise ValueError("diagnosis label is required")
        date, precision = _clean_date(payload.get("diagnosed_on"))
        source = payload.get("source") if payload.get("source") in DIAGNOSIS_SOURCES else "patient_reported"
        item = {
            "id": _new_id("dx"),
            "label": label,
            "diagnosed_on": date,
            "date_precision": precision,
            "source": source,
            "notes": _clean_text(payload.get("notes"), 500),
            "document_id": _clean_text(payload.get("document_id"), 64) or None,
            "created_at": _now(),
        }
        with _LOCK:
            rec = self._read(uid)
            rec["diagnoses"].append(item)
            self._write(uid, rec)
        return item

    def update_diagnosis(self, uid: str, item_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            rec = self._read(uid)
            for item in rec["diagnoses"]:
                if item.get("id") != item_id:
                    continue
                if "label" in payload:
                    label = _clean_text(payload.get("label"), 120)
                    if not label:
                        raise ValueError("diagnosis label is required")
                    item["label"] = label
                if "diagnosed_on" in payload:
                    item["diagnosed_on"], item["date_precision"] = _clean_date(payload.get("diagnosed_on"))
                if payload.get("source") in DIAGNOSIS_SOURCES:
                    item["source"] = payload["source"]
                if "notes" in payload:
                    item["notes"] = _clean_text(payload.get("notes"), 500)
                item["updated_at"] = _now()
                self._write(uid, rec)
                return item
        raise KeyError("diagnosis not found")

    def delete_diagnosis(self, uid: str, item_id: str) -> bool:
        with _LOCK:
            rec = self._read(uid)
            before = len(rec["diagnoses"])
            rec["diagnoses"] = [d for d in rec["diagnoses"] if d.get("id") != item_id]
            if len(rec["diagnoses"]) == before:
                return False
            self._write(uid, rec)
            return True

    # ------------------------------------------------------------------ allergies
    def allergies(self, uid: str) -> list[dict[str, Any]]:
        return self.get(uid)["allergies"]

    def add_allergy(self, uid: str, payload: dict[str, Any]) -> dict[str, Any]:
        substance = _clean_text(payload.get("substance"), 120)
        if not substance:
            raise ValueError("allergy substance is required")
        item = {
            "id": _new_id("alg"),
            "substance": substance,
            "reaction": _clean_text(payload.get("reaction"), 200),
            "severity": payload.get("severity") if payload.get("severity") in {"mild", "moderate", "severe", "unknown"} else "unknown",
            "source": payload.get("source") if payload.get("source") in DIAGNOSIS_SOURCES else "patient_reported",
            "notes": _clean_text(payload.get("notes"), 500),
            "created_at": _now(),
        }
        with _LOCK:
            rec = self._read(uid)
            rec["allergies"].append(item)
            if item["source"] != "unknown":
                rec["profile"]["allergies_status"] = "reported"
            self._write(uid, rec)
        return item

    def update_allergy(self, uid: str, item_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            rec = self._read(uid)
            for item in rec["allergies"]:
                if item.get("id") != item_id:
                    continue
                if "substance" in payload:
                    substance = _clean_text(payload.get("substance"), 120)
                    if not substance:
                        raise ValueError("allergy substance is required")
                    item["substance"] = substance
                for key, limit in (("reaction", 200), ("notes", 500)):
                    if key in payload:
                        item[key] = _clean_text(payload.get(key), limit)
                if payload.get("severity") in {"mild", "moderate", "severe", "unknown"}:
                    item["severity"] = payload["severity"]
                if payload.get("source") in DIAGNOSIS_SOURCES:
                    item["source"] = payload["source"]
                item["updated_at"] = _now()
                self._write(uid, rec)
                return item
        raise KeyError("allergy not found")

    def delete_allergy(self, uid: str, item_id: str) -> bool:
        with _LOCK:
            rec = self._read(uid)
            before = len(rec["allergies"])
            rec["allergies"] = [a for a in rec["allergies"] if a.get("id") != item_id]
            if len(rec["allergies"]) == before:
                return False
            if not rec["allergies"] and rec["profile"].get("allergies_status") == "reported":
                rec["profile"]["allergies_status"] = "not_reported"
            self._write(uid, rec)
            return True

    # ------------------------------------------------------------------ documents
    def documents(self, uid: str) -> list[dict[str, Any]]:
        return sorted(self.get(uid)["documents"], key=lambda d: d.get("created_at", ""), reverse=True)

    def add_document(self, uid: str, meta: dict[str, Any]) -> dict[str, Any]:
        with _LOCK:
            rec = self._read(uid)
            rec["documents"].append(meta)
            self._write(uid, rec)
        return meta

    def delete_document(self, uid: str, doc_id: str) -> Optional[dict[str, Any]]:
        with _LOCK:
            rec = self._read(uid)
            found = next((d for d in rec["documents"] if d.get("id") == doc_id), None)
            if not found:
                return None
            rec["documents"] = [d for d in rec["documents"] if d.get("id") != doc_id]
            self._write(uid, rec)
            return found

    # ------------------------------------------------------------------ translation cache
    def cached_translation(self, uid: str, key: str) -> Optional[dict[str, Any]]:
        return self.get(uid)["translations"].get(key)

    def cache_translation(self, uid: str, key: str, value: dict[str, Any]) -> None:
        with _LOCK:
            rec = self._read(uid)
            rec["translations"][key] = value
            # Keep the cache bounded; translations are reproducible.
            if len(rec["translations"]) > 300:
                for old in list(rec["translations"])[:50]:
                    rec["translations"].pop(old, None)
            self._write(uid, rec)

    # ------------------------------------------------------------------ demo seed
    def seed_demo(self, uid: str) -> dict[str, Any]:
        """A complete synthetic patient.  Never called for a real account."""
        uid = clean_uid(uid)
        rec = _empty_record(uid)
        rec["profile"].update({
            "patient_id": uid,
            "display_name": "Ali D.",
            "age": 47,
            "sex": "male",
            "diabetes_type": "type2",
            "weight_kg": 82.0,
            "height_cm": 176,
            "region": "Gabès",
            "language": "ar-TN",
            "doctor_name": "Dr. Ben Ali",
            "doctor_contact": "Cabinet El Amel, Gabès",
            "doctor_notes": "Suivi trimestriel ; contacter en cas d'hypoglycémie sévère.",
            "allergies_status": "reported",
            "onboarding_completed_at": _now(),
            "consent_version": "demo-2026-12",
        })
        rec["medications"] = [
            {"id": "t1", "name": "Metformine", "dose_text": "1000 mg", "frequency_text": "2 fois par jour",
             "start_date": "2019-03", "start_date_precision": "month", "notes": "",
             "prescription_document_id": None, "active": True, "route": "oral",
             "prescribed_by": "médecin traitant", "created_at": _now(), "updated_at": _now()},
            {"id": "t2", "name": "Insuline glargine", "dose_text": "18 UI", "frequency_text": "le soir",
             "start_date": "2023-11", "start_date_precision": "month", "notes": "",
             "prescription_document_id": None, "active": True, "route": "injection",
             "prescribed_by": "médecin traitant", "created_at": _now(), "updated_at": _now()},
            {"id": "t3", "name": "Amlodipine", "dose_text": "5 mg", "frequency_text": "1 fois par jour",
             "start_date": "2024-06", "start_date_precision": "month", "notes": "",
             "prescription_document_id": None, "active": True, "route": "oral",
             "prescribed_by": "médecin traitant", "created_at": _now(), "updated_at": _now()},
        ]
        rec["diagnoses"] = [
            {"id": "dx_t2d", "label": "Diabète de type 2", "diagnosed_on": "2019-03",
             "date_precision": "month", "source": "doctor_confirmed",
             "notes": "Suivi au cabinet.", "document_id": None, "created_at": _now()},
            {"id": "dx_htn", "label": "Hypertension artérielle", "diagnosed_on": "2024-06",
             "date_precision": "month", "source": "doctor_confirmed",
             "notes": "", "document_id": None, "created_at": _now()},
        ]
        rec["allergies"] = [
            {"id": "alg_pen", "substance": "Pénicilline", "reaction": "éruption cutanée",
             "severity": "moderate", "source": "patient_reported", "notes": "", "created_at": _now()},
        ]
        rec["documents"] = [
            {"id": "i_c21b", "category": "event_photo", "original_name": "lecteur-glycemie.png",
             "mime": "image/png", "size_bytes": None, "sha256": None,
             "document_date": "2026-11-21", "event_date": "2026-11-21", "event_id": None,
             "notes": "Lecteur de glycémie", "local_ref": "media/photos/i_c21b.png",
             "created_at": "2026-11-21T07:52:00+01:00", "label_fr": "Lecteur de glycémie"},
            {"id": "i_d40e", "category": "event_photo", "original_name": "site-injection.png",
             "mime": "image/png", "size_bytes": None, "sha256": None,
             "document_date": "2026-10-03", "event_date": "2026-10-03", "event_id": None,
             "notes": "Site d'injection", "local_ref": "media/photos/i_d40e.png",
             "created_at": "2026-10-03T18:02:00+01:00", "label_fr": "Site d'injection"},
        ]
        return self._write(uid, rec)

    def as_card_profile(self, uid: str) -> dict[str, Any]:
        """Shape the profile for ``doctor.build_card`` (legacy keys included)."""
        rec = self.get(uid)
        prof = dict(rec["profile"])
        prof["treatments"] = rec["medications"]
        prof["diagnoses"] = rec["diagnoses"]
        prof["allergies"] = rec["allergies"]
        return prof
