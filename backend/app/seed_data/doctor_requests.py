"""
Demandes de fiches médecins de démonstration (délégué → administrateur CRM).

Pour que la file de l'administrateur et la page « Mes demandes » ne soient pas vides :
    - 2 demandes EN ATTENTE, faites avec deux cartes d'exemple (frontend/public/demo-cards) :
      Wazzani (Salma, déjà en base sous « Ouazzani ») et Ettahiri (Hamza, déjà en base sous « Tahiri ») ;
    - 1 demande de MODIFICATION EN ATTENTE (Imane a cliqué « Modifier » : nouveau téléphone, jours de réception) ;
    - 1 demande VALIDÉE (mise à jour d'une fiche de Youssef : nouveau portable + établissement) ;
    - 1 demande REFUSÉE (Youssef : fiche déjà à jour), avec le motif.
Les cartes Elamrani et Bennis restent libres pour la démonstration en direct.
Aucun tirage au hasard : les autres données du seed ne bougent pas.
"""
from datetime import datetime, time, timedelta

from sqlalchemy import select

from app.ai.card_scanner import extract_fields
from app.models import Doctor, DoctorRequest, User
from app.models.enums import DoctorRequestStatus, Role
from app.schemas.doctor import DoctorCreate
from app.schemas.doctor_request import UpdateDecision
from app.services import doctor_request_service

# Texte imprimé sur les cartes d'exemple (le même que dans CardScanDialog.tsx)
CARD_WAZZANI = ("Dr Youssef WAZZANI\nPneumo-Allergologue\nCentre de pneumologie Agdal\n8, Av. de France\n"
                "Agdal - Rabat\nTél : 05 37 77 18 42\nSur rendez-vous")
CARD_ETTAHIRI = ("Dr Saïd ETTAHIRI\nRhumatologue\nOstéoporose - Rhumatismes\n5, Rue Ibn Aïcha\n"
                 "Daoudiate - Marrakech\nGSM : +212 668 127 730\ndr.ettahiri@gmail.com")


def _payload(fields: dict) -> dict:
    """Fiche complète telle que le formulaire l'enverrait (valeurs par défaut du formulaire)."""
    # Civilité choisie par le délégué dans le formulaire (déduite ici du prénom)
    from app.seed_data.names import FEMALE_FIRST_NAMES

    civility = "Mme" if fields.get("first_name") in FEMALE_FIRST_NAMES else "M"
    data = DoctorCreate(**{"segment": "B", "preferred_slot": "matin", "civility": civility, **fields})
    return data.model_dump(exclude={"delegue_id", "source", "prescriptions"}) | {"prescriptions": []}


def _from_card(text: str) -> tuple[dict, list[str]]:
    card, uncertain = extract_fields(text)
    fields = {k: v for k, v in card.model_dump().items() if v not in (None, "")}
    return _payload(fields), uncertain


def _at(today, days_ago: int, hour: int, minute: int) -> datetime:
    return datetime.combine(today - timedelta(days=days_ago), time(hour, minute))


def create_doctor_requests(db, today) -> int:
    users = {u.email.split("@")[0]: u for u in db.scalars(select(User))}
    admin = db.scalar(select(User).where(User.role == Role.ADMIN_CRM))
    youssef, salma, hamza = users["youssef.elidrissi"], users["salma.berrada"], users["hamza.aitlahcen"]
    imane = users["imane.fassifihri"]

    # 1 et 2. En attente : deux cartes de médecins qui existent déjà sous une autre orthographe
    for delegue, text, image, when, message in (
        (salma, CARD_WAZZANI, "/demo-cards/carte-wazzani.png", _at(today, 1, 17, 40),
         "Rencontré au centre de pneumologie d'Agdal, il reçoit sur rendez-vous."),
        (hamza, CARD_ETTAHIRI, "/demo-cards/carte-ettahiri.png", _at(today, 2, 11, 20), None),
    ):
        payload, uncertain = _from_card(text)
        db.add(DoctorRequest(delegue_id=delegue.id, created_at=when, source="carte_de_visite", payload=payload,
                             raw_text=text, image=image, uncertain_fields=uncertain, message=message,
                             status=DoctorRequestStatus.EN_ATTENTE))

    # 3. Modification en attente : Imane a modifié une de ses fiches (choisie sans hasard, hors doublons du seed)
    edited = db.scalar(select(Doctor).where(Doctor.delegue_id == imane.id).order_by(Doctor.id).offset(40).limit(1))
    fields = DoctorCreate.model_validate(edited, from_attributes=True).model_dump(exclude={"delegue_id", "source", "prescriptions"})
    db.add(DoctorRequest(
        delegue_id=imane.id, created_at=_at(today, 1, 9, 5), source="manuel", target_doctor_id=edited.id,
        payload=fields | {"phone": "06 70 52 33 18", "reception_days": "1,3", "prescriptions": []},
        uncertain_fields=[], status=DoctorRequestStatus.EN_ATTENTE,
        message="Le docteur a changé de numéro et ne reçoit plus que le mardi et le jeudi.",
    ))

    # Deux médecins de Youssef, choisis sans hasard, au milieu de son portefeuille : les doublons
    # volontaires du seed sont créés au tout début (originaux) et à la toute fin (variantes)
    doctors = list(db.scalars(
        select(Doctor).where(Doctor.delegue_id == youssef.id, Doctor.establishment.is_(None), Doctor.email.is_(None))
        .order_by(Doctor.id).offset(40).limit(2)
    ))
    updated, unchanged = doctors

    # 3. Validée : nouveau portable et nom du cabinet, reportés dans la fiche par l'administrateur
    fields = {k: getattr(updated, k) for k in ("first_name", "last_name", "specialty", "practice_type",
                                                "address", "city", "district")}
    text = (f"Dr {updated.first_name} {updated.last_name.upper()}\n{updated.specialty}\nCabinet médical {updated.district}\n"
            f"{updated.address}\n{updated.district} - {updated.city}\nGSM : 06 62 41 08 75")
    req = DoctorRequest(delegue_id=youssef.id, created_at=_at(today, 4, 10, 5), source="carte_de_visite",
                        payload=_payload(fields | {"phone": "06 62 41 08 75",
                                                   "establishment": f"Cabinet médical {updated.district}"}),
                        raw_text=text, uncertain_fields=[], status=DoctorRequestStatus.EN_ATTENTE)
    db.add(req)
    db.flush()
    doctor_request_service.approve_update(db, admin, req.id, UpdateDecision(doctor_id=updated.id, fields=["phone", "establishment"]))
    req.reviewed_at = _at(today, 3, 9, 30)

    # 4. Refusée : la carte n'apporte rien de nouveau, la fiche existe déjà
    fields = {k: getattr(unchanged, k) for k in ("first_name", "last_name", "specialty", "practice_type",
                                                  "address", "city", "district", "phone")}
    req = DoctorRequest(delegue_id=youssef.id, created_at=_at(today, 6, 15, 45), source="manuel",
                        payload=_payload(fields), uncertain_fields=[], status=DoctorRequestStatus.EN_ATTENTE)
    db.add(req)
    db.flush()
    doctor_request_service.reject(
        db, admin, req.id,
        f"Ce médecin existe déjà dans votre portefeuille ({unchanged.full_name}) avec les mêmes coordonnées : "
        "rien à créer ni à mettre à jour.",
    )
    req.reviewed_at = _at(today, 5, 11, 10)
    db.commit()
    return 5
