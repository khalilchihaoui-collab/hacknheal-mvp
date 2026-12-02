# Architecture — HackNHeal 2026 · Track 02 · Area A

**The law:** the diary declares, it does not measure. The system does not discard the patient's
words — it orders them, and keeps the exact words one tap away.

**The second law:** the clinician never reads free-form AI prose. A reply is a set of
*structured blocks* filed into the clinical structure. Messenger is only the container.

---

## 1 · Two zones, one boundary

```
┌─ ZONE A · THE DEVICE ────────────────────────────────────────────────┐
│  web/patient    Derja, RTL, mic, 6 icons, timeline                   │
│  web/clinician  French, Messenger thread, structured blocks          │
│  spa/           FastAPI · SQLite · media/ · profile.json             │
│                                                                      │
│  card + statistics are computed HERE, by code, with no model         │
│                        │ deid.py: names, phones, files → removed     │
│                        │ media → opaque tokens {{A:7f3a}}            │
│                        ▼                                             │
└──────────────────────────────────────────────────────────────────────┘
             │  TEXT AND STRUCTURED NUMBERS ONLY
             ▼
┌─ ZONE B · THE MODEL (free tier, optional) ───────────────────────────┐
│  sees : the card · ≤8 event rows · scrubbed text · declared treatments│
│  never: audio · images · filenames · names · the 80 raw rows          │
│  cannot type a number   → emits {{T1.period.coverage_pct}}            │
│  cannot hold a quotation→ emits {{Q:2026-11-14}}                      │
└──────────────────────────────────────────────────────────────────────┘
```

**Fallback chain.** Card → deterministic intent router → (optional) LLM with tools → grounding
slots → safety screens. Wi-Fi off, the first two still work; that is the demo.

---

## 2 · File tree

```
hacknheal-mvp/
├─ spa/                          backend                                    [B]
│  ├─ api.py                     every endpoint (the only shared file)
│  ├─ models.py                  Entry — one day, JSON blob, optional fields
│  ├─ memory.py                  SQLite: entries · facts · flags · runs      UNTOUCHED
│  ├─ analysis.py                Fisher / bootstrap / abstention             UNTOUCHED
│  ├─ report.py                  deterministic printable sheet               EXTENDED
│  ├─ safety.py                  red flags, no-diagnosis, no-dose            UNTOUCHED
│  ├─ grounding.py               {{T…}} number slots                         EXTENDED ({{Q:}})
│  ├─ agent.py · llm.py          tool loop + OpenAI-compatible client
│  ├─ extraction.py · synth.py   text → Entry · other personas
│  ├─ doctor.py        NEW       card builder + block router + thread store
│  ├─ deid.py          NEW       scrubber + "what stayed local" list
│  ├─ treatments.py    NEW       data/profile.json, free-text doses, never parsed
│  └─ seed_ali.py      NEW       80 logged days, planted pattern, 3 rich days
├─ web/
│  ├─ patient/                   Derja, dir=rtl, mobile-first                [C]
│  │  ├─ index.html · patient.css · patient.js
│  ├─ clinician/                 French, Messenger thread, blocks            [C]
│  │  ├─ index.html · clinician.css · clinician.js
│  ├─ landing.html               the front door: patient / clinician          [C]
│  ├─ icons/ · audio/labels/     (next: Lucide ISC + pre-recorded Derja labels)
│  └─ index.html · app.js · …    the base repo's original UI (kept, unused)
├─ data/
│  ├─ profile.json               declared treatments (gitignored)
│  ├─ doctor_thread.json         persisted questions + filed answers (gitignored)
│  ├─ spa.db                     SQLite (gitignored)
│  └─ seed/                      committed fixtures
├─ media/audio · media/photos    gitignored; served only by /api/media/{id}
├─ design/brand/                 name.txt · logo.svg  ← swap these two files
├─ docs/                         architecture.md · demo_script.md · annexes/
├─ scripts/                      run.ps1 · seed.ps1
├─ CONTRACT.md · AGENTS.md · README.md
```

**Ownership.** `spa/**` = B. `web/**` = C. `spa/api.py` is B's; C never edits it, C posts the
change in the group chat. `docs/**`, Annexes, demo = D. A drives integration and backups.

---

## 3 · Data model — the frozen part

```
entries(user_id, date, data JSON, created_at, PRIMARY KEY(user_id, date))
```

One entry per day. New fields ride **inside the JSON blob**. No migration, no new table, and
the primary key never changes — `analysis.py`, `report.py`, the chart, the flags and the
progress ruler all key on `date`.

`Entry` gains, all optional with defaults:

| field | meaning |
|---|---|
| `occurred_at` / `recorded_at` / `recall_delay_hours` | the distance between living a symptom and logging it |
| `body_regions` | 18 ids, symmetric left/right |
| `insulin_site` | 6 zones — context only, no recommendation |
| `glycemie_g_l` | g/L; displayed as `1,20 g/L (6,7 mmol/L)` |
| `meds_taken` | `{treatment_id, time, declared}` — *declared*, never "adherence" |
| `meals` | time, type, free description — context only |
| `events` | the context chain, sorted by time |
| `attachments` | audio/photo kept on device, never sent to a model |

Fixed vocabularies: `symptome · glycemie · insuline · repas · activite · mesure · autre`.
Units: g/L first (Tunisian habit), mmol/L in parentheses, `mmol/L = g/L × 5.55`.

---

## 4 · The eight flows

```
F1 LOG      mic/typed → POST /api/entries → extraction → safety → SQLite (one row/day)
F2 EVENT    sheet → POST /api/events → append to entry.events, sorted → return entry
F3 MEDIA    GET /api/media/{id} → FileResponse from media/ → <audio>/<img> (never a model)
F4 CARD     GET /api/doctor/card → report/analysis → JSON → rendered BEFORE any model call
F5 ASK      question → routeur déterministe → blocs → {{Q}}/{{T}} résolus → garde-fous
            (le panneau de dé-identification montre ce qui partirait si un modèle était branché)
F6 THREAD   POST /api/doctor/ask → append to data/doctor_thread.json → persisted
F7 DEID     GET /api/deid/preview → {sent, retained} → the proof panel
F8 REPORT   GET /report → printable A4 French sheet, deterministic
```

---

## 5 · The answer format (frozen contract)

A reply is JSON blocks, never prose:

```json
{"message_id":"m_014","role":"ai","blocks":[
  {"type":"summary","title":"Jour le plus documenté","text":"14/11/2026 · vertiges 5/10"},
  {"type":"chain","date":"2026-11-14","items":[{"time":"08:10","kind":"Insuline","text":"abdomen_l · glargine"}]},
  {"type":"quote","date":"2026-11-14","text":"« … » [2026-11-14]","audio":"a_7f3a"},
  {"type":"media","date":"2026-11-14","audio":["a_7f3a"],"images":[]},
  {"type":"stats","items":[{"slot":"T1","label":"sommeil court · 1 jour après","value":"+57 pts [IC …]"}]},
  {"type":"limits","text":"observationnel · non causal","sources":["T1","T2"]},
  {"type":"refusal","reason":"diagnostic","text":"…","observed":["fatigue rapporté 61 j"]}
]}
```

Allowed: `summary · chain · quote · media · stats · limits · refusal`. The frontend renders
only these and **drops unknown types**. A refusal is a normal, styled block — it is a feature.

---

## 6 · Wiring

| UI element | calls | renders |
|---|---|---|
| Patient mic | `POST /api/entries` | the day's chain |
| Patient 6 icons | `POST /api/events` | one new timeline row |
| Patient "سجّل اليوم" | `POST /api/entries` | status + red-flag notice |
| Clinician top card | `GET /api/doctor/card` | period, treatments, reported/not reported, trend |
| Chips (Motifs…) | `POST /api/doctor/ask` | an AI block card |
| Input "Demander" | `POST /api/doctor/ask` | an AI block card |
| `[▶]` / `[📷]` | `GET /api/media/{id}` | inline player / full-screen image |
| "Données envoyées au modèle" | `GET /api/deid/preview` | sent body + retained list |
| On load | `GET /api/doctor/thread` | the persisted thread |

---

## 7 · Build order (what blocks what)

```
models.py ─┬─> seed_ali.py ─> api.py ─> clinician.js ─> demo
           ├─> doctor.py ────┘
           ├─> deid.py ──────┘
           └─> treatments.py ┘
web/patient/*  independent (mock JSON first)
docs/*         independent, but last for the status table
```

---

## 8 · Where beginners get stuck (and the fix)

| Symptom | Pre-emptive instruction |
|---|---|
| `ModuleNotFoundError: spa` | always run from the repo root; `python -m uvicorn spa.api:app` |
| Nothing on `/clinician` | the page needs the seed: click "Charger le patient de démonstration" |
| Audio won't play | the file is `media/audio/*.wav`; `/api/media/{id}` must return 200 — check the id |
| Empty card | `data/spa.db` empty → run `scripts/seed.ps1` |
| Merge conflict | `spa/` vs `web/` are disjoint; only `api.py` is shared, and it is B's |
| Two laptops, one DB | each laptop runs its own copy; never point one at the other |

---

## 9 · The kill order (cut from the bottom)

1. Photo attachments (keep text)
2. Insulin site sheet (keep the 6 icons)
3. The persisted thread (keep the card + chips)
4. Derja voice (keep typed Derja)
5. **NEVER CUT:** the three-part card · exact audio playback · reported/not-reported wording ·
   treatments display · the Wi-Fi-off path · the demo video.

---

## 10 · Status (Annex B wording)

| Function | Status |
|---|---|
| Daily log, Derja text | **Met** |
| Daily log, Derja voice | **Partial** — browser ASR, offline Whisper is the next step |
| Event + context chain | **Met** |
| Body map / insulin zones | **Met (face avant)** — 18 zones tactiles, pas de vue arrière |
| Declared treatments | **Met** — « déclaré par le patient », never parsed |
| Clinician card, 3 blocks | **Met** — deterministic, no model |
| Exact quote + audio playback | **Met** |
| Structured Q&A (blocks) | **Met** — deterministic router; LLM path optional |
| De-identification panel | **Met** — demo-grade scrubber, declared as such |
| Diagnosis / triage / dose advice | **Refused by design** — demonstrated live |
| Flare prediction | **Refused by design** — detection only |
| Native app, HealthKit, real wearable | **Unmet** — next step |
