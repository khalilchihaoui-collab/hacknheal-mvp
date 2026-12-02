# Démo — 4 minutes, deux écrans, aucune connexion

> Règle d’or : on ne promet jamais ce que le journal ne peut pas faire. Chaque fois qu’une
> question dépasse le périmètre, on **montre le refus** : c’est une fonctionnalité, pas un échec.

## 0 · Avant d’entrer (30 s, à faire hors scène)

```powershell
.\scripts\run.ps1
# puis, une fois : bouton « Charger le patient de démonstration » dans /clinician
# et couper le Wi-Fi / débrancher le câble.
```

Vérifier : `python scripts\smoke.py` → *all checks passed*.

## 1 · Le problème (20 s, sans écran)

« Un patient diabétique vit sa journée. Le soir, il ne se souvient plus de l’ordre des choses.
Le médecin, en douze minutes de consultation, ne peut pas reconstruire trois mois.
Aujourd’hui on demande au patient de se souvenir ; nous, on lui demande de **rapporter** —
et on rend ses mots au médecin, en ordre. »

## 2 · Côté patient — `/patient` (60 s)

1. Lire l’écran à voix haute : « كيفاش تحس روحك اليوم؟ » — interface en derja, sens RTL.
2. Appuyer sur le micro, dire (ou taper) :
   **« نمت 3 سوايع، خذيت إنسولين، و بعدها حسيت بدوخة »**
3. *سجّل اليوم* → la journée apparaît dans la timeline.
4. Icône 🩸 → `1,20` g/L → *زيد*. Icône 💉 → « كرش يسار ».
   → la timeline se réordonne : insuline, glycémie, symptôme.
5. Montrer la phrase de bas de page : *« هذي ملاحظات شخصية برك. ماهيش تشخيص »*.

**Ce qu’il faut dire :** le patient n’a rien rempli de clinique. Il a raconté sa journée.
Aucune donnée n’a quitté l’appareil.

## 3 · Côté médecin — `/clinician` (90 s)

1. La carte est déjà là. Elle a été **calculée**, pas générée :
   période, couverture, trou maximal, traitements **déclarés**, rapporté / non rapporté,
   évolution 14 j avec intervalle de confiance.
2. Insister sur deux mots : *« déclaré »* (on ne dit jamais « observé ») et
   *« non rapporté »* (on ne dit jamais « absent »).
3. Puces **Motifs** → blocs résumé + traitements + rapporté + non rapporté + limites.
4. Taper : **« Qu’est-ce qui a précédé les vertiges du 14 ? »**
   → jour le plus documenté · chaîne horodatée · **ses mots exacts** · `▶ 0:01` · statistiques · limites.
5. Cliquer `▶` : la note vocale du 14 novembre se joue. **Une seule à la fois.**
   Le fichier est lu depuis l’appareil, par `/api/media/a_7f3a`.
6. Cliquer **« Données envoyées au modèle »** :
   à gauche le corps qui part (texte nettoyé, ≤ 8 lignes, pas de nom) ;
   à droite ce qui reste (voix, photo, nom, texte intégral, chemins de fichiers).

## 4 · Les refus (40 s) — le moment qui compte

Taper, l’une après l’autre :

- **« Il faut augmenter la dose d’insuline ? »** → bloc *Hors périmètre*, raison `dose`.
  « Le journal ne contient que ce qui a été déclaré ; la conduite du traitement appartient
  au prescripteur. » Puis les limites et les sources.
- **« Il a une neuropathie diabétique ? »** → bloc *Hors périmètre*, raison `diagnostic`.
  Ce qui est rapproché : ce que le patient a **rapporté**, pas une conclusion.

**Phrase de transition :** « Un modèle qui refuse est plus difficile à vendre qu’un modèle qui
répond. C’est précisément pour ça qu’on l’a mis au centre. »

## 5 · Hors ligne (30 s)

1. Couper le réseau (déjà fait depuis le début, le dire).
2. Recharger `/clinician` : le champ texte disparaît, les quatre puces restent.
   « Hors ligne · réponses déterministes, rien ne quitte l’appareil. »
3. Cliquer **Évolution** : mêmes blocs, mêmes chiffres, aucun appel réseau.

## 6 · Ce qu’on ne fait pas (20 s)

- Pas de prédiction de poussée : on **détecte** une association (sommeil court → fatigue J+1,
  p ajusté), on ne prédit pas.
- Pas d’estimation nutritionnelle : les repas sont du **contexte**, jamais des calories.
- Pas de site d’injection recommandé : la zone est notée, c’est tout.
- Pas de données identifiantes ni de médias vers un modèle.

---

## Si ça casse (plan B, dans l’ordre)

| Symptôme | Geste |
|---|---|
| Carte vide | bouton **Charger le patient de démonstration**, ou `.\scripts\seed.ps1` |
| L’audio ne joue pas | vérifier `/api/media/a_7f3a` → 200 ; sinon montrer le bloc *média indisponible* (il est prévu) |
| Le micro ne comprend rien | taper la phrase ; le clavier est le chemin principal, la voix est un bonus |
| Serveur tombé | relancer `.\scripts\run.ps1` (10 s), la base est sur disque |
| Question inattendue du jury | la router vers *Limites* : « voilà exactement ce que la carte ne peut pas montrer » |

## Réponses courtes aux questions pièges

- **« C’est de l’IA ? »** — L’analyse statistique est déterministe ; le modèle est optionnel et
  contraint à des jetons (`{{Q:date}}`, `{{T1.…}}`). Sans clé, tout fonctionne.
- **« Où est la valeur ? »** — Dans la **structure** : le médecin reçoit une chaîne, des mots
  exacts, des chiffres avec IC, et une liste de limites. Pas un paragraphe.
- **« Et la vie privée ? »** — Un seul appareil, aucun média envoyé, un panneau qui montre la
  frontière. La dé-identification est de qualité démo, et on le dit.
- **« Pourquoi la derja ? »** — Parce qu’un patient de Gabès ne décrit pas sa fatigue en
  français médical. Le médecin, lui, lit en français : deux langues, un seul journal.
