"""Aggrégateur de modèles — importé par Alembic pour découvrir toutes les tables."""

from app.auth.models import User  # noqa: F401
from app.core.db import Base  # noqa: F401
from app.gpx.models import POI, GrSegmentCache, Plan, Route  # noqa: F401
from app.transport.models import TransportLeg  # noqa: F401
