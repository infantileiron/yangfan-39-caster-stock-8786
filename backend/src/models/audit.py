from datetime import datetime

from sqlalchemy import JSON, BigInteger, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class Event(Base):
    __tablename__ = "events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor: Mapped[str] = mapped_column(String(160))
    action: Mapped[str] = mapped_column(String(60))
    subject: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class AuditShift(Base):
    """A shift's frozen audit sample; reruns must return exactly this sample."""

    __tablename__ = "audit_shifts"
    __table_args__ = (UniqueConstraint("dataset_id", "shift_key", name="one_shift_per_dataset"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    shift_key: Mapped[str] = mapped_column(String(40))
    max_samples: Mapped[int] = mapped_column(Integer)
    random_seed: Mapped[int] = mapped_column(BigInteger)
    trained_on: Mapped[int] = mapped_column(Integer, default=0)
    pool: Mapped[list] = mapped_column(JSON)
    samples: Mapped[list] = mapped_column(JSON)
    estimator: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    author: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)


class VerifiedReport(Base):
    """Crew-verified ground truth for one daily report.

    A report is identified by ``(sku, day)`` across dataset versions, because a
    later export re-ships the whole history under fresh sample ids.
    """

    __tablename__ = "verified_reports"
    __table_args__ = (UniqueConstraint("sku", "day", name="one_verdict_per_report"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    shift_id: Mapped[str | None] = mapped_column(ForeignKey("audit_shifts.id"), nullable=True, index=True)
    sample_id: Mapped[str] = mapped_column(String(120))
    sku: Mapped[str] = mapped_column(String(20))
    day: Mapped[str] = mapped_column(String(10))
    used: Mapped[int] = mapped_column(Integer)
    incorrect: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="")
    features: Mapped[list | None] = mapped_column(JSON, nullable=True)
    verifier: Mapped[str] = mapped_column(String(160))
    verified_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
