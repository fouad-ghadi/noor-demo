"""Prépare les données de la page : un petit échantillon de chaque jeu, et les
résultats complets calculés par `lancer.py`. Écrit `page/donnees.js`."""
import base64
import json
from pathlib import Path

import numpy as np
import pandas as pd

import donnees

ICI = Path(__file__).parent
TRAIN, TEST = 200, 100   # exemples par classe, pour que tout tourne en quelques secondes


def echantillon(nom: str) -> dict:
    """Chaque mesure est arrondie sur 256 niveaux, pour garder une page légère."""
    jeu = donnees.charger(nom)
    alea = np.random.default_rng(0)
    lignes = np.concatenate([alea.permutation(np.flatnonzero(jeu.y == c))[:TRAIN + TEST]
                             for c in range(len(jeu.classes))])
    X = jeu.X[lignes]
    bas, haut = X.min(0), X.max(0)
    utiles = haut > bas
    X, bas, haut = X[:, utiles], bas[utiles], haut[utiles]
    octets = np.round(255 * (X - bas) / (haut - bas)).astype(np.uint8)
    return {"classes": jeu.classes, "bas": bas.round(4).tolist(), "haut": haut.round(4).tolist(),
            "train": TRAIN, "test": TEST, "octets": base64.b64encode(octets.tobytes()).decode()}


def resultats(nom: str) -> dict:
    lire = lambda x: pd.read_csv(ICI / "resultats" / f"{nom}_{x}.csv")
    suite, une, memoire = lire("a_la_suite"), lire("une_attaque"), lire("memoire")
    moyennes = suite.groupby(["methode", "etape"]).f1.agg(["mean", "std"]).round(2)
    derniere = memoire[memoire.etape == memoire.etape.max()]
    # Perte par rapport à la référence, comme dans l'article 2.
    cles = ["graine", "ordre"]
    ref = une[une.methode == "Référence"].set_index(cles)
    perte = {}
    for m, t in une[une.methode != "Référence"].groupby("methode"):
        t = t.set_index(cles)
        perte[m] = {c: round(float((ref[c] - t[c]).mean()), 1)
                    for c in ("f1", "f1_anciennes", "f1_nouvelle", "rappel_nouvelle", "pauc", "pauc_nouvelle")}
        perte[m]["temps"] = round(float(100 * (1 - t.duree.sum() / ref.duree.sum())))
    return {
        "attaques": une.ordre.nunique(), "repetitions": int(suite.graine.nunique()),
        "suite": {m: {"moyenne": g["mean"].tolist(), "ecart": g["std"].tolist()}
                  for m, g in moyennes.groupby(level=0)},
        "memoire": {m: g.groupby("memoire").f1.mean().round(1).to_dict() for m, g in derniere.groupby("methode")},
        "une": perte, "reference": round(float(ref.f1.mean()), 1),
        "force": json.loads((ICI / "resultats" / f"{nom}_ewc.json").read_text())["force"],
    }


if __name__ == "__main__":
    noms = list(donnees.CATALOGUE)
    contenu = {"jeux": {n: echantillon(n) for n in noms}, "resultats": {n: resultats(n) for n in noms}}
    texte = "/* Écrit par exporter.py : ne pas modifier à la main. */\nconst DONNEES = "
    (ICI / "page" / "donnees.js").write_text(texte + json.dumps(contenu, ensure_ascii=False) + ";\n", encoding="utf-8")
    print("page/donnees.js écrit")
