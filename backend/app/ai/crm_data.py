"""
╔══════════════════════════════════════════════════════════════════════╗
║  IA n°2 (suite) — ASSISTANT NOOR : « MES CHIFFRES »                  ║
║  Statut : implémenté (règles ; Claude facultatif, avec des outils)    ║
╚══════════════════════════════════════════════════════════════════════╝

Objectif
    Répondre aux questions d'un délégué sur SES données : « Quel est mon CPA ? »,
    « Quels médecins F2 n'ai-je pas vus ? », « Ma tournée de demain ? »...
    L'assistant ne devine jamais un chiffre : il appelle des OUTILS qui interrogent
    la base avec les mêmes calculs que les pages de l'application
    (activity_service pour le CPA, objective_service pour les objectifs...),
    et cite la page où vérifier (lien « /statistiques », « /objectifs »...).

Les outils (un outil = une fonction Python + sa description pour Claude)
    indicateurs_activite      CPA, couverture, moyenne de visites / jour, jours travaillés
    medecins_a_voir           médecins ciblés pas encore vus à la bonne fréquence ce mois-ci
    visites_du_jour           la tournée d'un jour (aujourd'hui, demain, lundi, une date...)
    objectifs_du_mois         avancement de l'objectif mensuel
    comptes_rendus_en_attente visites passées sans compte-rendu

Deux façons de choisir l'outil
    - avec Claude (ANTHROPIC_API_KEY) : Claude lit la question, choisit le ou les outils
      et leurs paramètres (« tool use »), puis rédige la réponse à partir des résultats ;
    - sans clé : des règles (mots-clés) choisissent l'outil, et la réponse est une
      phrase type remplie avec les résultats.

Droits d'accès
    Les outils passent par services/access.py : un délégué ne voit que ses données
    (demander le CPA d'un collègue renvoie un refus) ; un superviseur voit son équipe.
"""
import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import llm
from app.ai.pharmacovigilance import normalize
from app.ai.schemas import AnswerItem, AskRequest, AskResponse, Citation
from app.models import Doctor, User, Visit
from app.models.enums import VISITS_PER_MONTH, Frequency, Role, VisitStatus
from app.services import access, activity_service, objective_service
from app.services.dates import month_bounds, now, period_label, period_of, previous_periods
from app.services.doctor_service import last_visit_dates, next_planned_visits

MONTHS_SHORT = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
STATUS_LABELS = {"planifiee": "planifiée", "realisee": "réalisée", "annulee": "annulée", "reportee": "reportée"}
PROGRESS_LABELS = {"en_avance": "en avance", "dans_les_temps": "dans les temps", "en_retard": "en retard"}


# ---------------------------------------------------------------------------
# Petits utilitaires d'affichage (format français, comme src/lib/format.ts)
# ---------------------------------------------------------------------------

def fmt_date(d: date | datetime) -> str:
    """date(2026, 10, 16) -> « 16 oct. 2026 »."""
    return f"{d.day} {MONTHS_SHORT[d.month - 1]} {d.year}"


def fmt_pct(x: float) -> str:
    """62.5 -> « 62,5 % » ; 40.0 -> « 40 % »."""
    return f"{x:.1f}".rstrip("0").rstrip(".").replace(".", ",") + " %"


def _specialty(name: str) -> str:
    """« Généraliste » → « généraliste », mais « ORL » reste « ORL »."""
    return name if name.isupper() else name.lower()


def _plural(n: int, word: str) -> str:
    """« 0 médecin », « 1 médecin », « 3 médecins » (0 et 1 au singulier, comme en français)."""
    return f"{n} {word}{'s' if n > 1 else ''}"


def _vu(n: int) -> str:
    return "vus" if n > 1 else "vu"


def fmt_num(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", ",")


class ToolError(Exception):
    """Erreur expliquée au délégué (ex. accès refusé) : renvoyée telle quelle à Claude ou dans la réponse."""


@dataclass
class ToolResult:
    data: dict                       # résultat brut (envoyé à Claude en JSON)
    text: str                        # réponse rédigée sans Claude
    citation: Citation               # source : page de l'application où vérifier
    extra: list[str] = field(default_factory=list)  # lignes de détail (liste de médecins, de visites...)
    items: list[AnswerItem] = field(default_factory=list)  # lignes cliquables (ex. médecins non conformes)


# ---------------------------------------------------------------------------
# Qui est concerné ? (soi-même, un délégué nommé, ou toute l'équipe)
# ---------------------------------------------------------------------------

def find_delegue(db: Session, text: str) -> User | None:
    """Délégué dont le prénom ou le nom apparaît dans le texte (« le CPA de Hamza »)."""
    q = f" {normalize(text)} "
    for d in db.scalars(select(User).where(User.role == Role.DELEGUE)):
        for part in normalize(d.name).replace("-", " ").split():
            if len(part) >= 4 and re.search(rf"\b{re.escape(part)}\b", q):
                return d
    return None


def _targets(db: Session, user: User, delegue: str) -> list[User]:
    """Délégués concernés par la question, en respectant les droits d'accès."""
    if delegue.strip():
        found = find_delegue(db, delegue)
        if found is None:
            raise ToolError(f"Je ne trouve pas de délégué nommé « {delegue} ».")
        if found.id not in access.visible_delegue_ids(db, user):
            raise ToolError("Vous ne pouvez consulter que vos propres données (ou celles de votre équipe si vous êtes superviseur).")
        return [found]
    ids = access.visible_delegue_ids(db, user)
    return list(db.scalars(select(User).where(User.id.in_(ids)).order_by(User.name)))


def _who(user: User, targets: list[User]) -> str:
    """« Votre », « L'équipe », ou « Hamza Ait Lahcen » : le sujet de la phrase."""
    if len(targets) == 1 and targets[0].id == user.id:
        return "vous"
    if len(targets) == 1:
        return targets[0].name
    return "l'équipe"


def _de(name: str) -> str:
    """« de Hamza », « d'Imane », « de l'équipe »."""
    # « y » suivi d'une voyelle est une consonne : « de Youssef », « de Yassine »
    return f"d'{name}" if normalize(name[:1]) in "aeiouh" and not name.startswith("l'") else f"de {name}"


# ---------------------------------------------------------------------------
# Les outils
# ---------------------------------------------------------------------------

def _vs_objective(freq: str, value: float) -> str:
    """« objectif 85 % atteint » ou « objectif 85 % non atteint » (objectifs du laboratoire)."""
    target = activity_service.objectives()[freq]
    return f"objectif {target} % {'atteint' if value >= target else 'non atteint'}"


def indicateurs_activite(db: Session, user: User, mois: str = "courant", delegue: str = "", focus: str = "cpa") -> ToolResult:
    """CPA, couverture, moyenne de visites par jour : mêmes calculs que la page Statistiques."""
    targets = _targets(db, user, delegue)
    period = _resolve_period(mois)
    rows, team, _ = activity_service.activity_rows(db, targets, period)
    row = rows[0] if len(rows) == 1 else team
    first, last = activity_service.period_range(period)
    is_current = period == period_of(now().date())
    when = f"en {period_label(period)}" + (f" (à date du {fmt_date(last)})" if is_current else "")
    who = _who(user, targets)

    data = {
        "periode": period_label(period), "a_date_du": last.isoformat(), "concerne": who,
        "cpa_pct": row.cpa_pct, "cpa_f1_pct": row.cpa_f1_pct, "cpa_f2_pct": row.cpa_f2_pct,
        "couverture_pct": row.coverage_pct, "moyenne_visites_par_jour": row.avg_visits_per_day,
        "visites_realisees": row.calls, "medecins_vus": row.contacts, "jours_travailles": row.worked_days,
        "medecins_cibles": row.targeted, "cibles_f1": row.targeted_f1, "cibles_f2": row.targeted_f2,
        "f1_vus_au_moins_1_fois": row.f1_ok, "f2_vus_au_moins_2_fois": row.f2_ok,
        "cibles_vus": row.targeted_visited,
        "definition_cpa": "(F1 vus au moins 1 fois + F2 vus au moins 2 fois) / médecins ciblés",
        "objectifs_cpa_pct": activity_service.objectives(),
    }
    if len(rows) > 1:
        data["par_delegue"] = [{"delegue": r.name, "cpa_pct": r.cpa_pct, "couverture_pct": r.coverage_pct,
                                "moyenne_visites_par_jour": r.avg_visits_per_day} for r in rows]

    subject = {"cpa": "CPA", "couverture": "couverture de la cible", "moyenne": "moyenne de visites par jour"}
    values = {"cpa": fmt_pct(row.cpa_pct), "couverture": fmt_pct(row.coverage_pct), "moyenne": fmt_num(row.avg_visits_per_day)}
    details = {
        "cpa": f"{_plural(row.f1_ok, 'médecin')} F1 sur {row.targeted_f1} {_vu(row.f1_ok)} au moins une fois "
               f"(CPA F1 {fmt_pct(row.cpa_f1_pct)}, {_vs_objective('F1', row.cpa_f1_pct)}) et "
               f"{_plural(row.f2_ok, 'médecin')} F2 sur {row.targeted_f2} "
               f"{_vu(row.f2_ok)} au moins deux fois (CPA F2 {fmt_pct(row.cpa_f2_pct)}, {_vs_objective('F2', row.cpa_f2_pct)})",
        "couverture": f"{row.targeted_visited} médecins ciblés vus sur {row.targeted}",
        "moyenne": f"{row.calls} visites sur {fmt_num(row.worked_days)} jours travaillés",
    }
    focus = focus if focus in subject else "cpa"
    article = "Le" if focus == "cpa" else "La"
    owner = "Votre" if who == "vous" else f"{article}"
    first = (f"{owner} {subject[focus]}{'' if who == 'vous' else ' ' + _de(who)} est de {values[focus]} {when} : "
             f"{details[focus]}.")
    others = [f"{subject[k][0].upper() + subject[k][1:]} : {values[k]} ({details[k]})." for k in subject if k != focus]
    text = " ".join([first] + others)
    if focus == "cpa" and is_current:
        # Mois en cours = chiffres « à date », forcément bas en début de mois : on rappelle le dernier mois complet
        prev = previous_periods(period, 2)[0]
        prev_rows, prev_team, _ = activity_service.activity_rows(db, targets, prev)
        p = prev_rows[0] if len(prev_rows) == 1 else prev_team
        data["dernier_mois_complet"] = {"periode": period_label(prev), "cpa_pct": p.cpa_pct,
                                        "cpa_f1_pct": p.cpa_f1_pct, "cpa_f2_pct": p.cpa_f2_pct}
        text += (f"\n\nLe mois en cours n'est pas terminé. Sur le dernier mois complet ({period_label(prev)}), "
                 f"le CPA était de {fmt_pct(p.cpa_pct)} : CPA F1 {fmt_pct(p.cpa_f1_pct)} ({p.f1_ok} sur {p.targeted_f1}), "
                 f"CPA F2 {fmt_pct(p.cpa_f2_pct)} ({p.f2_ok} sur {p.targeted_f2}). "
                 f"Par rapport aux objectifs du laboratoire : F1 {_vs_objective('F1', p.cpa_f1_pct)}, "
                 f"F2 {_vs_objective('F2', p.cpa_f2_pct)}.")
    if focus == "cpa" and len(rows) == 1:
        text += ("\n\nPour voir quels médecins ne sont pas conformes au ciblage, et pourquoi, demandez par exemple : "
                 "« Quels médecins F1 ne sont pas conformes en " + period_label(previous_periods(period, 2)[0] if is_current else period).split()[0] + " ? »")
    extra = [f"{r.name} : CPA {fmt_pct(r.cpa_pct)}, couverture {fmt_pct(r.coverage_pct)}" for r in rows] if len(rows) > 1 else []
    citation = Citation(
        document_id=0, document_title="Vos données NOOR : statistiques d'activité", section=period_label(period).capitalize(),
        excerpt=f"CPA {fmt_pct(row.cpa_pct)}, couverture {fmt_pct(row.coverage_pct)}, "
                f"{fmt_num(row.avg_visits_per_day)} visites par jour, {row.targeted} médecins ciblés.",
        link="/statistiques" if is_current else f"/statistiques?mois={period}",
    )
    return ToolResult(data, text, citation, extra)


def medecins_a_voir(db: Session, user: User, frequence: str = "tous", delegue: str = "", limite: int = 8) -> ToolResult:
    """Médecins ciblés qui n'ont pas encore eu leur nombre de visites du mois (F1 : 1, F2 : 2)."""
    targets = _targets(db, user, delegue)
    ids = [t.id for t in targets]
    names = {t.id: t.name for t in targets}
    first, last = activity_service.period_range(period_of(now().date()))
    frequencies, visits = activity_service._raw_counts(db, ids, first, last)  # mêmes comptes que le CPA

    wanted = {Frequency.F1, Frequency.F2} if frequence not in ("F1", "F2") else {Frequency(frequence)}
    missing = [doc for doc, (_, f) in frequencies.items() if f in wanted and visits[doc] < VISITS_PER_MONTH[Frequency(f)]]
    doctors = {d.id: d for d in db.scalars(select(Doctor).where(Doctor.id.in_(missing)))}
    last_seen = last_visit_dates(db, missing)
    planned = next_planned_visits(db, missing)
    # Priorité : F2 d'abord, potentiel A > B > C, puis le moins vu récemment
    order = sorted(missing, key=lambda i: (doctors[i].frequency != Frequency.F2, doctors[i].segment,
                                           last_seen.get(i) or datetime.min))

    def line(i: int) -> str:
        d = doctors[i]
        need = VISITS_PER_MONTH[Frequency(d.frequency)]
        seen = f"vu {visits[i]} fois sur {need} ce mois-ci" if visits[i] else "pas encore vu ce mois-ci"
        nxt = f", visite prévue le {fmt_date(planned[i])}" if i in planned else ", aucune visite planifiée"
        owner = f" ({names[d.delegue_id]})" if len(targets) > 1 else ""
        return f"{d.full_name}, {_specialty(d.specialty)}, {d.frequency} segment {d.segment}, {seen}{nxt}{owner}"

    label = {"F1": "F1", "F2": "F2"}.get(frequence, "ciblés F1 et F2")
    n_planned = sum(1 for i in missing if i in planned)
    who = _who(user, targets)
    if not missing:
        text = f"Tous les médecins {label} ont déjà eu leurs visites de {period_label(period_of(now().date()))}. Bravo !"
    else:
        text = (
            f"{len(missing)} médecins {label} {_de(who) + ' ' if who != 'vous' else ''}n'ont pas encore eu toutes leurs visites "
            f"de {period_label(period_of(now().date()))} ; {n_planned} ont déjà une visite planifiée. "
            f"À voir en priorité :"
        )
    data = {
        "mois": period_label(period_of(now().date())), "frequence": label, "nombre": len(missing),
        "deja_planifies": n_planned,
        "medecins": [
            {"nom": doctors[i].full_name, "specialite": doctors[i].specialty, "frequence": doctors[i].frequency,
             "segment": doctors[i].segment, "visites_ce_mois": visits[i],
             "visites_attendues": VISITS_PER_MONTH[Frequency(doctors[i].frequency)],
             "derniere_visite": last_seen[i].date().isoformat() if i in last_seen else None,
             "prochaine_visite": planned[i].date().isoformat() if i in planned else None,
             "delegue": names[doctors[i].delegue_id]}
            for i in order[:limite]
        ],
    }
    citation = Citation(
        document_id=0, document_title="Vos données NOOR : médecins ciblés", section=f"Médecins {label}",
        excerpt=f"{len(missing)} médecins {label} à voir ce mois-ci, dont {n_planned} déjà planifiés.",
        link="/medecins",
    )
    return ToolResult(data, text, citation, [line(i) for i in order[:limite]])


# ---------------------------------------------------------------------------
# Mois cité dans une question (« novembre », « le mois dernier », « ce mois-ci »)
# ---------------------------------------------------------------------------

MONTHS_FULL = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre",
               "octobre", "novembre", "decembre"]


def parse_month(text: str) -> str | None:
    """
    Mois cité dans le texte, au format « AAAA-MM » (None si aucun mois n'est cité).
    « ce mois-ci » → mois en cours ; « mois dernier » → mois précédent ;
    « novembre » → le dernier mois de novembre écoulé (ou en cours).
    """
    t = normalize(text)
    current = period_of(now().date())
    if m := re.search(r"\b(\d{4})-(\d{2})\b", t):
        return f"{m[1]}-{m[2]}"
    if re.search(r"mois (dernier|precedent|passe)", t):
        return previous_periods(current, 2)[0]
    if re.search(r"ce mois|mois en cours|mois-ci|mois actuel", t):
        return current
    for i, name in enumerate(MONTHS_FULL, start=1):
        # « mars » / « mai » : on exige « en mars », « de mai »... pour ne pas confondre avec un autre mot
        if re.search(rf"\b{name}\b", t) and (len(name) > 4 or re.search(rf"\b(en|de|d|du|mois de) {name}\b", t)):
            year = now().year if i <= now().month else now().year - 1
            return f"{year:04d}-{i:02d}"
    return None


def _resolve_period(mois: str, default: str = "courant") -> str:
    """« courant », « precedent », « AAAA-MM » ou un nom de mois → période « AAAA-MM » disponible."""
    current = period_of(now().date())
    mois = (mois or default).strip()
    if mois == "courant":
        period = current
    elif mois == "precedent":
        period = previous_periods(current, 2)[0]
    else:
        period = parse_month(mois) or current
    available = activity_service.available_periods()
    if period not in available:
        raise ToolError(f"Les données de démonstration couvrent les mois de {period_label(available[-1])} "
                        f"à {period_label(available[0])}.")
    return period


# ---------------------------------------------------------------------------
# Analyse du CPA : quels médecins ciblés ne sont pas conformes, et pourquoi ?
# ---------------------------------------------------------------------------

def analyse_cpa(db: Session, user: User, mois: str = "precedent", frequence: str = "tous",
                delegue: str = "", limite: int = 60) -> ToolResult:
    """
    Médecins ciblés NON CONFORMES sur un mois : pas vus du tout, ou vus moins souvent que prévu
    (F1 : 1 visite, F2 : 2 visites). Les comptes viennent de activity_service (les mêmes que le CPA
    de la page Statistiques) : non conformes + conformes = médecins ciblés, à l'unité près.

    Pour chaque médecin, NOOR cherche aussi la CAUSE dans le planning du mois :
    visite annulée ou reportée (avec le motif), visite passée sans compte-rendu, visite encore à venir,
    ou aucune visite planifiée. C'est ce qui permet d'agir (replanifier, saisir un compte-rendu...).

    Par défaut : le dernier mois complet (un mois en cours n'est pas terminé, les écarts peuvent encore se rattraper).
    """
    targets = _targets(db, user, delegue)
    ids = [t.id for t in targets]
    names = {t.id: t.name for t in targets}
    period = _resolve_period(mois, "precedent")
    first, last = activity_service.period_range(period)
    is_current = period == period_of(now().date())
    rows, team, _ = activity_service.activity_rows(db, targets, period)
    row = rows[0] if len(rows) == 1 else team
    frequencies, visits = activity_service._raw_counts(db, ids, first, last)  # mêmes comptes que le CPA

    freq = frequence if frequence in ("F1", "F2") else "tous"
    wanted = {Frequency.F1, Frequency.F2} if freq == "tous" else {Frequency(freq)}
    targeted = [doc for doc, (_, f) in frequencies.items() if f in wanted]
    missing = [doc for doc in targeted if visits[doc] < VISITS_PER_MONTH[Frequency(frequencies[doc][1])]]
    doctors = {d.id: d for d in db.scalars(select(Doctor).where(Doctor.id.in_(missing)))}

    # Planning du mois pour ces médecins : annulations, reports, visites sans compte-rendu, visites à venir
    start = datetime.combine(first, datetime.min.time())
    end = month_bounds(period)[1]  # 1er jour du mois suivant
    month_visits: dict[int, list[Visit]] = {}
    for v in db.scalars(select(Visit).where(Visit.doctor_id.in_(missing), Visit.delegue_id.in_(ids),
                                            Visit.planned_at >= start, Visit.planned_at < end,
                                            Visit.status != VisitStatus.REALISEE).order_by(Visit.planned_at)):
        month_visits.setdefault(v.doctor_id, []).append(v)
    # Dernière visite réalisée avant la fin du mois analysé, et première visite réalisée après (rattrapage)
    before = dict(db.execute(select(Visit.doctor_id, func.max(Visit.actual_at)).where(
        Visit.doctor_id.in_(missing), Visit.status == VisitStatus.REALISEE, Visit.actual_at < end).group_by(Visit.doctor_id)).all())
    after = dict(db.execute(select(Visit.doctor_id, func.min(Visit.actual_at)).where(
        Visit.doctor_id.in_(missing), Visit.status == VisitStatus.REALISEE, Visit.actual_at >= end).group_by(Visit.doctor_id)).all())
    current = now()

    def cause(i: int) -> tuple[str, str]:
        """(clé, phrase) : ce que le planning du mois dit de l'écart."""
        vs = month_visits.get(i, [])
        cancelled = [v for v in vs if v.status == VisitStatus.ANNULEE]
        postponed = [v for v in vs if v.status == VisitStatus.REPORTEE]
        no_report = [v for v in vs if v.status == VisitStatus.PLANIFIEE and v.planned_at < current]
        upcoming = [v for v in vs if v.status == VisitStatus.PLANIFIEE and v.planned_at >= current]
        if no_report:
            return "sans_compte_rendu", f"visite du {fmt_date(no_report[0].planned_at)} sans compte-rendu saisi"
        if cancelled:
            v = cancelled[-1]
            reason = f" ({v.cancel_reason[0].lower() + v.cancel_reason[1:]})" if v.cancel_reason else ""
            return "annulee", f"visite du {fmt_date(v.planned_at)} annulée{reason}"
        if postponed:
            return "reportee", f"visite du {fmt_date(postponed[-1].planned_at)} reportée"
        if upcoming:
            return "a_venir", f"visite prévue le {fmt_date(upcoming[0].planned_at)}"
        return "non_planifiee", "aucune visite planifiée ce mois-là"

    causes = {i: cause(i) for i in missing}
    # Priorité : potentiel A > B > C, puis jamais vus avant ceux vus une fois, puis le moins vu récemment
    order = sorted(missing, key=lambda i: (doctors[i].segment, visits[i] > 0, before.get(i) or datetime.min))

    def need(i: int) -> int:
        return VISITS_PER_MONTH[Frequency(doctors[i].frequency)]

    def title(i: int) -> str:
        d = doctors[i]
        owner = f" ({names[d.delegue_id]})" if len(targets) > 1 else ""
        return f"{d.full_name}, {_specialty(d.specialty)}, {d.district}, {d.frequency} segment {d.segment}{owner}"

    def detail(i: int) -> str:
        status = "jamais visité" if visits[i] == 0 else f"visité {visits[i]} fois au lieu de {need(i)}"
        seen = f"dernière visite le {fmt_date(before[i])}" if i in before else "aucune visite depuis 6 mois"
        caught = f", revu depuis le {fmt_date(after[i])}" if i in after else ""
        return f"{status} (prévu {need(i)}, réalisé {visits[i]}) ; {causes[i][1]} ; {seen}{caught}"

    # --- Chiffres du CPA (identiques à la page Statistiques) ---
    label = {"F1": "F1", "F2": "F2"}.get(freq, "ciblés F1 et F2")
    pct = {"F1": row.cpa_f1_pct, "F2": row.cpa_f2_pct}.get(freq, row.cpa_pct)
    ok = {"F1": row.f1_ok, "F2": row.f2_ok}.get(freq, row.f1_ok + row.f2_ok)
    total = {"F1": row.targeted_f1, "F2": row.targeted_f2}.get(freq, row.targeted)
    cpa_name = {"F1": "CPA F1", "F2": "CPA F2"}.get(freq, "CPA")
    who = _who(user, targets)
    when = (f"{period_label(period)} (mois en cours, à date du {fmt_date(last)})" if is_current
            else f"{period_label(period)} (mois complet)")
    owner = "Votre" if who == "vous" else "Le"
    of_who = "" if who == "vous" else " " + _de(who)
    never = sum(1 for i in missing if visits[i] == 0)
    partial = len(missing) - never
    count = Counter(k for k, _ in causes.values())
    seg_a = [i for i in missing if doctors[i].segment == "A"]

    text = (f"{owner} {cpa_name}{of_who} en {when} est de {fmt_pct(pct)} : {_plural(ok, 'médecin')} {label} sur {total} "
            f"{'ont été vus' if ok > 1 else 'a été vu'} à la fréquence prévue.")
    if not missing:
        text += f" Aucun médecin {label} n'est non conforme : le ciblage a été entièrement respecté."
    else:
        many = len(missing) > 1
        if not partial:
            kinds = "aucun n'a été visité dans le mois" if many else "il n'a pas été visité dans le mois"
        elif not never:
            kinds = ("tous ont été visités une seule fois au lieu de deux" if many
                     else "il a été visité une seule fois au lieu de deux")
        else:
            kinds = (f"{never} jamais visité{'s' if never > 1 else ''} et {partial} médecin{'s' if partial > 1 else ''} "
                     f"F2 visité{'s' if partial > 1 else ''} une seule fois au lieu de deux")
        text += (f"\n\n{_plural(len(missing), 'médecin')} {label} "
                 f"{'ne sont pas conformes' if many else "n'est pas conforme"} au ciblage : {kinds}. "
                 f"Vérification : {ok} conformes + {len(missing)} non conformes = {total} ciblés.")
        reasons = {
            "non_planifiee": "n'avaient aucune visite planifiée ce mois-là (à planifier)",
            "annulee": "avaient une visite annulée, non replanifiée",
            "reportee": "avaient une visite reportée",
            "sans_compte_rendu": "ont une visite passée sans compte-rendu saisi (si elle a eu lieu, saisir le compte-rendu la rend conforme)",
            "a_venir": "ont déjà une visite prévue d'ici la fin du mois",
        }
        why = [f"{count[k]} {reasons[k]}" for k in reasons if count[k]]
        text += "\n\nPourquoi ? D'après le planning : " + " ; ".join(why) + "."
        caught_up = sum(1 for i in missing if i in after)
        if caught_up and not is_current:
            text += f" Depuis, {caught_up} {'ont' if caught_up > 1 else 'a'} déjà été revu{'s' if caught_up > 1 else ''}."
        if seg_a:
            text += (f" {len(seg_a)} de ces médecins {'sont' if len(seg_a) > 1 else 'est'} de segment A (fort potentiel) : "
                     f"à revoir en premier, en tête de la liste ci-dessous.")
    data = {
        "mois": period_label(period), "mois_en_cours": is_current, "a_date_du": last.isoformat(), "concerne": who,
        "frequence": label, "cpa_pct": pct, "conformes": ok, "cibles": total, "non_conformes": len(missing),
        "jamais_visites": never, "vus_moins_que_prevu": partial,
        "causes": {k: count[k] for k in ("non_planifiee", "annulee", "reportee", "sans_compte_rendu", "a_venir")},
        "segment_a": len(seg_a), "revus_depuis": sum(1 for i in missing if i in after),
        "regle": "F1 : au moins 1 visite réalisée dans le mois ; F2 : au moins 2. CPA = conformes / ciblés.",
        "medecins": [
            {"nom": doctors[i].full_name, "specialite": doctors[i].specialty, "quartier": doctors[i].district,
             "frequence": doctors[i].frequency, "segment": doctors[i].segment,
             "visites_prevues": need(i), "visites_realisees": visits[i], "cause": causes[i][1],
             "derniere_visite": before[i].date().isoformat() if i in before else None,
             "vu_depuis_le": after[i].date().isoformat() if i in after else None,
             "delegue": names[doctors[i].delegue_id]}
            for i in order[:limite]
        ],
    }
    citation = Citation(
        document_id=0, document_title="Vos données NOOR : statistiques d'activité",
        section=f"{cpa_name}, {period_label(period)}",
        excerpt=f"{cpa_name} {fmt_pct(pct)} : {ok} conformes sur {total} médecins {label}, {len(missing)} non conformes.",
        link=f"/statistiques?mois={period}",
    )
    # La liste affichée est complète (le panneau en montre 8, puis « Afficher les autres ») ;
    # seule la liste envoyée à Claude est limitée
    items = [AnswerItem(text=title(i), detail=detail(i), link=f"/medecins/{i}") for i in order]
    return ToolResult(data, text, citation, [], items)


def parse_day(text: str) -> date | None:
    """« aujourd'hui », « demain », « après-demain », « lundi », « 2026-11-24 », « 24/11 » → date."""
    today = now().date()
    t = normalize(text)
    if m := re.search(r"(\d{4})-(\d{2})-(\d{2})", t):
        return date(int(m[1]), int(m[2]), int(m[3]))
    if m := re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b", t):
        return date(int(m[3] or today.year), int(m[2]), int(m[1]))
    if "apres-demain" in t or "apres demain" in t:
        return today + timedelta(days=2)
    if "demain" in t:
        return today + timedelta(days=1)
    if "hier" in t:
        return today - timedelta(days=1)
    for i, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name}\b", t):
            return today + timedelta(days=(i - today.weekday()) % 7)  # aujourd'hui si c'est ce jour-là
    if "aujourd" in t or "ce jour" in t:
        return today
    return None


def visites_du_jour(db: Session, user: User, jour: str = "aujourd'hui", delegue: str = "") -> ToolResult:
    """La tournée d'un jour : visites planifiées et réalisées, dans l'ordre de passage."""
    targets = _targets(db, user, delegue)
    day = parse_day(jour) or now().date()
    start = datetime.combine(day, datetime.min.time())
    visits = list(db.scalars(
        select(Visit).where(Visit.delegue_id.in_([t.id for t in targets]),
                            Visit.planned_at >= start, Visit.planned_at < start + timedelta(days=1))
        .order_by(Visit.planned_at)
    ))
    label = "aujourd'hui" if day == now().date() else "demain" if day == now().date() + timedelta(days=1) else f"le {WEEKDAYS[day.weekday()]} {fmt_date(day)}"
    many = len(targets) > 1

    def line(v: Visit) -> str:
        owner = f" ({v.delegue.name})" if many else ""
        return (f"{v.planned_at:%H:%M}, {v.doctor.full_name}, {_specialty(v.doctor.specialty)}, {v.doctor.district} ({v.doctor.city}), "
                f"{STATUS_LABELS.get(v.status, v.status)}{owner}")

    planned = sum(v.status == VisitStatus.PLANIFIEE for v in visits)
    if not visits:
        text = f"Aucune visite prévue {label}."
    else:
        text = f"{len(visits)} visites {label}, dont {planned} encore à faire :"
    data = {"jour": day.isoformat(), "nombre": len(visits), "a_faire": planned,
            "visites": [{"heure": f"{v.planned_at:%H:%M}", "medecin": v.doctor.full_name, "specialite": v.doctor.specialty,
                         "quartier": v.doctor.district, "ville": v.doctor.city, "statut": STATUS_LABELS.get(v.status, v.status),
                         "delegue": v.delegue.name} for v in visits]}
    citation = Citation(
        document_id=0, document_title="Vos données NOOR : planning", section=f"Journée du {fmt_date(day)}",
        excerpt=f"{len(visits)} visites prévues, {planned} encore planifiées.",
        link=f"/planning?vue=jour&date={day.isoformat()}",
    )
    return ToolResult(data, text, citation, [line(v) for v in visits])


def objectifs_du_mois(db: Session, user: User, delegue: str = "") -> ToolResult:
    """Avancement de l'objectif du mois (visites, couverture A, présentations par produit)."""
    targets = _targets(db, user, delegue)
    period = period_of(now().date())
    lines, data = [], []
    for t in targets:
        p = objective_service.get_progress(db, t.id, period)
        if p is None:
            lines.append(f"{t.name} : aucun objectif défini pour {period_label(period)}.")
            continue
        status = PROGRESS_LABELS.get(p.status, p.status)
        lines.append(
            f"{'Vous avez' if t.id == user.id else t.name + ' a'} réalisé {p.done_visits} visites sur {p.target_visits} "
            f"({fmt_pct(p.visits_pct)}, {fmt_pct(p.expected_pct)} attendus à date) : {status}. "
            f"Couverture des médecins A : {fmt_pct(p.coverage_a)} pour un objectif de {p.target_coverage_a} %."
        )
        data.append({"delegue": t.name, **p.model_dump(include={"target_visits", "done_visits", "visits_pct", "expected_pct",
                                                                "coverage_a", "target_coverage_a", "status"}),
                     "produits": [x.model_dump(include={"brand_name", "target", "done"}) for x in p.products]})
    text = lines[0] if len(lines) == 1 else f"Objectifs de {period_label(period)} :"
    citation = Citation(document_id=0, document_title="Vos données NOOR : objectifs", section=period_label(period).capitalize(),
                        excerpt=lines[0] if len(lines) == 1 else f"{len(data)} délégués avec un objectif ce mois-ci.",
                        link="/objectifs")
    return ToolResult({"mois": period_label(period), "objectifs": data}, text, citation, lines if len(lines) > 1 else [])


def comptes_rendus_en_attente(db: Session, user: User, delegue: str = "") -> ToolResult:
    """Visites passées encore « planifiées » : le compte-rendu reste à rédiger."""
    targets = _targets(db, user, delegue)
    current = now()
    visits = list(db.scalars(
        select(Visit).where(Visit.delegue_id.in_([t.id for t in targets]), Visit.status == VisitStatus.PLANIFIEE,
                            Visit.planned_at < current).order_by(Visit.planned_at)
    ))
    late = [v for v in visits if v.planned_at < current - timedelta(hours=48)]
    many = len(targets) > 1
    if not visits:
        text = "Aucun compte-rendu en attente : tout est à jour."
    else:
        text = (f"{len(visits)} comptes-rendus en attente, dont {len(late)} en retard de plus de 48 heures. "
                "Ouvrez la visite dans le planning puis « Rédiger le compte-rendu » :")
    lines = [f"{v.doctor.full_name}, visite du {fmt_date(v.planned_at)} à {v.planned_at:%H:%M}"
             + (f" ({v.delegue.name})" if many else "") for v in visits[:8]]
    data = {"nombre": len(visits), "en_retard_48h": len(late),
            "visites": [{"medecin": v.doctor.full_name, "date": v.planned_at.isoformat(timespec="minutes"),
                         "delegue": v.delegue.name} for v in visits[:8]]}
    citation = Citation(document_id=0, document_title="Vos données NOOR : comptes-rendus", section="En attente",
                        excerpt=f"{len(visits)} en attente, {len(late)} en retard de plus de 48 heures.",
                        link="/tableau-de-bord")
    return ToolResult(data, text, citation, lines)


def ventes_produit(db: Session, user: User, produit: str = "", delegue: str = "") -> ToolResult:
    """Ventes (marché type IMS, fictif) face à l'objectif, et part de marché, d'un produit ou de tout le portefeuille."""
    from app.services import sales_service

    targets = _targets(db, user, delegue)
    card = sales_service.scorecard(db, user, targets[0].id if len(targets) == 1 else None)
    q = normalize(produit)
    chosen = [r for r in card.products if normalize(r.name) in q] if q else []
    status = {"atteint": "objectif atteint", "proche": "proche de l'objectif", "en_retard": "en retard sur l'objectif"}
    if chosen:
        r = chosen[0]
        text = (f"{r.name} ({card.period_label.lower()}) : {fmt_num(round(r.value / 1_000_000, 2))} M DH de ventes, soit {fmt_pct(r.attainment_pct)} "
                f"de l'objectif ({status[r.status]}). Part de marché : {fmt_pct(r.pm or 0)} contre {fmt_pct(r.pm_prev or 0)} "
                f"un an plus tôt. Données de marché fictives de démonstration.")
        lines, link = [], f"/ventes?produit={r.product_id}"
    else:
        late = [r for r in card.products if r.status != "atteint"]
        text = (f"{card.summary} Données fictives de démonstration ({card.period_label.lower()}) :")
        lines = [f"{r.name} : {fmt_pct(r.attainment_pct)} de l'objectif, part de marché {fmt_pct(r.pm or 0)}"
                 for r in (late or card.products)[:6]]
        link = "/ventes"
    citation = Citation(document_id=0, document_title="Vos données NOOR : analyse des ventes", section=card.period_label,
                        excerpt=card.objective_rule, link=link)
    data = {"periode": card.period_label, "regle_objectif": card.objective_rule,
            "produits": [r.model_dump(include={"name", "value", "objective", "attainment_pct", "status", "pm", "pm_prev"})
                         for r in (chosen or card.products)]}
    return ToolResult(data, text, citation, lines)


# ---------------------------------------------------------------------------
# Description des outils pour Claude (format « tool use » de l'API)
# ---------------------------------------------------------------------------

_DELEGUE = {"type": "string", "description": "Prénom ou nom d'un délégué si la question porte sur un collègue "
                                             "précis ; chaîne vide pour l'utilisateur lui-même (ou toute son équipe s'il est superviseur)."}

_MOIS = {"type": "string", "description": "« courant » (mois en cours, à date), « precedent » (dernier mois complet) "
                                         "ou un mois au format AAAA-MM (ex. « 2026-11 »)."}

TOOLS: dict[str, tuple[Callable[..., ToolResult], dict]] = {
    "indicateurs_activite": (indicateurs_activite, {
        "description": "Indicateurs d'activité d'un mois : CPA (fréquence respectée), CPA F1 et F2, couverture de la cible, "
                       "moyenne de visites par jour, visites réalisées, jours travaillés, nombre de médecins ciblés.",
        "properties": {"mois": _MOIS, "delegue": _DELEGUE},
    }),
    "analyse_cpa": (analyse_cpa, {
        "description": "Analyse du CPA d'un mois : liste des médecins ciblés NON CONFORMES (jamais visités, ou F2 visités "
                       "une seule fois), avec visites prévues / réalisées, la cause trouvée dans le planning (annulation, "
                       "report, compte-rendu non saisi, aucune visite planifiée) et la dernière visite. À utiliser pour "
                       "« quels médecins ne sont pas conformes ? », « pourquoi mon CPA est bas ? ». Par défaut : dernier mois complet.",
        "properties": {"mois": _MOIS, "frequence": {"type": "string", "enum": ["F1", "F2", "tous"]}, "delegue": _DELEGUE},
    }),
    "medecins_a_voir": (medecins_a_voir, {
        "description": "Médecins ciblés (F1 ou F2) qui n'ont pas encore eu toutes leurs visites du mois en cours "
                       "(F1 : 1 visite, F2 : 2 visites), triés par priorité, avec leur prochaine visite planifiée.",
        "properties": {"frequence": {"type": "string", "enum": ["F1", "F2", "tous"]}, "delegue": _DELEGUE},
    }),
    "visites_du_jour": (visites_du_jour, {
        "description": "Tournée d'un jour : visites planifiées et réalisées, dans l'ordre, avec l'heure et le lieu.",
        "properties": {"jour": {"type": "string", "description": "Date au format AAAA-MM-JJ, ou « aujourd'hui », « demain », "
                                                                 "ou un jour de la semaine (« lundi »...)."},
                       "delegue": _DELEGUE},
    }),
    "objectifs_du_mois": (objectifs_du_mois, {
        "description": "Avancement de l'objectif du mois en cours : visites réalisées / objectif, rythme attendu à date, "
                       "couverture des médecins A, présentations par produit.",
        "properties": {"delegue": _DELEGUE},
    }),
    "ventes_produit": (ventes_produit, {
        "description": "Ventes du marché (type IMS, données fictives) depuis janvier face à l'objectif de ventes, "
                       "et part de marché, pour un produit ou tout le portefeuille (produits en retard d'abord).",
        "properties": {"produit": {"type": "string", "description": "Nom du produit (ex. « Amoxira ») ou chaîne vide pour tout le portefeuille."},
                       "delegue": _DELEGUE},
    }),
    "comptes_rendus_en_attente": (comptes_rendus_en_attente, {
        "description": "Visites passées dont le compte-rendu n'a pas encore été rédigé (et celles en retard de plus de 48 h).",
        "properties": {"delegue": _DELEGUE},
    }),
}


def tool_definitions() -> list[dict]:
    return [
        {"name": name, "description": spec["description"], "strict": True,
         "input_schema": llm.strict_object(spec["properties"])}
        for name, (_, spec) in TOOLS.items()
    ]


def run_tool(db: Session, user: User, name: str, args: dict) -> ToolResult:
    """Exécute un outil ; un refus d'accès devient une ToolError (message pour le délégué)."""
    fn, spec = TOOLS[name]
    # Seuls les paramètres connus passent (plus « focus », réservé aux règles sans Claude)
    clean = {k: v for k, v in args.items() if k in spec["properties"] or k == "focus"}
    try:
        return fn(db, user, **clean)
    except HTTPException as exc:
        raise ToolError(str(exc.detail)) from exc


# ---------------------------------------------------------------------------
# Sans Claude : quel outil pour quelle question ? (mots-clés)
# ---------------------------------------------------------------------------

PATTERNS: list[tuple[str, str]] = [
    ("comptes_rendus_en_attente", r"(comptes?.?rendus?|\bcr\b).*(attente|retard|rediger|reste|manque|faire|pas encore)"
                                  r"|(attente|retard|rediger|reste).*(comptes?.?rendus?|\bcr\b)"),
    ("ventes_produit", r"\bventes?\b|\bvendu|part de marche|parts de marche|chiffre d.?affaires"),
    # « Quel est l'objectif de CPA ? » : les indicateurs d'activité comparent le CPA aux objectifs (85 % / 90 %)
    ("indicateurs_activite", r"objectifs?.*\bcpa\b|\bcpa\b.*objectifs?"),
    ("objectifs_du_mois", r"\bobjectifs?\b"),
    ("analyse_cpa", r"non.?conform|pas conform|conformite|analys\w*.*\b(cpa|ciblage|activite)\b"
                    r"|pourquoi .*\b(cpa|couverture)\b|\b(cpa|couverture)\b.*\b(bas|faible|baisse|insuffisant)"
                    r"|frequence (prevue|pas respectee|non respectee)|(pas|jamais) .*a la (bonne )?frequence"
                    r"|ecarts? .*ciblage|(respect|suivi)\w* (pas )?(de )?(mon |le )?ciblage"),
    ("medecins_a_voir", r"(pas|jamais) (encore )?(vu|visite)|non (vus?|visites?)|a (voir|revoir|visiter)|reste a voir"
                        r"|qui (dois|doit|faut)|en retard de frequence|manque"),
    ("visites_du_jour", r"tournee|agenda|programme|planning|rendez.?vous|\brdv\b|visites? (prevues?|planifiees?)"
                        r"|(visites?|voir).*\b(aujourd|demain|lundi|mardi|mercredi|jeudi|vendredi|samedi)"),
    ("indicateurs_activite", r"\bcpa\b|couverture|moyenne|jours? travailles?|\bcalls?\b|contacts?|frequence respectee"
                             r"|indicateurs?|statistiques?|activite|combien de visites|nombre de visites|performance|resultats?"),
]

# Questions « mode d'emploi » : elles vont au guide, même si elles parlent de CPA ou de planning
HOWTO = re.compile(
    r"^(comment|ou (trouver|voir|se trouve|est |sont |puis|peut|faut|cliquer|ajouter|changer|modifier|saisir)|a quoi|c.?est quoi|qu.?est.?ce|que (signifie|veut dire|faire)|pourquoi|explique|definition|aide)"
    r"|comment (on |je |faire|calcul|est calcule|ajout|creer|planifi|amelior|utilis|marche|fonctionne|declar|signal"
    r"|modifi|supprim|annul|report|dict|redig|deplac|filtr|cherch|trouv|lire|interpret)"
    # Calendrier de la procédure NOOR (guide, section 32)
    r"|date limite|avant quelle date|avant le combien|\bprocedure\b|quand (le ciblage|change le ciblage|est revu"
    r"|(dois|doit|faut).?(je|il|on)? ?(saisir|planifier|valider|faire) (mon |le )?(planning|ciblage|comptes?.?rendus?))"
)


def is_howto(question: str) -> bool:
    return bool(HOWTO.search(normalize(question).strip()))


def detect_tool(db: Session, user: User, question: str) -> tuple[str, dict] | None:
    """Choisit l'outil et ses paramètres à partir de mots-clés (None : ce n'est pas une question sur les données)."""
    q = normalize(question)
    name = next((n for n, pattern in PATTERNS if re.search(pattern, q)), None)
    if name is None:
        return None
    named = find_delegue(db, question)
    args: dict = {"delegue": named.name if named and named.id != user.id else ""}
    month = parse_month(question)
    # « Quels médecins F1 n'ai-je pas vus en novembre ? » : sur un mois passé, c'est une analyse du CPA
    if name == "medecins_a_voir" and month and month != period_of(now().date()):
        name = "analyse_cpa"
    if name == "analyse_cpa":
        args["mois"] = month or "precedent"
        args["frequence"] = "F2" if re.search(r"\bf2\b", q) else "F1" if re.search(r"\bf1\b", q) else "tous"
    elif name == "indicateurs_activite":
        args["mois"] = month or "courant"
        args["focus"] = next((k for k, w in (("cpa", "cpa"), ("couverture", "couverture"), ("moyenne", "moyenne")) if w in q), "cpa")
    elif name == "medecins_a_voir":
        args["frequence"] = "F2" if re.search(r"\bf2\b", q) else "F1" if re.search(r"\bf1\b", q) else "tous"
    elif name == "visites_du_jour":
        args["jour"] = question
    elif name == "ventes_produit":
        args["produit"] = question
    return name, args


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------

def _compose(results: list[ToolResult]) -> str:
    parts = []
    for r in results:
        parts.append(r.text + ("\n" + "\n".join(f"• {x}" for x in r.extra) if r.extra else ""))
    return "\n\n".join(parts)


def answer(db: Session, user: User, request: AskRequest, detected: tuple[str, dict] | None = None) -> AskResponse:
    """Répond à une question sur les données de l'utilisateur, en appelant les outils."""
    detected = detected or detect_tool(db, user, request.question)
    results: list[ToolResult] = []

    # 1. Avec Claude : il choisit lui-même les outils (et peut en appeler plusieurs)
    def execute(name: str, args: dict) -> str:
        if name not in TOOLS:
            return json.dumps({"erreur": f"outil inconnu : {name}"}, ensure_ascii=False)
        try:
            result = run_tool(db, user, name, args)
        except ToolError as exc:
            return json.dumps({"erreur": str(exc)}, ensure_ascii=False)
        results.append(result)
        return json.dumps(result.data, ensure_ascii=False, default=str)

    today = now().date()
    role = "superviseur (il voit les données de son équipe)" if user.role == Role.SUPERVISEUR else "délégué médical"
    claude = llm.run_tools(
        system=(
            "Tu es l'assistant du CRM pharmaceutique NOOR. Tu réponds aux questions d'un utilisateur sur SES données "
            "d'activité (CPA, couverture, médecins non conformes au ciblage, médecins à voir, tournée, objectifs, "
            "comptes-rendus). La liste des médecins non conformes (outil analyse_cpa) s'affiche sous ta réponse : ne la recopie pas, "
            "résume les chiffres et les causes. Tu n'inventes jamais un "
            "chiffre : appelle toujours au moins un outil et utilise uniquement leurs résultats. Si un outil renvoie une "
            "erreur, explique-la simplement. Réponds en français, en 2 à 5 phrases simples, sans tableau ni markdown ; "
            "les dates au format « 16 oct. 2026 » et les pourcentages avec une virgule (« 62,5 % »)."
        ),
        prompt=f"Utilisateur : {user.name}, {role}. Nous sommes le {WEEKDAYS[today.weekday()]} {today.isoformat()}.\n\n"
               f"Question : {request.question}",
        tools=tool_definitions(),
        execute=execute,
    )
    if claude is not None and results:
        text, _ = claude
        return AskResponse(answer=text, citations=[r.citation for r in results], kind="donnees",
                           items=[it for r in results for it in r.items])

    # 2. Sans Claude (ou s'il n'a appelé aucun outil) : règles + phrases types
    results.clear()
    name, args = detected or ("indicateurs_activite", {"mois": "courant", "delegue": ""})
    try:
        result = run_tool(db, user, name, args)
    except ToolError as exc:
        return AskResponse(answer=str(exc), citations=[], refused=True, kind="donnees")
    return AskResponse(answer=_compose([result]), citations=[result.citation], kind="donnees", items=result.items)
