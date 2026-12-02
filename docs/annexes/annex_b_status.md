# Annexe B — état des fonctions (à recopier tel quel)

Projet : **Wa3y** · Hack’N’Heal 2026 · Track 02 · Area A
Jeu de données : **synthétique** (Ali, 47 ans, diabète de type 2, 80 journées, seed 42).

| # | Fonction | État | Ce qui est réel / ce qui est simulé |
|---|---|---|---|
| 1 | Journal quotidien, texte en derja | **Met** | Saisie + extraction ; texte conservé mot pour mot |
| 2 | Journal quotidien, voix en derja | **Partial** | Reconnaissance du navigateur (`ar-TN`) ; Whisper derja hors ligne identifié, non branché |
| 3 | Événement + chaîne de contexte | **Met** | Horodatage, ordre chronologique, 7 types figés |
| 4 | Cartographie corporelle | **Met (face avant)** | 18 zones tactiles ; pas de vue dorsale |
| 5 | Site d’injection | **Met — contexte seul** | 6 zones enregistrées ; **aucune recommandation** |
| 6 | Traitements déclarés | **Met** | `dose_text` libre, jamais parsé, jamais recalculé |
| 7 | Glycémie | **Met** | g/L d’abord, mmol/L entre parenthèses (`× 5,55`) |
| 8 | Carte clinicien (3 blocs) | **Met** | Calculée par le code, **sans modèle** |
| 9 | Citation exacte + lecture audio | **Met** | Jeton `{{A:id}}` → lecteur local ; un seul audio à la fois |
| 10 | Q&R structurée en blocs | **Met** | Routeur déterministe ; chemin LLM optionnel et contraint |
| 11 | Fil persistant entre consultations | **Met** | `data/doctor_thread.json` |
| 12 | Panneau de dé-identification | **Met — qualité démo** | Noms, courriels, numéros, chemins, médias retirés ; **pas** une anonymisation certifiée |
| 13 | Mode hors ligne | **Met** | Champ texte remplacé par 4 puces ; mêmes blocs |
| 14 | Diagnostic / triage | **Refusé par conception** | Bloc `refusal` affiché en démonstration |
| 15 | Modification de dose | **Refusé par conception** | Bloc `refusal`, politique du socle |
| 16 | Prédiction de poussée | **Refusé par conception** | Détection d’association seulement (IC + p ajusté) |
| 17 | Estimation nutritionnelle | **Refusé par conception** | Repas = contexte, jamais de calories |
| 18 | App native, HealthKit, montre | **Unmet** | Hors périmètre ; pas de capteur réel |

## Formulations imposées

- « Le journal **rapporte** » — jamais « le journal mesure ».
- « **Non rapporté** » — jamais « absent ».
- « **Prise déclarée** » — jamais « observance » ni « adhérence ».
- « **Journée signalée** » — jamais « crise » ni « poussée » (sauf définition du patient).
- « **Données synthétiques** » — à chaque écran de démonstration.

## Ce que le système ne fait jamais

1. Poser un diagnostic ou orienter un triage.
2. Modifier, suggérer ou calculer une dose.
3. Affirmer une causalité à partir du journal.
4. Prédire une poussée.
5. Estimer un apport nutritionnel.
6. Envoyer un média, un nom ou un identifiant à un modèle.

## Provenance

Socle : `jianiye-coder/symptom-pattern-agent` (MIT). L’analyse statistique, la mémoire et les
garde-fous viennent du socle ; l’interface patient en derja, la revue clinicien, la carte,
le fil en blocs et la cartographie corporelle sont ajoutés ici.
