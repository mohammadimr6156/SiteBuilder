import os
import tempfile
from pathlib import Path

# Isolate test database & storage in a temp folder before importing app
_TMP = tempfile.mkdtemp(prefix="sitebuilder_test_")
os.environ["DATA_DIR"] = _TMP
os.environ["DATABASE_URL"] = f"sqlite:///{(Path(_TMP) / 'test.db').as_posix()}"
os.environ["SECRET_KEY"] = "test-secret-key-for-pytest-only-123456"
os.environ["WEBHOOK_SECRET"] = "test-webhook-secret-xyz"
os.environ["SEED_DEMO_DATA"] = "true"
os.environ["COOKIE_SECURE"] = "false"

import pytest
from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.security import rate_limiter
from app.services.seed import seed_initial_data


@pytest.fixture(autouse=True)
def reset_db():
    rate_limiter.reset()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_initial_data(db, force_demo=True)
    finally:
        db.close()
    yield


@pytest.fixture()
def client():
    with TestClient(app, follow_redirects=False) as c:
        yield c
