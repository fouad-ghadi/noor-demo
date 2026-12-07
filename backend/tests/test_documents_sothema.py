"""
Alignement sur les documents transmis par le laboratoire le 7 déc. 2026 :
méthode du CPA (objectifs F1 85 %, F2 90 %, liste « bonne fréquence »),
champs du formulaire « Nouveau contact » (civilité, fax) et export au format du tableau de création.
"""
import io
import zipfile

from app.services import activity_service
from tests.conftest import headers


def _last_full_month() -> str:
    return activity_service.available_periods()[1]


# ---------------------------------------------------------------------------
# CPA
# ---------------------------------------------------------------------------

def test_objectifs_cpa_du_laboratoire(client, users):
    a = client.get("/api/activity", headers=headers(users["salma"])).json()
    assert a["cpa_objectives"] == {"F1": 85, "F2": 90}
    row = a["rows"][0]
    assert row["good_frequency"] == row["f1_ok"] + row["f2_ok"]


def test_liste_bonne_frequence_coherente_avec_le_cpa(client, users):
    salma = users["salma"]
    period = _last_full_month()
    row = client.get(f"/api/activity?period={period}", headers=headers(salma)).json()["rows"][0]
    out = client.get(f"/api/activity/cpa-doctors?period={period}", headers=headers(salma)).json()
    doctors = out["doctors"]
    # Même ciblage et même « bonne fréquence » que le tableau
    assert len(doctors) == row["targeted"]
    assert sum(d["ok"] for d in doctors) == row["good_frequency"]
    assert sum(d["ok"] for d in doctors if d["frequency"] == "F1") == row["f1_ok"]
    # Les non conformes d'abord, et « ok » = visites >= attendues
    assert all(d["ok"] == (d["visits"] >= d["expected"]) for d in doctors)
    first_ok = next(i for i, d in enumerate(doctors) if d["ok"])
    assert not any(d["ok"] for d in doctors[:first_ok]) and all(d["ok"] for d in doctors[first_ok:])


def test_liste_bonne_frequence_respecte_les_droits(client, users):
    salma, hamza = users["salma"], users["hamza"]
    r = client.get(f"/api/activity/cpa-doctors?delegue_id={salma.id}", headers=headers(hamza))
    assert r.status_code == 403


def test_chatbot_cite_les_objectifs(db, users):
    from app.ai import crm_data

    result = crm_data.indicateurs_activite(db, users["salma"], mois="precedent")
    assert "objectif 85 %" in result.text and "objectif 90 %" in result.text


# ---------------------------------------------------------------------------
# Fiche médecin : civilité, fax, export du tableau de création
# ---------------------------------------------------------------------------

def test_civilite_deduite_du_prenom_dans_la_demo(client, users):
    doctors = client.get("/api/doctors", headers=headers(users["salma"])).json()
    assert {d["civility"] for d in doctors} == {"M", "Mme"}


def test_fax_lu_sur_la_carte():
    from app.ai.card_scanner import extract_fields

    fields, _ = extract_fields("Dr Leila Bennani\nCardiologue\nTél : 05 22 26 41 10\nFax : 05 22 26 41 11\nCasablanca")
    assert fields.phone == "05 22 26 41 10"
    assert fields.fax == "05 22 26 41 11"


def test_export_tableau_de_creation(client, users):
    admin = users["karim.bouzoubaa"]
    r = client.get("/api/doctor-requests/export.xlsx", headers=headers(admin))
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
    # Les 11 colonnes du modèle du laboratoire, dans l'ordre
    for header in ["Civilité (M / Mme)", "NOM", "PRÉNOM", "SPÉCIALITÉ", "EXERCICE", "POTENTIEL CABINET",
                   "VILLE", "TERRITOIRE", "TÉLÉPHONE", "ADRESSE", "ADRESSE MAIL"]:
        assert f">{header}<" in sheet
    assert "WAZZANI" in sheet.upper()


def test_export_d_une_seule_demande(client, users):
    from app.services import doctor_request_service

    admin = users["karim.bouzoubaa"]
    rows = client.get("/api/doctor-requests", headers=headers(admin)).json()
    req = rows[0]
    from app.database import SessionLocal

    with SessionLocal() as db:
        lines = doctor_request_service.creation_table_rows(db, admin, request_id=req["id"])
    assert len(lines) == 1 and lines[0][11] == req["id"]
    assert len(lines[0]) == len(doctor_request_service.CREATION_TABLE_HEADERS)


# ---------------------------------------------------------------------------
# Procédure NOOR dans le guide du chatbot
# ---------------------------------------------------------------------------

import pytest  # noqa: E402


@pytest.mark.parametrize("question, expected", [
    ("Avant quelle date dois-je saisir mon planning du mois prochain ?", "25"),
    ("Quand le ciblage est-il revu ?", "mi-décembre"),
    ("Comment exporter les demandes au format du tableau de création ?", "Tableau de création"),
])
def test_guide_procedure_noor(db, users, question, expected):
    from app.ai import rag_assistant
    from app.ai.schemas import AskRequest

    response = rag_assistant.answer(db, users["salma"], AskRequest(question=question))
    assert response.kind == "guide", (question, response.answer)
    assert expected in response.citations[0].passage, (question, response.citations[0].section)


def test_objectif_cpa_dans_les_chiffres(db, users):
    from app.ai import rag_assistant
    from app.ai.schemas import AskRequest

    response = rag_assistant.answer(db, users["salma"], AskRequest(question="Quel est l'objectif de CPA pour les médecins F2 ?"))
    assert response.kind == "donnees" and "objectif 90 %" in response.answer
