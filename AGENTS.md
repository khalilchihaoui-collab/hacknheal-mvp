# AGENTS — qui touche quoi

Quatre personnes, quatre zones disjointes. Une seule règle : **on ne modifie pas le fichier
d’un autre sans le dire dans le fil d’équipe.**

| Zone | Propriétaire | Fichiers | Interdit |
|---|---|---|---|
| **A · Intégration** | A | `README.md`, `docs/`, `design/brand/`, `scripts/`, sauvegardes | éditer `spa/` ou `web/` sans demander |
| **B · Backend** | B | `spa/api.py`, `spa/doctor.py`, `spa/deid.py`, `spa/treatments.py`, `spa/seed_ali.py`, `spa/models.py` | `spa/analysis.py`, `spa/memory.py`, `spa/safety.py` (socle figé) |
| **C · Interface** | C | `web/patient/**`, `web/clinician/**` | `spa/api.py` (passer par B) |
| **D · Preuve** | D | `docs/annexes/`, `docs/demo_script.md`, vidéo, captures | code produit |

## Ce qui est gelé

- `spa/analysis.py` — statistiques et abstention. On lit, on n’écrit pas.
- `spa/memory.py` — schéma SQLite, clé `(user_id, date)`.
- `spa/safety.py` — liste des signaux d’alerte et politique « pas de dose ».
- Le format de blocs (`CONTRACT.md`) : un nouveau type se discute à quatre, pas à un.

## Conventions

- **Langue** : patient = derja (RTL), clinicien = français. Pas de texte anglais visible.
- **Chiffres** : virgule décimale (`1,20`), g/L d’abord, mmol/L entre parenthèses.
- **Vocabulaire** : « le journal rapporte », « non rapporté », « prise déclarée »,
  « journée signalée ». Jamais « absent », jamais « observance ».
- **Aucun CDN**, aucune police distante : la démo doit tourner sans réseau.
- **Commentaires** : expliquer *pourquoi*, pas *quoi*. Le code se lit.

## Avant de pousser

```powershell
python scripts\smoke.py      # doit finir sur « all checks passed »
```

Si un test casse, on répare ou on retire la fonctionnalité — on ne commente pas le test.

## Git (rappel)

Le dépôt est relié au remote GitHub (`origin`) et préparé pour l’évolution vers la version production. Sur cette machine, `git` n’est pas dans le `PATH` ; utiliser celui livré avec GitHub Desktop :

```
C:\Users\Shyhaoui Khalil\AppData\Local\GitHubDesktop\app-3.7.1\resources\app\git\cmd\git.exe
```

Ne jamais commiter : `data/`, `media/`, `.venv/`, `*.db`, `profile.json`, `doctor_thread.json`.
