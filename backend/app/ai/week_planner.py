"""
╔══════════════════════════════════════════════════════════════════════╗
║  IA n°8 — AGENT « REMPLIR MA SEMAINE » (agenda automatique)           ║
║  Statut : implémenté (règles expliquées, aucune clé nécessaire)       ║
╚══════════════════════════════════════════════════════════════════════╝

Le délégué clique « Remplir ma semaine » : NOOR propose des visites pour les places
libres de son agenda, puis le délégué décoche ce qu'il ne veut pas et valide.

Étapes
    1. Places libres : 10 visites par jour (5 le samedi matin), moins les visites déjà
       planifiées ; journée d'événement (formation, congé...) = pas de visite,
       demi-journée = moitié des places.
    2. Qui voir ? Les médecins classés par le copilote (recommendations.py) :
       ciblage F1/F2 en retard, potentiel, produits à pousser, parts de marché.
    3. Regroupement par QUARTIER : chaque jour reçoit une zone (le quartier où il y a
       le plus de médecins prioritaires ce jour-là, puis les quartiers les plus proches)
       → moins de route, plus de visites.
    4. Jours de RÉCEPTION : un médecin n'est proposé qu'un jour où il reçoit les délégués,
       et sur son créneau préféré (matin, midi, après-midi).
    5. Ordre de la tournée : par créneau, puis du plus proche au plus proche.
Chaque visite proposée garde son « pourquoi ». Rien n'est enregistré avant la validation.
"""
import math
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.recommendations import _recommend_for
from app.ai.schemas import (DayPlan, PlannedProposal, ReplanItem, ReplanLocked, ReplanMove, ReplanProposal,
                             ReplanRequest, ScoreBreakdown, VisitArbitration, WeekPlan, WeekPlanItem)
from app.models import Doctor, Event, User, Visit
from app.models.enums import Role, VisitStatus
from app.schemas.visit import VisitCancel, VisitCreate, VisitReschedule
from app.services import access, visit_service
from app.services.dates import now, week_start
from app.services.doctor_service import last_visit_dates

DAILY_TARGET = 10
SATURDAY_TARGET = 5
WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi"]
MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
EVENT_LABELS = {
    "reunion_equipe": "Réunion d'équipe", "formation": "Formation", "congres": "Congrès", "staff": "Staff",
    "table_ronde": "Table ronde", "administratif": "Administratif", "conge_annuel": "Congé",
    "conge_maladie": "Congé maladie", "fete": "Jour férié", "autre": "Événement",
}
SLOT_START = {"matin": time(9, 0), "midi": time(12, 0), "apres_midi": time(14, 30)}
SLOT_STEP_MIN = {"matin": 30, "midi": 30, "apres_midi": 35}
SLOT_ORDER = {"matin": 0, "midi": 1, "apres_midi": 2}
ROAD_FACTOR = 1.3      # la route fait des détours : distance à vol d'oiseau × 1,3
CITY_SPEED_KMH = 25    # vitesse moyenne en ville, arrêts compris
DAY_END = time(18, 30)
EXTRA_FOR_REPLAN = 2
MIN_FREE_PLACES = 25   # « Remplir ma semaine » choisit la première semaine où il reste au moins 25 places # au-delà, une visite décalée par un retard est reportée à un autre jour


def _fmt_day(d: date) -> str:
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distance approximative en km entre deux points (latitude, longitude)."""
    dx = (a[1] - b[1]) * 111 * math.cos(math.radians(a[0]))
    dy = (a[0] - b[0]) * 111
    return math.hypot(dx, dy)


def _receives(doctor: Doctor, d: date) -> bool:
    return not doctor.reception_days or str(d.weekday()) in doctor.reception_days.split(",")


def _reception_text(doctor: Doctor) -> str:
    if not doctor.reception_days:
        return "reçoit tous les jours"
    names = [WEEKDAYS[int(x)] for x in doctor.reception_days.split(",") if int(x) < 6]
    return "reçoit le " + " et le ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _target_delegue(db: Session, user: User, delegue_id: int | None) -> int:
    if delegue_id is None:
        if user.role != Role.DELEGUE:
            raise HTTPException(400, "Choisir un délégué")
        return user.id
    access.check_delegue_access(db, user, delegue_id)
    return delegue_id


def _days_of_week(db: Session, delegue_id: int, monday: date) -> list[dict]:
    """Jours de la semaine avec leurs places libres (événements et visites déjà planifiées déduits)."""
    days = [monday + timedelta(days=i) for i in range(6)]
    events = {e.day: e for e in db.scalars(
        select(Event).where(Event.delegue_id == delegue_id, Event.day >= days[0], Event.day <= days[-1]))}
    planned = defaultdict(list)
    for v in db.scalars(select(Visit).where(
            Visit.delegue_id == delegue_id, Visit.status == VisitStatus.PLANIFIEE,
            Visit.planned_at >= datetime.combine(days[0], time(0)),
            Visit.planned_at < datetime.combine(days[-1] + timedelta(days=1), time(0)))):
        planned[v.planned_at.date()].append(v)
    today = now().date()
    result = []
    for d in days:
        if d <= today:
            continue  # on ne remplit pas le passé ni la journée en cours
        event = events.get(d)
        target = SATURDAY_TARGET if d.weekday() == 5 else DAILY_TARGET
        slots = ["matin"] if d.weekday() == 5 else ["matin", "midi", "apres_midi"]
        label = None
        if event:
            label = EVENT_LABELS.get(event.type, "Événement")
            if event.duration_days >= 1 or d.weekday() == 5:
                target, slots = 0, []
            else:
                target //= 2
                slots = ["midi", "apres_midi"] if event.half == "matin" else ["matin", "midi"]
                label += " (matin)" if event.half == "matin" else " (après-midi)"
        result.append({"day": d, "target": target, "slots": slots, "event": label, "planned": planned[d]})
    return result


def _first_free_week(db: Session, delegue_id: int) -> date:
    """Première semaine qui a vraiment des places libres (une demi-semaine au moins)."""
    monday = week_start(now().date())
    for _ in range(6):
        free = sum(max(0, d["target"] - len(d["planned"])) for d in _days_of_week(db, delegue_id, monday))
        if free >= MIN_FREE_PLACES:
            return monday
        monday += timedelta(days=7)
    return monday


# --- Arbitrage du copilote : ciblage, fréquence, proximité ------------------------------------
# Chaque visite proposée reçoit une note sur 100, en trois parts lisibles :
#   Ciblage   (40) : F2 32, F1 24, hors cible 0 ; + potentiel A 8, B 4, C 0
#   Fréquence (35) : ciblé qui n'a pas encore eu ses visites du mois (F1 : 1, F2 : 2) = 20 + jusqu'à 15 selon le retard ;
#                    sinon jusqu'à 10 selon le retard (jours depuis la dernière visite / rythme du ciblage)
#   Proximité (25) : 25 à moins de 1 km du centre de la tournée du jour, 0 au-delà de 8 km (par la route)
# Règles d'arbitrage (dans cet ordre) :
#   1. Couverture d'abord : un médecin ciblé passe toujours avant un hors cible.
#   2. Entre deux ciblés, la note départage : la fréquence (visites dues ce mois) pèse plus que la proximité.
#   3. Un hors cible n'est ajouté que pour combler une place restée libre, s'il est à moins de 2 km d'un arrêt
#      de la tournée. Sinon la place reste libre (rendez-vous, médecin de son choix).
TARGETING_POINTS = {"F2": 32, "F1": 24, None: 0}
POTENTIAL_POINTS = {"A": 8, "B": 4, "C": 0}
REQUIRED_PER_MONTH = {"F2": 2, "F1": 1}
INTERVAL_DAYS = {"F2": 15, "F1": 30, None: 90}
NEAR_KM, FAR_KM = 1.0, 8.0
FILL_KM = 2.0          # un hors cible n'est ajouté qu'à moins de 2 km (par la route) d'un arrêt de la tournée
MAX_ROUTE_KM = 12.0    # un ciblé n'est placé que sur une tournée à moins de 12 km (autre ville = autre journée)
ADD_MAX_KM = 4.0       # annulation : médecin ciblé proposé à la place libérée, à moins de 4 km du trajet
RULES = [
    "Couverture d'abord : un médecin ciblé (F1, F2) passe toujours avant un médecin hors cible.",
    "Fréquence ensuite : priorité aux ciblés qui n'ont pas encore eu leurs visites du mois (F1 : 1, F2 : 2), "
    "puis au plus long retard.",
    "Proximité pour départager : à priorité proche, le cabinet le plus près du quartier du jour.",
    "Hors cible seulement pour combler une place libre, à moins de 2 km d'un arrêt de la tournée.",
]


def _km_text(km: float) -> str:
    return f"{km:.1f}".replace(".", ",") + " km"


def _visit_word(n: int) -> str:
    return f"{n} visite{'s' if n > 1 else ''}"


def _month_counts(db: Session, delegue_id: int, d: date) -> dict[int, int]:
    """{doctor_id: visites réalisées, ou prévues à venir, dans le mois de `d`} (ce qui compte pour le CPA)."""
    first = d.replace(day=1)
    nxt = (first + timedelta(days=32)).replace(day=1)
    counts: dict[int, int] = defaultdict(int)
    for (doctor_id,) in db.execute(select(Visit.doctor_id).where(
            Visit.delegue_id == delegue_id, Visit.status == VisitStatus.REALISEE,
            Visit.planned_at >= datetime.combine(first, time(0)), Visit.planned_at < datetime.combine(nxt, time(0)))):
        counts[doctor_id] += 1
    # Visites à venir déjà prévues dans le mois (elles compteront aussi pour le CPA)
    for (doctor_id,) in db.execute(select(Visit.doctor_id).where(
            Visit.delegue_id == delegue_id, Visit.status == VisitStatus.PLANIFIEE,
            Visit.planned_at >= max(datetime.combine(first, time(0)), now()),
            Visit.planned_at < datetime.combine(nxt, time(0)))):
        counts[doctor_id] += 1
    return counts


def _proximity_points(km: float) -> int:
    if km <= NEAR_KM:
        return 25
    if km >= FAR_KM:
        return 0
    return round(25 * (FAR_KM - km) / (FAR_KM - NEAR_KM))


def _breakdown(doc: Doctor, day: date, last_seen: datetime | None, month_count: int,
               km: float, where: str) -> ScoreBreakdown:
    """Note d'arbitrage d'un médecin pour un jour donné, avec la raison de chaque part."""
    freq = doc.frequency or None
    ciblage = TARGETING_POINTS[freq] + POTENTIAL_POINTS.get(doc.segment, 0)
    ciblage_why = (f"Ciblé {freq}, potentiel {doc.segment}" if freq
                   else f"Hors cible, potentiel {doc.segment}")
    days = (day - last_seen.date()).days if last_seen else None
    late = 2.0 if days is None else min(days / INTERVAL_DAYS[freq], 2.0)
    seen = "jamais visité" if days is None else f"dernière visite il y a {days} jours"
    required = REQUIRED_PER_MONTH.get(freq, 0)
    if required and month_count < required:
        frequence = 20 + round(15 * late / 2)
        frequence_why = (f"{month_count} visite sur {required} ce mois-ci, {seen}" if month_count <= 1
                         else f"{month_count} visites sur {required} ce mois-ci, {seen}")
    else:
        frequence = round(10 * late / 2)
        frequence_why = (f"Visites du mois déjà faites, {seen}" if required else
                         f"Pas de visite exigée (hors cible), {seen}")
    proximite = _proximity_points(km)
    return ScoreBreakdown(ciblage=ciblage, frequence=frequence, proximite=proximite,
                          total=ciblage + frequence + proximite, ciblage_why=ciblage_why,
                          frequence_why=frequence_why, proximite_why=f"À {_km_text(km)} {where}")


def plan_week(db: Session, user: User, start: date | None = None, delegue_id: int | None = None) -> WeekPlan:
    delegue = _target_delegue(db, user, delegue_id)
    monday = week_start(start) if start else _first_free_week(db, delegue)
    days = _days_of_week(db, delegue, monday)

    # Médecins déjà planifiés cette semaine (ou plus tard) : exclus par le copilote
    candidates = {r.doctor_id: r for r in _recommend_for(db, delegue, as_of=max(monday, now().date()))}
    doctors = {d.id: d for d in db.scalars(select(Doctor).where(Doctor.id.in_(candidates)))}
    last = last_visit_dates(db, list(candidates))
    remaining = set(candidates)
    planned_doctor_ids = {v.doctor_id for d in days for v in d["planned"]}
    remaining -= planned_doctor_ids
    months: dict[tuple[int, int], dict[int, int]] = {}

    def fits(doc: Doctor, d: dict) -> bool:
        return _receives(doc, d["day"]) and (doc.preferred_slot or "matin") in d["slots"]

    def month_of(day: date) -> dict[int, int]:
        return months.setdefault((day.year, day.month), _month_counts(db, delegue, day))

    def priority(doc: Doctor, day: date) -> int:
        b = _breakdown(doc, day, last.get(doc.id), month_of(day).get(doc.id, 0), 0, "")
        return b.ciblage + b.frequence

    free = {d["day"]: max(0, d["target"] - len(d["planned"])) for d in days}
    home = _home_city(db, delegue)
    targeted_all = [doctors[i] for i in remaining if doctors[i].frequency]

    # Étape A : le quartier de chaque jour, là où se concentrent les ciblés à voir qui reçoivent ce jour-là
    # (les visites déjà prévues comptent aussi). Un quartier déjà « servi » un jour pèse moins les jours suivants.
    centers: dict[date, tuple[tuple[float, float], str]] = {}
    claimed: set[int] = set()
    for d in days:
        day = d["day"]
        if not free[day]:
            continue
        weight = defaultdict(float)
        for doc in targeted_all:
            if doc.id not in claimed and fits(doc, d):
                weight[_zone(doc)] += priority(doc, day)
        for v in d["planned"]:
            weight[_zone(v.doctor)] += 20
        if not weight:
            continue
        main = max(weight, key=lambda z: (weight[z], z))
        members = sorted((doc for doc in targeted_all if _zone(doc) == main and doc.id not in claimed
                          and fits(doc, d)), key=lambda doc: (-priority(doc, day), doc.id))[:free[day]]
        claimed |= {doc.id for doc in members}
        centers[day] = (_center(members + [v.doctor for v in d["planned"] if _zone(v.doctor) == main]),
                        _zone_label(main, home))

    # Étape B : chaque ciblé, du plus prioritaire au moins prioritaire, va le jour où il reçoit
    # dont la tournée est la plus proche de son cabinet (tant qu'il reste de la place)
    by_day: dict[date, list[Doctor]] = defaultdict(list)
    left = dict(free)
    first_day = days[0]["day"] if days else monday
    for doc in sorted(targeted_all, key=lambda doc: (-priority(doc, first_day), doc.id)):
        options = [d["day"] for d in days if d["day"] in centers and left[d["day"]] > 0 and fits(doc, d)
                   and _road_km(centers[d["day"]][0], _pos(doc)) <= MAX_ROUTE_KM]
        if not options:
            continue
        best = min(options, key=lambda day: (_distance(centers[day][0], _pos(doc)), day))
        by_day[best].append(doc)
        left[best] -= 1

    day_plans = []
    for d in days:
        day = d["day"]
        month = month_of(day)
        proposals: list[PlannedProposal] = []
        zone, zone_reason, arbitration, free_left = [], "", "", 0
        if free[day] and day in centers:
            center, main = centers[day]
            where = f"du centre de la tournée ({main})"
            chosen = sorted(by_day[day], key=lambda doc: doc.id)
            scored = {doc.id: _breakdown(doc, day, last.get(doc.id), month.get(doc.id, 0),
                                         _road_km(center, _pos(doc)), where) for doc in chosen}
            roles = {doc.id: "cible" for doc in chosen}
            # Étape C : hors cible seulement pour combler une place libre, près d'un arrêt de la tournée
            anchors = [(doc.full_name, _pos(doc)) for doc in chosen if doc.latitude] + \
                      [(v.doctor.full_name, _pos(v.doctor)) for v in d["planned"] if v.doctor.latitude]
            if len(chosen) < free[day] and anchors:
                fillers: list[tuple[float, Doctor, str]] = []
                for i in remaining:
                    doc = doctors[i]
                    if doc.frequency or not doc.latitude or not fits(doc, d):
                        continue
                    name, pos = min(anchors, key=lambda a: _road_km(a[1], _pos(doc)))
                    km_near = _road_km(pos, _pos(doc))
                    if km_near <= FILL_KM:
                        fillers.append((km_near, doc, name))
                fillers.sort(key=lambda f: (f[0], f[1].id))
                for km_near, doc, name in fillers[:free[day] - len(chosen)]:
                    chosen.append(doc)
                    roles[doc.id] = "comble"
                    scored[doc.id] = _breakdown(doc, day, last.get(doc.id), month.get(doc.id, 0),
                                                km_near, f"de {name} (arrêt de la tournée)")
            free_left = free[day] - len(chosen)
            zone = sorted({_zone_label(_zone(doc), home) for doc in chosen} | ({main} if chosen else set()),
                          key=lambda z: (z != main, z))
            n_main = sum(_zone_label(_zone(doc), home) == main and roles[doc.id] == "cible" for doc in chosen)
            if n_main:
                zone_reason = (f"{n_main} médecin{'s' if n_main > 1 else ''} ciblé{'s' if n_main > 1 else ''} "
                               f"à voir à {main}" + (", complété par les quartiers voisins" if len(zone) > 1 else ""))
            elif d["planned"]:
                zone_reason = f"Autour des visites déjà prévues à {main}"
            proposals = _schedule(day, chosen, candidates, d["planned"], scored, roles)
            remaining -= {doc.id for doc in chosen}
            arbitration = _day_arbitration(proposals, free_left)
        elif free[day]:
            free_left = free[day]
            arbitration = (f"{free_left} place{'s' if free_left > 1 else ''} laissée{'s' if free_left > 1 else ''} "
                           f"libre{'s' if free_left > 1 else ''} : aucun médecin ciblé à voir ne reçoit ce jour-là.")
        elif d["planned"]:
            zone_reason = "Journée déjà complète"
        km, minutes = _route_stats(proposals)
        day_plans.append(DayPlan(
            day=day, zone=zone[:3], zone_reason=zone_reason, capacity=d["target"],
            already_planned=len(d["planned"]), event=d["event"], proposals=proposals,
            route_km=km, travel_min=minutes, free_left=free_left, arbitration=arbitration,
        ))

    total = sum(len(dp.proposals) for dp in day_plans)
    n_fill = sum(p.role == "comble" for dp in day_plans for p in dp.proposals)
    # Ciblés qui auraient encore besoin d'une visite ce mois-ci mais n'ont pas trouvé de place
    month = months.get((monday.year, monday.month)) or _month_counts(db, delegue, monday)
    top_left = [i for i in remaining if doctors[i].frequency
                and month.get(i, 0) < REQUIRED_PER_MONTH[doctors[i].frequency]]
    summary = (f"{_visit_word(total)} proposée{'s' if total > 1 else ''} pour la semaine du {_fmt_day(monday)} : "
               f"{total - n_fill} chez des médecins ciblés"
               + (f", {n_fill} hors cible sur le trajet pour combler {'des places' if n_fill > 1 else 'une place'}"
                  if n_fill else "")
               + ". Regroupées par quartier, les jours où chaque médecin reçoit.")
    if top_left:
        summary += (f" {len(top_left)} médecin{'s' if len(top_left) > 1 else ''} ciblé{'s' if len(top_left) > 1 else ''} "
                    "reste" + ("nt" if len(top_left) > 1 else "") + " à placer (jours de réception déjà pleins, "
                    "ou cabinet trop loin des tournées de la semaine).")
    return WeekPlan(week_start=monday, label=f"semaine du {_fmt_day(monday)}", days=day_plans,
                    total_proposed=total, not_placed=len(top_left), summary=summary,
                    targeted=total - n_fill, fillers=n_fill, rules=RULES)


def explain_visit(db: Session, user: User, visit_id: int) -> VisitArbitration:
    """
    « Pourquoi cette visite ? » : note d'arbitrage d'une visite déjà au planning, calculée comme dans
    « Remplir ma semaine » (proximité = centre des visites ciblées du jour ; hors cible = arrêt le plus proche).
    """
    visit = access.get_visit_or_403(db, user, visit_id)
    doc, day = visit.doctor, visit.planned_at.date()
    same_day = [v for v in db.scalars(select(Visit).where(
        Visit.delegue_id == visit.delegue_id, Visit.status.in_([VisitStatus.PLANIFIEE, VisitStatus.REALISEE]),
        Visit.planned_at >= datetime.combine(day, time(0)),
        Visit.planned_at < datetime.combine(day + timedelta(days=1), time(0)))) if v.id != visit.id]
    # Visites du mois AVANT celle-ci (réalisées, ou prévues plus tôt)
    first = day.replace(day=1)
    month_count = sum(1 for v in db.scalars(select(Visit).where(
        Visit.doctor_id == doc.id, Visit.id != visit.id,
        Visit.status.in_([VisitStatus.REALISEE, VisitStatus.PLANIFIEE]),
        Visit.planned_at >= datetime.combine(first, time(0)), Visit.planned_at < visit.planned_at)))
    last = db.scalar(select(Visit.actual_at).where(
        Visit.doctor_id == doc.id, Visit.status == VisitStatus.REALISEE, Visit.planned_at < visit.planned_at)
        .order_by(Visit.planned_at.desc()))
    others = [v.doctor for v in same_day if v.doctor.latitude]
    if doc.frequency or not others:
        # Quartier du jour : là où sont la plupart des ciblés de la journée (cette visite comprise)
        targeted = [d for d in others + [doc] if d.frequency and d.latitude] or others + [doc]
        zones = defaultdict(int)
        for d in targeted:
            zones[d.district] += 1
        main = max(zones, key=lambda z: (zones[z], z)) if zones else doc.district
        center = _center([d for d in targeted if d.district == main])
        b = _breakdown(doc, day, last, month_count, _road_km(center, _pos(doc)) if doc.latitude else 0,
                       f"du centre de la tournée ({main})")
        role = "cible" if doc.frequency else "comble"
    else:
        near = min(others, key=lambda d: _road_km(_pos(d), _pos(doc)))
        b = _breakdown(doc, day, last, month_count, _road_km(_pos(near), _pos(doc)),
                       f"de {near.full_name} (arrêt de la tournée)")
        role = "comble"
    return VisitArbitration(visit_id=visit.id, role=role, breakdown=b, arbitration=_arbitration_text(doc, b, role))


def _day_arbitration(proposals: list[PlannedProposal], free_left: int) -> str:
    """Bilan du jour en une phrase : combien de ciblés, de hors cible, de places libres, et pourquoi."""
    n_cible = sum(p.role == "cible" for p in proposals)
    n_fill = len(proposals) - n_cible
    parts = []
    if n_cible:
        due = sum(p.breakdown is not None and p.breakdown.frequence >= 20 for p in proposals if p.role == "cible")
        parts.append(f"{n_cible} ciblé{'s' if n_cible > 1 else ''}"
                     + (f" (dont {due} qui n'{'ont' if due > 1 else 'a'} pas encore eu {'leurs' if due > 1 else 'ses'} "
                        f"visites du mois)" if due else ""))
    if n_fill:
        parts.append(f"{n_fill} hors cible ajouté{'s' if n_fill > 1 else ''} pour combler des places libres, "
                     "car il ne restait aucun ciblé à voir près de la tournée (chacun à moins de 2 km d'un arrêt)")
    if free_left:
        parts.append(f"{free_left} place{'s' if free_left > 1 else ''} laissée{'s' if free_left > 1 else ''} "
                     f"libre{'s' if free_left > 1 else ''} (aucun autre médecin à voir près du trajet)")
    return ("Arbitrage : " + ", ".join(parts) + ".") if parts else ""


def _zone(doc: Doctor) -> tuple[str, str]:
    """Quartier repéré avec sa ville (« Centre-ville » existe à Marrakech et à Safi)."""
    return (doc.city, doc.district)


def _home_city(db: Session, delegue_id: int) -> str:
    """Ville principale du secteur (celle qui a le plus de médecins)."""
    cities = defaultdict(int)
    for (city,) in db.execute(select(Doctor.city).where(Doctor.delegue_id == delegue_id)):
        cities[city] += 1
    return max(cities, key=cities.get) if cities else ""


def _zone_label(zone: tuple[str, str], home: str) -> str:
    city, district = zone
    return district if city == home else f"{district} ({city})"


def _pos(doc: Doctor) -> tuple[float, float]:
    return (doc.latitude or 0.0, doc.longitude or 0.0)


def _center(docs: list[Doctor]) -> tuple[float, float]:
    pts = [_pos(d) for d in docs if d.latitude]
    if not pts:
        return (0.0, 0.0)
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def _schedule(day: date, chosen: list[Doctor], candidates: dict, planned: list[Visit],
              scored: dict[int, ScoreBreakdown], roles: dict[int, str]) -> list[PlannedProposal]:
    """Heures de passage : par créneau, en suivant le plus proche voisin, sans chevaucher l'agenda existant."""
    busy = {v.planned_at.replace(second=0, microsecond=0) for v in planned}
    by_slot = defaultdict(list)
    for doc in chosen:
        by_slot[doc.preferred_slot or "matin"].append(doc)
    out = []
    current = None
    for slot in sorted(by_slot, key=SLOT_ORDER.get):
        docs = by_slot[slot]
        ordered = []
        if current is None:  # premier arrêt : le cabinet le plus excentré, pour ne pas revenir sur ses pas
            mid = _center(docs)
            current = _pos(max(docs, key=lambda d: (_distance(mid, _pos(d)), d.id)))
        while docs:  # plus proche voisin
            nxt = min(docs, key=lambda d: _distance(current, _pos(d)))
            ordered.append(nxt)
            docs.remove(nxt)
            current = _pos(nxt)
        t = datetime.combine(day, SLOT_START[slot])
        for doc in ordered:
            while t in busy:
                t += timedelta(minutes=SLOT_STEP_MIN[slot])
            busy.add(t)
            reco = candidates[doc.id]
            b = scored[doc.id]
            # Raisons « produits / marché » du copilote (la première, ciblage + retard, est dans la note)
            reasons = list(reco.reasons[1:3]) + [f"{_reception_text(doc).capitalize()}, quartier {doc.district}"]
            out.append(PlannedProposal(
                doctor_id=doc.id, doctor_name=doc.full_name, specialty=doc.specialty, segment=doc.segment,
                frequency=doc.frequency, district=doc.district, planned_at=t, slot=slot, score=round(b.total / 100, 2),
                reasons=reasons, latitude=doc.latitude, longitude=doc.longitude, reception_days=doc.reception_days,
                role=roles[doc.id], breakdown=b, arbitration=_arbitration_text(doc, b, roles[doc.id]),
            ))
            t += timedelta(minutes=SLOT_STEP_MIN[slot])
    # Distance depuis l'arrêt précédent (tournée dans l'ordre des heures)
    out.sort(key=lambda p: p.planned_at)
    for prev, cur in zip(out, out[1:]):
        if prev.latitude and cur.latitude:
            cur.distance_km = round(_road_km((prev.latitude, prev.longitude), (cur.latitude, cur.longitude)), 1)
    return out


def _arbitration_text(doc: Doctor, b: ScoreBreakdown, role: str) -> str:
    """Pourquoi CE médecin : la phrase affichée sous son nom."""
    if role == "comble":
        return (f"Hors cible : ajouté seulement pour combler une place libre, car aucun médecin ciblé à voir "
                f"ne restait près de la tournée. {b.proximite_why}")
    if b.frequence >= 20:
        return f"Ciblé {doc.frequency} : {b.frequence_why[0].lower()}{b.frequence_why[1:]}, la visite compte pour le CPA"
    return f"Ciblé {doc.frequency} : visites du mois faites, proposé pour garder le rythme ({b.frequence_why.split(', ')[-1]})"


def _road_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distance par la route, estimée : vol d'oiseau × 1,3 (détours en ville)."""
    return _distance(a, b) * ROAD_FACTOR


def _route_stats(proposals: list[PlannedProposal]) -> tuple[float, int]:
    km = round(sum(p.distance_km or 0 for p in proposals), 1)
    return km, round(km / CITY_SPEED_KMH * 60)


def confirm(db: Session, user: User, items: list[WeekPlanItem]) -> int:
    """Le délégué valide : les visites cochées sont planifiées (mêmes règles que « Planifier une visite »)."""
    for item in items:
        visit_service.plan_visit(db, user, VisitCreate(doctor_id=item.doctor_id, planned_at=item.planned_at,
                                                       notes="Planifiée avec « Remplir ma semaine »"))
    return len(items)



# --- Imprévu : réorganiser la journée ------------------------------------------------------------
REPLAN_LABELS = {
    "annulation": "Un médecin annule",
    "retard": "Retard sur la tournée",
    "medecin_absent": "Médecin absent ou indisponible",
    "journee_interrompue": "Journée interrompue (urgence, panne, maladie...)",
}


def _next_free_slot(db: Session, delegue_id: int, doctor: Doctor, after: date,
                    taken: dict[date, set[datetime]]) -> tuple[datetime, str] | None:
    """Premier jour ouvré après `after` où le médecin reçoit et où l'agenda a de la place, sur son créneau préféré."""
    slot = doctor.preferred_slot or "matin"
    d = after
    for _ in range(14):
        d += timedelta(days=1)
        if d.weekday() == 6 or not _receives(doctor, d):
            continue
        if d.weekday() == 5 and slot != "matin":
            continue
        info = _days_of_week(db, delegue_id, week_start(d))
        day = next((x for x in info if x["day"] == d), None)
        if day is None or slot not in day["slots"]:
            continue
        busy = {v.planned_at.replace(second=0, microsecond=0) for v in day["planned"]} | taken.setdefault(d, set())
        # Une visite reportée peut s'ajouter à une journée pleine : 2 visites de plus au maximum
        if len(busy) >= day["target"] + EXTRA_FOR_REPLAN:
            continue
        t = datetime.combine(d, SLOT_START[slot])
        while t in busy:
            t += timedelta(minutes=SLOT_STEP_MIN[slot])
        taken[d].add(t)
        full = len(busy) > day["target"]
        why = (f"Prochain jour où le médecin reçoit ({_reception_text(doctor)}), sur son créneau habituel"
               + (" : journée déjà chargée, une visite de plus" if full else ""))
        return t, why
    return None


def replan_day(db: Session, user: User, req: ReplanRequest) -> ReplanProposal:
    """
    Un imprévu : NOOR propose une journée réorganisée. Rien n'est modifié avant la validation du délégué.
      - retard : les visites suivantes sont décalées ; celles qui finiraient après 18 h 30 sont reportées ;
      - médecin absent : les visites choisies sont reportées au prochain jour où le médecin reçoit ;
      - journée interrompue : tout le reste de la journée est reporté, médecin par médecin.
    """
    if req.reason not in REPLAN_LABELS:
        raise HTTPException(400, "Motif inconnu")
    delegue = _target_delegue(db, user, None)
    start = datetime.combine(req.day, time(0))
    if req.from_time:
        h, m = (int(x) for x in req.from_time.split(":"))
        start = datetime.combine(req.day, time(h, m))
    elif req.day == now().date():
        start = now().replace(second=0, microsecond=0)
    visits = list(db.scalars(select(Visit).where(
        Visit.delegue_id == delegue, Visit.status == VisitStatus.PLANIFIEE,
        Visit.planned_at >= datetime.combine(req.day, time(0)),
        Visit.planned_at < datetime.combine(req.day + timedelta(days=1), time(0))).order_by(Visit.planned_at)))
    remaining = [v for v in visits if v.planned_at >= start]
    if req.reason == "annulation":
        return _replan_cancellation(db, delegue, req, visits, start)
    if req.reason == "medecin_absent":
        targets = [v for v in visits if v.id in set(req.visit_ids)]
        if not targets:
            raise HTTPException(400, "Choisissez la ou les visites concernées")
    elif req.reason == "journee_interrompue":
        targets = remaining
    else:
        targets = []

    moves: list[ReplanMove] = []
    taken: dict[date, set[datetime]] = {}
    end = datetime.combine(req.day, DAY_END)
    if req.reason == "retard":
        for v in remaining:
            new_at = v.planned_at + timedelta(minutes=req.delay_min)
            if new_at <= end:
                moves.append(ReplanMove(
                    visit_id=v.id, doctor_id=v.doctor_id, doctor_name=v.doctor.full_name, district=v.doctor.district,
                    old_at=v.planned_at, new_at=new_at, kind="decalee",
                    why=f"Décalée de {req.delay_min} min pour absorber le retard"
                        + (". Rendez-vous confirmé : prévenir le cabinet" if v.confirmed else "")))
            else:
                targets.append(v)
    unplaced = []
    for v in targets:
        found = _next_free_slot(db, delegue, v.doctor, req.day, taken)
        if found is None:
            unplaced.append(v.doctor.full_name)
            continue
        new_at, why = found
        if req.reason == "retard":
            why = f"Finirait après {DAY_END:%H:%M} avec le retard. {why}"
        if v.confirmed:
            why += ". Rendez-vous confirmé : prévenir le cabinet"
        moves.append(ReplanMove(
            visit_id=v.id, doctor_id=v.doctor_id, doctor_name=v.doctor.full_name, district=v.doctor.district,
            old_at=v.planned_at, new_at=new_at, kind="reportee", why=why))

    moves.sort(key=lambda m: m.old_at)
    moved = {m.visit_id for m in moves}
    shifted = sum(m.kind == "decalee" for m in moves)
    postponed = len(moves) - shifted
    parts = []
    if shifted:
        parts.append(f"{shifted} visite{'s' if shifted > 1 else ''} décalée{'s' if shifted > 1 else ''} dans la journée")
    if postponed:
        parts.append(f"{postponed} reportée{'s' if postponed > 1 else ''} au prochain jour où le médecin reçoit")
    summary = (", ".join(parts) + ".") if parts else "Aucune visite à déplacer pour ce motif."
    if unplaced:
        summary += (f" Pas de place dans les deux semaines pour {', '.join(unplaced)} : "
                    "à reporter vous-même depuis le planning.")
    return ReplanProposal(day=req.day, reason_label=REPLAN_LABELS[req.reason], moves=moves,
                          unchanged=len([v for v in visits if v.id not in moved]), summary=summary)


def _slot_of(t: datetime) -> str:
    return "matin" if t.hour < 12 else "midi" if t.hour < 14 else "apres_midi"


def _route_km_of(stops: list[tuple[datetime, Doctor]]) -> float:
    pts = [_pos(doc) for _, doc in sorted(stops, key=lambda x: x[0]) if doc.latitude]
    return round(sum(_road_km(a, b) for a, b in zip(pts, pts[1:])), 1)


def _replan_cancellation(db: Session, delegue: int, req: ReplanRequest, visits: list[Visit],
                         start: datetime) -> ReplanProposal:
    """
    Un médecin annule. Règles :
      1. Les rendez-vous CONFIRMÉS avec le cabinet ne bougent jamais (heure gardée).
      2. Les visites avant l'annulation ne bougent pas non plus.
      3. La place libérée est proposée à un médecin CIBLÉ à voir qui reçoit ce jour-là sur ce créneau, près du trajet
         (même arbitrage que « Remplir ma semaine ») ; à défaut un hors cible à moins de 2 km ; sinon elle reste libre.
      4. Les visites non confirmées qui suivent sont remises dans l'ordre du trajet le plus court, sans quitter
         leur créneau de réception (matin, midi, après-midi).
      5. Le médecin qui annule : si c'est un ciblé, un nouveau rendez-vous est proposé à son prochain jour de réception.
    Rien n'est enregistré avant la validation du délégué.
    """
    ids = set(req.visit_ids)
    cancelled = [v for v in visits if v.id in ids]
    if not cancelled:
        raise HTTPException(400, "Choisissez la visite annulée")
    first = min(v.planned_at for v in cancelled)
    others = [v for v in visits if v.id not in ids]
    pivot = max(first, start)
    movable = [v for v in others if not v.confirmed and v.planned_at >= pivot]
    fixed = [v for v in others if v not in movable]  # confirmés, ou avant l'annulation
    locked = [ReplanLocked(visit_id=v.id, doctor_name=v.doctor.full_name, district=v.doctor.district, at=v.planned_at)
              for v in others if v.confirmed and v.planned_at >= start]

    # 3. Qui mettre à la place libérée ? Arbitrage ciblage / fréquence / proximité
    day_doctor_ids = {v.doctor_id for v in visits}
    candidates = {r.doctor_id: r for r in _recommend_for(db, delegue, as_of=req.day)}
    pool = [d for d in db.scalars(select(Doctor).where(Doctor.id.in_(candidates)))
            if d.id not in day_doctor_ids and d.latitude and _receives(d, req.day)]
    last = last_visit_dates(db, [d.id for d in pool])
    month = _month_counts(db, delegue, req.day)
    stops = [v for v in others if v.doctor.latitude]
    added: list[tuple[datetime, Doctor, ScoreBreakdown, str]] = []
    used: set[int] = set()
    for c in sorted(cancelled, key=lambda v: v.planned_at):
        slot = _slot_of(c.planned_at)
        if c.planned_at < start or not stops:
            continue
        # Proximité mesurée aux arrêts qui encadrent la place libérée (le détour réel)
        prev = max((v for v in stops if v.planned_at < c.planned_at), key=lambda v: v.planned_at, default=None)
        nxt = min((v for v in stops if v.planned_at > c.planned_at), key=lambda v: v.planned_at, default=None)
        neighbours = [(v, "arrêt précédent") for v in (prev,) if v] + [(v, "arrêt suivant") for v in (nxt,) if v]
        best = None
        for doc in pool:
            if doc.id in used or (doc.preferred_slot or "matin") != slot:
                continue
            near, label = min(neighbours, key=lambda n: _road_km(_pos(n[0].doctor), _pos(doc)))
            km = _road_km(_pos(near.doctor), _pos(doc))
            limit = ADD_MAX_KM if doc.frequency else FILL_KM
            if km > limit:
                continue
            b = _breakdown(doc, req.day, last.get(doc.id), month.get(doc.id, 0), km,
                           f"de {near.doctor.full_name} ({label})")
            key = (bool(doc.frequency), b.total, -doc.id)  # 1. un ciblé passe toujours avant un hors cible
            if best is None or key > best[0]:
                best = (key, doc, b)
        if best:
            _, doc, b = best
            used.add(doc.id)
            role = "cible" if doc.frequency else "comble"
            added.append((c.planned_at, doc, b, _arbitration_text(doc, b, role)))

    # 4. Visites non confirmées après l'annulation, créneau par créneau : deux variantes comparées
    #    a) on garde l'ordre prévu (la visite ajoutée prend la place libérée ; sans ajout, les suivantes avancent)
    #    b) ordre du plus proche voisin ; retenue seulement si elle raccourcit vraiment le trajet (≥ 0,5 km)
    new_times: dict[int, datetime] = {}       # visit_id -> nouvelle heure
    added_times: dict[int, datetime] = {}     # doctor_id -> heure
    prev_name: dict[int, str] = {}
    freed = [c.planned_at for c in cancelled if c.planned_at >= pivot]

    def day_stops() -> list[tuple[datetime, Doctor]]:
        return [(x.planned_at, x.doctor) for x in fixed] + \
               [(new_times.get(v.id, v.planned_at), v.doctor) for v in movable] + \
               [(added_times[doc.id], doc) for _, doc, _, _ in added if doc.id in added_times]

    for slot in ("matin", "midi", "apres_midi"):
        group: list[tuple[str, int, Doctor, datetime]] = [("visite", v.id, v.doctor, v.planned_at) for v in movable
                                                          if _slot_of(v.planned_at) == slot]
        group += [("ajout", doc.id, doc, at) for at, doc, _, _ in added if _slot_of(at) == slot]
        if not group:
            continue
        times = sorted({g[3] for g in group} | {t for t in freed if _slot_of(t) == slot})[:len(group)]

        def assign(order: list) -> dict:
            return {(g[0], g[1]): t for g, t in zip(order, times)}

        keep = assign(sorted(group, key=lambda g: g[3]))
        # Plus proche voisin, en partant de l'arrêt qui précède le créneau
        nn_order, rest = [], list(group)
        for t in times:
            before = [p for p in day_stops() if p[0] < t and p[1].id not in {g[2].id for g in rest}]
            before += [(tt, g[2]) for g, tt in zip(nn_order, times) if tt < t]
            ref = max(before, key=lambda p: p[0])[1] if before else None
            pick = (min(rest, key=lambda g: (_road_km(_pos(ref), _pos(g[2])), g[1])) if ref is not None
                    else min(rest, key=lambda g: g[3]))
            rest.remove(pick)
            nn_order.append(pick)
        nn = assign(nn_order)

        def km_with(choice: dict) -> float:
            saved = (dict(new_times), dict(added_times))
            for (kind, key), t in choice.items():
                (new_times if kind == "visite" else added_times)[key] = t
            km = _route_km_of(day_stops())
            new_times.clear(), new_times.update(saved[0]), added_times.clear(), added_times.update(saved[1])
            return km

        choice = nn if km_with(nn) <= km_with(keep) - 0.5 else keep
        for (kind, key), t in choice.items():
            (new_times if kind == "visite" else added_times)[key] = t

    # Arrêt précédent de chaque visite dans la nouvelle journée (pour expliquer l'ordre)
    ordered = sorted(day_stops(), key=lambda p: p[0])
    for prev, cur in zip(ordered, ordered[1:]):
        prev_name[cur[1].id] = prev[1].full_name

    moves: list[ReplanMove] = []
    names = ", ".join(c.doctor.full_name for c in cancelled)
    for c in cancelled:
        moves.append(ReplanMove(
            visit_id=c.id, doctor_id=c.doctor_id, doctor_name=c.doctor.full_name, district=c.doctor.district,
            old_at=c.planned_at, new_at=None, kind="annulee", required=True,
            why="Annulée par le médecin" + (" (le rendez-vous était confirmé)" if c.confirmed else "")))
    for v in movable:
        t = new_times.get(v.id, v.planned_at)
        if t == v.planned_at:
            continue
        ref = prev_name.get(v.doctor_id)
        if t < v.planned_at and t in freed:
            why = f"Avancée à {t:%H:%M} pour reprendre la place libérée par {names}"
        elif t < v.planned_at:
            why = f"Avancée à {t:%H:%M} : nouvel ordre de passage, trajet plus court" + (f", juste après {ref}" if ref else "")
        else:
            why = f"Nouvel ordre de passage, trajet plus court" + (f" : juste après {ref}" if ref else "")
        why += ", même créneau de réception. Rendez-vous non confirmé : prévenir le cabinet"
        moves.append(ReplanMove(visit_id=v.id, doctor_id=v.doctor_id, doctor_name=v.doctor.full_name,
                                district=v.doctor.district, old_at=v.planned_at, new_at=t, kind="decalee", why=why))
    for at, doc, b, text in added:
        moves.append(ReplanMove(visit_id=None, doctor_id=doc.id, doctor_name=doc.full_name, district=doc.district,
                                old_at=None, new_at=added_times.get(doc.id, at), kind="ajoutee", breakdown=b,
                                why=f"Place libérée proposée à ce médecin. {text}. {b.proximite_why}"))
    # 5. Nouveau rendez-vous pour le médecin ciblé qui annule
    taken: dict[date, set[datetime]] = {}
    for c in cancelled:
        if not c.doctor.frequency:
            continue
        found = _next_free_slot(db, delegue, c.doctor, req.day, taken)
        if found:
            new_at, why = found
            moves.append(ReplanMove(
                visit_id=None, doctor_id=c.doctor_id, doctor_name=c.doctor.full_name, district=c.doctor.district,
                old_at=None, new_at=new_at, kind="ajoutee",
                why=f"Nouveau rendez-vous : médecin ciblé {c.doctor.frequency}, la visite compte pour le CPA. {why}"))

    before_km = _route_km_of([(v.planned_at, v.doctor) for v in visits if v.planned_at >= pivot or v in fixed])
    after_stops = [(x.planned_at, x.doctor) for x in fixed] + \
                  [(new_times.get(v.id, v.planned_at), v.doctor) for v in movable] + \
                  [(added_times.get(doc.id, at), doc) for at, doc, _, _ in added]
    after_km = _route_km_of(after_stops)
    shifted = sum(m.kind == "decalee" for m in moves)
    filled = sum(m.kind == "ajoutee" and m.old_at is None and m.new_at and m.new_at.date() == req.day for m in moves)
    parts = [f"{len(locked)} rendez-vous confirmé{'s' if len(locked) > 1 else ''} gardé{'s' if len(locked) > 1 else ''} "
             "à leur heure"] if locked else ["Aucun rendez-vous confirmé dans la suite de la journée"]
    if filled:
        parts.append("la place libérée est proposée à un médecin " +
                     ("ciblé" if any(doc.frequency for _, doc, _, _ in added) else "hors cible") + " près du trajet")
    elif shifted:
        parts.append("pas de médecin à voir près du trajet sur ce créneau : les visites suivantes avancent")
    else:
        parts.append("pas de médecin à voir près du trajet sur ce créneau : la place reste libre")
    if shifted:
        pl = "s" if shifted > 1 else ""
        parts.append(f"{shifted} visite{pl} non confirmée{pl} remise{pl} dans l'ordre du trajet le plus court")
    summary = parts[0] + ", " + ", ".join(parts[1:]) + "."
    return ReplanProposal(day=req.day, reason_label=REPLAN_LABELS["annulation"], moves=moves,
                          unchanged=len(others) - shifted, summary=summary, locked=locked,
                          route_km_before=before_km, route_km_after=after_km)


def apply_replan(db: Session, user: User, items: list[ReplanItem]) -> int:
    """
    Le délégué valide. Dans l'ordre : les annulations (faits constatés), puis les déplacements
    (mêmes règles que « Déplacer une visite »), puis les visites ajoutées (mêmes règles que « Planifier »).
    """
    order = {"annuler": 0, "deplacer": 1, "ajouter": 2}
    for item in sorted(items, key=lambda i: order.get(i.kind, 1)):
        if item.kind == "annuler":
            visit_service.cancel_visit(db, user, item.visit_id, VisitCancel(reason="Annulée par le médecin"))
        elif item.kind == "ajouter":
            if item.doctor_id is None or item.planned_at is None:
                raise HTTPException(400, "Médecin et heure obligatoires pour ajouter une visite")
            visit_service.plan_visit(db, user, VisitCreate(doctor_id=item.doctor_id, planned_at=item.planned_at,
                                                           notes="Ajoutée par « Imprévu ? » (place libérée)"))
        else:
            if item.visit_id is None or item.planned_at is None:
                raise HTTPException(400, "Visite et heure obligatoires pour un déplacement")
            visit_service.reschedule_visit(db, user, item.visit_id, VisitReschedule(planned_at=item.planned_at))
    return len(items)
