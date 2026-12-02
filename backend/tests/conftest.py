import os
import tempfile
from pathlib import Path

_TEST_DB = Path(tempfile.mkdtemp(prefix="caster-audit-")) / "test.sqlite3"
os.environ.setdefault("DATABASE_URL", f"sqlite+pysqlite:///{_TEST_DB}")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/15")
os.environ.setdefault("JWT_SECRET", "test-secret-at-least-32-characters-long")
os.environ.setdefault("JWT_ISSUER", "test-suite")
os.environ.setdefault("SEED_DEMO", "false")
os.environ.setdefault("ARTIFACTS_DIR", str(_TEST_DB.parent / "artifacts"))

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from migrations.bootstrap import migrate
from src.business.demo import demo_rows
from src.business.profile import PROFILE
from src.config.settings import Session, engine
from src.constants.workflow import Role
from src.main import app
from src.models.account import Account
from src.models.audit import AuditShift, VerifiedReport
from src.models.dataset import Dataset
from src.utils.csv_data import render_csv
from src.utils.passwords import hash_password

PASSWORD = "audit-test-password"


@pytest.fixture()
def client():
    migrate(engine)
    with Session.begin() as db:
        db.execute(delete(VerifiedReport))
        db.execute(delete(AuditShift))
        db.execute(delete(Dataset))
        for role in Role:
            email = f"{role.value}@test.local"
            if db.get(Account, email) is None:
                db.add(Account(email=email, role=role.value, password_hash=hash_password(PASSWORD)))
    with TestClient(app) as test_client:
        yield test_client


def auth(client, role):
    response = client.post("/api/auth/login", json={"email": f"{role}@test.local", "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def csv_rows(rows):
    return render_csv(rows, [column["key"] for column in PROFILE["columns"]])


def import_demo(client, headers, name="日报.csv", rows=None):
    payload = csv_rows(rows if rows is not None else demo_rows())
    response = client.post("/api/datasets", headers=headers, json={"name": name, "csv": payload})
    assert response.status_code == 200, response.text
    return response.json()


def setup_dataset(client, name="日报.csv", rows=None):
    """Import a dataset as the analyst and return it plus a reviewer token."""
    analyst = auth(client, "analyst")
    reviewer = auth(client, "reviewer")
    return import_demo(client, analyst, name=name, rows=rows), reviewer


def shift(client, headers, dataset_id, key, max_samples=12):
    return client.post(
        "/api/audits/shifts", headers=headers,
        json={"dataset_id": dataset_id, "shift_key": key, "max_samples": max_samples},
    )
