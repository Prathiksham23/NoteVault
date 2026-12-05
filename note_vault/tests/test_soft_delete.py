from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import Note
from app.services.note_service import purge_expired_notes
from tests.conftest import TestSession


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def create_note(client: TestClient, title: str = "My note") -> int:
    res = client.post("/notes", json={"title": title, "content": "body"})
    assert res.status_code == 201
    return res.json()["id"]


def ids(res) -> list[int]:
    return [n["id"] for n in res.json()]


def get_row(note_id: int) -> Note | None:
    # fresh session each time, so we never read a stale MySQL snapshot
    with TestSession() as s:
        return s.get(Note, note_id)


# 1. delete -> gone from list, 404 on get
def test_delete_hides_note_from_list_and_get(client_a: TestClient):
    note_id = create_note(client_a)

    assert client_a.delete(f"/notes/{note_id}").status_code == 204

    assert note_id not in ids(client_a.get("/notes"))
    assert client_a.get(f"/notes/{note_id}").status_code == 404
    assert client_a.patch(f"/notes/{note_id}", json={"title": "x"}).status_code == 404


def test_delete_keeps_the_row(client_a: TestClient):
    note_id = create_note(client_a)
    client_a.delete(f"/notes/{note_id}")

    row = get_row(note_id)
    assert row is not None
    assert row.deleted_at is not None


# 2. delete -> appears in trash
def test_deleted_note_appears_in_trash(client_a: TestClient):
    note_id = create_note(client_a)
    client_a.delete(f"/notes/{note_id}")

    res = client_a.get("/notes/trash")
    assert res.status_code == 200  # not 422: route order is correct
    assert ids(res) == [note_id]
    assert res.json()[0]["deleted_at"] is not None


# 3. restore -> back in list
def test_restore_brings_note_back(client_a: TestClient):
    note_id = create_note(client_a)
    client_a.delete(f"/notes/{note_id}")

    res = client_a.post(f"/notes/{note_id}/restore")
    assert res.status_code == 200
    assert res.json()["id"] == note_id

    assert note_id in ids(client_a.get("/notes"))
    assert client_a.get("/notes/trash").json() == []
    assert client_a.get(f"/notes/{note_id}").status_code == 200


# 4. restoring an active note -> 409
def test_restore_active_note_is_409(client_a: TestClient):
    note_id = create_note(client_a)
    assert client_a.post(f"/notes/{note_id}/restore").status_code == 409


# 5. permanently deleting an active note -> 409
def test_permanent_delete_active_note_is_409(client_a: TestClient):
    note_id = create_note(client_a)
    assert client_a.delete(f"/notes/{note_id}/permanent").status_code == 409
    assert get_row(note_id) is not None


# 6. permanently deleting a trashed note -> gone from trash and DB
def test_permanent_delete_trashed_note(client_a: TestClient):
    note_id = create_note(client_a)
    client_a.delete(f"/notes/{note_id}")

    assert client_a.delete(f"/notes/{note_id}/permanent").status_code == 204

    assert client_a.get("/notes/trash").json() == []
    assert get_row(note_id) is None


# 7. user B can't see, restore or permanently delete A's trashed note
def test_other_user_cannot_touch_trashed_note(
    client_a: TestClient, client_b: TestClient
):
    note_id = create_note(client_a)
    client_a.delete(f"/notes/{note_id}")

    assert client_b.get("/notes/trash").json() == []
    assert client_b.get(f"/notes/{note_id}").status_code == 404
    assert client_b.post(f"/notes/{note_id}/restore").status_code == 404
    assert client_b.delete(f"/notes/{note_id}/permanent").status_code == 404

    row = get_row(note_id)
    assert row is not None and row.deleted_at is not None  # untouched


# 8. deleting an already deleted note -> 404
def test_delete_already_deleted_note_is_404(client_a: TestClient):
    note_id = create_note(client_a)
    assert client_a.delete(f"/notes/{note_id}").status_code == 204
    assert client_a.delete(f"/notes/{note_id}").status_code == 404


# extra: missing note ids
def test_missing_note_returns_404(client_a: TestClient):
    assert client_a.delete("/notes/999999").status_code == 404
    assert client_a.post("/notes/999999/restore").status_code == 404
    assert client_a.delete("/notes/999999/permanent").status_code == 404


# extra: trash ordering, newest deletion first
def test_trash_is_ordered_newest_deletion_first(client_a: TestClient, user_a: int):
    now = _now()
    with TestSession() as s:
        old = Note(title="old", user_id=user_a, deleted_at=now - timedelta(days=3))
        mid = Note(title="mid", user_id=user_a, deleted_at=now - timedelta(days=2))
        new = Note(title="new", user_id=user_a, deleted_at=now - timedelta(days=1))
        s.add_all([old, new, mid])  # inserted out of order on purpose
        s.commit()

    titles = [n["title"] for n in client_a.get("/notes/trash").json()]
    assert titles == ["new", "mid", "old"]


# extra: empty the trash
def test_empty_trash_only_removes_own_trashed_notes(
    client_a: TestClient, client_b: TestClient
):
    a_trashed_1 = create_note(client_a, "a1")
    a_trashed_2 = create_note(client_a, "a2")
    a_active = create_note(client_a, "a-active")
    b_trashed = create_note(client_b, "b1")

    for nid in (a_trashed_1, a_trashed_2):
        client_a.delete(f"/notes/{nid}")
    client_b.delete(f"/notes/{b_trashed}")

    assert client_a.delete("/notes/trash").status_code == 204

    assert client_a.get("/notes/trash").json() == []
    assert ids(client_a.get("/notes")) == [a_active]  # active untouched
    assert get_row(a_trashed_1) is None and get_row(a_trashed_2) is None
    assert ids(client_b.get("/notes/trash")) == [b_trashed]  # B untouched


# bonus: purge notes deleted more than 30 days ago
def test_purge_removes_only_notes_trashed_over_30_days(user_a: int):
    now = _now()
    with TestSession() as s:
        expired = Note(title="expired", user_id=user_a, deleted_at=now - timedelta(days=31))
        recent = Note(title="recent", user_id=user_a, deleted_at=now - timedelta(days=5))
        active = Note(title="active", user_id=user_a)
        s.add_all([expired, recent, active])
        s.commit()
        expired_id, recent_id, active_id = expired.id, recent.id, active.id

    with TestSession() as s:
        assert purge_expired_notes(s, older_than_days=30) == 1

    assert get_row(expired_id) is None
    assert get_row(recent_id) is not None
    assert get_row(active_id) is not None