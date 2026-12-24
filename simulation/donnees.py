"""Chargement des jeux de données.

Quatre jeux publics sont prêts à l'emploi, et `charger_csv` accepte n'importe
quel autre fichier CSV où chaque ligne est un échange réseau et où une colonne
donne le type d'attaque.

Trois précautions, pour que les scores veuillent dire quelque chose :
  1. on retire ce qui identifie la machine ou l'heure (adresses IP, ports,
     horodatages...) : le modèle apprendrait le banc d'essai, pas l'attaque ;
  2. on supprime les lignes identiques AVANT de séparer entraînement et test,
     sinon le même exemple se retrouverait des deux côtés ;
  3. la mise à l'échelle est calculée plus tard, sur les classes de départ
     seulement (voir `experience.py`) : le modèle ne « voit » pas l'avenir.
"""
from __future__ import annotations

import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

DOSSIER = Path(__file__).parent / "donnees"
HF = "https://huggingface.co/datasets"

# Pour chaque jeu : où le trouver, quelle colonne contient l'attaque, quelles
# étiquettes désignent du trafic normal, et quelles colonnes retirer.
CATALOGUE = {
    "UNSW-NB15": {
        "url": f"{HF}/Mouwiya/UNSW-NB15/resolve/main/UNSW_NB15_training-set.csv",
        "fichier": "unsw.csv",
        "etiquette": "attack_cat",
        "normal": ["Normal"],
        "retirer": ["id", "label", "stcpb", "dtcpb"],
    },
    "TON-IoT": {
        "url": f"{HF}/codymlewis/TON_IoT_network/resolve/main/train_test_network.csv",
        "fichier": "ton.csv",
        "etiquette": "type",
        "normal": ["normal"],
        "retirer": ["label", "src_ip", "dst_ip", "src_port", "dst_port", "dns_query",
                    "ssl_subject", "ssl_issuer", "http_uri", "http_user_agent",
                    "weird_name", "weird_addl", "weird_notice"],
    },
    "Edge-IIoT": {
        "url": f"{HF}/Sunayanajagadesh/ML_EdgeIIoT_dataset/resolve/main/ML-EdgeIIoT-dataset.csv",
        "fichier": "edge.csv",
        "etiquette": "Attack_type",
        "normal": ["Normal"],
        "retirer": ["Attack_label", "frame.time", "ip.src_host", "ip.dst_host",
                    "arp.dst.proto_ipv4", "arp.src.proto_ipv4", "http.file_data",
                    "http.request.uri.query", "http.referer", "http.request.full_uri",
                    "tcp.options", "tcp.payload", "tcp.srcport", "tcp.dstport", "udp.port",
                    "tcp.checksum", "icmp.checksum", "icmp.seq_le", "tcp.ack_raw",
                    "icmp.transmit_timestamp", "udp.stream", "dns.qry.name", "mqtt.msg",
                    "mqtt.topic"],
    },
    # Mesures extraites des mêmes captures réseau qu'IoT-NID, le jeu de l'article 2.
    "IoTID20": {
        "url": f"{HF}/maruuf/iotid20_dataset/resolve/main/iotid20_dataset.csv",
        "fichier": "iotid20.csv",
        "etiquette": "Label",
        "normal": ["Normal"],
        "retirer": ["Dst_Port"],
    },
}


@dataclass
class Jeu:
    """Un jeu de données prêt à l'emploi. La classe 0 est toujours « Normal »."""
    nom: str
    X: np.ndarray          # une ligne par échange, une colonne par mesure
    y: np.ndarray          # numéro de la classe
    classes: list[str]     # nom de chaque classe
    colonnes: list[str]    # nom de chaque mesure


def telecharger(nom: str) -> Path:
    """Télécharge le jeu une seule fois, puis le garde dans `donnees/`."""
    info = CATALOGUE[nom]
    chemin = DOSSIER / info["fichier"]
    if not chemin.exists():
        print(f"Téléchargement de {nom}...")
        DOSSIER.mkdir(exist_ok=True)
        contenu = urllib.request.urlopen(info["url"], timeout=300).read()
        chemin.write_bytes(contenu)
    return chemin


def charger(nom: str, **options) -> Jeu:
    """Charge un des quatre jeux du catalogue."""
    info = CATALOGUE[nom]
    return charger_csv(telecharger(nom), info["etiquette"], info["normal"],
                       info["retirer"], nom=nom, **options)


def charger_csv(chemin, etiquette: str, normal: list[str], retirer: list[str] = (),
                nom: str = "Mes données", minimum: int = 300, maximum: int = 6000,
                graine: int = 0) -> Jeu:
    """Transforme un CSV en `Jeu`.

    `minimum` : une attaque avec moins d'exemples distincts est ignorée.
    `maximum` : au-delà, on tire des exemples au hasard, pour aller vite.
    """
    df = pd.read_csv(chemin, low_memory=False)
    if etiquette not in df.columns:
        raise ValueError(f"Colonne « {etiquette} » introuvable. Colonnes : {list(df.columns)}")
    df = df.dropna(subset=[etiquette])
    etiquettes = df[etiquette].astype(str).str.strip()
    absents = [n for n in normal if n not in set(etiquettes)]
    if absents:
        raise ValueError(f"Étiquette normale {absents} introuvable. Présentes : {sorted(set(etiquettes))}")
    etiquettes = etiquettes.where(~etiquettes.isin(normal), "Normal")
    X = _en_nombres(df.drop(columns=[etiquette, *[c for c in retirer if c in df.columns]]))

    # Une ligne identique dans la même classe n'apporte rien : on n'en garde qu'une.
    garder = ~pd.concat([X, etiquettes.rename("_classe")], axis=1).duplicated()
    X, etiquettes = X[garder], etiquettes[garder]

    comptes = etiquettes.value_counts()
    if comptes.get("Normal", 0) < minimum:
        raise ValueError(f"Il faut au moins {minimum} exemples normaux distincts.")
    attaques = [c for c in comptes.index if c != "Normal" and comptes[c] >= minimum]
    classes = ["Normal", *sorted(attaques, key=str.lower)]

    alea = np.random.default_rng(graine)
    lignes, y = [], []
    for numero, classe in enumerate(classes):
        positions = np.flatnonzero(etiquettes.to_numpy() == classe)
        positions = alea.permutation(positions)[:maximum]
        lignes.append(positions)
        y.append(np.full(len(positions), numero))
    lignes = np.concatenate(lignes)
    return Jeu(nom, X.to_numpy(np.float32)[lignes], np.concatenate(y), classes, list(X.columns))


def _en_nombres(df: pd.DataFrame, modalites: int = 8) -> pd.DataFrame:
    """Nombres : échelle logarithmique. Texte : une colonne 0/1 par valeur fréquente."""
    colonnes = {}
    for nom in df.columns:
        serie = df[nom]
        if not pd.api.types.is_numeric_dtype(serie):
            essai = pd.to_numeric(serie, errors="coerce")
            if essai.notna().mean() < 0.95:
                for valeur in serie.value_counts().index[:modalites]:
                    colonnes[f"{nom}={valeur}"] = (serie == valeur).astype(np.float32)
                continue
            serie = essai
        v = serie.replace([np.inf, -np.inf], np.nan).fillna(0).astype(float)
        colonnes[nom] = np.sign(v) * np.log1p(np.abs(v))
    X = pd.DataFrame(colonnes, index=df.index).round(4)
    return X.loc[:, X.nunique() > 1]  # une colonne constante ne sert à rien
