"""Permanently delete notes that have been in the trash for more than 30 days.
Run from project root:  python -m scripts.purge_trash
"""
from app.database import SessionLocal
from app.services.note_service import purge_expired_notes


def main() -> None:
    with SessionLocal() as db:
        removed = purge_expired_notes(db, older_than_days=30)
        print(f"Purged {removed} note(s)")


if __name__ == "__main__":
    main()