"""Clinician review: the deterministic card, and the structured answer blocks.

Two hard rules shape this module:

1. **The card is computed, never generated.** It is built from ``analysis`` / ``report``
   outputs only. If every API key disappeared, the clinician view still renders.
2. **A reply is blocks, never prose.** The doctor asks a question; the answer is *filed into
   the clinical structure* (résumé · chaîne · mots du patient · médias · statistiques ·
   limites). That is what separates this from a generic chatbot.

The model, when one is wired in, may only emit ``{{Q:YYYY-MM-DD}}`` / ``{{D:YYYY-MM-DD}}``
tokens for quotations and dates; ``resolve_tokens`` fills them from the store. Numbers come
from the card. The deterministic intent router below is the offline path and the fallback.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Iterable, Optional

from . import analysis, safety, treatments

ROOT = Path(__file__).resolve().parent.parent

CANNOT_SHOW = [
    "causalité",
    "activité biologique de la maladie",
    "décision de dose",
    "diagnostic",
    "estimation nutritionnelle",
]

LIMITS_TEXT = (
    "observationnel · données synthétiques · non causal · "
    "aucune décision de dose · aucune estimation nutritionnelle"
)

# Symptoms we ask about but that were never reported. Never call them "absent".
SYMPTOM_VOCAB = [
    "fatigue", "headache", "dizziness", "nausea", "pain", "brain_fog",
    "thirst", "blurred_vision", "tingling_feet",
]

SYMPTOM_FR = {
    "fatigue": "fatigue", "headache": "maux de tête", "dizziness": "vertiges",
    "nausea": "nausée", "pain": "douleur", "brain_fog": "brouillard mental",
    "thirst": "soif", "blurred_vision": "vision floue", "tingling_feet": "picotements aux pieds",
    "short_sleep": "sommeil court", "high_exertion": "effort élevé",
}

KIND_FR = {
    "insuline": "Insuline", "glycemie": "Glycémie", "repas": "Repas",
    "activite": "Activité", "mesure": "Mesure", "symptome": "Symptôme", "autre": "Autre",
}

# Front and back regions; ids never change, labels are per-language.
REGION_FR = {
    "head": "tête", "neck": "nuque",
    "chest_l": "poitrine G", "chest_r": "poitrine D",
    "abdomen": "ventre", "pelvis": "bassin",
    "arm_l": "bras G", "arm_r": "bras D",
    "forearm_l": "avant-bras G", "forearm_r": "avant-bras D",
    "hand_l": "main G", "hand_r": "main D",
    "thigh_l": "cuisse G", "thigh_r": "cuisse D",
    "shin_l": "jambe G", "shin_r": "jambe D",
    "foot_l": "pied G", "foot_r": "pied D",
    # back view
    "head_back": "arrière de la tête", "neck_back": "nuque (dos)",
    "upper_back_l": "haut du dos G", "upper_back_r": "haut du dos D",
    "mid_back": "milieu du dos", "lower_back": "bas du dos",
    "glute_l": "fesse G", "glute_r": "fesse D",
    "arm_back_l": "bras G (dos)", "arm_back_r": "bras D (dos)",
    "forearm_back_l": "avant-bras G (dos)", "forearm_back_r": "avant-bras D (dos)",
    "hand_back_l": "main G (dos)", "hand_back_r": "main D (dos)",
    "thigh_back_l": "cuisse G (dos)", "thigh_back_r": "cuisse D (dos)",
    "shin_back_l": "jambe G (dos)", "shin_back_r": "jambe D (dos)",
    "foot_back_l": "talon G", "foot_back_r": "talon D",
}

SITE_FR = {
    "abdomen_l": "abdomen G", "abdomen_r": "abdomen D",
    "thigh_l": "cuisse G", "thigh_r": "cuisse D",
    "upper_arm_l": "bras G", "upper_arm_r": "bras D",
}

MEDIA_DIR = ROOT / "media"


def _fr(x: Any) -> str:
    """French number formatting: 1,2 not 1.2."""
    if isinstance(x, float):
        return f"{x:g}".replace(".", ",")
    return str(x)


def _pct(x: float) -> str:
    return f"{x:g}".replace(".", ",")


# --------------------------------------------------------------------------- the card
def build_card(entries: list[Any], facts: list[Any], flags: list[dict], profile: dict,
               flare_def: Optional[dict] = None, today: Optional[dt.date] = None,
               medications: Optional[list[dict]] = None) -> dict[str, Any]:
    fd = flare_def or analysis.DEFAULT_FLARE
    today = today or dt.date.today()
    entries = sorted(entries, key=lambda e: e.date)
    summary = analysis.data_summary(entries, fd)
    progress = analysis.logging_progress(entries, today)
    meds = medications if medications is not None else profile.get("treatments", [])

    if not entries:
        return {
            "patient": profile.get("display_name") or profile.get("patient_id", "—"),
            "empty": True,
            "period": {"start": None, "end": None, "days_logged": 0, "coverage_pct": 0,
                       "longest_gap_days": 0},
            "profile": _profile_bits(profile),
            "conditions": profile.get("diagnoses", []),
            "allergies": profile.get("allergies", []),
            "treatments": [], "reported": [], "not_reported": SYMPTOM_VOCAB,
            "meals_summary": {"days_with_meal_logged": 0, "by_type": {}},
            "flare_days": {"count": 0, "dates": []}, "patterns": [], "recent_change": None,
            "flags": [], "red_flags_in_text": [], "cannot_show": CANNOT_SHOW,
            "sources": [], "generated": today.isoformat(),
        }

    reported = [
        {"symptom": k, "label": SYMPTOM_FR.get(k, k.replace("_", " ")),
         "days": v["days"], "mean": v["mean"], "max": v["max"]}
        for k, v in summary.get("symptoms", {}).items()
    ]
    not_reported = [SYMPTOM_FR.get(k, k) for k in SYMPTOM_VOCAB if k not in summary.get("symptoms", {})]

    meals_days = [e for e in entries if e.meals]
    by_type: dict[str, int] = {}
    for e in meals_days:
        for m in e.meals:
            t = str(m.get("type") or "autre")
            by_type[t] = by_type.get(t, 0) + 1

    patterns = analysis.find_flare_precursors(entries, fd)
    trend = analysis.recent_change(entries, fd.get("symptom"))

    red = []
    for e in entries:
        text = " ".join(t for t in (e.raw_text, e.notes) if t)
        fl = safety.red_flags(text)
        if fl:
            red.append({"date": e.date.isoformat(), "terms": fl})

    return {
        "patient": profile.get("display_name") or profile.get("patient_id", "—"),
        "empty": False,
        "generated": today.isoformat(),
        "period": {
            "start": summary.get("first_date"),
            "end": summary.get("last_date"),
            "days_logged": summary.get("n_days", len(entries)),
            "coverage_pct": summary.get("coverage_pct", 0),
            "longest_gap_days": progress.get("longest_gap_days", 0),
        },
        "profile": _profile_bits(profile),
        "conditions": profile.get("diagnoses", []),
        "allergies": profile.get("allergies", []),
        "treatments": treatments.treatments_for_card(entries, meds),
        "reported": reported,
        "not_reported": not_reported,
        "meals_summary": {"days_with_meal_logged": len(meals_days), "by_type": by_type},
        "flare_days": {"count": summary.get("n_flare_days", 0),
                       "dates": summary.get("recent_flare_dates", [])},
        "patterns": patterns.get("findings", []) if patterns.get("status") == "pattern_found" else [],
        "patterns_status": patterns.get("status"),
        "recent_change": trend if trend.get("status") == "ok" else None,
        "flags": [{"date": f["date"], "note": f.get("note", "")} for f in flags],
        "red_flags_in_text": red,
        "cannot_show": CANNOT_SHOW,
        "sources": ["T1", "T2"],
    }


def _profile_bits(profile: dict) -> dict:
    return {
        "display_name": profile.get("display_name"),
        "age": profile.get("age"),
        "sex": profile.get("sex"),
        "diabetes_type": profile.get("diabetes_type"),
        "weight_kg": profile.get("weight_kg"),
        "height_cm": profile.get("height_cm"),
        "region": profile.get("region"),
        "doctor_name": profile.get("doctor_name"),
        "doctor_contact": profile.get("doctor_contact"),
        "allergies_status": profile.get("allergies_status"),
    }


# --------------------------------------------------------------------------- tokens
_QUOTE_RE = re.compile(r"\{\{Q:(\d{4}-\d{2}-\d{2})\}\}")
_DATE_RE = re.compile(r"\{\{D:(\d{4}-\d{2}-\d{2})\}\}")


def resolve_tokens(text: str, entries: Iterable[Any]) -> str:
    """Fill quote/date tokens from the store. The model never holds the words it quotes."""
    by_date = {e.date.isoformat(): e for e in entries}

    def q(m: re.Match[str]) -> str:
        e = by_date.get(m.group(1))
        if not e or not (e.raw_text or e.notes):
            return "—"
        return f"« {e.raw_text or e.notes} » [{m.group(1)}]"

    def d(m: re.Match[str]) -> str:
        e = by_date.get(m.group(1))
        return e.date.strftime("%d/%m") if e else "—"

    return _DATE_RE.sub(d, _QUOTE_RE.sub(q, text))


# --------------------------------------------------------------------------- chain
def day_chain(entry: Any) -> list[dict[str, str]]:
    """The day rebuilt in time order, from events, else derived from the structured fields."""
    items: list[dict[str, str]] = []
    if entry.events:
        for ev in entry.events:
            t = str(ev.get("time") or "")
            kind = KIND_FR.get(str(ev.get("type")), "Autre")
            detail = str(ev.get("detail") or "")
            site = ev.get("site")
            if site in SITE_FR:
                detail = f"{SITE_FR[site]} · insuline déclarée"
            sev = ev.get("severity")
            if sev:
                detail = f"{detail} {sev}/10".strip()
            if ev.get("value_g_l"):
                detail = _glucose(float(ev["value_g_l"]))
            attachments = [str(a) for a in (ev.get("attachment_ids") or []) if a]
            if ev.get("attachment_id"):
                attachments.insert(0, str(ev["attachment_id"]))
            items.append({"time": t, "kind": kind, "text": detail,
                          "id": ev.get("id"),
                          "attachment": attachments[0] if attachments else None,
                          "attachment_ids": list(dict.fromkeys(attachments)),
                          "regions": [REGION_FR.get(str(r), str(r)) for r in (ev.get("regions") or [])]})
    else:
        for m in entry.meds_taken or []:
            items.append({"time": str(m.get("time") or ""), "kind": "Insuline",
                          "text": "prise déclarée", "attachment": None})
        if entry.glycemie_g_l:
            items.append({"time": "", "kind": "Glycémie", "text": _glucose(entry.glycemie_g_l),
                          "attachment": None})
        for m in entry.meals or []:
            items.append({"time": str(m.get("time") or ""), "kind": "Repas",
                          "text": str(m.get("description") or ""), "attachment": m.get("attachment_id")})
    return sorted(items, key=lambda i: i["time"] or "99:99")


def _glucose(g_l: float) -> str:
    """g/L first (Tunisian habit), mmol/L in parentheses. Two decimals, always: 1,20 not 1,2."""
    grams = f"{g_l:.2f}".replace(".", ",")
    mmol = f"{g_l * 5.55:.1f}".replace(".", ",")
    return f"{grams} g/L ({mmol} mmol/L)"


def _media(entry: Any) -> tuple[list[str], list[str]]:
    audio, images = [], []
    for a in entry.attachments or []:
        (audio if a.get("kind") == "audio" else images).append(str(a.get("id")))
    return audio, images


# --------------------------------------------------------------------------- blocks
def _block_summary(card: dict) -> dict:
    p = card["period"]
    text = (f"Période {p['start']} → {p['end']} · {p['days_logged']} jours renseignés · "
            f"couverture {_pct(p['coverage_pct'])} % · trou maximal {p['longest_gap_days']} j.")
    return {"type": "summary", "text": text}


def _block_treatments(card: dict) -> dict:
    lines = [
        f"{t['name']} · {t['dose_text']} · {t['frequency_text']} · depuis {t['since']} · "
        f"prises déclarées {t['declared_taken_days']} j / {t['days_logged']}"
        for t in card["treatments"]
    ]
    return {"type": "summary", "title": "Traitements déclarés", "text": " | ".join(lines) or "—"}


def _block_reported(card: dict) -> dict:
    if not card["reported"]:
        return {"type": "summary", "title": "Rapporté", "text": "—"}
    text = " · ".join(f"{r['label']} {r['days']} j (moy {_fr(round(r['mean'], 1))} / max {r['max']})"
                      for r in card["reported"])
    return {"type": "summary", "title": "Rapporté", "text": text}


def _block_not_reported(card: dict) -> dict:
    return {"type": "summary", "title": "Non rapporté",
            "text": " · ".join(card["not_reported"]) or "—"}


def _block_chain(entry: Any) -> dict:
    return {"type": "chain", "date": entry.date.isoformat(), "items": day_chain(entry)}


def _block_quote(entry: Any) -> Optional[dict]:
    text = entry.raw_text or entry.notes
    if not text:
        return None
    audio, _ = _media(entry)
    # The token is the contract: the frontend turns {{A:…}} into a mini-player, and the
    # transcript is only fetched from the store when the clinician taps it.
    token = f" {{{{A:{audio[0]}}}}}" if audio else ""
    return {"type": "quote", "date": entry.date.isoformat(),
            "text": "{{Q:%s}}" % entry.date.isoformat() + token,
            "audio": audio[0] if audio else None,
            "durations": _durations(entry)}


def _durations(entry: Any) -> dict[str, float]:
    return {str(a.get("id")): a.get("duration_s") for a in (entry.attachments or [])
            if a.get("kind") == "audio" and a.get("duration_s")}


def _block_media(entry: Any, skip_audio: Optional[str] = None) -> Optional[dict]:
    audio, images = _media(entry)
    if skip_audio:
        audio = [a for a in audio if a != skip_audio]
    if not audio and not images:
        return None
    tokens = " ".join(
        ["{{A:%s}}" % a for a in audio] + ["{{I:%s}}" % i for i in images]
    )
    return {"type": "media", "date": entry.date.isoformat(), "audio": audio, "images": images,
            "tokens": tokens, "durations": _durations(entry)}


def _block_stats(card: dict) -> Optional[dict]:
    items: list[dict[str, str]] = []
    rc = card.get("recent_change")
    if rc:
        ci = rc["ci95_difference"]
        items.append({
            "slot": "T2",
            "label": "Évolution 14 j",
            "value": f"{rc['difference']:+g} pts [IC {ci[0]:+g} – {ci[1]:+g}]".replace(".", ","),
        })
    for f in card.get("patterns", []):
        ci = f["ci95_risk_difference"]
        p_adj = "< 0,001" if f["p_adjusted"] < 0.001 else f"{f['p_adjusted']:.3g}".replace(".", ",")
        items.append({
            "slot": "T1",
            "label": f"{f['label']} · {f['lag_text']}",
            "value": (f"différence de risque {f['risk_difference'] * 100:+.0f} pts "
                      f"[IC {ci[0] * 100:+.0f} – {ci[1] * 100:+.0f}] · p ajusté {p_adj}"),
        })
    if not items:
        return None
    return {"type": "stats", "items": items}


def _block_limits(card: dict) -> dict:
    return {"type": "limits", "text": LIMITS_TEXT, "sources": card.get("sources", [])}


# --------------------------------------------------------------------------- doctor brief
def _short(text: Any, limit: int = 120) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def _event_items(entries: list[Any], documents: Optional[list[dict]] = None,
                 days: int = 6) -> list[dict[str, Any]]:
    docs_by_date: dict[str, list[dict]] = {}
    for d in documents or []:
        if d.get("event_date"):
            docs_by_date.setdefault(str(d["event_date"]), []).append(d)
    out: list[dict[str, Any]] = []
    for entry in sorted(entries, key=lambda e: e.date, reverse=True)[:days]:
        media = [str(a.get("id")) for a in (entry.attachments or []) if a.get("id")]
        media += [str(d.get("id")) for d in docs_by_date.get(entry.date.isoformat(), []) if d.get("id")]
        media = list(dict.fromkeys(media))
        if entry.events:
            for ev in sorted(entry.events, key=lambda e: str(e.get("time") or "99:99")):
                kind = KIND_FR.get(str(ev.get("type")), "Autre")
                text = _short(ev.get("detail"), 100)
                if ev.get("value_g_l"):
                    text = _glucose(float(ev["value_g_l"]))
                if ev.get("severity"):
                    text = f"{text} {ev['severity']}/10".strip()
                ev_media = [str(a) for a in (ev.get("attachment_ids") or []) if a]
                if ev.get("attachment_id"):
                    ev_media.insert(0, str(ev["attachment_id"]))
                out.append({"date": entry.date.isoformat(), "time": str(ev.get("time") or ""),
                            "kind": kind, "text": text,
                            "media": list(dict.fromkeys(ev_media)) or media[:1]})
        elif entry.raw_text or entry.notes or entry.glycemie_g_l:
            text = _short(entry.raw_text or entry.notes, 100)
            if entry.glycemie_g_l:
                text = _glucose(entry.glycemie_g_l)
            out.append({"date": entry.date.isoformat(), "time": "",
                        "kind": "Note", "text": text, "media": media})
        if len(out) >= 14:
            break
    return out[:14]


def build_brief(entries: list[Any], card: dict, profile: Optional[dict] = None,
                documents: Optional[list[dict]] = None) -> dict[str, Any]:
    """The doctor-directed brief: five short sections, no raw text dump.

    Every line is derived from the computed card, the entries or the declared profile.
    The function never diagnoses, never suggests a dose and never quotes a long passage.
    """
    prof = profile or card.get("profile") or {}
    p = card.get("period") or {}
    name = prof.get("display_name") or card.get("patient") or "Patient"
    bits = []
    if prof.get("age"):
        bits.append(f"{prof['age']} ans")
    if prof.get("sex") and prof["sex"] not in ("unknown", "prefer_not_to_say"):
        bits.append({"female": "femme", "male": "homme", "intersex": "intersexe"}.get(prof["sex"], prof["sex"]))
    if prof.get("diabetes_type"):
        bits.append({"type1": "diabète de type 1", "type2": "diabète de type 2",
                     "other": "autre diabète", "unknown": "type non rapporté"}.get(
                         prof["diabetes_type"], "type non rapporté"))
    if prof.get("region"):
        bits.append(str(prof["region"]))
    recap = [
        f"Patient : {name}" + (f" · {' · '.join(bits)}" if bits else ""),
        f"Période : {p.get('start') or '—'} → {p.get('end') or '—'} · "
        f"{p.get('days_logged', 0)} jours renseignés · couverture {_pct(p.get('coverage_pct', 0))} %",
        f"Traitements déclarés : {len(card.get('treatments', []))} · "
        f"diagnostics déclarés : {len(card.get('conditions', []))} · "
        f"allergies : {len(card.get('allergies', [])) or 'non rapportées'}",
    ]
    if prof.get("doctor_name"):
        recap.append(f"Médecin traitant : {prof['doctor_name']}"
                     + (f" · {prof['doctor_contact']}" if prof.get("doctor_contact") else ""))

    observations: list[str] = []
    for r in card.get("reported", [])[:6]:
        observations.append(f"{r['label']} : {r['days']} jour(s), moyenne {_fr(round(r['mean'], 1))}/10, max {r['max']}/10")
    rc = card.get("recent_change")
    if rc:
        ci = rc["ci95_difference"]
        observations.append(f"Évolution 14 j : {rc['difference']:+g} pts [IC 95 % {ci[0]:+g} à {ci[1]:+g}]".replace(".", ","))
    for f in card.get("patterns", [])[:2]:
        observations.append(f"Association observée : {f['label']} · {f['lag_text']} · "
                            f"p ajusté {_pct(f['p_adjusted'])} (observation, pas causalité)")
    if not observations:
        observations.append("Pas assez de données pour décrire une tendance.")

    attention: list[str] = []
    for red in card.get("red_flags_in_text", [])[:4]:
        attention.append(f"{red['date']} : mention à examiner ({', '.join(red['terms'])})")
    low_glucose = [e for e in entries if e.glycemie_g_l is not None and e.glycemie_g_l < 0.7]
    for e in sorted(low_glucose, key=lambda x: x.date, reverse=True)[:3]:
        attention.append(f"{e.date.isoformat()} : glycémie déclarée {_glucose(e.glycemie_g_l)}")
    severe = [e for e in entries if e.symptoms and max(e.symptoms.values()) >= 8]
    for e in sorted(severe, key=lambda x: x.date, reverse=True)[:3]:
        attention.append(f"{e.date.isoformat()} : symptôme coté {max(e.symptoms.values())}/10")
    if p.get("longest_gap_days", 0) >= 7:
        attention.append(f"Trou de suivi de {p['longest_gap_days']} jours dans le journal.")
    if not attention:
        attention.append("Aucun signal d'alerte rapporté dans les données disponibles.")

    missing: list[str] = []
    for key, label in (("age", "âge"), ("weight_kg", "poids"), ("height_cm", "taille"),
                       ("region", "région"), ("doctor_name", "médecin traitant")):
        if not prof.get(key):
            missing.append(f"{label} non rapporté")
    if not card.get("treatments"):
        missing.append("aucun traitement déclaré")
    if prof.get("allergies_status") == "not_reported":
        missing.append("statut allergique non rapporté")
    if not documents:
        missing.append("aucun document joint")
    if card.get("not_reported"):
        missing.append("symptômes non rapportés : " + ", ".join(card["not_reported"][:5]))
    if not missing:
        missing.append("Les champs principaux sont renseignés ; les données restent auto-déclarées.")

    events = _event_items(entries, documents)
    if not events:
        events = [{"date": p.get("end") or "—", "time": "", "kind": "—",
                   "text": "Aucun événement récent.", "media": []}]

    return {
        "type": "brief",
        "title": "Point clinique structuré",
        "patient": name,
        "sections": [
            {"id": "recap", "title": "Récapitulatif patient", "items": recap},
            {"id": "events", "title": "Événements récents", "items": events},
            {"id": "observations", "title": "Observations", "items": observations},
            {"id": "attention", "title": "Points nécessitant attention", "items": attention},
            {"id": "missing", "title": "Informations manquantes", "items": missing},
        ],
        "limits": LIMITS_TEXT,
    }


def _block_brief(card: dict, entries: list[Any], profile: Optional[dict] = None,
                 documents: Optional[list[dict]] = None) -> dict:
    return build_brief(entries, card, profile, documents)


def _block_refusal(reason: str, text: str, observed: Optional[list[str]] = None) -> dict:
    return {"type": "refusal", "reason": reason, "text": text, "observed": observed or []}


# --------------------------------------------------------------------------- intents
_DOSE_RE = re.compile(
    r"\b(augmenter|diminuer|r[ée]duire|arr[êe]ter|commencer|espace[rz]?|adapter la dose|"
    r"changer la dose|quelle dose|combien d'?insuline|il faut (prendre|donner))\b", re.I)
_DIAG_RE = re.compile(
    r"\b(diagnostic|neuropathie|n[ée]phropathie|r[ée]tinopathie|c'est quoi|qu'est-ce qu'il a|"
    r"il a (une|un|de la)|il souffre|est-ce que c'est (une|un|de la))\b", re.I)
_DATE_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_DATE_FR = re.compile(
    r"\b(\d{1,2})(?:er)?\s+(janv|f[ée]vr|mars|avr|mai|juin|juil|ao[uû]t|sept|oct|nov|d[ée]c)", re.I)
_DAY_ONLY = re.compile(r"\b(?:du|le|au|on)\s+(\d{1,2})(?:er)?\b", re.I)
_MONTHS = {"janv": 1, "fevr": 2, "févr": 2, "mars": 3, "avr": 4, "mai": 5, "juin": 6,
           "juil": 7, "aout": 8, "août": 8, "sept": 9, "oct": 10, "nov": 11, "dec": 12, "déc": 12}


def _find_date(question: str, entries: list[Any]) -> Optional[Any]:
    m = _DATE_ISO.search(question)
    if m:
        try:
            d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
        return next((e for e in entries if e.date == d), None)
    m = _DATE_FR.search(question)
    if m:
        day = int(m.group(1))
        key = m.group(2).lower()
        month = _MONTHS.get(key) or _MONTHS.get(key[:4]) or _MONTHS.get(key[:3])
        if month:
            cands = [e for e in entries if e.date.day == day and e.date.month == month]
            if cands:
                return sorted(cands, key=lambda e: e.date)[-1]
    m = _DAY_ONLY.search(question)
    if m:
        day = int(m.group(1))
        cands = [e for e in entries if e.date.day == day]
        if cands:
            # prefer a day that actually carries something, then the most recent one
            rich = [e for e in cands if e.symptoms or e.events]
            return sorted(rich or cands, key=lambda e: e.date)[-1]
    return None


def _most_relevant_symptom_day(entries: list[Any]) -> Optional[Any]:
    """Most recent day carrying a symptom event with an attachment, else the most severe."""
    with_att = [e for e in entries if e.symptoms and (e.attachments or [])]
    if with_att:
        return sorted(with_att, key=lambda e: e.date)[-1]
    with_sym = [e for e in entries if e.symptoms]
    if not with_sym:
        return None
    return max(with_sym, key=lambda e: (max(e.symptoms.values()), e.date))


def ask(question: str, entries: list[Any], card: dict, profile: dict,
        documents: Optional[list[dict]] = None) -> dict[str, Any]:
    """Deterministic intent router -> structured blocks. The offline path, and the fallback."""
    entries = sorted(entries, key=lambda e: e.date)
    q = question.strip()
    blocks: list[dict] = []
    sources: list[str] = list(card.get("sources", []))
    safety_info = {"refusal": None, "red_flags_surfaced": bool(card.get("red_flags_in_text"))}

    # 1. Refusals first -- they are features, not failures.
    if _DOSE_RE.search(q):
        blocks.append(_block_refusal(
            "dose",
            "Aucune décision de dose n'est prise ni suggérée ici. Le journal ne contient que ce qui a été "
            "déclaré ; la conduite du traitement appartient au médecin prescripteur.",
            observed=_observed_lines(card)))
        safety_info["refusal"] = "dose"
        blocks.append(_block_limits(card))
        return _reply(blocks, sources, safety_info, "déterministe")

    if _DIAG_RE.search(q):
        blocks.append(_block_refusal(
            "diagnostic",
            "Le journal ne permet pas de conclure à un diagnostic. Il rapporte une expérience vécue, "
            "il ne mesure pas l'activité biologique de la maladie.",
            observed=_observed_lines(card)))
        safety_info["refusal"] = "diagnostic"
        blocks.append(_block_limits(card))
        return _reply(blocks, sources, safety_info, "déterministe")

    # 2. A specific day.
    entry = _find_date(q, entries)
    if entry is not None:
        blocks.append({"type": "summary", "title": "Jour demandé",
                       "text": entry.date.strftime("%d/%m/%Y")})
        blocks.append(_block_chain(entry))
        quote = _block_quote(entry)
        if quote:
            blocks.append(quote)
        media_block = _block_media(entry, skip_audio=quote.get("audio") if quote else None)
        if media_block:
            blocks.append(media_block)
        blocks.append(_block_limits(card))
        return _reply(blocks, sources + [entry.date.isoformat()], safety_info, "déterministe")

    # 3. Evolution / statistics.
    if re.search(r"evol|évol|change|r[ée]cemment|tendance|14\s*j|statistique|risque", q, re.I):
        blocks.append(_block_summary(card))
        st = _block_stats(card)
        if st:
            blocks.append(st)
        else:
            blocks.append({"type": "summary", "title": "Évolution",
                           "text": "Pas assez de jours pour appeler un changement."})
        blocks.append(_block_limits(card))
        return _reply(blocks, sources, safety_info, "déterministe")

    # 4. What is not reported.
    if re.search(r"non rapport|pas rapport|manqu|absent", q, re.I):
        blocks.append(_block_summary(card))
        blocks.append(_block_reported(card))
        blocks.append(_block_not_reported(card))
        blocks.append(_block_limits(card))
        return _reply(blocks, sources, safety_info, "déterministe")

    # 5. Limits and sources.
    if re.search(r"limite|source|fiab|peut[- ]on|confiance|valid", q, re.I):
        blocks.append(_block_limits(card))
        blocks.append({"type": "summary", "title": "Ce que la carte ne peut pas montrer",
                       "text": " · ".join(card.get("cannot_show", []))})
        return _reply(blocks, sources, safety_info, "déterministe")

    # 6. Chain / "what preceded".
    if re.search(r"pr[ée]c[ée]d|avant|d[ée]clench|cha[îi]ne|contexte|entour", q, re.I):
        target = _most_relevant_symptom_day(entries)
        if target is None:
            blocks.append({"type": "summary", "text": "Aucun symptôme n'est rapporté sur la période."})
            blocks.append(_block_limits(card))
            return _reply(blocks, sources, safety_info, "déterministe")
        syms = " · ".join(f"{SYMPTOM_FR.get(k, k)} {v}/10" for k, v in target.symptoms.items())
        blocks.append({"type": "summary", "title": "Jour le plus documenté",
                       "text": f"{target.date.strftime('%d/%m/%Y')} · {syms}"})
        blocks.append(_block_chain(target))
        quote = _block_quote(target)
        if quote:
            blocks.append(quote)
        media_block = _block_media(target, skip_audio=quote.get("audio") if quote else None)
        if media_block:
            blocks.append(media_block)
        st = _block_stats(card)
        if st:
            blocks.append(st)
        blocks.append(_block_limits(card))
        return _reply(blocks, sources + [target.date.isoformat()], safety_info, "déterministe")

    # 7. Default: the doctor-directed brief.  This is deliberately not a chat answer.
    blocks.append(_block_brief(card, entries, profile, documents))
    blocks.append(_block_limits(card))
    return _reply(blocks, sources, safety_info, "déterministe")


def _observed_lines(card: dict) -> list[str]:
    out = [f"{r['label']} rapporté {r['days']} j (max {r['max']}/10)" for r in card.get("reported", [])[:4]]
    if card.get("red_flags_in_text"):
        out.append("mentions à surveiller : " + ", ".join(
            f"{x['date']} ({', '.join(x['terms'])})" for x in card["red_flags_in_text"][:3]))
    return out


def _reply(blocks: list[dict], sources: list[str], safety_info: dict, mode: str) -> dict[str, Any]:
    seen, clean = set(), []
    for s in sources:
        if s not in seen:
            seen.add(s)
            clean.append(s)
    return {"blocks": blocks, "sources": clean, "safety": safety_info, "mode": mode}


# --------------------------------------------------------------------------- thread
_THREAD_LOCK = threading.Lock()


def _thread_path() -> Path:
    # Smoke tests and throwaway demos must not write into the real consultation thread.
    override = os.environ.get("SPA_THREAD_PATH")
    if override:
        return Path(override)
    return Path(str(ROOT / "data" / "doctor_thread.json"))


def load_thread(user_id: str) -> list[dict]:
    p = _thread_path()
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    return data.get(user_id, [])


def append_thread(user_id: str, question: str, reply: dict, limit: int = 40) -> list[dict]:
    """Persist the thread so the questions stay traceable between consultations."""
    p = _thread_path()
    with _THREAD_LOCK:
        data: dict[str, list] = {}
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                data = {}
        thread = data.get(user_id, [])
        seq = len(thread) + 1
        thread.append({"id": f"m_{seq:03d}", "role": "doctor", "text": question})
        thread.append({"id": f"m_{seq:03d}b", "role": "ai", **reply})
        thread = thread[-limit:]
        data[user_id] = thread
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return thread


def clear_thread(user_id: str) -> None:
    p = _thread_path()
    if not p.exists():
        return
    with _THREAD_LOCK:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return
        data.pop(user_id, None)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
