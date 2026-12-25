"""Synthetic persona for the demo: Ali, 47, insulin-treated type 2 diabetes, Gabès.

Deterministic (seed=42). One planted pattern -- short sleep (< 6 h) tends to precede a
fatigue flare the next day -- plus null controls. Everything is synthetic; the UI says so.

Run:  python -m spa.seed_ali
"""
from __future__ import annotations

import datetime as dt
import math
import random
import struct
import zlib
from pathlib import Path
from typing import Any

from .memory import MemoryStore
from .models import Entry
from . import treatments

ROOT = Path(__file__).resolve().parent.parent
MEDIA = ROOT / "media"
START = dt.date(2026, 9, 3)
END = dt.date(2026, 12, 1)

INSULIN_SITES = ["abdomen_l", "abdomen_r", "thigh_l", "thigh_r", "upper_arm_l", "upper_arm_r"]

MEALS = {
    "petit_dejeuner": ["pain, huile d'olive, café", "pain, fromage, thé", "msemen, café"],
    "dejeuner": ["couscous, salade", "riz, poulet, salade", "pâtes, légumes"],
    "diner": ["chorba, pain", "omelette, salade", "soupe, pain"],
    "collation": ["dattes", "fruit", "yaourt"],
}


# ----------------------------------------------------------------------------- media
def _png(path: Path, w: int, h: int, rgb: tuple[int, int, int]) -> None:
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
                     + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _wav(path: Path, seconds: float = 1.2, freq: float = 440.0, rate: int = 16000) -> None:
    n = int(seconds * rate)
    frames = b"".join(
        struct.pack("<h", int(8000 * math.sin(2 * math.pi * freq * i / rate)))
        for i in range(n)
    )
    header = (b"RIFF" + struct.pack("<I", 36 + len(frames)) + b"WAVEfmt "
              + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
              + b"data" + struct.pack("<I", len(frames)))
    path.write_bytes(header + frames)


def ensure_media() -> None:
    (MEDIA / "audio").mkdir(parents=True, exist_ok=True)
    (MEDIA / "photos").mkdir(parents=True, exist_ok=True)
    if not (MEDIA / "audio" / "a_7f3a.wav").exists():
        _wav(MEDIA / "audio" / "a_7f3a.wav", 1.2, 392.0)
    if not (MEDIA / "audio" / "a_9c02.wav").exists():
        _wav(MEDIA / "audio" / "a_9c02.wav", 1.4, 330.0)
    if not (MEDIA / "photos" / "i_c21b.png").exists():
        _png(MEDIA / "photos" / "i_c21b.png", 480, 360, (214, 226, 224))
    if not (MEDIA / "photos" / "i_d40e.png").exists():
        _png(MEDIA / "photos" / "i_d40e.png", 480, 360, (233, 214, 198))


# ----------------------------------------------------------------------------- generator
def generate(seed: int = 42) -> list[Entry]:
    rng = random.Random(seed)
    entries: list[Entry] = []
    day = START
    prev_short = False
    n = 0

    while day <= END:
        n += 1
        if rng.random() < 0.10 and day not in (dt.date(2026, 11, 14), dt.date(2026, 11, 21),
                                               dt.date(2026, 10, 3)):
            day += dt.timedelta(days=1)
            continue

        sleep = round(rng.uniform(4.5, 8.5), 1)
        short = sleep < 6.0
        flare = (prev_short and rng.random() < 0.55) or (not prev_short and rng.random() < 0.10)

        symptoms: dict[str, int] = {}
        symptoms["fatigue"] = rng.randint(7, 9) if flare else rng.randint(2, 6)
        if flare and rng.random() < 0.6:
            symptoms["headache"] = rng.randint(4, 8)
        if rng.random() < 0.25:
            symptoms["dizziness"] = rng.randint(3, 6)
        if rng.random() < 0.30:
            symptoms["brain_fog"] = rng.randint(3, 7)
        if rng.random() < 0.35:
            symptoms["thirst"] = rng.randint(3, 7)
        if rng.random() < 0.15:
            symptoms["tingling_feet"] = rng.randint(2, 5)

        glucose = round(rng.uniform(0.85, 1.75), 2)
        if day == dt.date(2026, 11, 21):
            glucose = 0.68

        meals = [
            {"time": "07:30", "type": "petit_dejeuner",
             "description": rng.choice(MEALS["petit_dejeuner"]), "attachment_id": None},
            {"time": "12:30", "type": "dejeuner",
             "description": rng.choice(MEALS["dejeuner"]), "attachment_id": None},
            {"time": "19:30", "type": "diner",
             "description": rng.choice(MEALS["diner"]), "attachment_id": None},
        ]
        meds_taken = [
            {"treatment_id": "t1", "time": "08:00", "declared": True},
            {"treatment_id": "t2", "time": "20:30", "declared": rng.random() > 0.06},
            {"treatment_id": "t3", "time": "08:00", "declared": rng.random() > 0.12},
        ]
        site = INSULIN_SITES[n % len(INSULIN_SITES)]

        events = [
            {"time": "08:00", "type": "mesure", "detail": "poids", "severity": None, "attachment_id": None},
            {"time": "08:10", "type": "insuline", "detail": f"{site} · insuline glargine",
             "severity": None, "attachment_id": None},
            {"time": "08:15", "type": "glycemie", "detail": "glycémie", "severity": None,
             "value_g_l": glucose, "attachment_id": None},
            {"time": "08:30", "type": "repas", "detail": "petit-déjeuner", "severity": None,
             "attachment_id": None},
        ]
        if rng.random() < 0.4:
            events.append({"time": "08:40", "type": "activite", "detail": "marche 25 min",
                           "severity": None, "attachment_id": None})
        for sym, sev in symptoms.items():
            if sev >= 6:
                events.append({"time": "09:20", "type": "symptome",
                               "detail": sym.replace("_", " "), "severity": sev, "attachment_id": None})

        raw_text = None
        if flare:
            raw_text = rng.choice([
                "اليوم كنت متعب برشا، نمت شوية و بعدها حسيت بروحي مڨطوع",
                "fatigue forte aujourd'hui, j'ai dormi 5 heures seulement",
                "راسي يوجعني و جسمي كامل يوجعني، ما نجحتش نخدم",
            ])

        entries.append(Entry(
            date=day,
            symptoms=symptoms,
            sleep_hours=sleep,
            exertion=rng.randint(3, 9),
            foods=[],
            meds=["metformine", "insuline glargine"] if rng.random() > 0.1 else ["metformine"],
            notes="",
            raw_text=raw_text,
            body_regions=["head"] if "headache" in symptoms else [],
            insulin_site=site,
            glycemie_g_l=glucose,
            steps=rng.randint(1200, 8200),
            weight_kg=round(82.0 + rng.uniform(-0.8, 0.8), 1),
            meds_taken=meds_taken,
            meals=meals,
            events=sorted(events, key=lambda e: e["time"]),
        ))
        prev_short = short
        day += dt.timedelta(days=1)

    _apply_demo_days(entries)
    return entries


def _apply_demo_days(entries: list[Entry]) -> None:
    """Three rich days the demo leans on. Written explicitly, not randomly."""
    by_date = {e.date: e for e in entries}

    d14 = by_date.get(dt.date(2026, 11, 14))
    if d14:
        d14.symptoms = {"dizziness": 5, "fatigue": 7}
        d14.body_regions = ["head"]
        d14.raw_text = "رأسي يوجعني، نمت 3 ساعات، أخذت أنسولين و سرت نجري، و بعدها حسيت بدوخة. جيت نقعد."
        d14.occurred_at = "2026-11-14T09:20:00+01:00"
        d14.recorded_at = "2026-11-14T13:05:00+01:00"
        d14.recall_delay_hours = 3.75
        d14.glycemie_g_l = 1.20
        d14.sleep_hours = 3.0
        d14.exertion = 7
        d14.events = [
            {"time": "08:10", "type": "insuline", "detail": "abdomen_l · insuline glargine",
             "severity": None, "attachment_id": None},
            {"time": "08:15", "type": "glycemie", "detail": "glycémie", "severity": None,
             "value_g_l": 1.20, "attachment_id": None},
            {"time": "08:30", "type": "repas", "detail": "petit-déjeuner : pain, huile d'olive, café",
             "severity": None, "attachment_id": None},
            {"time": "08:40", "type": "activite", "detail": "course 25 min",
             "severity": None, "attachment_id": None},
            {"time": "09:20", "type": "symptome", "detail": "vertiges", "severity": 5,
             "attachment_id": "a_7f3a", "regions": ["head", "neck"]},
        ]
        d14.attachments = [{
            "id": "a_7f3a", "kind": "audio", "category": "douleur",
            "label_fr": "Vertiges après la course", "local_ref": "media/audio/a_7f3a.wav",
            "mime": "audio/wav", "duration_s": 1.2, "created_at": "2026-11-14T09:22:00+01:00",
        }]

    d21 = by_date.get(dt.date(2026, 11, 21))
    if d21:
        d21.symptoms = {"dizziness": 6, "fatigue": 8}
        d21.glycemie_g_l = 0.68
        d21.raw_text = "حسيت بروحي نرجف و نعرق، قست السكر لقيته 0,68. كليت شوية حلوى و تحسنت."
        d21.events = [
            {"time": "07:50", "type": "glycemie", "detail": "glycémie", "severity": None,
             "value_g_l": 0.68, "attachment_id": "i_c21b"},
            {"time": "08:05", "type": "symptome", "detail": "sueurs, tremblements", "severity": 6,
             "attachment_id": None},
            {"time": "08:20", "type": "repas", "detail": "collation : dattes", "severity": None,
             "attachment_id": None},
        ]
        d21.attachments = [{
            "id": "i_c21b", "kind": "photo", "category": "prise_de_sang",
            "label_fr": "Lecteur de glycémie", "local_ref": "media/photos/i_c21b.png",
            "mime": "image/png", "duration_s": None, "created_at": "2026-11-21T07:52:00+01:00",
        }]

    d03 = by_date.get(dt.date(2026, 10, 3))
    if d03:
        d03.symptoms = {"fatigue": 9, "brain_fog": 7}
        d03.sleep_hours = 3.5
        d03.raw_text = "ما قدرتش نخرج من الفراش، راسي ثقيل و ما نجمش نركز."
        d03.attachments = [
            {"id": "a_9c02", "kind": "audio", "category": "autre",
             "label_fr": "Journée difficile", "local_ref": "media/audio/a_9c02.wav",
             "mime": "audio/wav", "duration_s": 1.4, "created_at": "2026-10-03T18:00:00+01:00"},
            {"id": "i_d40e", "kind": "photo", "category": "photo_de_plaie",
             "label_fr": "Site d'injection", "local_ref": "media/photos/i_d40e.png",
             "mime": "image/png", "duration_s": None, "created_at": "2026-10-03T18:02:00+01:00"},
        ]


def seed(store: MemoryStore, user_id: str = "demo", seed_value: int = 42, db: object = None) -> int:
    ensure_media()
    treatments.save({**treatments.DEFAULT_PROFILE, "patient_id": user_id}, user_id=user_id, db=db)
    store.clear_user(user_id)
    n = store.add_entries(user_id, generate(seed_value))
    store.set_flag(user_id, "2026-10-03", "impossible de sortir du lit")
    store.set_flag(user_id, "2026-11-21", "glycémie basse le matin")
    return n


def seed_multi_user_demo(store: MemoryStore, db: Any) -> dict[str, Any]:
    """Create 2 demo patients and 2 demo doctors with distinct consent links."""
    from . import auth

    demo_pw = "DemoPass123!"
    accounts = [
        ("ali@demo.wa3y", "patient", "Ali D.", "demo_ali"),
        ("salma@demo.wa3y", "patient", "Salma K.", "demo_salma"),
        ("dr.amine@demo.wa3y", "doctor", "Dr. Amine B.", "doc_amine"),
        ("dr.leila@demo.wa3y", "doctor", "Dr. Leila M.", "doc_leila"),
    ]
    created: list[str] = []
    for email, role, name, uid in accounts:
        with db._lock:
            exists = db._conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if not exists:
            auth.register_user(db, email, demo_pw, role, name, user_id=uid)
            created.append(email)

    if not store.get_entries("demo_ali"):
        seed(store, "demo_ali", seed_value=42, db=db)

    if not store.get_entries("demo_salma"):
        salma_profile = {
            "patient_id": "demo_salma",
            "display_name": "Salma K.",
            "age": 34,
            "diabetes_type": "type1",
            "weight_kg": 61.5,
            "height_cm": 165,
            "region": "Tunis",
            "language": "ar-TN",
            "flare_definition": "fatigue >= 6",
            "allergies_text": "Pénicilline",
            "treatments": [
                {
                    "id": "s1",
                    "name": "Insuline rapide",
                    "dose_text": "6 UI avant repas",
                    "frequency_text": "3 fois par jour",
                    "route": "injection",
                    "since": "2022-05",
                    "prescribed_by": "endocrinologue",
                    "active": True,
                }
            ],
        }
        treatments.save(salma_profile, user_id="demo_salma", db=db)
        salma_entries = [
            Entry(
                date=dt.date(2026, 11, 20) + dt.timedelta(days=i),
                symptoms={"fatigue": 4 + (i % 4), "headache": 6 if i % 5 == 0 else 2},
                sleep_hours=5.0 if i % 4 == 0 else 7.2,
                exertion=5,
                glycemie_g_l=round(1.05 + (i % 5) * 0.12, 2),
                meds=["insuline rapide"],
                meds_taken=[{"treatment_id": "s1", "time": "08:00", "declared": True}],
                raw_text="اليوم تعبت شوية الصباح" if i % 4 == 0 else "نهار عادي",
            )
            for i in range(18)
        ]
        store.add_entries("demo_salma", salma_entries)

    # Dr. Amine sees both Ali and Salma; Dr. Leila sees only Salma.
    auth.link_doctor_patient(db, "doc_amine", "demo_ali", "DEMO-ALI")
    auth.link_doctor_patient(db, "doc_amine", "demo_salma", "DEMO-SALMA")
    auth.link_doctor_patient(db, "doc_leila", "demo_salma", "DEMO-SALMA")

    return {
        "created": created,
        "accounts": [
            {"email": e, "role": r, "display_name": n} for e, r, n, _ in accounts
        ],
    }


if __name__ == "__main__":
    db = Path(__file__).resolve().parent.parent / "data" / "spa.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    s = MemoryStore(str(db))
    print("seeded", seed(s, "demo"), "days ->", db)
