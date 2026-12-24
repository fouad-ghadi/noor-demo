"""Les quatre méthodes étudiées dans le rapport : FT, EWC, EEIL et BiC.

Elles partagent le même réseau et le même entraînement. Seule change la façon
de protéger les anciennes attaques pendant la mise à jour :

            rejeu   distillation   protection des poids   correction du biais
  FT          -          -                  -                      -
  EWC        oui         -                 oui                     -
  EEIL       oui        oui                 -                  partielle
  BiC        oui        oui                 -                     oui

FT-Mem (FT + rejeu) sert de témoin : c'est la mémoire seule, sans rien d'autre.
Il permet de savoir si un progrès vient de la méthode ou juste de la mémoire.

Écart avec l'article 2 : il utilise un CNN sur les 10 premiers paquets. Nos
données résument déjà chaque échange, donc un réseau dense suffit.
"""
from __future__ import annotations

import copy
import math

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

TEMPERATURE = 2.0   # adoucit les réponses de l'ancien modèle pour la distillation


class Reseau(nn.Module):
    """Un corps qui résume l'échange, puis une sortie par classe."""

    def __init__(self, entrees: int, classes: int):
        super().__init__()
        self.corps = nn.Sequential(nn.Linear(entrees, 128), nn.ReLU(),
                                   nn.Linear(128, 64), nn.ReLU())
        self.tete = nn.Linear(64, classes)

    def forward(self, x):
        return self.tete(self.corps(x))

    def ajouter_une_classe(self):
        """Ajoute une sortie, sans toucher aux anciennes."""
        ancienne = self.tete
        self.tete = nn.Linear(64, ancienne.out_features + 1)
        with torch.no_grad():
            self.tete.weight[:-1] = ancienne.weight
            self.tete.bias[:-1] = ancienne.bias


def entrainer(parametres, perte, taille: int, epoques: int, pas: float = 1e-3, lot: int = 128):
    """Boucle d'entraînement commune. `perte(indices)` renvoie l'erreur sur un lot."""
    optimiseur = torch.optim.Adam(parametres, lr=pas)
    for _ in range(epoques):
        for indices in torch.randperm(taille).split(lot):
            optimiseur.zero_grad()
            perte(indices).backward()
            optimiseur.step()


class FT:
    """Fine-Tuning : on continue l'entraînement avec la nouvelle attaque seulement."""
    nom = "FT"
    avec_memoire = False

    def __init__(self, memoire: int = 25, epoques: int = 30):
        if memoire < 1:
            raise ValueError("La mémoire doit contenir au moins un exemple par classe.")
        self.taille_memoire = memoire
        self.epoques = epoques
        self.memoire_X, self.memoire_y = None, None

    # --- Cycle de vie -----------------------------------------------------
    def demarrer(self, reseau: Reseau, X, y):
        """Reçoit le modèle de départ, déjà entraîné sur les premières classes."""
        self.reseau = copy.deepcopy(reseau)
        self._preparer_la_suite(X, y)

    def apprendre(self, X, classe: int):
        """Met le modèle à jour avec les exemples `X` d'une seule nouvelle classe."""
        self.ancien = copy.deepcopy(self.reseau).eval()
        self.reseau.ajouter_une_classe()
        y = torch.full((len(X),), classe)
        self._mettre_a_jour(X, y)
        self._preparer_la_suite(X, y)

    @torch.no_grad()
    def scores(self, X):
        return self.reseau(X)

    # --- Ce que chaque méthode peut changer ---------------------------------
    def _mettre_a_jour(self, X, y):
        X, y = self._avec_les_anciens(X, y)
        entrainer(self.reseau.parameters(),
                  lambda i: F.cross_entropy(self.reseau(X[i]), y[i]), len(X), self.epoques)

    def _preparer_la_suite(self, X, y):
        if self.avec_memoire:
            self._memoriser(X, y)

    # --- Mémoire ------------------------------------------------------------
    def _avec_les_anciens(self, X, y):
        if not self.avec_memoire:
            return X, y
        return torch.cat([X, self.memoire_X]), torch.cat([y, self.memoire_y])

    @torch.no_grad()
    def _memoriser(self, X, y):
        """Herding : garde, pour chaque classe, les exemples dont la moyenne
        reste la plus proche de la moyenne de toute la classe."""
        gardes_X = [] if self.memoire_X is None else [self.memoire_X]
        gardes_y = [] if self.memoire_y is None else [self.memoire_y]
        for classe in y.unique():
            Xc = X[y == classe]
            v = F.normalize(self.reseau.corps(Xc), dim=1)
            moyenne, somme, choisis = v.mean(0), torch.zeros(v.shape[1]), []
            for k in range(min(self.taille_memoire, len(Xc))):
                distances = ((somme + v) / (k + 1) - moyenne).norm(dim=1)
                distances[choisis] = math.inf
                meilleur = int(distances.argmin())
                choisis.append(meilleur)
                somme += v[meilleur]
            gardes_X.append(Xc[choisis])
            gardes_y.append(torch.full((len(choisis),), int(classe)))
        self.memoire_X, self.memoire_y = torch.cat(gardes_X), torch.cat(gardes_y)


class FTMem(FT):
    """Témoin : FT avec la mémoire, sans autre protection."""
    nom = "FT-Mem"
    avec_memoire = True


class EWC(FTMem):
    """Elastic Weight Consolidation : un « ressort » retient les poids importants."""
    nom = "EWC"

    def __init__(self, force: float = 1000.0, **options):
        super().__init__(**options)
        self.force = force        # le lambda de la formule
        self.importance = None    # le F_i de la formule (information de Fisher)

    def _mettre_a_jour(self, X, y):
        X, y = self._avec_les_anciens(X, y)

        def perte(i):
            ressort = 0.0
            for nom, poids in self.reseau.named_parameters():
                anciens = self.repere[nom]
                # La sortie de la nouvelle classe n'a pas de passé : elle reste libre.
                partie = poids[:len(anciens)] if nom.startswith("tete") else poids
                ressort = ressort + (self.importance[nom] * (partie - anciens) ** 2).sum()
            return F.cross_entropy(self.reseau(X[i]), y[i]) + self.force / 2 * ressort

        entrainer(self.reseau.parameters(), perte, len(X), self.epoques)

    def _preparer_la_suite(self, X, y):
        super()._preparer_la_suite(X, y)
        self._mesurer_l_importance(X, y)
        self.repere = {n: p.detach().clone() for n, p in self.reseau.named_parameters()}

    def _mesurer_l_importance(self, X, y, exemples: int = 400):
        """F_i = moyenne, exemple par exemple, du carré de la dérivée de l'erreur."""
        nouvelle = {n: torch.zeros_like(p) for n, p in self.reseau.named_parameters()}
        choix = torch.randperm(len(X))[:exemples]
        for i in choix:
            self.reseau.zero_grad()
            F.cross_entropy(self.reseau(X[i:i + 1]), y[i:i + 1]).backward()
            for n, p in self.reseau.named_parameters():
                nouvelle[n] += p.grad ** 2 / len(choix)
        self.reseau.zero_grad()
        if self.importance is not None:   # on cumule avec les mises à jour précédentes
            for n, ancienne in self.importance.items():
                nouvelle[n][:len(ancienne)] += ancienne
        self.importance = nouvelle


def distillation(scores, anciens_scores):
    """Écart entre les réponses du nouveau modèle et celles de l'ancien."""
    cible = F.softmax(anciens_scores / TEMPERATURE, dim=1)
    reponse = F.log_softmax(scores[:, :anciens_scores.shape[1]] / TEMPERATURE, dim=1)
    return -(cible * reponse).sum(1).mean()


class EEIL(FTMem):
    """End-to-End Incremental Learning : imiter l'ancien modèle, puis rééquilibrer."""
    nom = "EEIL"

    def _mettre_a_jour(self, X_nouveau, y_nouveau):
        # 1. Apprendre la nouvelle classe en imitant l'ancien modèle.
        X, y = self._avec_les_anciens(X_nouveau, y_nouveau)
        self._apprendre_en_imitant(X, y, pas=1e-3)
        # 2. Recommencer plus doucement, avec autant d'exemples pour chaque classe.
        choix = torch.randperm(len(X_nouveau))[:self.taille_memoire]
        X, y = self._avec_les_anciens(X_nouveau[choix], y_nouveau[choix])
        self._apprendre_en_imitant(X, y, pas=1e-4)

    def _apprendre_en_imitant(self, X, y, pas):
        with torch.no_grad():
            anciens = self.ancien(X)

        def perte(i):
            scores = self.reseau(X[i])
            return F.cross_entropy(scores, y[i]) + distillation(scores, anciens[i])

        entrainer(self.reseau.parameters(), perte, len(X), self.epoques, pas)


class BiC(FTMem):
    """Bias Correction : corriger le score de la nouvelle classe (alpha * score + beta)."""
    nom = "BiC"

    def demarrer(self, reseau, X, y):
        super().demarrer(reseau, X, y)
        classes = reseau.tete.out_features
        self.alpha, self.beta = torch.ones(classes), torch.zeros(classes)

    def scores(self, X):
        with torch.no_grad():
            return self.reseau(X) * self.alpha + self.beta

    def _mettre_a_jour(self, X_nouveau, y_nouveau):
        # On met de côté 10 % de la mémoire (3 exemples par classe quand elle en
        # contient 25) pour régler alpha et beta sur un ensemble équilibré.
        cote = math.ceil(0.1 * self.taille_memoire)
        reserve = torch.zeros(len(self.memoire_y), dtype=torch.bool)
        for classe in self.memoire_y.unique():
            positions = (self.memoire_y == classe).nonzero().flatten()
            reserve[positions[torch.randperm(len(positions))[:cote]]] = True
        melange = torch.randperm(len(X_nouveau))
        X_regl = torch.cat([self.memoire_X[reserve], X_nouveau[melange[:cote]]])
        y_regl = torch.cat([self.memoire_y[reserve], y_nouveau[melange[:cote]]])
        X = torch.cat([self.memoire_X[~reserve], X_nouveau[melange[cote:]]])
        y = torch.cat([self.memoire_y[~reserve], y_nouveau[melange[cote:]]])

        # Étape 1 : apprendre en imitant l'ancien modèle. Plus il y a d'anciennes
        # classes, plus l'imitation pèse lourd (réglage de l'article 2).
        with torch.no_grad():
            anciens = self.ancien(X) * self.alpha + self.beta
        alpha = torch.cat([self.alpha, torch.ones(1)])
        beta = torch.cat([self.beta, torch.zeros(1)])
        poids = 1 / len(alpha)

        def perte(i):
            scores = self.reseau(X[i]) * alpha + beta
            return poids * F.cross_entropy(scores, y[i]) + (1 - poids) * distillation(scores, anciens[i])

        entrainer(self.reseau.parameters(), perte, len(X), self.epoques)

        # Étape 2 : le réseau est figé, on ne règle plus que deux nombres.
        a, b = nn.Parameter(torch.ones(())), nn.Parameter(torch.zeros(()))
        with torch.no_grad():
            figes = self.reseau(X_regl) * alpha + beta

        def perte_du_reglage(i):
            corriges = torch.cat([figes[i, :-1], (a * figes[i, -1] + b)[:, None]], dim=1)
            return F.cross_entropy(corriges, y_regl[i])

        entrainer([a, b], perte_du_reglage, len(X_regl), epoques=200, pas=0.02)
        alpha[-1], beta[-1] = a.detach(), b.detach()
        self.alpha, self.beta = alpha, beta


METHODES = {m.nom: m for m in (FT, FTMem, EWC, EEIL, BiC)}


def depuis_zero(X, y, classes: int, epoques: int = 30) -> Reseau:
    """La référence : un réseau neuf entraîné avec toutes les données disponibles."""
    reseau = Reseau(X.shape[1], classes)
    entrainer(reseau.parameters(), lambda i: F.cross_entropy(reseau(X[i]), y[i]), len(X), epoques)
    return reseau


def fixer_le_hasard(graine: int):
    """Même graine, mêmes résultats."""
    np.random.seed(graine)
    torch.manual_seed(graine)
