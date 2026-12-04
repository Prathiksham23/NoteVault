"""Test setup: separate `notes_test` MySQL database, two users (A and B).

The test database URL is derived from your normal DATABASE_URL by swapping the
database name, so your development data is never touched.
"""
import pytest
from fastapi import Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401  (registers all tables on Base.metadata)
from app.config import settings
from app.core.deps import get_current_user
from app.database import Base, get_db
from app.main import app
from app.models import User

TEST_DB_NAME = "notes_test"

test_url = make_url(settings.database_url).set(database=TEST_DB_NAME)
assert test_url.database == TEST_DB_NAME  # safety: never point at dev data

test_engine = create_engine(test_url, pool_pre_ping=True)
TestSession = sessionmaker(bind=test_engine, autoflush=False)

USER_A_EMAIL = "a@test.com"
USER_B_EMAIL = "b@test.com"


@pytest.fixture(scope="session", autouse=True)
def _create_schema():
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)
    yield
    Base.metadata.drop_all(test_engine)


@pytest.fixture(autouse=True)
def _clean_tables():
    yield
    with test_engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


def _override_get_db():
    db = TestSession()
    try:
        yield db
    finally:
        db.close()


def _override_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Pick the user from the X-Test-User header so one app serves both A and B."""
    email = request.headers["X-Test-User"]
    return db.scalars(select(User).where(User.email == email)).one()


@pytest.fixture(autouse=True)
def _dependency_overrides():
    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user] = _override_current_user
    yield
    app.dependency_overrides.clear()


def _make_user(email: str, name: str) -> int:
    with TestSession() as s:
        user = User(email=email, name=name, hashed_password="not-a-real-hash")
        s.add(user)
        s.commit()
        return user.id


@pytest.fixture
def user_a() -> int:
    return _make_user(USER_A_EMAIL, "User A")


@pytest.fixture
def user_b() -> int:
    return _make_user(USER_B_EMAIL, "User B")


@pytest.fixture
def client_a(user_a: int) -> TestClient:
    return TestClient(app, headers={"X-Test-User": USER_A_EMAIL})


@pytest.fixture
def client_b(user_b: int) -> TestClient:
    return TestClient(app, headers={"X-Test-User": USER_B_EMAIL})