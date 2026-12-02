# CONTRACT — ce que les deux interfaces peuvent attendre du serveur

Tout passe par `X-User-Id` (défaut `demo`). Aucun endpoint ne renvoie de prose libre pour une
réponse clinique : soit une **carte**, soit des **blocs**.

## Endpoints

| Méthode | Chemin | Réponse | Note |
|---|---|---|---|
| GET | `/api/brand` | `{name, logo, placeholder}` | lit `design/brand/` |
| GET | `/api/profile` · PUT | profil déclaré | champs limités, jamais de calcul |
| GET | `/api/treatments` · PUT | `{treatments:[…]}` | `dose_text` reste **texte libre** |
| POST | `/api/seed/demo` | `{loaded, persona}` | vide le user puis recharge Ali |
| GET | `/api/doctor/card` | carte (voir plus bas) | déterministe, sans modèle |
| POST | `/api/doctor/ask` | `{message, thread}` | `{question}` 1–500 car. |
| GET | `/api/doctor/thread` | `{thread:[…]}` | persiste entre consultations |
| DELETE | `/api/doctor/thread` | `{ok}` | repartir à zéro en démo |
| GET | `/api/media/{id}` | fichier | 404 = « média indisponible » |
| GET | `/api/deid/preview` | `{sent, retained}` | le panneau de preuve |
| POST | `/api/events` | `{entry}` | ajoute **un** événement au jour |
| GET/POST | `/api/entries` | `{entries}` / `{entry,…}` | une ligne par jour, fusionnée |

## Carte (`GET /api/doctor/card`)

```
patient, generated, empty
period        {start, end, days_logged, coverage_pct, longest_gap_days}
profile       {age, diabetes_type, weight_kg}
treatments    [{name, dose_text, frequency_text, since, declared_taken_days, days_logged}]
reported      [{symptom, label, days, mean, max}]
not_reported  [label…]                  ← jamais « absent »
meals_summary {days_with_meal_logged, by_type}
flare_days    {count, dates}
patterns      [finding…]                ← IC + p ajusté, jamais une prédiction
recent_change {difference, ci95_difference} | null
flags, red_flags_in_text, cannot_show, sources
```

## Réponse (`POST /api/doctor/ask`)

```json
{"message": {"id":"m_003b","role":"ai","mode":"déterministe","sources":["T1","T2"],
 "blocks":[{"type":"summary","title":"…","text":"…"}]},
 "thread": [ … ]}
```

Blocs autorisés : `summary · chain · quote · media · stats · limits · refusal`.
**Type inconnu → le frontend le jette.** Aucune exception.

- `quote.text` contient les mots exacts + un jeton `{{A:id}}` s’il y a une note vocale.
- `media.tokens` contient `{{A:id}}` / `{{I:id}}` ; `durations` donne `{id: secondes}`.
- `limits.sources` liste `T1` (patterns) / `T2` (évolution).
- `refusal.reason` ∈ `dose · diagnostic` ; `observed` rappelle ce qui **est** rapporté.

## Invariants (un test casse = on ne pitche pas)

1. La carte se construit sans réseau ni clé API.
2. Aucun média, nom, courriel, numéro ou chemin dans `deid.sent`.
3. Une question de dose ou de diagnostic renvoie `refusal` **en premier bloc**.
4. `mode` reste `déterministe` quand aucun modèle n’est branché.
5. Deux enregistrements le même jour **fusionnent** (événements et mots conservés).
6. `analysis.py`, `memory.py`, `safety.py` non modifiés ; pas de table ni de migration.
7. Chaque bloc chiffré porte son IC et ses limites dans la même réponse.
