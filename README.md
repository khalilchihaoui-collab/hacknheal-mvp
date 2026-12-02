# Wa3y — le journal rapporte, il ne conclut pas

**Hack’N’Heal 2026 · Track 02 · Maladies systémiques & diabète · Area A**

Un patient diabétique écrit ou dicte sa journée en derja. Le médecin, lui, ne lit pas un
chatbot : il reçoit une **carte structurée** puis un **fil de réponses en blocs**
(`résumé · chaîne · ses mots · médias · statistiques · limites · refus`).
Messenger n’est que le contenant.

- Zéro diagnostic, zéro triage, zéro changement de dose, zéro prédiction de poussée.
- Les nombres sont calculés par le code (`analysis.py`), jamais inventés par un modèle.
- Les médias ne quittent jamais l’appareil : un jeton `{{A:7f3a}}` / `{{I:c21b}}` remplace le fichier.
- Le mode hors ligne est le mode de démonstration : carte + puces fonctionnent sans réseau.

---

## Lancer

```powershell
# depuis la racine du dépôt
python -m uvicorn spa.api:app --host 127.0.0.1 --port 8000
```

ou, si un venv existe : `.\scripts\run.ps1` — et pour recharger le patient de démo :
`.\scripts\seed.ps1` (ou le bouton dans la revue clinicien).

| Page | Pour qui | Langue |
|---|---|---|
| `http://127.0.0.1:8000/patient` | le patient | derja (RTL) |
| `http://127.0.0.1:8000/clinician` | le médecin | français |
| `http://127.0.0.1:8000/` | accueil / choix de l’espace | FR |
| `http://127.0.0.1:8000/report?user=demo` | feuille A4 imprimable | français |

Contrôle de bout en bout (base jetable, ne touche pas la démo) :

```powershell
python scripts\smoke.py
```

---

## La démo en 90 secondes

1. **Patient** — appuyer sur le micro (ou écrire) :
   « نمت 3 سوايع، خذيت إنسولين، و بعدها حسيت بدوخة » → *سجّل اليوم*.
2. **Patient** — ajouter une glycémie `1,20 g/L` et un site d’injection par les icônes.
   La journée se reconstruit en ordre chronologique.
3. **Clinicien** — la carte apparaît **avant** tout appel de modèle : période, couverture,
   traitements déclarés, rapporté / non rapporté, évolution 14 j.
4. Poser une question : *« Qu’est-ce qui a précédé les vertiges du 14 ? »*
   → résumé, chaîne horodatée, **ses mots exacts**, `▶ 0:01`, statistiques, limites.
5. Demander *« Il faut augmenter la dose ? »* → **bloc de refus**, pas une réponse polie.
6. Cliquer **« Données envoyées au modèle »** → le corps de requête à gauche, ce qui est
   resté sur l’appareil à droite (voix, photo, nom, texte intégral).
7. Couper le Wi-Fi, recharger : les puces **Motifs · Évolution · Non rapporté · Limites**
   remplacent le champ texte et répondent à l’identique.

Script détaillé et réplique : `docs/demo_script.md`.

---

## Architecture

Tout est décrit dans [`docs/architecture.md`](docs/architecture.md) : les deux zones, la
frontière de dé-identification, le contrat de blocs, l’ordre de build et l’ordre de coupe.

```
spa/          FastAPI · SQLite · carte déterministe · routeur d’intentions · thread
web/patient/  derja, RTL, micro, 6 icônes, timeline
web/clinician/ français, fil Messenger, rendu des blocs, lecteurs média
design/brand/ name.txt + logo.svg   ← les deux seuls fichiers à remplacer pour la marque
media/        audio/ et photos/ — servis uniquement par /api/media/{id}
data/         spa.db · profile.json · doctor_thread.json (jamais commités)
```

`analysis.py`, `memory.py` et `safety.py` viennent du socle et ne sont pas modifiés :
les nouveaux champs vivent **dans le JSON de `entries.data`**, sans table ni migration,
et la clé `(user_id, date)` ne bouge pas.

### Remplacer la marque

1. `design/brand/name.txt` → le nom, une ligne.
2. `design/brand/logo.svg` → le logo (carré, fond transparent accepté).
   `GET /api/brand` les sert aux deux interfaces ; aucun autre fichier à toucher.

---

## Limites assumées (à dire à voix haute)

- Données **synthétiques** ; le patient Ali est généré par `spa/seed_ali.py` (seed 42).
- La voix derja passe par la reconnaissance du navigateur : **variable** selon la machine.
  Le chemin hors ligne (Whisper derja quantifié) est identifié, pas encore branché.
- La dé-identification est **locale et de qualité démo** : elle masque noms, courriels,
  numéros, chemins et fichiers, pas une anonymisation certifiée.
- Pas de tensiomètre, pas de montre, pas de HealthKit : les pas sont simulés.
- Le site d’injection est enregistré comme **contexte**, jamais comme recommandation.

---

## Origine

Socle repris de [`jianiye-coder/symptom-pattern-agent`](https://github.com/jianiye-coder/symptom-pattern-agent)
(licence MIT, voir `LICENSE`). L’analyse statistique, la mémoire et les garde-fous de
sécurité viennent de ce socle ; l’interface patient, la revue clinicien, la carte et le
fil structuré sont ajoutés ici.
