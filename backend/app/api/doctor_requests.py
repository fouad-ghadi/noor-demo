"""
Routes des demandes de fiches médecins (le délégué propose, l'administrateur CRM valide).
Logique métier : app/services/doctor_request_service.py.
"""
from fastapi import APIRouter, Response

from app.api.deps import DB, CurrentUser
from app.schemas.doctor_request import (
    DoctorRequestDetail,
    DoctorRequestIn,
    DoctorRequestOut,
    RejectDecision,
    UpdateDecision,
)
from app.services import doctor_request_service as service

router = APIRouter(prefix="/doctor-requests", tags=["Demandes de fiches médecins"])


@router.get("", response_model=list[DoctorRequestOut])
def list_requests(db: DB, user: CurrentUser, status: str | None = None):
    """Délégué : ses demandes. Administrateur CRM : la file complète (en attente d'abord)."""
    return service.list_requests(db, user, status)


@router.get("/export.xlsx")
def export_creation_table(db: DB, user: CurrentUser, status: str | None = None, request_id: int | None = None):
    """
    Les demandes au format du « tableau de création » du laboratoire (fichier Excel) :
    Civilité, Nom, Prénom, Spécialité, Exercice, Potentiel cabinet, Ville, Territoire, Téléphone, Adresse, E-mail.
    """
    content = service.export_creation_table(db, user, status, request_id)
    name = f"tableau_creation_demande_{request_id}.xlsx" if request_id else "tableau_creation_medecins.xlsx"
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("", response_model=DoctorRequestOut, status_code=201)
def submit_request(data: DoctorRequestIn, db: DB, user: CurrentUser):
    """Le délégué soumet la fiche relue (après le scan de la carte ou une saisie)."""
    return service.submit(db, user, data)


@router.get("/{request_id}", response_model=DoctorRequestDetail)
def get_request(request_id: int, db: DB, user: CurrentUser):
    """Détail ; pour l'administrateur : fiches qui ressemblent + comparaison champ par champ."""
    return service.get_detail(db, user, request_id)


@router.post("/{request_id}/create", response_model=DoctorRequestOut)
def approve_creation(request_id: int, db: DB, user: CurrentUser):
    """Administrateur : crée la nouvelle fiche dans le portefeuille du délégué."""
    return service.approve_creation(db, user, request_id)


@router.post("/{request_id}/update", response_model=DoctorRequestOut)
def approve_update(request_id: int, data: UpdateDecision, db: DB, user: CurrentUser):
    """Administrateur : met à jour la fiche existante avec les champs cochés."""
    return service.approve_update(db, user, request_id, data)


@router.post("/{request_id}/reject", response_model=DoctorRequestOut)
def reject_request(request_id: int, data: RejectDecision, db: DB, user: CurrentUser):
    """Administrateur : refuse la demande avec un motif (lu par le délégué)."""
    return service.reject(db, user, request_id, data.reason)
