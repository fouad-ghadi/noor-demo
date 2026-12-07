"""
Demandes de fiches médecins : le délégué propose, l'administrateur CRM valide.

Demande du laboratoire partenaire (5 déc. 2026) : le délégué ne décide plus lui-même de
« compléter une fiche » ou de « créer quand même ». Il scanne la carte, vérifie les champs et
SOUMET. L'administrateur CRM compare la demande aux fiches qui ressemblent, puis :
    - crée la nouvelle fiche (dans le portefeuille du délégué) ;
    - ou met à jour une fiche existante, en choisissant les champs un par un ;
    - ou refuse, avec un motif que le délégué lit dans « Mes demandes ».

Le bouton « Modifier » d'une fiche passe aussi par l'administrateur (demande de MODIFICATION,
`target_doctor_id`) : même file, même tableau champ par champ, mêmes statuts dans « Mes demandes ».

La détection des doublons réutilise app/services/duplicate_service.py (aucune IA générative).
"""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Doctor, DoctorRequest, Product, User
from app.models.enums import DoctorRequestDecision, DoctorRequestStatus, DoctorSource, Role
from app.schemas.doctor import DoctorCreate, PrescriptionIn
from app.schemas.doctor_request import DoctorRequestIn, UpdateDecision
from app.seed_data.geography import REGIONS
from app.seed_data.territories import territory_of
from app.services import access, doctor_service, duplicate_service
from app.services.dates import now
from app.services.duplicate_service import FIELD_LABELS, address_tokens, phone_key, simplify

# Champs d'une carte de visite comparés à la fiche existante (ordre d'affichage)
CARD_FIELDS = ("last_name", "first_name", "specialty", "practice_type", "establishment",
               "address", "city", "district", "phone", "fax", "email")
# Demande de modification (« Modifier » une fiche) : tous les champs du formulaire
EDIT_FIELDS = ("civility",) + CARD_FIELDS + ("segment", "frequency", "preferred_slot", "patients_per_day", "reception_days", "notes")
LABELS = FIELD_LABELS | {
    "segment": "Potentiel cabinet", "frequency": "Ciblage", "preferred_slot": "Créneau préféré",
    "patients_per_day": "Patients par jour", "reception_days": "Jours de réception", "notes": "Notes",
}

# Valeurs lisibles (le tableau de l'administrateur et « Mes demandes » affichent des mots, pas des codes)
_READABLE = {
    "civility": {"M": "M.", "Mme": "Mme"},
    "practice_type": {"cabinet": "Cabinet", "clinique": "Clinique", "hopital_public": "Hôpital public"},
    "frequency": {"F1": "F1, une visite par mois", "F2": "F2, deux visites par mois"},
    "preferred_slot": {"matin": "Matin", "midi": "Midi", "apres_midi": "Après-midi"},
    "prescription": {"regulier": "Régulier", "occasionnel": "Occasionnel", "non_prescripteur": "Non prescripteur"},
}
_DAYS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam."]


def readable(field: str, value) -> str:
    """Valeur affichable d'un champ ; "" si vide (sauf ciblage vide = « Hors cible »)."""
    if field == "frequency" and not value:
        return "Hors cible"
    if field == "reception_days" and not value:
        return "Tous les jours"
    if value is None or value == "":
        return ""
    if field == "reception_days":
        return ", ".join(_DAYS[int(d)] for d in str(value).split(",") if d.isdigit() and int(d) < 6)
    kind = "prescription" if field.startswith("prescription:") else field
    return _READABLE.get(kind, {}).get(str(value), str(value))


def _row(field: str, label: str, current, proposed, action: str, selected: bool) -> dict:
    return {"field": field, "label": label, "current": current, "proposed": proposed,
            "current_display": readable(field, current), "proposed_display": readable(field, proposed),
            "action": action, "selected": selected}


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
        "kind": "modification" if req.target_doctor_id else "creation",
        "target_doctor_id": req.target_doctor_id,
        "target_doctor_name": req.target_doctor.full_name if req.target_doctor else None,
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
            if count_duplicates and req.status == DoctorRequestStatus.EN_ATTENTE and not req.target_doctor_id else 0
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
        selectinload(DoctorRequest.target_doctor),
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
        rows.append(_row(field, FIELD_LABELS[field], old, new, action,
                         action == "ajout" or (action == "remplacement" and field not in ("specialty", "practice_type"))))
    return rows


def _clean(value):
    """Valeur comparable : texte sans espaces autour, texte vide = None."""
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def compare_changes(db: Session, doctor: Doctor, payload: dict) -> list[dict]:
    """
    Demande de MODIFICATION : seulement ce que le délégué a changé dans la fiche, champ par champ
    (tout est coché par défaut : c'est une modification voulue). Les statuts de prescription
    modifiés font une ligne par produit.
    """
    rows = []
    for field in EDIT_FIELDS:
        old, new = _clean(getattr(doctor, field)), _clean(payload.get(field))
        if old == new:
            continue
        action = "ajout" if old is None else "suppression" if new is None else "remplacement"
        rows.append(_row(field, LABELS[field], old, new, action, True))

    current = {p.product_id: p.status for p in doctor.prescriptions}
    for item in payload.get("prescriptions") or []:
        old = current.get(item["product_id"], "non_prescripteur")
        if item["status"] != old:
            product = db.get(Product, item["product_id"])
            if product is None:
                continue
            field = f"prescription:{product.id}"
            rows.append(_row(field, f"Prescription {product.brand_name}", old, item["status"], "remplacement", True))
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
    out = to_out(db, req) | {"raw_text": req.raw_text, "image": req.image, "candidates": [], "changes": []}
    if req.target_doctor_id:
        # Modification : ce qui change dans la fiche (délégué et administrateur)
        if req.status == DoctorRequestStatus.EN_ATTENTE:
            out["changes"] = compare_changes(db, req.target_doctor, req.payload)
        return out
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
    if data.target_doctor_id is not None:
        # Modification : seulement une fiche de son portefeuille, et il faut qu'elle change
        target = access.get_doctor_or_403(db, user, data.target_doctor_id)
        if not compare_changes(db, target, data.doctor.model_dump()):
            raise HTTPException(400, "Aucune modification : la fiche est déjà comme ceci")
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
        target_doctor_id=data.target_doctor_id,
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
    if req.target_doctor_id:
        raise HTTPException(400, "Demande de modification : appliquez-la à la fiche existante, ou refusez-la")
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
    edit = req.target_doctor_id is not None
    if edit and doctor.id != req.target_doctor_id:
        raise HTTPException(400, "Cette demande concerne une autre fiche")

    rows = {r["field"]: r for r in (compare_changes(db, doctor, req.payload) if edit else compare_fields(doctor, req.payload))
            if r["action"] != "identique"}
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
    for field, row in rows.items():  # ordre du tableau
        if field not in chosen:
            continue
        if field.startswith("prescription:"):
            product_id = int(field.split(":")[1])
            doctor_service._apply_prescriptions(db, doctor, [PrescriptionIn(product_id=product_id, status=row["proposed"])])
        else:
            if field == "frequency":
                doctor_service._check_frequency(row["proposed"])
            setattr(doctor, field, row["proposed"])
        changes.append({"label": row["label"], "old": row["current_display"] or None, "new": row["proposed_display"] or None})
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

    what = "modifiée" if edit else "mise à jour"
    notes.append(f"Fiche {what} depuis la demande n° {req.id} de {req.delegue.name}, validée par {user.name}.")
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


# ---------------------------------------------------------------------------
# Export au format du « tableau de création » du laboratoire
# ---------------------------------------------------------------------------

# Mêmes colonnes, dans le même ordre, que le modèle transmis par le laboratoire (7 déc. 2026),
# suivies de 4 colonnes utiles au suivi de la demande dans NOOR.
CREATION_TABLE_HEADERS = [
    "Civilité (M / Mme)", "NOM", "PRÉNOM", "SPÉCIALITÉ", "EXERCICE", "POTENTIEL CABINET",
    "VILLE", "TERRITOIRE", "TÉLÉPHONE", "ADRESSE", "ADRESSE MAIL",
    "N° DEMANDE", "TYPE", "DÉLÉGUÉ", "JUSTIFICATIF", "STATUT",
]
_STATUS_LABEL = {"en_attente": "En attente", "validee": "Validée", "refusee": "Refusée"}


def creation_table_rows(db: Session, user: User, status: str | None = None,
                        request_id: int | None = None) -> list[list]:
    """Une ligne par demande (création ou modification), dans l'ordre de la file."""
    requests = list_requests(db, user, status)
    if request_id is not None:
        requests = [r for r in requests if r["id"] == request_id]
        if not requests:
            raise HTTPException(404, "Demande introuvable")
    rows = []
    for r in requests:
        p = r["doctor"]
        address = ", ".join(filter(None, [p.get("establishment"), p.get("address"), p.get("district")]))
        rows.append([
            p.get("civility") or "", (p.get("last_name") or "").upper(), p.get("first_name") or "",
            p.get("specialty") or "", readable("practice_type", p.get("practice_type")), p.get("segment") or "",
            p.get("city") or "", territory_of(p.get("city") or "", p.get("district") or ""),
            p.get("phone") or "", address, p.get("email") or "",
            r["id"], "Modification" if r["kind"] == "modification" else "Création", r["delegue_name"],
            # Procédure du laboratoire : toute création est justifiée (carte de visite et/ou ordonnance cachetée)
            "Carte de visite scannée" if r["has_image"] or r["source"] == "carte_de_visite"
            else "Non requis (modification)" if r["kind"] == "modification" else "À joindre",
            _STATUS_LABEL.get(r["status"], r["status"]),
        ])
    return rows


def export_creation_table(db: Session, user: User, status: str | None = None,
                          request_id: int | None = None) -> bytes:
    """Fichier Excel prêt à envoyer, au format du tableau de création du laboratoire."""
    from app.services.xlsx_export import build_xlsx  # import local : seulement pour l'export

    rows = creation_table_rows(db, user, status, request_id)
    widths = [18, 18, 16, 20, 14, 18, 16, 22, 16, 44, 30, 12, 14, 20, 24, 12]
    return build_xlsx("Tableau de création", CREATION_TABLE_HEADERS, rows, widths)
