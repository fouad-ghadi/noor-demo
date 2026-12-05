"""Utilisateurs et connexion (mock, sans sécurité réelle)."""
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import User


def login(db: Session, email: str, password: str) -> User:
    """Vérifie email + mot de passe (en clair, démo uniquement)."""
    user = db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
    if user is None or user.password != password:
        raise HTTPException(401, "Email ou mot de passe incorrect")
    return user


def list_users(db: Session) -> list[User]:
    """Tous les utilisateurs (pour l'écran de sélection du profil à la connexion)."""
    return list(db.scalars(select(User).order_by(User.role.desc(), User.name)))


def get_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Utilisateur introuvable")
    return user


# Compte « Administrateur CRM » de la démo (siège du laboratoire) : il valide les demandes de fiches
# médecins envoyées par les délégués. Utilisé par le seed et par ensure_admin_crm().
ADMIN_CRM_PROFILE = {
    "name": "Karim Bouzoubaa", "email": "karim.bouzoubaa@noor-demo.ma",
    "region": "Siège, Casablanca", "phone": "05 22 48 10 10",
}


def ensure_admin_crm() -> None:
    """
    Ajoute le compte administrateur CRM s'il manque (base locale créée avant son arrivée) :
    pas besoin de relancer le seed. Ne fait rien si la base n'a encore aucun utilisateur.
    """
    from app.database import SessionLocal
    from app.models.enums import Role

    with SessionLocal() as db:
        if db.scalar(select(User.id).limit(1)) is None:
            return
        if db.scalar(select(User.id).where(User.role == Role.ADMIN_CRM)) is None:
            db.add(User(role=Role.ADMIN_CRM, password="demo", **ADMIN_CRM_PROFILE))
            db.commit()
