"""Phase 3 tests: next stop, verify and release.

Demo bags used here: LS-001 and LS-002 belong to Arun (KT4821),
LS-003 belongs to Divya (KT4822)."""

import pytest

import database
from app import nice_time


def owner(db, pnr="KT4821"):
    return db.execute("SELECT * FROM passengers WHERE pnr = ?", (pnr,)).fetchone()


def bag(db, tag_number="LS-001"):
    return db.execute("SELECT * FROM bags WHERE tag_number = ?", (tag_number,)).fetchone()


def last_log(db):
    return db.execute("SELECT * FROM activity_log ORDER BY id DESC").fetchone()


def log_count(db):
    return db.execute("SELECT COUNT(*) FROM activity_log").fetchone()[0]


def check(client, code, tag_number="LS-001"):
    """Send a code for a bag and return the page that comes back."""
    return client.post("/verify", data={"tag_number": tag_number, "code": code},
                       follow_redirects=True).text


def wrong_otp(real_otp):
    """An OTP that is certainly different from the real one."""
    return "111111" if real_otp != "111111" else "222222"


def manual(client, db, **changes):
    form = {"name_ok": "yes", "mobile_ok": "yes", "reason": "Phone is dead"}
    form.update(changes)
    return client.post(f"/bag/{bag(db)['id']}/manual", data=form, follow_redirects=True).text


# ---------- Correct match ----------

@pytest.mark.parametrize("code_type", ["qr_token", "otp"])
def test_correct_match_releases_bag(staff, db, code_type):
    page = check(staff, owner(db)[code_type])
    assert "Correct bag" in page and "result match" in page
    assert bag(db)["status"] == "released" and bag(db)["released_at"]
    assert last_log(db)["action"] == "RELEASE"
    assert bag(db, "LS-002")["status"] == "loaded"   # their other bag stays


def test_verify_needs_login(client, db):
    client.post("/verify", data={"tag_number": "LS-001", "code": owner(db)["qr_token"]})
    assert bag(db)["status"] == "loaded"


# ---------- Wrong passenger ----------

def test_wrong_passenger_qr_is_refused(staff, db):
    page = check(staff, owner(db, "KT4822")["qr_token"])
    assert "Do not release" in page and "result mismatch" in page
    assert "seat 1B" in page
    assert bag(db)["status"] == "loaded"
    assert last_log(db)["action"] == "MISMATCH"
    assert bag(db)["wrong_attempts"] == 0   # only wrong OTPs are counted


def test_link_token_cannot_release(staff, db):
    assert "Do not release" in check(staff, owner(db)["link_token"])
    assert bag(db)["status"] == "loaded"


def test_strange_qr_text_is_refused(staff, db):
    assert "Do not release" in check(staff, "https://example.com/தமிழ்/பை")
    assert bag(db)["status"] == "loaded"


# ---------- Already released ----------

def test_already_released_shows_warning_and_time(staff, db):
    code = owner(db)["qr_token"]
    check(staff, code)
    time, logs = bag(db)["released_at"], log_count(db)
    again = check(staff, code)
    assert "Already released" in again and nice_time(time) in again
    # The warning also comes up at step 1, before any code is asked for
    assert "Already released" in staff.get("/verify?tag=ls-001", follow_redirects=True).text
    assert bag(db)["released_at"] == time and log_count(db) == logs


# ---------- OTP limit ----------

def test_otp_locks_after_5_wrong_tries(staff, db):
    real = owner(db)["otp"]
    for _ in range(5):
        assert "Do not release" in check(staff, wrong_otp(real))
    assert "OTP locked" in check(staff, real)       # even the right OTP is refused
    assert bag(db)["status"] == "loaded" and bag(db)["wrong_attempts"] == 5

    check(staff, real, "LS-002")                    # the limit is for each bag
    assert bag(db, "LS-002")["status"] == "released"
    assert "Correct bag" in check(staff, owner(db)["qr_token"])   # QR still works


def test_typing_slip_does_not_use_a_try(staff, db):
    for slip in ["", "12345", "1234567", "LS-001"]:
        assert "all 6 digits" in check(staff, slip)
    assert bag(db)["wrong_attempts"] == 0


def test_refreshing_result_does_not_send_code_again(staff, db):
    check(staff, wrong_otp(owner(db)["otp"]))
    staff.get("/result")
    assert bag(db)["wrong_attempts"] == 1


# ---------- Manual release ----------

@pytest.mark.parametrize("reason", ["", "   "])
def test_manual_release_without_reason_is_refused(staff, db, reason):
    logs = log_count(db)
    assert "enter a reason" in manual(staff, db, reason=reason)
    assert bag(db)["status"] == "loaded" and log_count(db) == logs


@pytest.mark.parametrize("missing", ["name_ok", "mobile_ok"])
def test_manual_release_needs_both_ticks(staff, db, missing):
    logs = log_count(db)
    assert "Tick both" in manual(staff, db, **{missing: ""})
    assert bag(db)["status"] == "loaded" and log_count(db) == logs


def test_details_do_not_match_is_logged(staff, db):
    # "refuse" wins even if both boxes are ticked
    assert "Do not release" in manual(staff, db, refuse="yes")
    assert bag(db)["status"] == "loaded" and last_log(db)["action"] == "MISMATCH"


def test_manual_form_shows_booked_details_to_staff_only(staff, db):
    page = staff.get("/bag/1/manual").text
    assert "Arun Kumar" in page and "55500 10001" in page
    staff.post("/logout")
    assert staff.get("/bag/1/manual").location == "/login"


def test_manual_release_logs_the_reason(staff, db):
    assert "Correct bag" in manual(staff, db)
    assert bag(db)["status"] == "released"
    log = last_log(db)
    assert (log["action"], log["details"]) == ("MANUAL_RELEASE", "Phone is dead")


# ---------- Next stop ----------

def test_next_stop_list(staff, db):
    page = staff.get("/next-stop").text
    assert "3 bags to unload here" in page
    assert "LS-003" in page and "LS-004" not in page

    check(staff, owner(db)["qr_token"])
    page = staff.get("/next-stop").text
    assert "2 bags to unload here" in page and "1 already released" in page


def test_next_stop_can_be_chosen(staff, db):
    koyambedu = db.execute("SELECT id FROM stops WHERE name = 'Koyambedu'").fetchone()[0]
    page = staff.get(f"/next-stop?stop={koyambedu}").text
    assert "1 bag to unload here" in page and "LS-005" in page


def test_unknown_tag(staff):
    assert "No bag with tag LS-099" in staff.get("/verify?tag=LS-099").text


def test_passenger_sees_released_status(staff, db):
    for tag_number in ["LS-001", "LS-002"]:
        check(staff, owner(db)["qr_token"], tag_number)
    page = staff.get(f"/p/{owner(db)['link_token']}").text
    assert "All your bags are collected" in page
    assert "Show this to collect" not in page
