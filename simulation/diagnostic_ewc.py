"""Pourquoi EWC ne fait-il pas mieux que la mémoire seule dans nos expériences ?

On renforce le ressort (lambda) et on regarde trois choses : le F1, la distance
parcourue par les poids, et la part des réponses « nouvelle attaque ».
On essaie deux optimiseurs, pour vérifier que l'effet ne vient pas d'Adam.

  python diagnostic_ewc.py        écrit resultats/diagnostic_ewc.csv
"""
import sys

import pandas as pd
import torch

import donnees
import experience
import methodes


def avec_sgd(parametres, perte, taille, epoques, pas=1e-3, lot=128):
    """Même boucle que `methodes.entrainer`, avec l'optimiseur classique SGD."""
    parametres = list(parametres)
    optimiseur = torch.optim.SGD(parametres, lr=0.05, momentum=0.9)
    for _ in range(epoques):
        for indices in torch.randperm(taille).split(lot):
            optimiseur.zero_grad()
            perte(indices).backward()
            torch.nn.utils.clip_grad_norm_(parametres, 5.0)
            optimiseur.step()


def mesurer(jeu, nouvelle, force, optimiseur):
    methodes.fixer_le_hasard(0)
    partage = experience.Partage(jeu, 0)
    connues = [c for c in range(len(jeu.classes)) if c != nouvelle]
    partage.preparer(connues)
    vues = [*connues, nouvelle]
    X, y = partage.prendre("entrainement", connues)
    modele = methodes.EWC(force=force, memoire=25)
    modele.demarrer(methodes.depuis_zero(X, y, len(connues)), X, y)
    repere = modele.repere
    adam = methodes.entrainer
    methodes.entrainer = {"Adam": adam, "SGD": avec_sgd}[optimiseur]
    try:
        modele.apprendre(partage.prendre("entrainement", [nouvelle])[0], len(connues))
    finally:
        methodes.entrainer = adam
    X, _ = partage.prendre("reglage", vues)
    distance = sum(((p[:len(repere[n])] - repere[n]) ** 2).sum().item()
                   for n, p in modele.reseau.named_parameters()) ** 0.5
    return {"jeu": jeu.nom, "optimiseur": optimiseur, "lambda": force,
            **experience.evaluer(modele.scores, partage, vues, "reglage"),
            "repond_nouvelle": 100 * (modele.scores(X).argmax(1) == len(connues)).float().mean().item(),
            "deplacement": distance}


if __name__ == "__main__":
    torch.set_num_threads(1)
    lignes = [mesurer(jeu, nouvelle, force, optimiseur)
              for jeu in map(donnees.charger, sys.argv[1:] or donnees.CATALOGUE)
              for optimiseur in ("Adam", "SGD") for force in (0, 10, 1_000, 10_000) for nouvelle in (2, 4, 6)]
    table = pd.DataFrame(lignes).groupby(["jeu", "optimiseur", "lambda"]).mean().round(2)
    table.to_csv("resultats/diagnostic_ewc.csv")
    print(table.to_string())
