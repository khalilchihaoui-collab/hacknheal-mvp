"""Translation with deterministic guards.

Machine translation is useful for a patient quote, dangerous for a dose.  This module
therefore protects numbers, units, dates, times and drug names *before* any provider is
called, then verifies that every protected token survived unchanged.  If a token is
missing, duplicated or altered, the original is returned with a low-confidence flag
instead of a silent guess.

The default provider is a small local glossary.  It is deliberately conservative: it
translates known words and marks the result as low confidence.  When an OpenAI-compatible
model is configured, the caller may pass it as ``provider``; the same guards apply.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Callable, Optional

GLOSSARY_VERSION = "wa3y-glossary-2026-12-1"

# Words we translate in the offline demo.  This is a glossary, not a medical translator.
WORDS: dict[str, dict[str, str]] = {
    "ar": {
        "أنا": "je", "راسي": "ma tête", "يوجعني": "me fait mal", "وجيعة": "douleur",
        "نمت": "j'ai dormi", "سوايع": "heures", "ساعات": "heures", "شوية": "un peu",
        "أخذت": "j'ai pris", "خذيت": "j'ai pris", "أنسولين": "insuline", "إنسولين": "insuline",
        "و": "et", "بعدها": "ensuite", "بعد": "après", "حسيت": "j'ai senti", "بروحي": "que j'étais",
        "بدوخة": "étourdi", "دوخة": "vertiges", "جيت": "je suis venu", "نقعد": "m'asseoir",
        "اليوم": "aujourd'hui", "كنت": "j'étais", "م": "pas", "تعبان": "fatigué",
        "تعب": "fatigue", "ما": "ne pas", "نجحتش": "je n'ai pas pu", "نخدم": "travailler",
        "راسي": "ma tête", "ثقيل": "lourd", "ما نجمش": "je ne peux pas", "نركز": "me concentrer",
        "حسيت بروحي نرجف": "j'ai senti des tremblements", "نعرق": "transpirer",
        "قست": "j'ai mesuré", "السكر": "la glycémie", "لقيته": "je l'ai trouvé",
        "كليت": "j'ai mangé", "حلوى": "des sucreries", "تحسنت": "je me suis senti mieux",
        "نخرج": "sortir", "من": "de", "الفراش": "du lit", "قدرتش": "je n'ai pas pu",
        "الجرد": "le journal", "ملاحظة": "note", "طبيب": "médecin", "الدوا": "le traitement",
        "سكر": "sucre", "الدم": "sang", "ماكلة": "repas", "تصويرة": "photo",
        "وجيعة راس": "mal de tête", "غثيان": "nausée", "عطش": "soif",
        "شوفة مغبشة": "vision floue", "تنميل": "picotements", "ساقين": "jambes",
        "فطور": "petit-déjeuner", "غدا": "déjeuner", "عشا": "dîner", "سناك": "collation",
    },
    "fr": {
        "je": "ana", "j'ai": "andi", "douleur": "وجيعة", "tête": "راس", "fatigue": "تعب",
        "insuline": "إنسولين", "glycémie": "سكّر الدم", "repas": "ماكلة", "médecin": "طبيب",
        "traitement": "دوا", "nuit": "ليل", "heures": "سوايع", "sucre": "سكّر",
        "vertiges": "دوخة", "nausée": "غثيان", "soif": "عطش", "vision": "شوفة",
        "jambes": "ساقين", "photo": "تصويرة", "journal": "جرد", "note": "ملاحظة",
        "aujourd'hui": "اليوم", "et": "و", "puis": "بعدها", "après": "بعد",
        "je me suis senti": "حسيت بروحي", "mieux": "أحسن", "pas": "ما",
    },
    "en": {
        "i": "je", "my": "mon", "head": "tête", "hurts": "fait mal", "pain": "douleur",
        "tired": "fatigué", "fatigue": "fatigue", "insulin": "insuline", "sugar": "sucre",
        "blood": "sang", "meal": "repas", "doctor": "médecin", "treatment": "traitement",
        "slept": "dormi", "hours": "heures", "dizzy": "étourdi", "nausea": "nausée",
        "thirst": "soif", "blurred": "floue", "vision": "vision", "feet": "pieds",
        "today": "aujourd'hui", "and": "et", "then": "ensuite", "felt": "senti",
        "better": "mieux", "not": "pas", "could": "pouvais", "work": "travailler",
    },
}

# Exact demo sentences: better output for the synthetic persona without pretending to
# be a general translator.  They are still labelled as machine/local translation.
SENTENCES: dict[tuple[str, str, str], str] = {
    ("ar-TN", "fr", "رأسي يوجعني، نمت 3 ساعات، أخذت أنسولين و سرت نجري، و بعدها حسيت بدوخة. جيت نقعد."):
        "Ma tête me fait mal. J'ai dormi 3 heures, j'ai pris de l'insuline et suis allé courir, puis j'ai eu des vertiges. Je me suis assis.",
    ("ar-TN", "fr", "حسيت بروحي نرجف و نعرق، قست السكر لقيته 0,68. كليت شوية حلوى و تحسنت."):
        "J'ai senti des tremblements et j'ai transpiré. J'ai mesuré la glycémie : 0,68. J'ai mangé quelques sucreries et je me suis senti mieux.",
    ("ar-TN", "fr", "ما قدرتش نخرج من الفراش، راسي ثقيل و ما نجمش نركز."):
        "Je n'ai pas pu sortir du lit. Ma tête était lourde et je n'arrivais pas à me concentrer.",
    ("ar-TN", "en", "رأسي يوجعني، نمت 3 ساعات، أخذت أنسولين و سرت نجري، و بعدها حسيت بدوخة. جيت نقعد."):
        "My head hurts. I slept 3 hours, took insulin and went running, then felt dizzy. I sat down.",
    ("ar-TN", "en", "حسيت بروحي نرجف و نعرق، قست السكر لقيته 0,68. كليت شوية حلوى و تحسنت."):
        "I felt shaky and sweaty. I measured my glucose: 0.68. I ate some sweets and felt better.",
    ("ar-TN", "en", "ما قدرتش نخرج من الفراش، راسي ثقيل و ما نجمش نركز."):
        "I could not get out of bed. My head felt heavy and I could not concentrate.",
}

PROTECTED_RE = re.compile(
    r"(?<![\w])("
    r"⟦NAME\d+⟧"
    r"|\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:[+-]\d{2}:?\d{2}|Z)?)?"
    r"|\d{1,2}[/.]\d{1,2}[/.]\d{2,4}"
    r"|\d{1,2}:\d{2}"
    r"|\d+(?:[.,]\d+)?\s*(?:mg|g|UI|U|mL|ml|L|l|kg|cm|mmol/L|g/L|%|heures?|hours?|سوايع|ساعات)"
    r"|\d+(?:[.,]\d+)?"
    r")(?![\w])",
    re.I,
)
PLACEHOLDER = "⟦{}⟧"


def _protect(text: str, drug_names: list[str]) -> tuple[str, list[str]]:
    spans: list[str] = []

    def keep(value: str) -> str:
        idx = len(spans)
        spans.append(value)
        return PLACEHOLDER.format(idx)

    names = sorted({n for n in drug_names if n and len(n) >= 3}, key=len, reverse=True)
    protected = text
    for name in names:
        protected = re.sub(re.escape(name), lambda m: keep(m.group(0)), protected, flags=re.I)
    protected = PROTECTED_RE.sub(lambda m: keep(m.group(0)), protected)
    return protected, spans


def _restore(text: str, spans: list[str]) -> tuple[str, list[int]]:
    found: list[int] = []

    def put(m: re.Match[str]) -> str:
        idx = int(m.group(1))
        if 0 <= idx < len(spans):
            found.append(idx)
            return spans[idx]
        return m.group(0)

    restored = re.sub(r"⟦(\d+)⟧", put, text)
    return restored, found


def _local_translate(text: str, source: str, target: str, drug_names: list[str]) -> tuple[str, float]:
    exact = SENTENCES.get((source, target, text.strip()))
    if exact:
        return exact, 0.72
    src_key = "ar" if source.startswith("ar") else source.split("-")[0]
    tgt_key = "fr" if target.startswith("fr") else ("en" if target.startswith("en") else "ar")
    table = WORDS.get(src_key, {})
    if not table:
        return text, 0.2
    known = unknown = 0
    out: list[str] = []
    # Placeholders must survive tokenisation intact, otherwise the verification step
    # would see a "lost" number and fall back to the original.
    for word in re.findall(r"⟦\d+⟧|[\w\u0600-\u06FF]+|[^\w\s]", text, re.UNICODE):
        if re.fullmatch(r"⟦\d+⟧", word):
            out.append(word)
            continue
        key = word.lower()
        if key in table:
            out.append(table[key])
            known += 1
        elif re.fullmatch(r"[\w\u0600-\u06FF]+", word, re.UNICODE):
            out.append(word)
            unknown += 1
        else:
            out.append(word)
    if known == 0:
        return text, 0.25
    ratio = known / max(1, known + unknown)
    return " ".join(out).replace(" ,", ",").replace(" .", "."), round(0.35 + 0.45 * ratio, 2)


def translate(
    text: str,
    source: str,
    target: str,
    drug_names: Optional[list[str]] = None,
    provider: Optional[Callable[[str, str, str], str]] = None,
) -> dict[str, Any]:
    """Translate one piece of text and prove what was preserved.

    ``provider`` receives (protected_text, source, target) and returns translated text.
    It must not be given the original unprotected string.
    """
    original = str(text or "")
    if not original.strip():
        return {"original": original, "translated": original, "machine": False,
                "confidence": 1.0, "low_confidence": False, "provider": "none",
                "protected": [], "changed_protected": []}
    if source == target:
        return {"original": original, "translated": original, "machine": False,
                "confidence": 1.0, "low_confidence": False, "provider": "none",
                "protected": [], "changed_protected": []}

    # Curated demo sentences are checked against the source numbers before use.  They
    # are still labelled machine/local translation, but they read naturally in a demo.
    exact = SENTENCES.get((source, target, original.strip()))
    if exact:
        numbers = re.findall(r"\d+(?:[.,]\d+)?", original)
        if all(n in exact for n in numbers):
            return {"original": original, "translated": exact, "machine": True,
                    "confidence": 0.72, "low_confidence": False,
                    "provider": "local-glossary", "protected": numbers,
                    "changed_protected": [], "glossary_version": GLOSSARY_VERSION}

    protected, spans = _protect(original, drug_names or [])
    confidence = 0.9
    provider_name = "local-glossary"
    if provider is not None:
        try:
            translated_raw = provider(protected, source, target)
            provider_name = "llm"
        except Exception:
            translated_raw = protected
            confidence = 0.3
    else:
        translated_raw, confidence = _local_translate(protected, source, target, drug_names or [])

    restored, found = _restore(translated_raw, spans)
    missing = [i for i in range(len(spans)) if i not in found]
    duplicated = len(found) != len(set(found))
    changed = missing or duplicated
    low = changed or confidence < 0.6
    if changed:
        # Never return a translation that lost or duplicated a dose, date or number.
        restored = original
    return {
        "original": original,
        "translated": restored,
        "machine": restored.strip() != original.strip(),
        "confidence": round(0.0 if changed else confidence, 2),
        "low_confidence": bool(low),
        "provider": provider_name,
        "protected": spans,
        "changed_protected": missing,
        "glossary_version": GLOSSARY_VERSION,
    }


def cache_key(text: str, source: str, target: str) -> str:
    raw = f"{GLOSSARY_VERSION}|{source}|{target}|{text}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def llm_provider(llm: Any) -> Callable[[str, str, str], str]:
    """Adapt the project's OpenAI-compatible client to the translation signature."""
    def call(protected_text: str, source: str, target: str) -> str:
        prompt = (
            "Translate the following health-journal text from "
            f"{source} to {target}. Keep placeholders like ⟦0⟧ exactly as they are. "
            "Do not add advice, diagnoses or explanations. Return only the translation.\n\n"
            + protected_text
        )
        res = llm.complete([{"role": "user", "content": prompt}])
        content = (res.content or "").strip()
        if content.startswith("```"):
            content = content.strip("`").strip()
            if content.lower().startswith("json"):
                content = content[4:].strip()
        return content
    return call


def parse_json_translation(raw: str) -> str:
    try:
        data = json.loads(raw)
        return str(data.get("translation") or data.get("text") or raw)
    except (ValueError, TypeError):
        return raw
