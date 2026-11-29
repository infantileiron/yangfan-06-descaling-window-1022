from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class AdditionShift(Base):
    """Shared spare-labour quota for one run on one shift.

    ``charged`` is the authoritative counter of minutes already committed.  It is advanced
    with a compare-and-set update, so two groups confirming at the same moment cannot both
    spend the same leftover minutes even when the database has no row locks for reads.
    """

    __tablename__ = "addition_shifts"
    __table_args__ = (UniqueConstraint("run_id", name="one_quota_per_run"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    quota: Mapped[int] = mapped_column(Integer, default=0)
    charged: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Addition(Base):
    """One work group's confirmed additions, charged against a shift quota once."""

    __tablename__ = "additions"
    __table_args__ = (
        UniqueConstraint("shift_id", "idempotency_key", name="one_confirmation_per_key"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    shift_id: Mapped[str] = mapped_column(ForeignKey("addition_shifts.id"), index=True)
    group_name: Mapped[str] = mapped_column(String(60))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    samples: Mapped[list] = mapped_column(JSON)
    minutes: Mapped[int] = mapped_column(Integer)
    savings: Mapped[int] = mapped_column(Integer)
    actor: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
