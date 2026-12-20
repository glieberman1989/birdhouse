"""Human decisions are separate from machine predictions."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, JSON, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base
from .models import utcnow


class Decision(BaseModel):
    label: Literal["bird", "empty", "other", "unsure"]
    species: str = Field(default="", max_length=100)
    notes: str = Field(default="", max_length=1000)


class Review(Base):
    __tablename__ = "birdhouse_reviews_v1"
    event_id: Mapped[str] = mapped_column(ForeignKey("events.event_id"), primary_key=True)
    label: Mapped[str] = mapped_column(String(12))
    species: Mapped[str] = mapped_column(String(100))
    notes: Mapped[str] = mapped_column(Text)
    prediction: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    def public(self):
        return {"event_id": self.event_id, "label": self.label, "species": self.species,
                "notes": self.notes, "updated_at": self.updated_at}


def save(db, event_id, decision, prediction):
    review = db.get(Review, event_id)
    if review is None:
        review = Review(event_id=event_id, prediction=prediction)
        db.add(review)
    review.label = decision.label
    review.species = decision.species.strip() if decision.label == "bird" else ""
    review.notes = decision.notes.strip()
    review.updated_at = utcnow()
    db.commit()
    return review.public()


def labels(db):
    return {row.event_id: row.label for row in db.execute(select(Review.event_id, Review.label))}
