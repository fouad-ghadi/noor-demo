"""
Demandes de fiches médecins : le délégué propose, l'administrateur CRM valide.

Demande du laboratoire partenaire (5 déc. 2026) : le délégué ne décide plus lui-même de
« compléter une fiche » ou de « créer quand même ». Il scanne la carte, vérifie les champs et
SOUMET. L'administrateur CRM compare la demande aux fiches qui ressemblent, puis :
    - crée la nouvelle fiche (dans le portefeuille du délégué) ;
    - ou met à jour une fiche existante, en choisissant les champs un par un ;
    - ou refuse, avec un motif que le délégué lit dans « Mes demandes ».

La détection des doublons réutilise app/services/duplicate_service.py (aucune IA générative).
"""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Doctor, DoctorRequest, User
from app.models.enums import DoctorRequestDecision, DoctorRequestStatus, DoctorSource, Role
from app.schemas.doctor import DoctorCreate
from app.schemas.doctor_request import DoctorRequestIn, UpdateDecision
from app.seed_data.geography import REGIONS
from app.seed_data.territories import territory_of
from app.services import access, doctor_service, duplicate_service
from app.services.dates import now
from app.services.duplicate_service import FIELD_LABELS, address_tokens, phone_key, simplify

# Champs d'une carte de visite comparés à la fiche existante (ordre d'affichage)
CARD_FIELDS = ("last_name", "first_name", "specialty", "practice_type", "establishment",
               "address", "city", "district", "phone", "email")


# ---------------------------------------------------------------------------
# Droits
# ---------------------------------------------------------------------------

def _require_admin(user: User) -> None:
    if user.role != Role.ADMIN_CRM:
        raise HTTPException(403, "Seul l'administrateur CRM peut valider ou refuser une demande")


def _get_request(db: Session, user: User, request_id: int) -> DoctorRequest:
    """Une demande, si l'utilisateur a le droit de la voir (son auteur, son superviseur, l'admin)."""
    req = db.get(DoctorRequest, request_id)
    if req is None:
        raise HTTPException(404, "Demande introuvable")
    if user.role != Role.ADMIN_CRM:
        access.check_delegue_access(db, user, req.delegue_id)
    return req


def _get_pending(db: Session, user: User, request_id: int) -> DoctorRequest:
    _require_admin(user)
    req = _get_request(db, user, request_id)
    if req.status != DoctorRequestStatus.EN_ATTENTE:
        raise HTTPException(409, "Cette demande a déjà été traitée")
    return req


# ---------------------------------------------------------------------------
# Lecture
# ---------------------------------------------------------------------------

def _identity(payload: dict) -> dict:
    """Champs utiles à la recherche de doublons."""
    return {k: payload.get(k) for k in ("first_name", "last_name", "phone", "email", "address", "city")}


def to_out(db: Session, req: DoctorRequest, *, count_duplicates: bool = False) -> dict:
    p = req.payload
    return {
        "id": req.id,
        "delegue_id": req.delegue_id,
        "delegue_name": req.delegue.name,
        "delegue_region": req.delegue.region,
        "created_at": req.created_at,
        "source": req.source,
        "doctor": p,
        "doctor_name": f"Dr {p.get('first_name', '')} {p.get('last_name', '')}".strip(),
        "has_image": bool(req.image),
        "uncertain_fields": req.uncertain_fields or [],
        "message": req.message,
        "status": req.status,
        "decision": req.decision,
        "doctor_id": req.doctor_id,
        "result_doctor_name": req.doctor.full_name if req.doctor else None,
        "reviewer_name": req.reviewer.name if req.reviewer else None,
        "reviewed_at": req.reviewed_at,
        "rejection_reason": req.rejection_reason,
        "applied_changes": req.applied_changes,
        "possible_duplicates": (
            len(duplicate_service.find_duplicates(db, req.delegue, _identity(p), limit=3))
            if count_duplicates and req.status == DoctorRequestStatus.EN_ATTENTE else 0
        ),
    }


def list_requests(db: Session, user: User, status: str | None = None) -> list[dict]:
    """
    Délégué : ses demandes. Superviseur : celles de son équipe. Administrateur : toutes.
    Ordre : demandes en attente d'abord (la plus ancienne en tête, comme une file),
    puis les demandes traitées, de la plus récente à la plus ancienne.
    """
    query = select(DoctorRequest).options(
        selectinload(DoctorRequest.delegue), selectinload(DoctorRequest.reviewer), selectinload(DoctorRequest.doctor),
    )
    if user.role != Role.ADMIN_CRM:
        query = query.where(DoctorRequest.delegue_id.in_(access.visible_delegue_ids(db, user)))
    if status:
        query = query.where(DoctorRequest.status == status)
    requests = list(db.scalars(query))
    pending = sorted((r for r in requests if r.status == DoctorRequestStatus.EN_ATTENTE), key=lambda r: r.created_at)
    done = sorted((r for r in requests if r.status != DoctorRequestStatus.EN_ATTENTE),
                  key=lambda r: r.reviewed_at or r.created_at, reverse=True)
    admin = user.role == Role.ADMIN_CRM
    return [to_out(db, r, count_duplicates=admin) for r in pending + done]


def compare_fields(doctor: Doctor, payload: dict) -> list[dict]:
    """
    Tableau champ par champ : fiche actuelle / demande du délégué, et ce qui est coché par défaut.
    - champ vide dans la fiche → « ajout », coché ;
    - valeur différente (téléphone, adresse...) → « remplacement », coché (la carte est plus récente) ;
    - nom ou prénom écrit autrement → « orthographe », NON coché (la graphie de la base fait référence) ;
    - spécialité ou type d'exercice différents → « remplacement » NON coché : le formulaire les remplit
      par défaut (Généraliste, cabinet) quand la carte ne les dit pas, l'administrateur coche s'il est sûr ;
    - même valeur, même écrite autrement (05 22... / +212 522...) → « identique ».
    """
    rows = []
    for field in CARD_FIELDS:
        new = payload.get(field)
        new = new.strip() if isinstance(new, str) else new
        if not new:
            continue
        old = getattr(doctor, field)
        if not old:
            action = "ajout"
        elif _same(field, old, new):
            action = "identique"
        elif field in ("first_name", "last_name"):
            action = "orthographe"
        else:
            action = "remplacement"
        rows.append({
            "field": field, "label": FIELD_LABELS[field], "current": old, "proposed": new,
            "action": action,
            "selected": action == "ajout" or (action == "remplacement" and field not in ("specialty", "practice_type")),
        })
    return rows


def _same(field: str, old: str, new: str) -> bool:
    if field == "phone":
        return phone_key(old) == phone_key(new)
    if field == "address":
        a, b = address_tokens(old), address_tokens(new)
        return bool(a | b) and len(a & b) / len(a | b) >= 0.75
    return simplify(old) == simplify(new)


def get_detail(db: Session, user: User, request_id: int) -> dict:
    """Détail d'une demande ; pour l'administrateur, avec les fiches qui ressemblent et la comparaison."""
    req = _get_request(db, user, request_id)
    out = to_out(db, req) | {"raw_text": req.raw_text, "image": req.image, "candidates": []}
    if user.role == Role.ADMIN_CRM and req.status == DoctorRequestStatus.EN_ATTENTE:
        matches = duplicate_service.find_duplicates(db, user, _identity(req.payload), limit=3)
        for m in matches:
            doctor = db.get(Doctor, m["doctor_id"])
            out["candidates"].append(m | {"comparison": compare_fields(doctor, req.payload)})
        out["possible_duplicates"] = len(matches)
    return out


# ---------------------------------------------------------------------------
# Délégué : soumettre
# ---------------------------------------------------------------------------

def submit(db: Session, user: User, data: DoctorRequestIn) -> dict:
    """Le délégué envoie la fiche qu'il a relue. Rien n'est créé tant que l'administrateur n'a pas validé."""
    if user.role != Role.DELEGUE:
        raise HTTPException(403, "Seul un délégué envoie des demandes de fiches")
    payload = data.doctor.model_dump(exclude={"delegue_id"})
    source = payload.pop("source", DoctorSource.MANUEL) or DoctorSource.MANUEL
    req = DoctorRequest(
        delegue_id=user.id,
        created_at=now(),
        source=source,
        payload=payload,
        raw_text=(data.raw_text or None),
        image=(data.image or None),
        uncertain_fields=data.uncertain_fields,
        message=(data.message or "").strip() or None,
        status=DoctorRequestStatus.EN_ATTENTE,
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return to_out(db, req)


# ---------------------------------------------------------------------------
# Administrateur : décider
# ---------------------------------------------------------------------------

def _close(req: DoctorRequest, user: User, status: str) -> None:
    req.status = status
    req.reviewer_id = user.id
    req.reviewed_at = now()


def approve_creation(db: Session, user: User, request_id: int) -> dict:
    """Crée la fiche demandée, dans le portefeuille du délégué qui l'a envoyée."""
    req = _get_pending(db, user, request_id)
    data = DoctorCreate(**req.payload, delegue_id=req.delegue_id, source=req.source)
    doctor = doctor_service.create_doctor(db, user, data)  # enregistre la fiche (commit)
    req.doctor_id = doctor.id
    req.decision = DoctorRequestDecision.CREATION
    _close(req, user, DoctorRequestStatus.VALIDEE)
    db.commit()
    db.refresh(req)
    return to_out(db, req)


def approve_update(db: Session, user: User, request_id: int, decision: UpdateDecision) -> dict:
    """Met à jour une fiche existante avec les champs choisis par l'administrateur."""
    req = _get_pending(db, user, request_id)
    doctor = db.get(Doctor, decision.doctor_id)
    if doctor is None:
        raise HTTPException(404, "Médecin introuvable")

    rows = {r["field"]: r for r in compare_fields(doctor, req.payload) if r["action"] != "identique"}
    chosen = set(decision.fields)
    unknown = chosen - set(rows)
    if unknown:
        raise HTTPException(400, f"Champ impossible à mettre à jour : {', '.join(sorted(unknown))}")
    # Ville et quartier vont ensemble (sinon un quartier d'une autre ville)
    if chosen & {"city", "district"}:
        chosen |= {f for f in ("city", "district") if f in rows}
    if not chosen:
        raise HTTPException(400, "Cochez au moins un champ à mettre à jour, ou refusez la demande")

    changes, notes = [], []
    for field in CARD_FIELDS:  # ordre stable
        if field not in chosen:
            continue
        row = rows[field]
        setattr(doctor, field, row["proposed"])
        changes.append({"label": row["label"], "old": row["current"], "new": row["proposed"]})
        if field == "phone" and row["current"]:
            notes.append(f"Ancien téléphone : {row['current']}.")
    # Nom écrit autrement sur la carte, graphie de la base gardée : on le note pour la recherche
    kept = [rows[f]["proposed"] for f in ("first_name", "last_name") if f in rows and f not in chosen
            and rows[f]["action"] == "orthographe"]
    if kept:
        card_name = f"{req.payload.get('first_name', '')} {req.payload.get('last_name', '')}".strip()
        notes.append(f"Nom écrit « {card_name} » sur la carte de visite.")

    # Quartier changé : position GPS = centre du nouveau quartier, territoire recalculé
    if chosen & {"city", "district"}:
        for places in REGIONS.values():
            for city, district, lat, lon, _ in places:
                if city == doctor.city and district == doctor.district:
                    doctor.latitude, doctor.longitude = lat, lon
        doctor.territory = territory_of(doctor.city, doctor.district)

    notes.append(f"Fiche mise à jour depuis la demande n° {req.id} de {req.delegue.name}, validée par {user.name}.")
    doctor.notes = "\n".join(filter(None, [doctor.notes, " ".join(notes)]))

    req.doctor_id = doctor.id
    req.decision = DoctorRequestDecision.MISE_A_JOUR
    req.applied_changes = changes
    _close(req, user, DoctorRequestStatus.VALIDEE)
    db.commit()
    db.refresh(req)
    return to_out(db, req)


def reject(db: Session, user: User, request_id: int, reason: str) -> dict:
    """Refuse la demande ; le délégué voit le motif dans « Mes demandes »."""
    req = _get_pending(db, user, request_id)
    req.rejection_reason = reason.strip()
    _close(req, user, DoctorRequestStatus.REFUSEE)
    db.commit()
    db.refresh(req)
    return to_out(db, req)
