"""Trace les figures pour les diapos, à partir de `resultats/`."""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from donnees import CATALOGUE

RESULTATS = Path(__file__).parent / "resultats"
COULEURS = {"FT": "#ec4647", "EWC": "#f2a600", "EEIL": "#257de0", "BiC": "#008a17"}
plt.rcParams.update({"font.family": "sans-serif", "font.size": 12, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.edgecolor": "#9aa0aa"})


def lire(nom, partie):
    return pd.read_csv(RESULTATS / f"{nom}_{partie}.csv")


def quatre_graphiques():
    figure, axes = plt.subplots(1, 4, figsize=(15, 4.3), sharey=True)
    for axe, nom in zip(axes, CATALOGUE):
        axe.set_title(nom, fontweight="bold", loc="left")
        axe.set_ylim(0, 100)
        axe.grid(axis="y", color="#e6e8ec")
        axe.set_axisbelow(True)
    return figure, axes


def oubli_a_la_suite():
    """Moyenne et écart-type du F1 quand les attaques arrivent l'une après l'autre."""
    figure, axes = quatre_graphiques()
    for axe, nom in zip(axes, CATALOGUE):
        t = lire(nom, "a_la_suite").groupby(["methode", "etape"]).f1.agg(["mean", "std"])
        axe.plot(t.loc["Référence"]["mean"], color="#10131a", ls=":", lw=2, label="Ré-entraînement complet")
        for m, c in COULEURS.items():
            g = t.loc[m]
            axe.plot(g["mean"], color=c, lw=3, label=m)
            axe.fill_between(g.index, g["mean"] - g["std"], g["mean"] + g["std"], color=c, alpha=0.13, lw=0)
        axe.set_xlabel("Mises à jour")
    axes[0].set_ylabel("F1 moyen (%)")
    finir(figure, axes, "oubli_a_la_suite")


def effet_de_la_memoire():
    """F1 après la dernière mise à jour, selon le nombre d'exemples gardés par classe."""
    figure, axes = quatre_graphiques()
    for axe, nom in zip(axes, CATALOGUE):
        t = lire(nom, "memoire")
        t = t[t.etape == t.etape.max()].groupby(["methode", "memoire"]).f1.mean()
        tailles = [str(m) for m in t.loc["BiC"].index]
        axe.plot(tailles, t.loc["Référence"].to_numpy(), color="#10131a", ls=":", lw=2, label="Ré-entraînement complet")
        for m, c in COULEURS.items():
            axe.plot(tailles, t.loc[m].to_numpy(), color=c, lw=3, marker="o", label=m)
        axe.set_xlabel("Exemples gardés par classe")
    axes[0].set_ylabel("F1 final (%)")
    finir(figure, axes, "effet_de_la_memoire")


def finir(figure, axes, nom):
    traits, noms = axes[0].get_legend_handles_labels()
    figure.legend(traits, noms, loc="upper center", ncol=5, frameon=False)
    figure.tight_layout(rect=(0, 0, 1, 0.92))
    figure.savefig(RESULTATS / f"{nom}.png", dpi=200)
    print(f"resultats/{nom}.png écrit")


if __name__ == "__main__":
    oubli_a_la_suite()
    effet_de_la_memoire()
