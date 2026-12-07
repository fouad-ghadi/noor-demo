"""
Demandes de fiches médecins : le délégué soumet, l'administrateur CRM valide
(retour du laboratoire partenaire du 5 déc. 2026).

Vérifie : rien n'est créé tant que l'administrateur n'a pas décidé, droits d'accès,
comparaison champ par champ avec les doublons, création / mise à jour / refus avec motif.
"""
from sqlalchemy import func, select

from tests.conftest import headers

CARD_ELAMRANI = ("Dr Mohamed ELAMRANI\nCardiologue\nCabinet de cardiologie Zerktouni\n45, Bd Zerktouni\n"
                 "Maârif - Casablanca\nTél : +212 522-251478\nGSM : 06 61 90 12 34")

NEW_DOCTOR = {
    "first_name": "Nadia", "last_name": "Lamrini", "specialty": "Endocrinologue", "practice_type": "cabinet",
    "address": "12, Rue Ibnou Mounir", "city": "Casablanca", "district": "Maârif", "phone": "05 22 98 76 54",
    "segment": "B", "source": "carte_de_visite",
}


def _admin(users):
    return users["karim.bouzoubaa"]


def _doctor_count(db):
    from app.models import Doctor

    db.expire_all()
    return db.scalar(select(func.count(Doctor.id)))


def _submit(client, user, doctor, **extra):
    r = client.post("/api/doctor-requests", json={"doctor": doctor, **extra}, headers=headers(user))
    assert r.status_code == 201, r.text
    return r.json()


def _seeded(client, users, name):
    rows = client.get("/api/doctor-requests", headers=headers(_admin(users))).json()
    return next(r for r in rows if r["doctor_name"] == name)


# ---------------------------------------------------------------------------
# Compte administrateur et données de démo
# ---------------------------------------------------------------------------

def test_compte_admin_crm_dans_la_demo(client):
    users = client.get("/api/users").json()
    admins = [u for u in users if u["role"] == "admin_crm"]
    assert len(admins) == 1
    r = client.post("/api/auth/login", json={"email": admins[0]["email"], "password": "demo"})
    assert r.status_code == 200 and r.json()["role"] == "admin_crm"


def test_ensure_admin_crm_ne_cree_pas_de_doublon(client):
    from app.services import user_service

    user_service.ensure_admin_crm()
    user_service.ensure_admin_crm()
    assert sum(u["role"] == "admin_crm" for u in client.get("/api/users").json()) == 1


def test_file_de_demo_admin(client, users):
    rows = client.get("/api/doctor-requests", headers=headers(_admin(users))).json()
    statuses = [r["status"] for r in rows]
    # En attente d'abord, puis les demandes traitées
    assert statuses[:2] == ["en_attente", "en_attente"]
    assert {"validee", "refusee"} <= set(statuses)
    refused = next(r for r in rows if r["status"] == "refusee")
    assert refused["rejection_reason"] and "Dr Dr" not in refused["rejection_reason"]


def test_admin_voit_toutes_les_fiches(client, users):
    """L'administrateur voit les médecins de tous les délégués (lecture)."""
    team = client.get("/api/users/team", headers=headers(_admin(users))).json()
    assert len(team) == 4 and all(u["role"] == "delegue" for u in team)


# ---------------------------------------------------------------------------
# Côté délégué
# ---------------------------------------------------------------------------

def test_soumettre_ne_cree_aucune_fiche(client, db, users):
    youssef = users["youssef.elidrissi"]
    card = client.post("/api/ai/card-scanner", json={"raw_text": CARD_ELAMRANI}, headers=headers(youssef)).json()
    fields = {k: v for k, v in card["doctor"].items() if v is not None} | {"segment": "B", "source": "carte_de_visite"}
    before = _doctor_count(db)

    req = _submit(client, youssef, fields, raw_text=card["raw_text"], message="Vu au cabinet ce matin")
    assert req["status"] == "en_attente" and req["doctor_id"] is None
    assert req["source"] == "carte_de_visite" and req["message"] == "Vu au cabinet ce matin"
    assert _doctor_count(db) == before  # rien n'est créé avant la validation

    mine = client.get("/api/doctor-requests", headers=headers(youssef)).json()
    assert req["id"] in [r["id"] for r in mine]
    assert all(r["delegue_id"] == youssef.id for r in mine)
    # Un collègue ne voit pas cette demande
    salma = users["salma.berrada"]
    assert req["id"] not in [r["id"] for r in client.get("/api/doctor-requests", headers=headers(salma)).json()]
    assert client.get(f"/api/doctor-requests/{req['id']}", headers=headers(salma)).status_code == 403
    # Le délégué voit sa demande, sans la comparaison réservée à l'administrateur
    detail = client.get(f"/api/doctor-requests/{req['id']}", headers=headers(youssef)).json()
    assert detail["candidates"] == []


def test_seul_un_delegue_soumet(client, users):
    for login in ("nadia.tazi", "karim.bouzoubaa"):
        r = client.post("/api/doctor-requests", json={"doctor": NEW_DOCTOR}, headers=headers(users[login]))
        assert r.status_code == 403


def test_seul_l_admin_decide(client, users):
    youssef = users["youssef.elidrissi"]
    req = _submit(client, youssef, NEW_DOCTOR | {"first_name": "Samira"})
    for login in ("youssef.elidrissi", "nadia.tazi"):
        h = headers(users[login])
        assert client.post(f"/api/doctor-requests/{req['id']}/create", headers=h).status_code == 403
        assert client.post(f"/api/doctor-requests/{req['id']}/reject", json={"reason": "non"}, headers=h).status_code == 403


# ---------------------------------------------------------------------------
# Côté administrateur
# ---------------------------------------------------------------------------

def test_comparaison_avec_le_doublon(client, users):
    req = _seeded(client, users, "Dr Youssef Wazzani")
    assert req["possible_duplicates"] >= 1
    detail = client.get(f"/api/doctor-requests/{req['id']}", headers=headers(_admin(users))).json()
    best = detail["candidates"][0]
    assert best["doctor_name"] == "Dr Youssef Ouazzani" and best["level"] == "tres_probable"
    rows = {r["field"]: r for r in best["comparison"]}
    # Graphie de la base gardée par défaut, établissement ajouté, téléphone identique
    assert rows["last_name"]["action"] == "orthographe" and not rows["last_name"]["selected"]
    assert rows["establishment"]["action"] == "ajout" and rows["establishment"]["selected"]
    assert rows["phone"]["action"] == "identique"
    # Type d'exercice différent : proposé mais pas coché d'office (valeur par défaut du formulaire)
    if "practice_type" in rows and rows["practice_type"]["action"] == "remplacement":
        assert not rows["practice_type"]["selected"]


def test_creation_dans_le_portefeuille_du_delegue(client, db, users):
    youssef = users["youssef.elidrissi"]
    req = _submit(client, youssef, NEW_DOCTOR)
    before = _doctor_count(db)
    r = client.post(f"/api/doctor-requests/{req['id']}/create", headers=headers(_admin(users)))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "validee" and out["decision"] == "creation" and out["reviewer_name"] == "Karim Bouzoubaa"
    assert _doctor_count(db) == before + 1
    doctor = client.get(f"/api/doctors/{out['doctor_id']}", headers=headers(youssef)).json()
    assert doctor["delegue_id"] == youssef.id and doctor["source"] == "carte_de_visite"
    assert doctor["last_name"] == "Lamrini" and doctor["territory"]
    # Une demande traitée ne peut pas l'être une deuxième fois
    assert client.post(f"/api/doctor-requests/{req['id']}/create", headers=headers(_admin(users))).status_code == 409


def test_mise_a_jour_champ_par_champ(client, db, users):
    req = _seeded(client, users, "Dr Saïd Ettahiri")
    admin = _admin(users)
    detail = client.get(f"/api/doctor-requests/{req['id']}", headers=headers(admin)).json()
    target = detail["candidates"][0]
    assert target["doctor_name"] == "Dr Said Tahiri"
    selectable = [r["field"] for r in target["comparison"] if r["action"] != "identique"]
    assert "email" in selectable

    # Champ inconnu ou aucun champ : refusé
    bad = client.post(f"/api/doctor-requests/{req['id']}/update",
                      json={"doctor_id": target["doctor_id"], "fields": ["segment"]}, headers=headers(admin))
    assert bad.status_code == 400
    empty = client.post(f"/api/doctor-requests/{req['id']}/update",
                        json={"doctor_id": target["doctor_id"], "fields": []}, headers=headers(admin))
    assert empty.status_code == 400

    r = client.post(f"/api/doctor-requests/{req['id']}/update",
                    json={"doctor_id": target["doctor_id"], "fields": ["email"]}, headers=headers(admin))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["decision"] == "mise_a_jour" and out["doctor_id"] == target["doctor_id"]
    assert [c["label"] for c in out["applied_changes"]] == ["E-mail"]

    hamza = users["hamza.aitlahcen"]
    doctor = client.get(f"/api/doctors/{target['doctor_id']}", headers=headers(hamza)).json()
    assert doctor["email"] == "dr.ettahiri@gmail.com"
    assert doctor["last_name"] == "Tahiri"  # graphie de la base gardée
    assert "Ettahiri" in doctor["notes"] and f"demande n° {req['id']}" in doctor["notes"]

    # Le délégué voit la décision
    mine = client.get("/api/doctor-requests", headers=headers(hamza)).json()
    assert next(x for x in mine if x["id"] == req["id"])["status"] == "validee"


def test_refus_avec_motif(client, users):
    youssef = users["youssef.elidrissi"]
    req = _submit(client, youssef, NEW_DOCTOR | {"first_name": "Rim", "last_name": "Lamrini Test"})
    admin = _admin(users)
    assert client.post(f"/api/doctor-requests/{req['id']}/reject", json={"reason": ""}, headers=headers(admin)).status_code == 422
    r = client.post(f"/api/doctor-requests/{req['id']}/reject",
                    json={"reason": "Carte illisible : merci de reprendre la photo"}, headers=headers(admin))
    assert r.status_code == 200
    mine = {x["id"]: x for x in client.get("/api/doctor-requests", headers=headers(youssef)).json()}
    assert mine[req["id"]]["status"] == "refusee"
    assert mine[req["id"]]["rejection_reason"] == "Carte illisible : merci de reprendre la photo"


# ---------------------------------------------------------------------------
# « Modifier » une fiche : demande de modification
# ---------------------------------------------------------------------------

def _doctor_payload(client, user, doctor_id):
    """La fiche telle que le formulaire « Modifier » l'envoie."""
    d = client.get(f"/api/doctors/{doctor_id}", headers=headers(user)).json()
    keys = ("civility", "first_name", "last_name", "specialty", "practice_type", "address", "establishment", "city", "district",
            "phone", "fax", "email", "latitude", "longitude", "segment", "frequency", "preferred_slot", "patients_per_day",
            "reception_days", "notes")
    return {k: d[k] for k in keys} | {"prescriptions": [{"product_id": p["product_id"], "status": p["status"]} for p in d["prescriptions"]]}


def _a_doctor_of(client, user, index=10):
    return client.get("/api/doctors", headers=headers(user)).json()[index]["id"]


def test_modifier_une_fiche_passe_par_l_admin(client, users):
    salma, admin = users["salma.berrada"], _admin(users)
    doctor_id = _a_doctor_of(client, salma)
    before = _doctor_payload(client, salma, doctor_id)
    product_id = before["prescriptions"][0]["product_id"] if before["prescriptions"] else 1
    other = [p for p in before["prescriptions"] if p["product_id"] != product_id]
    changed = before | {
        "phone": "06 11 22 33 44", "reception_days": "0,2", "frequency": "F2",
        "prescriptions": other + [{"product_id": product_id, "status": "regulier"}],
    }
    req = _submit(client, salma, changed, target_doctor_id=doctor_id, message="Nouveau numéro")
    assert req["kind"] == "modification" and req["target_doctor_id"] == doctor_id
    assert req["possible_duplicates"] == 0
    # Rien n'a changé dans la fiche avant la validation
    assert _doctor_payload(client, salma, doctor_id)["phone"] == before["phone"]

    detail = client.get(f"/api/doctor-requests/{req['id']}", headers=headers(admin)).json()
    assert detail["candidates"] == []
    rows = {r["field"]: r for r in detail["changes"]}
    assert {"phone", "reception_days"} <= set(rows) and all(r["selected"] for r in rows.values())
    assert rows["reception_days"]["proposed_display"] == "lun., mer."
    if before["frequency"] != "F2":
        assert rows["frequency"]["proposed_display"] == "F2, deux visites par mois"
    # Une modification ne peut pas « créer » une fiche, ni viser une autre fiche
    assert client.post(f"/api/doctor-requests/{req['id']}/create", headers=headers(admin)).status_code == 400
    other_id = _a_doctor_of(client, salma, 11)
    assert client.post(f"/api/doctor-requests/{req['id']}/update", json={"doctor_id": other_id, "fields": ["phone"]},
                       headers=headers(admin)).status_code == 400

    # L'administrateur applique tout sauf les jours de réception
    fields = [f for f in rows if f != "reception_days"]
    out = client.post(f"/api/doctor-requests/{req['id']}/update", json={"doctor_id": doctor_id, "fields": fields},
                      headers=headers(admin))
    assert out.status_code == 200, out.text
    after = _doctor_payload(client, salma, doctor_id)
    assert after["phone"] == "06 11 22 33 44" and after["frequency"] == "F2"
    assert after["reception_days"] == before["reception_days"]
    statuses = {p["product_id"]: p["status"] for p in after["prescriptions"]}
    assert statuses[product_id] == "regulier"
    assert f"Fiche modifiée depuis la demande n° {req['id']}" in after["notes"]


def test_modification_sans_changement_refusee(client, users):
    salma = users["salma.berrada"]
    doctor_id = _a_doctor_of(client, salma, 12)
    r = client.post("/api/doctor-requests", json={"doctor": _doctor_payload(client, salma, doctor_id), "target_doctor_id": doctor_id},
                    headers=headers(salma))
    assert r.status_code == 400


def test_modification_d_une_fiche_d_un_collegue_interdite(client, users):
    salma, youssef = users["salma.berrada"], users["youssef.elidrissi"]
    doctor_id = _a_doctor_of(client, salma, 13)
    payload = _doctor_payload(client, salma, doctor_id) | {"phone": "06 99 99 99 99"}
    r = client.post("/api/doctor-requests", json={"doctor": payload, "target_doctor_id": doctor_id}, headers=headers(youssef))
    assert r.status_code == 403


def test_modification_de_demo_en_attente(client, users):
    rows = client.get("/api/doctor-requests", headers=headers(_admin(users))).json()
    edits = [r for r in rows if r["kind"] == "modification" and r["status"] == "en_attente" and r["delegue_name"] == "Imane Fassi Fihri"]
    assert len(edits) == 1 and edits[0]["target_doctor_name"]
