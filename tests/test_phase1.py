"""Phase 1 tests. Run them from the luggage-safe folder with: python -m pytest"""

import database
from app import app


def log_in(client, pin):
    return client.post("/login", data={"staff_id": 1, "pin": pin}, follow_redirects=True)


def test_demo_data_counts(client):
    db = database.connect(app.config["DATABASE"])
    expected = {"trips": 1, "stops": 3, "passengers": 8, "bags": 5}
    for table, count in expected.items():
        assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == count
    for bag in db.execute("SELECT photo FROM bags"):
        assert (app.config["UPLOAD_FOLDER"] / bag["photo"]).exists()
    db.close()


def test_trip_page_needs_login(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response.location == "/login"


def test_wrong_pin_is_refused(client):
    assert b"Wrong PIN" in log_in(client, "0000").data
    assert client.get("/").status_code == 302


def test_correct_pin_shows_trip(client):
    page = log_in(client, database.DEMO_STAFF[0][1]).text
    assert "<span>Vellore</span>" in page and "<span>Chennai</span>" in page
    assert "3</span>" in page   # bags to unload at the next stop
    for name, pnr, seat, stop, mobile in database.DEMO_PASSENGERS:
        assert name in page
        assert mobile not in page   # private: staff must ask the passenger
    for tag, pnr, colour in database.DEMO_BAGS:
        assert tag in page


def test_logout(client):
    log_in(client, database.DEMO_STAFF[0][1])
    client.post("/logout")
    assert client.get("/").status_code == 302


def test_reset_can_run_again_and_changes_tokens(client):
    def tokens():
        db = database.connect(app.config["DATABASE"])
        found = {row["qr_token"] for row in db.execute("SELECT qr_token FROM passengers")}
        db.close()
        return found

    before = tokens()
    database.reset_database(app.config["DATABASE"], app.config["UPLOAD_FOLDER"])
    after = tokens()
    assert len(after) == 8
    assert not before & after                                          # none reused
    assert len(list(app.config["UPLOAD_FOLDER"].glob("*.jpg"))) == 5   # old photos gone
