"""Optional LLM polish for the clinician summary -- never the source of truth.

The deterministic reply is built first by :mod:`spa.doctor`.  This module may rewrite
**one** ``summary`` block when a real model is configured.  Everything else (chain,
quotes, media, statistics, limits, refusals) is left untouched.

Hard boundaries, enforced here rather than trusted to the prompt:

* refusals never reach the model;
* the payload is the de-identified card plus the eight most recent structured rows,
  with no names, raw text, media or attachment ids;
* dates must be written as ``{{D:YYYY-MM-DD}}`` / ``{{Q:YYYY-MM-DD}}`` tokens and must
  point at dates the model actually received;
* numbers are checked with :mod:`spa.grounding`, and prescriptive/diagnostic French
  or English output is rejected;
* any failure at all returns the deterministic reply unchanged.
"""
from __future__ import annotations

import copy
import json
import re
from typing import Any, Iterable

from . import deid, grounding, safety

MODE = "llm"
MAX_LEN = 1200

SYSTEM_PROMPT = """Tu réécris UNIQUEMENT le bloc « résumé » d'une fiche clinique.

Règles absolues :
- Réponds en français, ton factuel et sobre, en 1 à 3 phrases.
- N'invente aucun fait, symptôme, chiffre, unité, date, Diagnostic ou traitement.
- Conserve exactement les chiffres et unités déjà présents dans le bloc ou dans les données.
- N'écris jamais une date en clair : utilise {{D:AAAA-MM-JJ}}.
- Pour citer les mots du patient, utilise {{Q:AAAA-MM-JJ}} ; ne cite que si les données le permettent.
- N'utilise que des dates présentes dans les données fournies.
- Aucun diagnostic, aucune interprétation causale, aucun conseil de dose, aucun changement de traitement.
- Ne mentionne ni nom de patient, ni fichier, ni média.
- Ne réponds pas à la question : réécris seulement le résumé.
- Retourne uniquement le texte du résumé, sans titre, sans JSON, sans balises de code.
"""

# The English guard in safety.py is the shared policy; these are the French forms a
# French summary could otherwise smuggle through.
_UNSAFE_FR = [
    re.compile(
        r"\b(?:vous|tu)\s+(?:devriez|devrais|devez|dois|pourriez|pourrais)\s+"
        r"(?:arrêter|commencer|augmenter|diminuer|baisser|doubler|réduire|changer|modifier)\b",
        re.I,
    ),
    re.compile(
        r"\bil\s+(?:faut|convient)\s+(?:d'|de\s+)?"
        r"(?:arrêter|commencer|augmenter|diminuer|baisser|doubler|réduire|changer|modifier)\b",
        re.I,
    ),
    re.compile(
        r"\bje\s+(?:vous|te)\s+(?:recommande|conseille|suggère)\s+(?:d'|de\s+)?"
        r"(?:arrêter|commencer|augmenter|diminuer|baisser|doubler|réduire|changer|modifier)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:modifier|changer|ajuster|adapter|augmenter|diminuer|baisser|doubler|réduire)\s+"
        r"(?:la\s+|votre\s+|sa\s+)?(?:dose|posologie|traitement)\b",
        re.I,
    ),
    re.compile(r"\b(?:diagnostic|diagnostique)\s+(?:de|d')\b", re.I),
    re.compile(
        r"\b(?:vous avez|il a|elle a|c'est|il s'agit d')\s+(?:un|une)\s+"
        r"(?:diabète|neuropathie|néphropathie|rétinopathie)\b",
        re.I,
    ),
]

_TOKEN_RE = re.compile(r"\{\{([QD]):(\d{4}-\d{2}-\d{2})\}\}")
_ANY_TOKEN_RE = re.compile(r"\{\{[^{}]+\}\}")


def _unsafe(text: str) -> bool:
    return bool(safety.unsafe_spans(text) or any(rx.search(text) for rx in _UNSAFE_FR))


def _clean(text: str) -> str:
    text = (text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return re.sub(r"[ \t]+", " ", text).strip()[:MAX_LEN]


def _payload_rows(entries: Iterable[Any], limit: int = 8) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for entry in sorted(entries, key=lambda e: e.date)[-limit:]:
        events = []
        for ev in entry.events or []:
            events.append({
                "time": ev.get("time"),
                "type": ev.get("type"),
                "detail": ev.get("detail"),
                "severity": ev.get("severity"),
                "value_g_l": ev.get("value_g_l"),
                "site": ev.get("site"),
                "regions": [str(r) for r in (ev.get("regions") or [])],
            })
        meals = []
        for meal in entry.meals or []:
            meals.append({
                "time": meal.get("time"),
                "type": meal.get("type"),
                "description": meal.get("description"),
            })
        meds = []
        for med in entry.meds_taken or []:
            meds.append({"time": med.get("time"), "declared": med.get("declared")})
        rows.append({
            "date": entry.date.isoformat(),
            "symptoms": dict(entry.symptoms),
            "sleep_hours": entry.sleep_hours,
            "exertion": entry.exertion,
            "glycemie_g_l": entry.glycemie_g_l,
            "events": events,
            "meals": meals,
            "meds_taken": meds,
        })
    return rows


def build_payload(card: dict, entries: Iterable[Any], limit: int = 8) -> dict[str, Any]:
    """The exact de-identified object sent with the summary request.

    ``deid.scrub`` removes the card's patient name and refuses media/raw text; the
    row builder already keeps only structured fields.
    """
    payload = {"card": card, "entries": _payload_rows(entries, limit)}
    sent = deid.scrub(payload)["sent"]
    # Belt and braces: these keys must never survive even if a caller passes richer rows.
    if isinstance(sent.get("card"), dict):
        sent["card"].pop("patient", None)
        sent["card"].pop("display_name", None)
    for row in sent.get("entries", []):
        row.pop("attachments", None)
        row.pop("raw_text", None)
        row.pop("attachment_id", None)
        row.pop("patient", None)
        row.pop("display_name", None)
    return sent


# Alias kept explicit for callers that prefer the boundary's vocabulary.
deid_payload = build_payload


def _allowed_dates(card: dict, payload: dict) -> set[str]:
    dates = {str(row.get("date")) for row in payload.get("entries", []) if row.get("date")}
    period = card.get("period") or {}
    for key in ("start", "end"):
        if period.get(key):
            dates.add(str(period[key]))
    return dates


def _validate(text: str, card: dict, entries: list[Any], payload: dict) -> bool:
    if not text or len(text) > MAX_LEN or _unsafe(text):
        return False

    # Dates are only allowed through the two token forms.  A literal ISO date is a
    # contract break even when it happens to be true.
    tokens = list(_TOKEN_RE.finditer(text))
    without_tokens = _TOKEN_RE.sub(" ", text)
    if grounding.DATE_RE.search(without_tokens):
        return False
    if len(_ANY_TOKEN_RE.findall(text)) != len(tokens):
        return False
    if text.count("{{") != len(tokens) or text.count("}}") != len(tokens):
        return False

    allowed = _allowed_dates(card, payload)
    by_date = {e.date.isoformat(): e for e in entries}
    for match in tokens:
        kind, date = match.group(1), match.group(2)
        if date not in allowed:
            return False
        if kind == "Q":
            entry = by_date.get(date)
            if entry is None or not (entry.raw_text or entry.notes):
                return False

    # French decimal commas would otherwise be read as two unrelated integers.
    normalized = re.sub(r"(?<=\d),(?=\d)", ".", text)
    checked = grounding.check(normalized, [payload])
    return bool(checked.get("grounded"))


def _summary_index(blocks: list[dict]) -> int | None:
    for index, block in enumerate(blocks):
        if block.get("type") == "summary" and block.get("text"):
            return index
    return None


def _is_refusal(reply: dict) -> bool:
    safety_info = reply.get("safety") or {}
    if safety_info.get("refusal"):
        return True
    return any(block.get("type") == "refusal" for block in reply.get("blocks") or [])


def _messages(question: str, summary: str, payload: dict) -> list[dict[str, str]]:
    # The question is clinician-authored, but scrub it too: no name should cross by accident.
    question = deid._scrub_text(question or "", [])
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "Question du clinicien (contexte seulement) :\n"
                f"{question}\n\n"
                "Bloc résumé déterministe à réécrire :\n"
                f"{summary}\n\n"
                "Données dé-identifiées (carte + 8 lignes) :\n"
                f"{json.dumps(payload, ensure_ascii=False, default=str)}"
            ),
        },
    ]


def enhance_reply(
    question: str,
    reply: dict,
    entries: list[Any],
    card: dict,
    llm: Any,
    profile: dict | None = None,
) -> dict:
    """Rewrite the first summary block, or return ``reply`` unchanged.

    ``profile`` is accepted for API symmetry/backwards compatibility; it is deliberately
    not sent.  The card already carries the only profile fields the summary may use.
    """
    if getattr(llm, "name", "mock") == "mock" or _is_refusal(reply):
        return reply

    blocks = reply.get("blocks") or []
    index = _summary_index(blocks)
    if index is None:
        return reply

    payload = build_payload(card, entries)
    try:
        response = llm.complete(_messages(question, str(blocks[index].get("text") or ""), payload))
        text = _clean(str(getattr(response, "content", "") or ""))
        if not _validate(text, card, entries, payload):
            return reply
        out = copy.deepcopy(reply)
        out["blocks"][index]["text"] = text
        out["mode"] = MODE
        return out
    except Exception:
        # Network, auth, timeout, malformed response, provider quirk: the deterministic
        # reply is already complete and correct, so there is nothing to repair.
        return reply
