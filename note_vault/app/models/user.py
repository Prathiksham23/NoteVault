from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import String, and_, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.note import Note
    from app.models.tag import Tag


def _note():
    from app.models.note import Note
    return Note


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    hashed_password: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    bio: Mapped[str | None] = mapped_column(String(255))

    notes: Mapped[list["Note"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan"
    )

    # Read-only view of active notes only.
    # Keep notes unfiltered for delete-orphan cascade.
    active_notes: Mapped[list["Note"]] = relationship(
        "Note",
        primaryjoin=lambda: and_(
            User.id == _note().user_id,
            _note().deleted_at.is_(None),
        ),
        viewonly=True,
    )

    tags: Mapped[list["Tag"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email}>"