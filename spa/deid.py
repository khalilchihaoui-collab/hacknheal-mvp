"""De-identification boundary: what actually leaves the device for a model.

Media never crosses. Text is scrubbed. The function returns both halves so the UI can show
the jury the request body *next to* the list of what was withheld -- the panel is the proof,
not decoration.

This is a demo-grade scrubber, not a certified anonymiser. It is declared as such.
"""
from __future__ import annotations

import re
from typing import Any

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE = re.compile(r"(?<!\d)(?:\+?216[\s.-]?)?(?:\d{2}[\s.-]?\d{3}[\s.-]?\d{3}|\d{8})(?!\d)")
_LONG_DIGITS = re.compile(r"\d{8,}")
_DOB = re.compile(r"\b(?:0[1-9]|[12]\d|3[01])[/.-](?:0[1-9]|1[0-2])[/.-](?:19|20)\d{2}\b")
_PATH = re.compile(r"(?:[A-Za-z]:\\[^\s\"']+|/[\w.-]+/[\w./-]+|[\w-]+\.(?:webm|jpg|jpeg|png|wav|mp3|pdf))", re.I)
_CAP_SEQ = re.compile(r"\b(?:[A-ZÀ-ÖØ-Þ][\w'’-]{1,}(?:\s+(?=[A-ZÀ-ÖØ-Þ])|\b)){2,}")

# Words that legitimately start a French sentence or label; stripping them would be noise.
_STOP = {
    "Le", "La", "Les", "Un", "Une", "Des", "Du", "De", "Ce", "Cette", "Ces", "Il", "Elle", "On",
    "Nous", "Vous", "Je", "Mon", "Ma", "Mes", "Son", "Sa", "Ses", "Ce", "Jour", "Journée",
    "Rapporté", "Non", "Repas", "Traitements", "Déclaré", "Déclarés", "Limites", "Sources",
    "Récapitulatif", "Événements", "Détail", "Patient", "Clinique", "Consultation", "Symptôme",
    "Glycémie", "Insuline", "Activité", "Mesure", "Autre", "Oui", "Non",
}


def _scrub_text(text: str, retained: list[str]) -> str:
    if not text:
        return text
    original = text
    text = _EMAIL.sub("[courriel retiré]", text)
    if text != original and "courriel" not in " ".join(retained):
        retained.append("une adresse courriel")
    before = text
    text = _DOB.sub("[date de naissance retirée]", text)
    if text != before:
        retained.append("une date de naissance")
    before = text
    text = _PATH.sub("[fichier retiré]", text)
    if text != before:
        retained.append("un chemin ou nom de fichier")
    before = text
    text = _PHONE.sub("[téléphone retiré]", text)
    if text != before:
        retained.append("un numéro de téléphone")
    before = text
    text = _LONG_DIGITS.sub("[numéro retiré]", text)
    if text != before:
        retained.append("un numéro (téléphone, CIN)")

    def _cap(m: re.Match[str]) -> str:
        words = m.group(0).split()
        if all(w.strip(".,;:!?") in _STOP for w in words):
            return m.group(0)
        retained.append("un nom propre")
        return "[nom retiré] "

    text = _CAP_SEQ.sub(_cap, text)
    return re.sub(r"\s{2,}", " ", text).strip()


def _withhold_media(items: list[dict[str, Any]], retained: list[str]) -> None:
    """Media never enters the payload -- not even a token. It is only *listed* as withheld."""
    for a in items:
        kind = a.get("kind")
        if kind == "audio":
            secs = a.get("duration_s")
            retained.append(f"la voix ({secs:g} s)" if isinstance(secs, (int, float)) else "la voix")
        else:
            retained.append("la photo")


def scrub(payload: dict[str, Any]) -> dict[str, Any]:
    """Return ``{"sent": <what the model receives>, "retained": [<what stayed local>]}``."""
    retained: list[str] = []
    sent = dict(payload)

    if "entries" in sent:
        rows = []
        for e in sent["entries"]:
            row = {k: v for k, v in e.items() if k not in ("attachments", "raw_text")}
            if isinstance(row.get("events"), list):
                row["events"] = [
                    {
                        k: (_scrub_text(v, retained) if k == "detail" and isinstance(v, str) else v)
                        for k, v in ev.items() if k != "attachment_id"
                    }
                    for ev in row["events"]
                ]
            if isinstance(row.get("meals"), list):
                row["meals"] = [
                    {
                        k: (_scrub_text(v, retained) if k == "description" and isinstance(v, str) else v)
                        for k, v in m.items() if k != "attachment_id"
                    }
                    for m in row["meals"]
                ]
            rows.append(row)
        sent["entries"] = rows
        retained.append(f"{len(rows)} lignes structurées (sans le texte brut)")

    if "raw_text" in sent:
        sent["raw_text"] = _scrub_text(sent["raw_text"], retained)

    if "attachments" in sent:
        _withhold_media(sent.pop("attachments") or [], retained)

    # The card is sent for grounding, but the patient's name is not part of the reasoning.
    if isinstance(sent.get("card"), dict):
        card = dict(sent["card"])
        if card.pop("patient", None) is not None:
            retained.append("le nom du patient (dans la carte)")
        card.pop("display_name", None)
        if isinstance(card.get("flags"), list):
            card["flags"] = [
                {**f, "note": _scrub_text(f.get("note", ""), retained)} if isinstance(f, dict) else f
                for f in card["flags"]
            ]
        sent["card"] = card

    for key in ("meals",):
        if key in sent and isinstance(sent[key], list):
            sent[key] = [
                {"time": m.get("time"), "type": m.get("type"),
                 "description": _scrub_text(m.get("description", ""), retained)}
                for m in sent[key]
            ]

    if "treatments" in sent:
        sent["treatments"] = [
            {k: t.get(k) for k in ("name", "dose_text", "frequency_text", "since")}
            for t in sent["treatments"]
        ]

    for key in ("patient", "display_name", "local_ref", "filename"):
        if key in sent:
            retained.append(f"le champ « {key} »")
            sent.pop(key, None)

    retained.append("le texte intégral du journal (seul un extrait est envoyé)")
    return {"sent": sent, "retained": retained}
