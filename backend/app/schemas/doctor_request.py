"""Schémas des demandes de fiches médecins (délégué → administrateur CRM)."""
from datetime import datetime

from pydantic import BaseModel, Field

from app.ai.schemas import DuplicateMatch
from app.schemas.doctor import DoctorCreate


class DoctorRequestIn(BaseModel):
    """Ce que le délégué soumet après avoir relu la fiche (scan de carte ou saisie)."""
    doctor: DoctorCreate
    raw_text: str | None = None
    image: str | None = Field(default=None, max_length=4_000_000)  # photo de la carte (data URL)
    uncertain_fields: list[str] = []
    message: str | None = Field(default=None, max_length=1000)
    # Demande de modification : la fiche à modifier (vide = demande de création)
    target_doctor_id: int | None = None


class AppliedChange(BaseModel):
    label: str
    old: str | None
    new: str | None


class DoctorRequestOut(BaseModel):
    id: int
    delegue_id: int
    delegue_name: str
    delegue_region: str
    created_at: datetime
    source: str
    kind: str                         # creation / modification
    target_doctor_id: int | None      # fiche à modifier (demande de modification)
    target_doctor_name: str | None
    doctor: dict                      # fiche proposée (champs du formulaire)
    doctor_name: str                  # « Dr Prénom Nom » tel que soumis
    has_image: bool
    uncertain_fields: list[str]
    message: str | None
    status: str                       # en_attente / validee / refusee
    decision: str | None              # creation / mise_a_jour
    doctor_id: int | None             # fiche créée ou mise à jour
    result_doctor_name: str | None    # nom de cette fiche (graphie de la base)
    reviewer_name: str | None
    reviewed_at: datetime | None
    rejection_reason: str | None
    applied_changes: list[AppliedChange] | None
    possible_duplicates: int = 0      # nombre de fiches qui ressemblent (file de l'administrateur)


class FieldComparison(BaseModel):
    """Une ligne du tableau « fiche actuelle / demande » vu par l'administrateur."""
    field: str
    label: str
    current: str | int | None
    proposed: str | int | None
    current_display: str              # valeur lisible (« Hors cible », « mar., jeu. »...) ; "" = vide
    proposed_display: str
    # ajout : champ vide dans la fiche ; remplacement : valeur différente ;
    # orthographe : nom écrit autrement (on garde la graphie de la base par défaut) ; identique ;
    # suppression : le délégué a vidé le champ (demande de modification)
    action: str
    selected: bool                    # coché par défaut ?


class RequestCandidate(DuplicateMatch):
    comparison: list[FieldComparison]


class DoctorRequestDetail(DoctorRequestOut):
    raw_text: str | None
    image: str | None
    candidates: list[RequestCandidate]  # fiches qui ressemblent (vide pour le délégué)
    # Demande de modification : ce qui change dans la fiche, champ par champ (administrateur)
    changes: list[FieldComparison]


class UpdateDecision(BaseModel):
    doctor_id: int
    fields: list[str]                 # champs de la demande à reporter dans la fiche existante


class RejectDecision(BaseModel):
    reason: str = Field(min_length=3, max_length=500)
