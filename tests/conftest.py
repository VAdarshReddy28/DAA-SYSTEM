import pytest

from app import create_app
from app.extensions import db
from app.services.seed_service import seed_demo_data


@pytest.fixture
def app():
    test_app = create_app("testing")
    with test_app.app_context():
        db.create_all()
        seed_demo_data()
        yield test_app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login_as(client, role: str, username: str, password: str):
    return client.post(
        f"/auth/{role}/login",
        data={"username": username, "password": password},
        follow_redirects=True,
    )
