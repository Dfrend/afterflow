from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import SupportAgent, User


def test_dev_identity_list_returns_only_ids_and_names_and_preserves_header_identity():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as db:
        db.add_all([
            User(name="Seed User Alice"),
            User(name="Seed User Bob"),
            SupportAgent(name="Seed Support Agent Maya"),
            SupportAgent(name="Seed Support Agent Li"),
        ])
        db.commit()

    def override_db():
        with factory() as db:
            yield db

    original_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.get("/dev/identities")
            assert response.status_code == 200, response.text
            body = response.json()
            assert [item["name"] for item in body["users"]] == [
                "Seed User Alice", "Seed User Bob"
            ]
            assert [item["name"] for item in body["support_agents"]] == [
                "Seed Support Agent Maya", "Seed Support Agent Li"
            ]
            assert all(set(item) == {"id", "name"} for item in body["users"])
            assert all(set(item) == {"id", "name"} for item in body["support_agents"])

            assert client.get("/orders").status_code == 401
            assert client.get("/support/handoffs").status_code == 401
            assert client.get("/orders", headers={"X-User-Id": "1"}).status_code == 200
            assert client.get(
                "/support/handoffs", headers={"X-Support-Agent-Id": "1"}
            ).status_code == 200

        with patch("app.api.dev.get_settings", return_value=SimpleNamespace(app_env="production")):
            with TestClient(app) as client:
                unavailable = client.get("/dev/identities")
                assert unavailable.status_code == 404, unavailable.text
                assert unavailable.json()["error"]["code"] == "DEV_IDENTITIES_UNAVAILABLE"
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)
        engine.dispose()
