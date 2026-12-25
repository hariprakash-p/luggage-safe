"""Phase 5 tests: trip download and sync. The tests play the part of the phone."""

import time

import pytest

import database
from app import app, fingerprint


def owner(db, pnr="KT4821"):
    return db.execute("SELECT * FROM passengers WHERE pnr = ?", (pnr,)).fetchone()


def bag(db, tag_number="LS-001"):
    return db.execute("SELECT * FROM bags WHERE tag_number = ?", (tag_number,)).fetchone()


def last_log(db):
    return db.execute("SELECT * FROM activity_log ORDER BY id DESC").fetchone()


def log_count(db):
    return db.execute("SELECT COUNT(*) FROM activity_log").fetchone()[0]


def qr_scan(code, tag="LS-001", scan_id="scan-1", handed_over=True):
    return {"id": scan_id, "tag": tag, "kind": "qr", "code": code,
            "handed_over": handed_over, "time_ms": (time.time() - 3600) * 1000}


def manual_scan(**changes):
    scan = {"id": "scan-1", "tag": "LS-001", "kind": "manual", "handed_over": True,
            "mobile": "5550010001", "reason": "Phone is dead",
            "id_checked": True, "time_ms": time.time() * 1000}
    scan.update(changes)
    return scan


def sync(client, db, *scans, **changes):
    key = db.execute("SELECT sync_key FROM trips").fetchone()[0]
    data = {"sync_key": key, "staff_id": 1, "scans": list(scans)}
    data.update(changes)
    return client.post("/offline/sync", json=data)


# ---------- Download ----------

def test_download_has_fingerprints_but_no_secrets(staff, db):
    response = staff.get("/offline/data")
    people = db.execute("SELECT * FROM passengers").fetchall()
    assert len(response.json["passengers"]) == 8 and len(response.json["bags"]) == 5
    for person in people:
        assert fingerprint(person["qr_token"]) in response.text
        for secret in ["qr_token", "otp", "mobile", "link_token"]:
            assert f'"{person[secret]}"' not in response.text
            assert secret not in response.text
        # A fingerprint of a short code could be guessed, so it must not be there
        assert fingerprint(person["otp"]) not in response.text
        assert fingerprint(person["mobile"]) not in response.text


@pytest.mark.parametrize("page", ["/offline", "/offline/data"])
def test_offline_pages_need_login(client, page):
    assert client.get(page).location == "/login"


def test_sync_needs_login(client, db):
    assert sync(client, db, qr_scan(owner(db)["qr_token"])).location == "/login"
    assert bag(db)["status"] == "loaded"


# ---------- Sync: QR ----------

def test_correct_scan_is_released_with_the_phone_time(staff, db):
    result = sync(staff, db, qr_scan(owner(db)["qr_token"])).json["results"][0]
    assert result["ok"] is True
    assert bag(db)["status"] == "released"
    assert bag(db)["released_at"] < database.time_now()   # an hour ago, not now
    assert last_log(db)["action"] == "RELEASE" and "Offline" in last_log(db)["details"]


def test_same_scan_sent_twice_counts_once(staff, db):
    scan = qr_scan(owner(db)["qr_token"])
    first = sync(staff, db, scan).json
    logs = log_count(db)
    assert sync(staff, db, scan).json == first
    assert log_count(db) == logs


def test_server_does_not_trust_the_phone(staff, db):
    """A changed phone claims a match, but the QR is someone else's."""
    result = sync(staff, db, qr_scan(owner(db, "KT4822")["qr_token"])).json["results"][0]
    assert result["ok"] is False
    assert bag(db)["status"] == "loaded" and last_log(db)["action"] == "MISMATCH"


def test_fingerprint_is_not_accepted_as_a_code(staff, db):
    stolen = fingerprint(owner(db)["qr_token"])
    assert sync(staff, db, qr_scan(stolen)).json["results"][0]["ok"] is False
    assert bag(db)["status"] == "loaded"


def test_offline_mismatch_is_logged(staff, db):
    scan = qr_scan(owner(db, "KT4822")["qr_token"], handed_over=False)
    assert sync(staff, db, scan).json["results"][0]["ok"] is True
    assert last_log(db)["action"] == "MISMATCH" and bag(db)["status"] == "loaded"


def test_two_phones_releasing_one_bag_is_reported(staff, db):
    code = owner(db)["qr_token"]
    sync(staff, db, qr_scan(code, scan_id="phone-a"))
    released_at = bag(db)["released_at"]
    result = sync(staff, db, qr_scan(code, scan_id="phone-b")).json["results"][0]
    assert result["ok"] is False and "already released" in result["message"]
    assert last_log(db)["action"] == "MISMATCH" and bag(db)["released_at"] == released_at


# ---------- Sync: manual release ----------

def test_offline_manual_release(staff, db):
    assert sync(staff, db, manual_scan(mobile="+91 55500 10001")).json["results"][0]["ok"] is True
    assert bag(db)["status"] == "released"
    assert last_log(db)["action"] == "MANUAL_RELEASE"
    assert "Phone is dead" in last_log(db)["details"]


@pytest.mark.parametrize("wrong", [
    {"mobile": "5550010002"}, {"reason": " "}, {"id_checked": False}])
def test_bad_offline_manual_release_is_reported(staff, db, wrong):
    assert sync(staff, db, manual_scan(**wrong)).json["results"][0]["ok"] is False
    assert bag(db)["status"] == "loaded" and last_log(db)["action"] == "MISMATCH"


# ---------- Sync: refused ----------

def test_scans_from_before_a_reset_are_refused(staff, db):
    old_key = db.execute("SELECT sync_key FROM trips").fetchone()[0]
    staff.post("/reset")
    response = sync(staff, db, manual_scan(), sync_key=old_key)
    assert response.status_code == 409 and bag(db)["status"] == "loaded"


def test_other_staff_cannot_sync_my_scans(staff, db):
    assert sync(staff, db, manual_scan(), staff_id=2).status_code == 409
    assert bag(db)["status"] == "loaded"


def test_strange_data_does_not_crash(staff, db):
    for data in [None, [], {}, {"scans": "x"}, {"scans": [1]}]:
        assert staff.post("/offline/sync", json=data).status_code == 400
    strange = {"id": "\ud800", "tag": "LS-001", "handed_over": True, "code": "\ud800", "time_ms": "x"}
    unknown = {"id": "2", "tag": "LS-099"}
    results = sync(staff, db, strange, unknown).json["results"]
    assert [result["ok"] for result in results] == [False, False]
    future = manual_scan(id="3", time_ms=9e15)
    sync(staff, db, future)
    assert bag(db)["released_at"] <= database.time_now()


# ---------- Passenger page ----------

def test_passenger_page_never_reloads_itself(client, db):
    page = client.get(f"/p/{owner(db)['link_token']}").text
    assert 'http-equiv="refresh"' not in page and "passenger.js" in page
    assert "screenshot" in page
