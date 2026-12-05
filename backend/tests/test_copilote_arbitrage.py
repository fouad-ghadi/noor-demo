"""
Tests du copilote de tournée explicable (retour du laboratoire, 5 déc. 2026) :
  - « Remplir ma semaine » : chaque visite a sa note ciblage / fréquence / proximité, avec la raison ;
    un hors cible n'est proposé que pour combler une place, près d'un arrêt de la tournée ;
  - « Imprévu ? » → « Un médecin annule » : les rendez-vous confirmés ne bougent jamais, la place libérée
    est proposée à un médecin ciblé près du trajet, rien n'est modifié avant la validation.
"""
from datetime import datetime, time, timedelta

from sqlalchemy import select

from app.ai import week_planner
from app.models import Doctor, Visit
from app.models.enums import VisitStatus
from app.services.dates import now
from tests.conftest import headers


def _day_with_confirmed(db, user):
    """Premier jour à venir avec au moins une visite confirmée et une non confirmée."""
    start = datetime.combine(now().date() + timedelta(days=1), time(0))
    visits = list(db.scalars(select(Visit).where(Visit.delegue_id == user.id, Visit.status == VisitStatus.PLANIFIEE,
                                                 Visit.planned_at >= start).order_by(Visit.planned_at)))
    by_day: dict = {}
    for v in visits:
        by_day.setdefault(v.planned_at.date(), []).append(v)
    for day, day_visits in sorted(by_day.items()):
        if any(v.confirmed for v in day_visits) and sum(not v.confirmed for v in day_visits) >= 2:
            return day, day_visits
    raise AssertionError("aucun jour avec des rendez-vous confirmés dans les données de démo")


# --- Remplir ma semaine : arbitrage expliqué ------------------------------------------------------

def test_semaine_note_et_raisons(client, users):
    for name in ("youssef", "salma", "hamza", "imane"):
        plan = client.get("/api/ai/week-plan", headers=headers(users[name])).json()
        assert plan["rules"] and plan["targeted"] + plan["fillers"] == plan["total_proposed"]
        for day in plan["days"]:
            for p in day["proposals"]:
                b = p["breakdown"]
                assert b["total"] == b["ciblage"] + b["frequence"] + b["proximite"]
                assert 0 <= b["ciblage"] <= 40 and 0 <= b["frequence"] <= 35 and 0 <= b["proximite"] <= 25
                assert b["ciblage_why"] and b["frequence_why"] and b["proximite_why"] and p["arbitration"]
                # Un hors cible n'est jamais proposé comme « couverture du ciblage »
                assert (p["role"] == "comble") == (p["frequency"] is None)


def test_hors_cible_seulement_pres_du_trajet(client, db, users):
    """Un hors cible n'arrive que pour combler une place libre, à moins de 2 km d'un arrêt ciblé ou déjà prévu."""
    for name in ("youssef", "salma", "imane"):
        plan = client.get("/api/ai/week-plan", headers=headers(users[name])).json()
        for day in plan["days"]:
            fillers = [p for p in day["proposals"] if p["role"] == "comble"]
            if not fillers:
                continue
            assert "hors cible" in day["arbitration"]
            anchors = [db.get(Doctor, p["doctor_id"]) for p in day["proposals"] if p["role"] == "cible"]
            anchors += list(db.scalars(select(Doctor).join(Visit).where(
                Visit.delegue_id == users[name].id, Visit.status == VisitStatus.PLANIFIEE,
                Visit.planned_at >= datetime.fromisoformat(day["day"]),
                Visit.planned_at < datetime.fromisoformat(day["day"]) + timedelta(days=1))))
            for f in fillers:
                doc = db.get(Doctor, f["doctor_id"])
                km = min(week_planner._road_km(week_planner._pos(a), week_planner._pos(doc)) for a in anchors)
                assert km <= week_planner.FILL_KM + 0.01
                assert "combler une place libre" in f["arbitration"]


def test_cibles_avant_hors_cible(client, db, users):
    """Couverture d'abord : un jour où un hors cible est proposé, aucun ciblé à voir qui reçoit ce jour-là
    sur un créneau libre n'est laissé de côté (sauf cabinet trop loin de la tournée : autre ville)."""
    for name in ("youssef", "salma", "imane"):
        user = users[name]
        plan = client.get("/api/ai/week-plan", headers=headers(user)).json()
        monday = datetime.fromisoformat(plan["week_start"]).date()
        slots = {d["day"].isoformat(): d["slots"] for d in week_planner._days_of_week(db, user.id, monday)}
        proposed = {p["doctor_id"] for d in plan["days"] for p in d["proposals"]}
        recos = {r.doctor_id for r in week_planner._recommend_for(db, user.id, as_of=max(monday, now().date()))}
        forgotten = list(db.scalars(select(Doctor).where(Doctor.id.in_(recos - proposed),
                                                         Doctor.frequency.isnot(None))))
        for day in plan["days"]:
            if not any(p["role"] == "comble" for p in day["proposals"]):
                continue
            targeted = [db.get(Doctor, p["doctor_id"]) for p in day["proposals"] if p["role"] == "cible"]
            d = datetime.fromisoformat(day["day"]).date()
            for doc in forgotten:
                if week_planner._receives(doc, d) and (doc.preferred_slot or "matin") in slots[day["day"]]:
                    near = min(week_planner._road_km(week_planner._pos(t), week_planner._pos(doc)) for t in targeted)
                    assert near > 2, f"{doc.full_name} (ciblé) oublié le {day['day']} alors qu'un hors cible est proposé"


# --- Rendez-vous confirmés --------------------------------------------------------------------------

def test_confirmer_un_rendez_vous(client, db, users):
    user = users["imane"]
    day, visits = _day_with_confirmed(db, user)
    v = next(x for x in visits if not x.confirmed)
    r = client.patch(f"/api/visits/{v.id}/confirm", headers=headers(user), json={"confirmed": True})
    assert r.status_code == 200 and r.json()["confirmed"] is True
    # Déplacer la visite : l'heure change, le rendez-vous est à reconfirmer
    client.patch(f"/api/visits/{v.id}/reschedule", headers=headers(user),
                 json={"planned_at": (v.planned_at + timedelta(days=1)).isoformat()})
    assert client.get(f"/api/visits/{v.id}", headers=headers(user)).json()["confirmed"] is False
    # Un collègue ne peut pas confirmer
    assert client.patch(f"/api/visits/{v.id}/confirm", headers=headers(users["salma"]),
                        json={"confirmed": True}).status_code == 403


# --- Imprévu : un médecin annule ---------------------------------------------------------------------

def test_annulation_garde_les_rendez_vous_confirmes(client, db, users):
    user = users["youssef"]
    day, visits = _day_with_confirmed(db, user)
    cancelled = next(v for v in visits if not v.confirmed)
    confirmed = {v.id: v.planned_at for v in visits if v.confirmed}
    r = client.post("/api/ai/replan-day", headers=headers(user),
                    json={"day": day.isoformat(), "reason": "annulation", "visit_ids": [cancelled.id]})
    assert r.status_code == 200
    data = r.json()
    moved_ids = {m["visit_id"] for m in data["moves"] if m["visit_id"]}
    assert not moved_ids & set(confirmed)                       # 1. aucun RDV confirmé ne bouge
    assert {x["visit_id"] for x in data["locked"]} == {i for i, at in confirmed.items()}
    first = data["moves"][0]
    assert first["kind"] == "annulee" and first["required"] and first["visit_id"] == cancelled.id
    for m in data["moves"]:
        assert m["why"]
        if m["kind"] == "decalee":                              # même jour, même créneau de réception
            old, new = datetime.fromisoformat(m["old_at"]), datetime.fromisoformat(m["new_at"])
            assert old.date() == new.date() == day
            assert week_planner._slot_of(old) == week_planner._slot_of(new)
        if m["kind"] == "ajoutee" and datetime.fromisoformat(m["new_at"]).date() == day:
            assert m["breakdown"] and "Place libérée" in m["why"]
    # Les heures ne se chevauchent pas avec les rendez-vous confirmés
    new_times = [datetime.fromisoformat(m["new_at"]) for m in data["moves"] if m["new_at"]]
    assert not set(new_times) & set(confirmed.values())
    # Rien n'est modifié avant la validation
    db.expire_all()
    assert db.get(Visit, cancelled.id).status == VisitStatus.PLANIFIEE

    # Validation : annulation + déplacements + ajouts
    items = []
    for m in data["moves"]:
        if m["kind"] == "annulee":
            items.append({"kind": "annuler", "visit_id": m["visit_id"]})
        elif m["kind"] == "ajoutee":
            items.append({"kind": "ajouter", "doctor_id": m["doctor_id"], "planned_at": m["new_at"]})
        else:
            items.append({"kind": "deplacer", "visit_id": m["visit_id"], "planned_at": m["new_at"]})
    ok = client.post("/api/ai/replan-day/apply", headers=headers(user), json={"moves": items})
    assert ok.status_code == 200 and ok.json()["moved"] == len(items)
    db.expire_all()
    assert db.get(Visit, cancelled.id).status == VisitStatus.ANNULEE
    for vid, at in confirmed.items():
        assert db.get(Visit, vid).planned_at == at and db.get(Visit, vid).confirmed


def test_annulation_sans_visite_refusee(client, db, users):
    user = users["salma"]
    day, _ = _day_with_confirmed(db, user)
    r = client.post("/api/ai/replan-day", headers=headers(user),
                    json={"day": day.isoformat(), "reason": "annulation", "visit_ids": []})
    assert r.status_code == 400


# --- Planning de démo : construit par le copilote -------------------------------------------------

def test_planning_a_venir_suit_les_regles(client, db, users):
    """Planning des deux semaines à venir (seed) : hors cible seulement à moins de 2 km d'un ciblé du jour,
    et chaque visite a sa note « Pourquoi cette visite ? »."""
    tomorrow = datetime.combine(now().date() + timedelta(days=1), time(0))
    for name in ("youssef", "salma", "hamza", "imane"):
        user = users[name]
        visits = list(db.scalars(select(Visit).where(Visit.delegue_id == user.id, Visit.status == VisitStatus.PLANIFIEE,
                                                     Visit.planned_at >= tomorrow)))
        assert len(visits) > 50
        by_day: dict = {}
        for v in visits:
            by_day.setdefault(v.planned_at.date(), []).append(v)
        for day_visits in by_day.values():
            targeted = [v.doctor for v in day_visits if v.doctor.frequency]
            for v in day_visits:
                if not v.doctor.frequency:
                    assert targeted
                    km = min(week_planner._road_km(week_planner._pos(t), week_planner._pos(v.doctor)) for t in targeted)
                    assert km <= week_planner.FILL_KM + 0.01
        v = visits[0]
        why = client.get(f"/api/ai/visit-arbitration/{v.id}", headers=headers(user)).json()
        b = why["breakdown"]
        assert b["total"] == b["ciblage"] + b["frequence"] + b["proximite"] and why["arbitration"]
        assert why["role"] == ("cible" if v.doctor.frequency else "comble")
    # Un collègue ne peut pas lire la note
    assert client.get(f"/api/ai/visit-arbitration/{v.id}", headers=headers(users["youssef"])).status_code == 403
