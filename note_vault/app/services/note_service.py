from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models import Note, User
from app.schemas import NoteCreate, NoteUpdate


# helpers (the ONLY place the deleted_at filter lives)

def _utcnow() -> datetime:
    """Current UTC time as a naive datetime (MySQL DATETIME has no tz)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _owned_notes_stmt(user: User) -> Select[tuple[Note]]:
    """Every note of this user, active or trashed."""
    return select(Note).where(Note.user_id == user.id)


def _active_notes_stmt(user: User) -> Select[tuple[Note]]:
    """Only this user's active notes."""
    return _owned_notes_stmt(user).where(Note.deleted_at.is_(None))


def _trashed_notes_stmt(user: User) -> Select[tuple[Note]]:
    """Only this user's trashed notes."""
    return _owned_notes_stmt(user).where(Note.deleted_at.is_not(None))


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Note not found"
    )


# lookups

def get_owned_note(db: Session, user: User, note_id: int) -> Note:
    """Active note owned by the user. Trashed, missing or foreign -> 404."""
    stmt = _active_notes_stmt(user).where(Note.id == note_id)
    note = db.scalars(stmt).first()
    if note is None:
        raise _not_found()
    return note


def get_owned_note_any(db: Session, user: User, note_id: int) -> Note:
    """Note owned by the user, active OR trashed (used by restore/permanent)."""
    stmt = _owned_notes_stmt(user).where(Note.id == note_id)
    note = db.scalars(stmt).first()
    if note is None:
        raise _not_found()
    return note


# C / R / U 

def list_notes(db: Session, user: User) -> list[Note]:
    stmt = _active_notes_stmt(user).order_by(
        Note.is_pinned.desc(),
        Note.updated_at.desc()
    )
    return list(db.scalars(stmt).all())


def create_note(db: Session, user: User, payload: NoteCreate) -> Note:
    note = Note(**payload.model_dump(), user_id=user.id)
    db.add(note)
    db.commit()
    db.refresh(note)
    return note


def update_note(db: Session, user: User, note_id: int, payload: NoteUpdate) -> Note:
    note = get_owned_note(db, user, note_id)  # skips trashed notes
    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    for field, value in changes.items():
        setattr(note, field, value)

    db.commit()
    db.refresh(note)
    return note


# D: soft delete / trash 

def delete_note(db: Session, user: User, note_id: int) -> None:
    """Soft delete: row stays, deleted_at is set. Already trashed -> 404."""
    note = get_owned_note(db, user, note_id)
    note.deleted_at = _utcnow()
    db.commit()


def list_trash(db: Session, user: User) -> list[Note]:
    stmt = _trashed_notes_stmt(user).order_by(
        Note.deleted_at.desc(),
        Note.id.desc()
    )
    return list(db.scalars(stmt).all())


def restore_note(db: Session, user: User, note_id: int) -> Note:
    note = get_owned_note_any(db, user, note_id)
    if note.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Note is not in the trash"
        )
    note.deleted_at = None
    db.commit()
    db.refresh(note)
    return note


def permanently_delete_note(db: Session, user: User, note_id: int) -> None:
    note = get_owned_note_any(db, user, note_id)
    if note.deleted_at is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Note is still active; move it to the trash first"
        )
    db.delete(note)
    db.commit()


def empty_trash(db: Session, user: User) -> None:
    """Permanently delete all of this user's trashed notes. Active notes untouched."""
    for note in db.scalars(_trashed_notes_stmt(user)).all():
        db.delete(note)  # ORM delete also cleans the note_tags association rows
    db.commit()


#  purge old trash 

def purge_expired_notes(db: Session, older_than_days: int = 30) -> int:
    """Permanently delete notes (all users) trashed more than N days ago.
    Returns how many were removed. Meant to be run by a script/cron, not an API route."""
    cutoff = _utcnow() - timedelta(days=older_than_days)
    stmt = select(Note).where(
        Note.deleted_at.is_not(None),
        Note.deleted_at < cutoff
    )
    notes = list(db.scalars(stmt).all())
    for note in notes:
        db.delete(note)
    db.commit()
    return len(notes)