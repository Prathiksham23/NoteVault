# Soft Delete for Notes

## Design
- `notes.deleted_at` (nullable DATETIME, no default, indexed). `NULL` = active,
  a UTC timestamp = in the trash. Existing notes stay active after migrating.
- `DELETE /notes/{id}` only sets `deleted_at`; the row stays.
- All filtering lives in `note_service.py` in three private helpers
  (`_owned_notes_stmt`, `_active_notes_stmt`, `_trashed_notes_stmt`), so the
  `deleted_at` condition is never repeated.
- Two lookups: `get_owned_note` (active only, used by GET/PATCH/DELETE) and
  `get_owned_note_any` (active or trashed, used by restore and permanent delete).
- Every lookup filters by `user_id`, so another user's note (active or trashed)
  always returns 404.
- Status codes: restore on an active note -> 409; permanent delete on an
  active note -> 409; soft-deleting an already trashed note -> 404.
- `/notes/trash` routes are declared before `/notes/{note_id}` in the router,
  otherwise "trash" would be parsed as an integer id.
- Bonus: `purge_expired_notes()` + `scripts/purge_trash.py` delete notes that
  have been in the trash for more than 30 days.

## Leak points found
1. `list_notes`, `get_owned_note`, `update_note`: all go through the
   active-notes helper. The old code used `db.get(Note, id)`, which ignores filters.
2. `Tag.notes` and `User.notes` load notes through relationships and do not
   apply the filter, so any code using them would show trashed notes.

## How I handled them
- Added read-only `User.active_notes` and `Tag.active_notes` relationships
  that filter `deleted_at IS NULL`. Code that shows notes must use these.
- Left `User.notes` and `Tag.notes` unfiltered on purpose: `User.notes` has
  `delete-orphan` cascade, which must also remove trashed notes when a user is
  deleted, and `Tag.notes` is paired with `Note.tags` via `back_populates`.