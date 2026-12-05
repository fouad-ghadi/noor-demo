"""
Modèles SQLAlchemy (tables de la base).

On les importe tous ici pour que `Base.metadata.create_all()` les connaisse,
et pour pouvoir écrire simplement `from app.models import Doctor, Visit`.
"""
from app.models.alert import Alert
from app.models.closing import DayClosing
from app.models.doctor import Doctor, DoctorProductStatus
from app.models.doctor_request import DoctorRequest
from app.models.event import Event
from app.models.objective import Objective, ObjectiveProduct
from app.models.pharmacovigilance import PharmacovigilanceCase
from app.models.product import Document, Product
from app.models.sales import MarketProduct, SalesRecord
from app.models.user import User
from app.models.visit import Visit, VisitObjection, VisitProduct, VisitSample

__all__ = [
    "Alert",
    "DayClosing",
    "Doctor",
    "DoctorProductStatus",
    "DoctorRequest",
    "Document",
    "Event",
    "MarketProduct",
    "Objective",
    "ObjectiveProduct",
    "PharmacovigilanceCase",
    "Product",
    "SalesRecord",
    "User",
    "Visit",
    "VisitObjection",
    "VisitProduct",
    "VisitSample",
]
