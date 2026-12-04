from sqlalchemy import String, ForeignKey, UniqueConstraint, and_

from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.note_tags import note_tags


def _note():
    from app.models.note import Note
    return Note


class Tag(Base):
    __tablename__ = "tags"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_tags_user_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )

    user: Mapped["User"] = relationship(back_populates="tags")

    # Unfiltered: includes trashed notes. Needed for back_populates with Note.tags.
    notes: Mapped[list["Note"]] = relationship(
        secondary=note_tags,
        back_populates="tags"
    )

    # Read-only view of active notes only. Use this for anything user-facing.
    active_notes: Mapped[list["Note"]] = relationship(
        "Note",
        secondary=note_tags,
        primaryjoin=lambda: Tag.id == note_tags.c.tag_id,
        secondaryjoin=lambda: and_(
            _note().id == note_tags.c.note_id,
            _note().deleted_at.is_(None),
        ),
        viewonly=True,
    )

    def __repr__(self) -> str:
        return f"<Tag id={self.id}, name={self.name!r}>"

