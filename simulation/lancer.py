"""Lance les expériences et enregistre les résultats dans `resultats/`.

Exemples :
  python lancer.py --rapide                      un essai court sur un jeu
  python lancer.py                               tout refaire (quatre jeux)
  python lancer.py --jeu TON-IoT --graines 3     un seul jeu
  python lancer.py --csv mon.csv --etiquette Attaque --normal Normal
"""
import argparse
import json
from pathlib import Path

import pandas as pd
import torch

import donnees
import experience

RESULTATS = Path(__file__).parent / "resultats"
MEMOIRES = [5, 10, 25, 50, 100]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--jeu", choices=list(donnees.CATALOGUE), help="un seul des quatre jeux")
    p.add_argument("--csv", help="votre propre fichier")
    p.add_argument("--etiquette", help="colonne qui contient le type d'attaque (avec --csv)")
    p.add_argument("--normal", nargs="+", default=["Normal"], help="étiquettes du trafic normal (avec --csv)")
    p.add_argument("--retirer", nargs="*", default=[], help="colonnes à ignorer : IP, ports, dates (avec --csv)")
    p.add_argument("--graines", type=int, default=5, help="nombre de répétitions")
    p.add_argument("--memoire", type=int, default=25, help="exemples gardés par classe")
    p.add_argument("--partie", choices=["une", "suite", "memoire"], help="une seule des trois expériences")
    p.add_argument("--rapide", action="store_true", help="une seule répétition, sans l'étude de la mémoire")
    a = p.parse_args()
    torch.set_num_threads(1)   # plus rapide pour de si petits réseaux

    if a.csv:
        if not a.etiquette:
            p.error("--csv demande aussi --etiquette")
        jeux = [donnees.charger_csv(a.csv, a.etiquette, a.normal, a.retirer, nom=Path(a.csv).stem)]
    else:
        noms = [a.jeu] if a.jeu else (["TON-IoT"] if a.rapide else list(donnees.CATALOGUE))
        jeux = [donnees.charger(n) for n in noms]

    RESULTATS.mkdir(exist_ok=True)
    graines = 1 if a.rapide else a.graines
    for jeu in jeux:
        print(f"\n{jeu.nom} : {len(jeu.classes) - 1} attaques, {jeu.X.shape[1]} mesures par échange")
        force = _force(jeu)
        if a.partie in (None, "une"):
            _enregistrer(jeu, "une_attaque",
                         [l for g in range(graines) for l in experience.une_attaque(jeu, g, force, a.memoire)])
        if a.partie in (None, "suite"):
            # Les ordres d'arrivée changent à chaque répétition : on en fait deux fois plus.
            _enregistrer(jeu, "a_la_suite",
                         [l for g in range(2 * graines) for l in experience.a_la_suite(jeu, g, force, a.memoire)])
        if a.partie == "memoire" or (a.partie is None and not a.rapide):
            lignes = []
            for m in MEMOIRES:
                for g in range(graines):
                    lignes += [{**l, "memoire": m} for l in experience.a_la_suite(jeu, g, force, m)]
            _enregistrer(jeu, "memoire", lignes)


def _force(jeu) -> float:
    """Le lambda d'EWC, choisi une fois par jeu puis gardé dans un fichier."""
    chemin = RESULTATS / f"{jeu.nom}_ewc.json"
    if not chemin.exists():
        force, notes = experience.regler_ewc(jeu)
        chemin.write_text(json.dumps({"force": force, "f1_reglage": notes}, indent=1))
    force = json.loads(chemin.read_text())["force"]
    print(f"  lambda d'EWC choisi sur les données de réglage : {force:g}")
    return force


def _enregistrer(jeu, nom, lignes):
    table = pd.DataFrame(lignes)
    table.round(4).to_csv(RESULTATS / f"{jeu.nom}_{nom}.csv", index=False, encoding="utf-8")
    derniere = table[table.etape == table.etape.max()]
    print(f"\n  {nom} : F1 moyen (%)")
    print(derniere.groupby("methode").f1.mean().sort_values(ascending=False).round(1).to_string())


if __name__ == "__main__":
    main()
