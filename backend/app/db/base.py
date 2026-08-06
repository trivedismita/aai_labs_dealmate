"""Declarative base and the single metadata object every table registers against.

Table definitions live with the feature that owns them
(`features/<feature>/backend/models.py`). They all share this metadata so Alembic
sees one schema, which is the whole point: 25 foreign keys cross feature
boundaries and cannot be migrated independently.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase

#: Deterministic constraint names so Alembic autogenerate produces stable diffs
#: and hand-written downgrades can drop by name.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = sa.MetaData(naming_convention=NAMING_CONVENTION)


def import_all_models() -> None:
    """Import every feature's models so `Base.metadata` is complete.

    Alembic's env.py and the test suite call this. Ordering does not matter —
    SQLAlchemy resolves string-named foreign keys after all tables are mapped.
    """
    from backend.app.db import models as _infra  # noqa: F401
    from features.alerts.backend import models as _alerts  # noqa: F401
    from features.auth.backend import models as _auth  # noqa: F401
    from features.deals.backend import models as _deals  # noqa: F401
    from features.feed.backend import models as _feed  # noqa: F401
    from features.ingestion.backend import models as _ingestion  # noqa: F401
    from features.profile.backend import models as _profile  # noqa: F401
