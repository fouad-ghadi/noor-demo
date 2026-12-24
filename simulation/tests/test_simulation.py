"""Vérifie que chaque méthode fait bien ce que le rapport en dit."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import torch

sys.path.insert(0, str(Path(__file__).parents[1]))
import donnees
import experience
from methodes import EWC, FT, METHODES, BiC, FTMem, Reseau, depuis_zero, fixer_le_hasard


@pytest.fixture(scope="module")
def jeu():
    """Cinq nuages de points bien séparés : un problème facile, sans ambiguïté."""
    alea = np.random.default_rng(0)
    centres = alea.normal(0, 3, (5, 10))
    X = np.concatenate([alea.normal(c, 1, (800, 10)) for c in centres]).astype(np.float32)
    return donnees.Jeu("test", X, np.repeat(range(5), 800), ["Normal", "a", "b", "c", "d"], list("abcdefghij"))


@pytest.fixture
def depart(jeu):
    """Modèle formé sur quatre classes, prêt à recevoir la cinquième."""
    fixer_le_hasard(0)
    partage = experience.Partage(jeu, 0)
    partage.preparer([0, 1, 2, 3])
    X, y = partage.prendre("entrainement", [0, 1, 2, 3])
    X_nouveau, _ = partage.prendre("entrainement", [4])
    return partage, depuis_zero(X, y, 4, epoques=10), X, y, X_nouveau


def f1(modele, partage):
    return experience.evaluer(modele.scores, partage, [0, 1, 2, 3, 4])


def test_ajouter_une_classe_ne_change_pas_les_anciens_scores():
    reseau, x = Reseau(10, 4), torch.randn(6, 10)
    avant = reseau(x)
    reseau.ajouter_une_classe()
    assert reseau(x).shape == (6, 5)
    assert torch.allclose(reseau(x)[:, :4], avant)


def test_entrainement_reglage_et_test_sont_separes(jeu):
    parts = experience.Partage(jeu, 0).parts
    toutes = np.concatenate([l for p in parts.values() for l in p.values()])
    assert len(toutes) == len(np.unique(toutes))


def test_la_mise_a_l_echelle_ignore_la_nouvelle_classe(jeu):
    partage = experience.Partage(jeu, 0)
    partage.preparer([0, 1])
    X, _ = partage.prendre("entrainement", [0, 1])
    assert torch.allclose(X.mean(0), torch.zeros(10), atol=0.05)


def test_ft_oublie_et_les_autres_beaucoup_moins(depart):
    partage, base, X, y, X_nouveau = depart
    notes = {}
    for nom, classe in METHODES.items():
        fixer_le_hasard(0)
        modele = classe(memoire=25, epoques=20)
        modele.demarrer(base, X, y)
        modele.apprendre(X_nouveau, 4)
        notes[nom] = f1(modele, partage)["f1_anciennes"]
    assert notes["FT"] < 60
    assert all(notes[n] > 85 for n in ("FT-Mem", "EWC", "EEIL", "BiC")), notes


def test_la_memoire_garde_le_bon_nombre_d_exemples(depart):
    _, base, X, y, X_nouveau = depart
    modele = FTMem(memoire=7, epoques=1)
    modele.demarrer(base, X, y)
    modele.apprendre(X_nouveau, 4)
    assert modele.memoire_y.bincount().tolist() == [7] * 5
    # Ce sont de vrais exemples d'entraînement, sans répétition.
    assert len(modele.memoire_X.unique(dim=0)) == 35


def test_ft_n_a_pas_de_memoire(depart):
    _, base, X, y, _ = depart
    modele = FT()
    modele.demarrer(base, X, y)
    assert modele.memoire_X is None


def test_ewc_retient_les_poids_importants(depart):
    _, base, X, y, X_nouveau = depart
    ecarts = []
    for force in (0, 1e5):
        fixer_le_hasard(0)
        modele = EWC(force=force, memoire=25, epoques=10)
        modele.demarrer(base, X, y)
        importance, repere = modele.importance, modele.repere
        modele.apprendre(X_nouveau, 4)
        ecarts.append(sum((importance[n] * (p[:len(repere[n])] - repere[n]) ** 2).sum().item()
                          for n, p in modele.reseau.named_parameters()))
    assert ecarts[1] < ecarts[0] / 10


def test_l_importance_d_ewc_est_bien_la_moyenne_des_derivees_au_carre():
    """Compare au calcul à la main sur la sortie : dérivée = (p - cible) * activation."""
    fixer_le_hasard(0)
    X, y = torch.randn(20, 10), torch.randint(0, 3, (20,))
    modele = EWC(memoire=2)
    modele.reseau = Reseau(10, 3)
    modele._mesurer_l_importance(X, y)
    with torch.no_grad():
        a = modele.reseau.corps(X)
        ecart = torch.softmax(modele.reseau.tete(a), 1) - torch.eye(3)[y]
        attendu = ((ecart[:, :, None] * a[:, None, :]) ** 2).mean(0)
    assert torch.allclose(modele.importance["tete.weight"], attendu, atol=1e-6)


def test_bic_ne_corrige_que_la_nouvelle_classe(depart):
    _, base, X, y, X_nouveau = depart
    modele = BiC(memoire=25, epoques=5)
    modele.demarrer(base, X, y)
    modele.apprendre(X_nouveau, 4)
    assert modele.alpha[:4].tolist() == [1] * 4 and modele.beta[:4].tolist() == [0] * 4
    assert modele.alpha[4] != 1 or modele.beta[4] != 0


def test_meme_graine_memes_resultats(jeu):
    def lancer():
        lignes = experience.a_la_suite(jeu, 3, 10, methodes=("EWC", "BiC"))
        return [(l["methode"], l["f1"]) for l in lignes]
    assert lancer() == lancer()


def test_charger_un_csv_quelconque(tmp_path):
    alea = np.random.default_rng(0)
    n = 1200
    df = pd.DataFrame({"octets": alea.permutation(n), "ip": "10.0.0.1",
                       "proto": alea.choice(["tcp", "udp"], n), "vide": 3,
                       "type": ["ok"] * 500 + ["dos"] * 500 + ["rare"] * 200})
    df = pd.concat([df, df.iloc[:50]])            # 50 doublons exacts
    df.to_csv(tmp_path / "a.csv", index=False)
    jeu = donnees.charger_csv(tmp_path / "a.csv", "type", ["ok"], ["ip"])
    assert jeu.classes == ["Normal", "dos"]       # « rare » a moins de 300 exemples
    assert jeu.colonnes == ["octets", "proto=tcp", "proto=udp"] or \
           jeu.colonnes == ["octets", "proto=udp", "proto=tcp"]
    assert (jeu.y == 0).sum() == len(df.iloc[:500].drop_duplicates())
    with pytest.raises(ValueError, match="introuvable"):
        donnees.charger_csv(tmp_path / "a.csv", "absente", ["ok"])
