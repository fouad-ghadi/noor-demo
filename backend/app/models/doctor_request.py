"""
Demande de fiche médecin : le délégué propose, l'administrateur CRM décide.

Parcours (demande du laboratoire partenaire, 5 déc. 2026) :
    1. le délégué scanne la carte de visite (ou saisit la fiche), vérifie les champs et SOUMET ;
    2. l'administrateur CRM compare la demande aux fiches qui ressemblent (doublons) ;
    3. il CRÉE la fiche, MET À JOUR une fiche existante (champ par champ) ou REFUSE avec un motif ;
    4. le délégué suit le statut de ses demandes (en attente, validée, refusée + motif).

Deux sortes de demandes :
    - CRÉATION (target_doctor_id vide) : nouvelle fiche, après un scan de carte ou une saisie ;
    - MODIFICATION (target_doctor_id = la fiche) : le délégué a cliqué « Modifier » sur une de ses fiches.
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class DoctorRequest(Base):
    __tablename__ = "doctor_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Délégué qui a envoyé la demande (la fiche créée ira dans son portefeuille)
    delegue_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(20), default="carte_de_visite")  # voir enums.DoctorSource
    # Fiche proposée par le délégué (mêmes champs que le formulaire « Nouveau médecin »)
    payload: Mapped[dict] = mapped_column(JSON)
    raw_text: Mapped[str | None] = mapped_column(Text)        # texte lu sur la carte
    image: Mapped[str | None] = mapped_column(Text)           # photo de la carte (data URL) ou chemin d'exemple
    uncertain_fields: Mapped[list] = mapped_column(JSON, default=list)  # champs « à vérifier » après lecture
    message: Mapped[str | None] = mapped_column(Text)         # mot du délégué pour l'administrateur
    # Demande de MODIFICATION : la fiche que le délégué veut modifier (vide pour une création)
    target_doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctors.id"))

    status: Mapped[str] = mapped_column(String(20), default="en_attente", index=True)  # enums.DoctorRequestStatus
    decision: Mapped[str | None] = mapped_column(String(20))  # enums.DoctorRequestDecision
    doctor_id: Mapped[int | None] = mapped_column(ForeignKey("doctors.id"))  # fiche créée ou mise à jour
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    # Changements appliqués lors d'une mise à jour : [{"label", "old", "new"}]
    applied_changes: Mapped[list | None] = mapped_column(JSON)

    delegue: Mapped["User"] = relationship(foreign_keys=[delegue_id])  # noqa: F821
    reviewer: Mapped["User | None"] = relationship(foreign_keys=[reviewer_id])  # noqa: F821
    doctor: Mapped["Doctor | None"] = relationship(foreign_keys=[doctor_id])  # noqa: F821
    target_doctor: Mapped["Doctor | None"] = relationship(foreign_keys=[target_doctor_id])  # noqa: F821
