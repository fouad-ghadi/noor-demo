"""
Tests des questions de la démonstration du chatbot (retour du laboratoire, 5 déc. 2026).

Le laboratoire veut voir quatre questions, plus une analyse du CPA :
  1. une question produit, avec accès au passage du document utilisé ;
  2. une question pratique sur l'utilisation de NOOR ;
  3. une question sur le CPA du délégué ;
  4. une question dont la réponse est absente des documents (refus clair, rien d'inventé) ;
  5. l'analyse du CPA : la liste des médecins non conformes au ciblage (pas vus, ou pas assez souvent).

Tout est testé SANS clé API (le site en ligne n'en a pas) : ce sont les règles et les calculs de NOOR.
Les chiffres attendus sont recalculés ici de façon indépendante (requêtes directes sur les visites),
puis comparés à ceux de la page Statistiques (activity_service) et à la réponse de l'assistant.

Lancer (dans le dossier backend) :   python -m pytest tests/test_chatbot_demo.py
"""
import re
from collections import Counter
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.ai import crm_data, rag_assistant
from app.ai.schemas import AskRequest
from app.models import Doctor, User, Visit
from app.models.enums import Frequency, Role, VisitStatus
from app.services import activity_service
from app.services.dates import month_bounds, now, period_label, period_of, previous_periods

from .test_assistant import _text, _tool_use, fake_claude  # noqa: F401  (fixture réutilisée)

DELEGUES = ["youssef", "salma", "hamza", "imane"]


def ask(db, user, question):
    return rag_assistant.answer(db, user, AskRequest(question=question))


def last_month() -> str:
    """Dernier mois complet, ex. « 2026-11 »."""
    return previous_periods(period_of(now().date()), 2)[0]


def month_name(period: str) -> str:
    """« 2026-11 » → « novembre »."""
    return period_label(period).split()[0]


def non_conformes_attendus(db, delegue: User, period: str, frequence: Frequency | None) -> set[int]:
    """
    Calcul INDÉPENDANT (sans activity_service) : médecins ciblés du délégué qui ont eu moins de
    visites réalisées dans le mois que leur fréquence (F1 : 1, F2 : 2).
    """
    first, last = activity_service.period_range(period)
    start = datetime.combine(first, datetime.min.time())
    end = datetime.combine(last + timedelta(days=1), datetime.min.time())
    done = Counter(v.doctor_id for v in db.scalars(select(Visit).where(
        Visit.delegue_id == delegue.id, Visit.status == VisitStatus.REALISEE,
        Visit.actual_at >= start, Visit.actual_at < end)))
    need = {Frequency.F1: 1, Frequency.F2: 2}
    doctors = db.scalars(select(Doctor).where(Doctor.delegue_id == delegue.id, Doctor.frequency.isnot(None)))
    return {d.id for d in doctors
            if (frequence is None or d.frequency == frequence) and done[d.id] < need[Frequency(d.frequency)]}


# ---------------------------------------------------------------------------
# 1. Question produit : réponse tirée du RCP, avec le passage du document
# ---------------------------------------------------------------------------

def test_question_produit_avec_passage_du_document(db, users):
    response = ask(db, users["youssef"], "Peut-on donner Amoxira à un enfant de moins de 6 ans ?")
    assert response.kind == "produit" and not response.refused
    assert response.citations, "une réponse produit cite toujours sa source"
    rcp = (rag_assistant.DOCS_DIR / "Amoxira" / "rcp_Amoxira.md").read_text(encoding="utf-8")
    sections = [c.section for c in response.citations]
    assert "Posologie et mode d'administration" in sections
    for c in response.citations:
        assert c.document_title.startswith("RCP — Amoxira")
        assert c.passage and c.passage in rcp            # la section complète, mot pour mot
        for sentence in re.split(r"(?<=[.!?])\s+", c.excerpt):
            assert sentence in c.passage                 # l'extrait (surligné) vient bien de cette section
        assert c.excerpt in response.answer              # et la réponse ne dit rien d'autre que l'extrait
    assert "moins de 6 ans" in response.answer and "poudre pour suspension buvable" in response.answer


@pytest.mark.parametrize("question", [
    "Quelles sont les contre-indications de Cardiovex ?",
    "Amoxira est-il autorisé pendant la grossesse ?",
    "Posologie de Calmapyr chez l'enfant ?",
])
def test_autres_questions_produit_citees(db, users, question):
    response = ask(db, users["salma"], question)
    assert response.kind == "produit" and not response.refused
    assert all(c.passage and c.excerpt.split(". ")[0] in c.passage for c in response.citations)


# ---------------------------------------------------------------------------
# 2. Question pratique sur NOOR : réponse du guide d'utilisation, avec sa section
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("question, section", [
    ("Comment remplir ma semaine ?", "Remplir ma semaine automatiquement"),
    ("Comment rédiger le compte-rendu d'une visite ?", "Rédiger le compte-rendu d'une visite"),
    ("Comment est calculé le CPA ?", "Comprendre les statistiques"),
])
def test_question_pratique_sur_noor(db, users, question, section):
    response = ask(db, users["youssef"], question)
    assert response.kind == "guide" and not response.refused
    assert response.citations[0].section.startswith(section)
    assert response.citations[0].passage and response.citations[0].excerpt in response.citations[0].passage


# ---------------------------------------------------------------------------
# 3. « Quel est mon CPA ? » : les chiffres de la page Statistiques, mois en cours + dernier mois complet
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("login", DELEGUES)
def test_quel_est_mon_cpa(db, users, login):
    user = users[login]
    response = ask(db, user, "Quel est mon CPA ?")
    assert response.kind == "donnees" and not response.refused
    current = activity_service.delegue_activity(db, user)
    previous = activity_service.delegue_activity(db, user, last_month())
    assert response.answer.startswith(f"Votre CPA est de {crm_data.fmt_pct(current.cpa_pct)}")
    # Rappel du dernier mois complet (le mois en cours est forcément bas en début de mois)
    assert f"({period_label(last_month())}), le CPA était de {crm_data.fmt_pct(previous.cpa_pct)}" in response.answer
    assert f"CPA F1 {crm_data.fmt_pct(previous.cpa_f1_pct)} ({previous.f1_ok} sur {previous.targeted_f1})" in response.answer
    # Et la piste pour aller plus loin
    assert f"ne sont pas conformes en {month_name(last_month())}" in response.answer


def test_cpa_d_un_mois_nomme(db, users):
    period = last_month()
    response = ask(db, users["hamza"], f"Quel était mon CPA en {month_name(period)} ?")
    row = activity_service.delegue_activity(db, users["hamza"], period)
    assert response.answer.startswith(f"Votre CPA est de {crm_data.fmt_pct(row.cpa_pct)} en {period_label(period)}")
    assert response.citations[0].link == f"/statistiques?mois={period}"


# ---------------------------------------------------------------------------
# 4. Réponse absente des documents : refus clair, aucune source inventée
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("question", [
    "Quel est le prix d'Amoxira ?",
    "Amoxira est-il remboursé par la CNSS ?",
    "Quel est le prix public de Cardiovex ?",
])
def test_question_produit_hors_documents(db, users, question):
    response = ask(db, users["youssef"], question)
    assert response.refused and response.citations == []
    assert response.answer.startswith("Je ne trouve pas cette information dans les documents validés")
    assert "plutôt que d'inventer" in response.answer
    assert not re.search(r"\d", response.answer)  # aucun chiffre (prix, taux...) inventé


@pytest.mark.parametrize("question", [
    "Qui a gagné la coupe du monde ?",      # « coupe » trouvait la section « hors connexion » du guide
    "Quelle est la météo demain à Casablanca ?",
    "Quel est le meilleur restaurant de Rabat ?",
])
def test_question_hors_sujet(db, users, question):
    response = ask(db, users["salma"], question)
    assert response.refused and response.citations == []
    assert response.answer == rag_assistant.REFUSAL_GENERAL


def test_refus_produit_dit_ce_que_le_document_contient(db, users):
    response = ask(db, users["youssef"], "Quel est le prix d'Amoxira ?")
    assert "posologie et mode d'administration" in response.answer and "contre-indications" in response.answer


# ---------------------------------------------------------------------------
# 5. Analyse du CPA : médecins non conformes au ciblage
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("login", DELEGUES)
@pytest.mark.parametrize("freq", ["F1", "F2"])
def test_medecins_non_conformes(db, users, login, freq):
    user = users[login]
    period = last_month()
    response = ask(db, user, f"Quels médecins {freq} ne sont pas conformes en {month_name(period)} ?")
    assert response.kind == "donnees" and not response.refused

    expected = non_conformes_attendus(db, user, period, Frequency(freq))
    row = activity_service.delegue_activity(db, user, period)
    ok, total, pct = ((row.f1_ok, row.targeted_f1, row.cpa_f1_pct) if freq == "F1"
                      else (row.f2_ok, row.targeted_f2, row.cpa_f2_pct))
    # Même CPA que la page Statistiques, et conformes + non conformes = ciblés
    assert ok + len(expected) == total
    assert response.answer.startswith(f"Votre CPA {freq} en {period_label(period)} (mois complet) est de {crm_data.fmt_pct(pct)}")
    assert f"Vérification : {ok} conformes + {len(expected)} non conformes = {total} ciblés." in response.answer
    # La liste contient exactement les médecins attendus, chacun avec un lien vers sa fiche
    listed = {int(item.link.rsplit("/", 1)[1]) for item in response.items if item.link}
    assert listed == expected
    for item in response.items:
        d = db.get(Doctor, int(item.link.rsplit("/", 1)[1]))
        assert d.delegue_id == user.id and d.frequency == freq and item.text.startswith(d.full_name)
        assert re.search(r"\(prévu [12], réalisé [01]\)", item.detail)


def test_analyse_explique_les_causes(db, users):
    """Les causes (planning du mois) couvrent chaque médecin non conforme, et les A sont en tête."""
    user = users["hamza"]
    result = crm_data.analyse_cpa(db, user, mois=last_month(), frequence="tous")
    data = result.data
    assert sum(data["causes"].values()) == data["non_conformes"] > 0
    assert data["jamais_visites"] + data["vus_moins_que_prevu"] == data["non_conformes"]
    segments = [m["segment"] for m in data["medecins"]]
    assert segments == sorted(segments)  # A, puis B, puis C
    assert "Pourquoi ? D'après le planning" in result.text


def test_exemple_du_laboratoire(db, users):
    """« Mon CPA F1 est de 85 %, liste les médecins non conformes à mon ciblage » (formulation libre)."""
    response = ask(db, users["youssef"], "Mon CPA F1 est de 85 %, liste les médecins non conformes à mon ciblage")
    row = activity_service.delegue_activity(db, users["youssef"], last_month())
    assert response.answer.startswith(f"Votre CPA F1 en {period_label(last_month())}")
    assert crm_data.fmt_pct(row.cpa_f1_pct) in response.answer
    assert len(response.items) == row.targeted_f1 - row.f1_ok


@pytest.mark.parametrize("question", [
    "Pourquoi mon CPA est bas ?",
    "Analyse mon CPA",
    "Quels médecins n'ont pas été visités à la fréquence prévue ?",
    "Liste les médecins non conformes à mon ciblage",
])
def test_aiguillage_vers_l_analyse(db, users, question):
    response = ask(db, users["salma"], question)
    assert response.kind == "donnees" and response.citations[0].section.startswith("CPA")


def test_mois_passe_nomme_bascule_sur_l_analyse(db, users):
    period = last_month()
    response = ask(db, users["salma"], f"Quels médecins F2 n'ai-je pas vus en {month_name(period)} ?")
    assert response.answer.startswith(f"Votre CPA F2 en {period_label(period)}")


def test_analyse_du_mois_en_cours(db, users):
    response = ask(db, users["imane"], "Quels médecins F1 ne sont pas conformes ce mois-ci ?")
    assert "(mois en cours, à date du" in response.answer
    expected = non_conformes_attendus(db, users["imane"], period_of(now().date()), Frequency.F1)
    assert len(response.items) == len(expected)


def test_superviseur_analyse_un_delegue(db, users):
    nadia = users["nadia"]
    assert nadia.role == Role.SUPERVISEUR
    response = ask(db, nadia, f"Analyse le CPA F1 de Youssef en {month_name(last_month())}")
    row = activity_service.delegue_activity(db, users["youssef"], last_month())
    assert response.answer.startswith(f"Le CPA F1 de Youssef El Idrissi en {period_label(last_month())}")
    assert crm_data.fmt_pct(row.cpa_f1_pct) in response.answer
    assert len(response.items) == row.targeted_f1 - row.f1_ok


def test_un_delegue_ne_peut_pas_analyser_un_collegue(db, users):
    response = ask(db, users["hamza"], "Liste les médecins non conformes de Salma")
    assert response.refused and response.items == []


def test_mois_hors_donnees(db, users):
    # Plus de 6 mois en arrière : refus expliqué, pas de chiffre inventé
    old = previous_periods(period_of(now().date()), 8)[0]
    with pytest.raises(crm_data.ToolError):
        crm_data.analyse_cpa(db, users["hamza"], mois=old)


def test_parse_month():
    current = period_of(now().date())
    assert crm_data.parse_month("ce mois-ci") == current
    assert crm_data.parse_month("le mois dernier") == previous_periods(current, 2)[0]
    assert crm_data.parse_month(f"en {month_name(last_month())}") == last_month()
    assert crm_data.parse_month("mais encore") is None      # « mais » n'est pas « mai »
    assert crm_data.parse_month("Quel est mon CPA ?") is None


# ---------------------------------------------------------------------------
# Avec Claude (simulé) : la liste vient toujours du calcul de NOOR
# ---------------------------------------------------------------------------

def test_claude_analyse_cpa_garde_la_liste_calculee(db, users, fake_claude):  # noqa: F811
    fake_claude.script = [_tool_use("analyse_cpa", {"mois": last_month(), "frequence": "F1", "delegue": ""}),
                          _text("Voici l'analyse de votre CPA F1.")]
    response = ask(db, users["youssef"], "Quels médecins F1 ne sont pas conformes ?")
    assert response.answer == "Voici l'analyse de votre CPA F1."
    row = activity_service.delegue_activity(db, users["youssef"], last_month())
    assert len(response.items) == row.targeted_f1 - row.f1_ok


# ---------------------------------------------------------------------------
# Route HTTP : le panneau reçoit le passage et la liste
# ---------------------------------------------------------------------------

def test_route_api_passage_et_liste(client, users):
    h = {"X-User-Id": str(users["youssef"].id)}
    r = client.post("/api/ai/assistant/ask", json={"question": "Posologie d'Amoxira ?"}, headers=h).json()
    assert r["citations"][0]["passage"]
    r = client.post("/api/ai/assistant/ask",
                    json={"question": f"Quels médecins F1 ne sont pas conformes en {month_name(last_month())} ?"},
                    headers=h).json()
    assert r["items"] and r["items"][0]["link"].startswith("/medecins/") and r["items"][0]["detail"]
