# Simulation : qui oublie le moins ?

Quatre méthodes d'apprentissage incrémental (**FT, EWC, EEIL, BiC**) apprennent de nouvelles
attaques réseau, l'une après l'autre, sur quatre jeux de données réels ou sur le vôtre.
Cette simulation accompagne le rapport du groupe 39 (`../rapport/rapport.pdf`).

## Le plus simple : la page interactive

Téléchargez `simulateur.html` et ouvrez-le d'un double-clic. Rien à installer, pas besoin d'internet.
Les méthodes s'entraînent en direct dans le navigateur.

- **Jeu de données** : UNSW-NB15 (celui de l'article 1), TON-IoT et Edge-IIoT (article 2), IoTID20
  (tiré des mêmes captures qu'IoT-NID, article 2).
- **Pause**, puis **Étape suivante** : avancer une attaque à la fois, pratique à l'oral.
- **Votre CSV** : une ligne par échange, une colonne avec le type d'attaque, au moins trois attaques
  et 60 exemples distincts de chaque. Le fichier reste sur l'ordinateur.

## Refaire les calculs complets (Python)

Sous Windows, dans PowerShell, avec Python 3.11 à 3.13 :

```powershell
cd simulation
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe lancer.py --rapide
```

`--rapide` prend quelques minutes, téléchargement compris. Sans cette option, tout est refait
(environ 1 h 20 de calcul au total ; quatre fois moins en lançant chaque `--jeu` dans sa propre fenêtre).
Attention, ces commandes remplacent les fichiers de `resultats/`.

Avec votre fichier :

```powershell
.venv\Scripts\python.exe lancer.py --csv mon.csv --etiquette Attaque --normal Normal --retirer ip_src ip_dst
```

Puis `figures.py` (images pour les diapos), `exporter.py` et `page/construire.py` (mettre la page à jour).

## Les fichiers

| Fichier | Rôle |
|---|---|
| `donnees.py` | télécharger et nettoyer les jeux, lire un CSV |
| `methodes.py` | le réseau et les quatre méthodes, plus un témoin (FT avec mémoire) |
| `experience.py` | les deux protocoles et les mesures (F1, PAUC) |
| `lancer.py` | tout exécuter et remplir `resultats/` |
| `diagnostic_ewc.py` | pourquoi EWC n'ajoute rien à la mémoire ici |
| `page/` | la page ; `moteur.js` réécrit les méthodes en JavaScript |
| `tests/` | `python -m pytest tests` et `node tests/moteur.test.js` |

## Ce que nous avons trouvé

F1 moyen après six mises à jour (dix ordres d'arrivée, 25 exemples par classe en mémoire) :

| | FT | EWC | EEIL | BiC | Ré-entraînement complet |
|---|---|---|---|---|---|
| UNSW-NB15 | 2,2 ± 0,1 | 48,4 ± 4,2 | 55,8 ± 1,5 | 55,1 ± 2,3 | 67,5 ± 0,9 |
| TON-IoT | 2,1 ± 0,6 | 66,4 ± 4,5 | 73,0 ± 2,8 | 71,3 ± 3,7 | 85,0 ± 2,7 |
| Edge-IIoT | 2,2 ± 0,5 | 79,2 ± 4,5 | 84,3 ± 3,6 | 82,5 ± 4,9 | 91,0 ± 0,5 |
| IoTID20 | 2,2 ± 0,0 | 40,9 ± 6,0 | 46,5 ± 4,1 | 47,1 ± 1,9 | 56,9 ± 0,8 |

1. **EEIL rattrape BiC.** Après une mise à jour, BiC est en tête. Après six, moins de 2 points les séparent :
   on ne peut pas dire laquelle est la meilleure. L'article 2 ne teste qu'une seule mise à jour.
2. **EWC ne fait pas mieux que la mémoire seule**, alors qu'il bat EEIL sur trois jeux dans l'article.
   Le ressort retient les poids, mais ne corrige pas le biais vers la nouvelle attaque.
3. **La mémoire compte autant que la méthode** : passer de 5 à 50 exemples par classe fait gagner
   17 à 32 points à BiC.
4. **FT voit la nouvelle attaque partout** : son rappel sur elle dépasse celui de la référence,
   mais son F1 s'effondre.

## Limites

- Réseau dense sur des mesures déjà résumées, et non le CNN de l'article sur les dix premiers paquets :
  on compare des tendances, pas des points exacts.
- Seul le lambda d'EWC est réglé, sur des données de réglage séparées du test. Les autres réglages sont fixes.
- Sans les lignes identiques et sans les adresses, certaines attaques d'IoTID20 et d'UNSW-NB15 se ressemblent
  beaucoup : même le ré-entraînement complet reste à 57 et 67 %.
- Le réseau à impulsions de l'article 1 n'est pas simulé.

## Sources des données

UNSW-NB15 (Moustafa et Slay, 2015) et TON_IoT (Moustafa, 2021), UNSW Canberra, usage académique ;
Edge-IIoTset (Ferrag et al., 2022) ; IoTID20 (Ullah et Mahmoud, 2020). `page/donnees.js` et `simulateur.html`
n'en contiennent qu'un petit échantillon arrondi, sans adresse ni date.
