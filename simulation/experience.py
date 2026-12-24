"""Les deux expériences.

  UNE_ATTAQUE : le protocole de l'article 2. Le modèle connaît tout sauf une
  attaque, on l'ajoute, on mesure ce qui est perdu. Puis on change d'attaque.

  A_LA_SUITE : ce que l'article 2 ne teste pas. Le modèle part de deux attaques
  et apprend toutes les autres, l'une après l'autre.
"""
from __future__ import annotations

import time

import numpy as np
import torch
from sklearn.metrics import f1_score, roc_auc_score

from donnees import Jeu
from methodes import EWC, METHODES, depuis_zero, fixer_le_hasard

FORCES = [0.1, 1, 10, 100, 1_000, 10_000]   # valeurs essayées pour le lambda d'EWC


class Partage:
    """Sépare chaque classe en entraînement, réglage et test (jamais mélangés)."""

    def __init__(self, jeu: Jeu, graine: int, entrainement: int = 1000):
        alea = np.random.default_rng(graine)
        self.jeu = jeu
        self.parts = {"entrainement": {}, "reglage": {}, "test": {}, "normal_en_plus": {}}
        for c in range(len(jeu.classes)):
            lignes = alea.permutation(np.flatnonzero(jeu.y == c))
            t, r = min(300, len(lignes) // 4), min(150, len(lignes) // 10)
            self.parts["test"][c] = lignes[:t]
            self.parts["reglage"][c] = lignes[t:t + r]
            self.parts["entrainement"][c] = lignes[t + r:t + r + entrainement]
            if c == 0:   # compter 1 % de fausses alertes demande beaucoup de trafic normal
                self.parts["normal_en_plus"][c] = lignes[t + r + entrainement:][:1500]

    def preparer(self, classes_de_depart):
        """Met les données à l'échelle avec les classes de départ uniquement."""
        X = self.jeu.X[np.concatenate([self.parts["entrainement"][c] for c in classes_de_depart])]
        ecart = X.std(0)
        self.moyenne, self.ecart = X.mean(0), np.where(ecart < 1e-3, 1.0, ecart)

    def prendre(self, part: str, classes):
        """Renvoie (X, y). Les classes sont renumérotées dans l'ordre d'arrivée."""
        lignes = [self.parts[part][c] for c in classes]
        X = (self.jeu.X[np.concatenate(lignes)] - self.moyenne) / self.ecart
        y = np.concatenate([np.full(len(l), k) for k, l in enumerate(lignes)])
        return torch.tensor(np.clip(X, -5, 5), dtype=torch.float32), torch.tensor(y)


def evaluer(scores_de, partage: Partage, vues, part: str = "test") -> dict:
    """F1 pour l'identification, PAUC (1 % de fausses alertes) pour la détection.
    La dernière classe de `vues` est la nouvelle attaque."""
    X, y = partage.prendre(part, vues)
    scores = scores_de(X)
    f1 = 100 * f1_score(y, scores.argmax(1), labels=range(len(vues)), average=None, zero_division=0)
    trouvees = (scores.argmax(1) == y)[y == len(vues) - 1]
    mesures = {"f1": f1.mean(), "f1_anciennes": f1[:-1].mean(), "f1_nouvelle": f1[-1],
               "rappel_nouvelle": 100 * float(trouvees.float().mean())}
    if part == "test":
        X_normal, _ = partage.prendre("normal_en_plus", [0])
        alerte = 1 - torch.softmax(torch.cat([scores, scores_de(X_normal)]), 1)[:, 0].numpy()
        attaque = np.concatenate([y.numpy() > 0, np.zeros(len(X_normal), bool)])
        nouvelle = np.concatenate([y.numpy() == len(vues) - 1, np.zeros(len(X_normal), bool)])
        seul = ~attaque | nouvelle
        mesures["pauc"] = 100 * roc_auc_score(attaque, alerte, max_fpr=0.01)
        mesures["pauc_nouvelle"] = 100 * roc_auc_score(nouvelle[seul], alerte[seul], max_fpr=0.01)
    return mesures


def une_attaque(jeu: Jeu, graine: int, force: float, memoire: int = 25,
                methodes=tuple(METHODES), attaques=None, part: str = "test") -> list[dict]:
    """Protocole de l'article 2 : une seule attaque ajoutée à un modèle déjà formé."""
    lignes = []
    for nouvelle in attaques or range(1, len(jeu.classes)):
        fixer_le_hasard(graine)
        partage = Partage(jeu, graine)
        connues = [c for c in range(len(jeu.classes)) if c != nouvelle]
        partage.preparer(connues)
        vues = [*connues, nouvelle]
        lignes += _mises_a_jour(partage, connues, [nouvelle], force, memoire, methodes, part,
                                {"jeu": jeu.nom, "graine": graine, "ordre": jeu.classes[vues[-1]]})
    return lignes


def a_la_suite(jeu: Jeu, graine: int, force: float, memoire: int = 25,
               methodes=tuple(METHODES), depart: int = 2) -> list[dict]:
    """Toutes les attaques arrivent l'une après l'autre, dans un ordre tiré au sort."""
    fixer_le_hasard(graine)
    ordre = [int(c) for c in np.random.default_rng(graine).permutation(range(1, len(jeu.classes)))]
    partage = Partage(jeu, graine)
    connues = [0, *ordre[:depart]]
    partage.preparer(connues)
    return _mises_a_jour(partage, connues, ordre[depart:], force, memoire, methodes, "test",
                         {"jeu": jeu.nom, "graine": graine,
                          "ordre": " > ".join(jeu.classes[c] for c in ordre)})


def _mises_a_jour(partage, connues, arrivees, force, memoire, methodes, part, commun):
    X, y = partage.prendre("entrainement", connues)
    base = depuis_zero(X, y, len(connues))
    lignes = []

    def noter(etape, methode, scores_de, vues, duree=0.0):
        lignes.append({**commun, "etape": etape, "nouvelle": partage.jeu.classes[vues[-1]],
                       "methode": methode, **evaluer(scores_de, partage, vues, part), "duree": duree})

    modeles = {}
    for nom in methodes:
        options = {"force": force} if METHODES[nom] is EWC else {}
        modeles[nom] = METHODES[nom](memoire=memoire, **options)
        modeles[nom].demarrer(base, X, y)

    vues = list(connues)
    for etape, nouvelle in enumerate(arrivees, 1):
        vues.append(nouvelle)
        X_nouveau, _ = partage.prendre("entrainement", [nouvelle])
        for nom, modele in modeles.items():
            debut = time.perf_counter()
            modele.apprendre(X_nouveau, len(vues) - 1)
            noter(etape, nom, modele.scores, vues, time.perf_counter() - debut)
        debut = time.perf_counter()
        reference = depuis_zero(*partage.prendre("entrainement", vues), len(vues))
        duree = time.perf_counter() - debut
        with torch.no_grad():
            noter(etape, "Référence", reference, vues, duree)
            noter(etape, "Jamais mis à jour", base, vues)   # le modèle de départ, figé
    return lignes


def regler_ewc(jeu: Jeu, graine: int = 1000) -> tuple[float, dict]:
    """Choisit le lambda d'EWC sur les données de réglage, jamais sur le test.
    La graine est différente de celles des expériences."""
    attaques = np.random.default_rng(graine).permutation(range(1, len(jeu.classes)))[:4].tolist()
    notes = {}
    for force in FORCES:
        lignes = une_attaque(jeu, graine, force, methodes=("EWC",), attaques=attaques, part="reglage")
        notes[force] = float(np.mean([l["f1"] for l in lignes if l["methode"] == "EWC"]))
    return max(notes, key=notes.get), notes
