"""Things that all the test files share. pytest loads this file by itself."""

import sys
from pathlib import Path

import pytest

# Lets the tests find app.py and database.py in the folder above
sys.path.insert(0, str(Path(__file__).parent.parent))

import database
from app import app


@pytest.fixture
def client(tmp_path):
    """A pretend browser with its own temporary database, so the tests
    never touch the real demo data."""
    app.config["TESTING"] = True
    app.config["DATABASE"] = tmp_path / "test.db"
    app.config["UPLOAD_FOLDER"] = tmp_path / "uploads"
    database.reset_database(app.config["DATABASE"], app.config["UPLOAD_FOLDER"])
    return app.test_client()


@pytest.fixture
def staff(client):
    """The same pretend browser, already logged in as the first staff member."""
    client.post("/login", data={"staff_id": 1, "pin": database.DEMO_STAFF[0][1]})
    return client


@pytest.fixture
def db(client):
    """The temporary database, for looking at what was saved."""
    connection = database.connect(app.config["DATABASE"])
    yield connection
    connection.close()
