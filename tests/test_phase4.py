"""Phase 4 tests: activity log, reset, printed tags and photo cleanup."""

from datetime import datetime, timedelta

import pytest

import cleanup
from app import app, nice_time


def test_nice_time():
    assert nice_time("2026-12-25 18:30:00") == "25 Dec, 6:30 PM"
    assert nice_time("2026-01-05 00:05:09") == "5 Jan, 12:05 AM"


@pytest.mark.parametrize("page", ["/more", "/log", "/print-tags"])
def test_pages_need_login(client, page):
    assert client.get(page).location == "/login"


# ---------- Activity log ----------

def test_log_shows_each_action_with_staff_name(staff):
    staff.post("/verify", data={"tag_number": "LS-001", "code": "x" * 32})
    staff.post("/bag/3/manual", data={
        "name_ok": "yes", "mobile_ok": "yes", "reason": "<b>Phone dead</b>"})
    page = staff.get("/log").text
    assert "Unknown QR" in page and "Murugan" in page
    assert "&lt;b&gt;Phone dead" in page        # typed text can never become HTML
    assert page.index("Phone dead") < page.index("Unknown QR")   # newest first


def test_log_filter(staff):
    staff.post("/verify", data={"tag_number": "LS-001", "code": "x" * 32})
    page = staff.get("/log?show=MISMATCH").text
    assert "LS-001" in page and "LS-005" not in page
    assert "Nothing here yet" in staff.get("/log?show=MANUAL_RELEASE").text


# ---------- Reset ----------

def test_reset_restores_demo(staff, db):
    old_link = db.execute("SELECT link_token FROM passengers").fetchone()[0]
    staff.post("/bag/1/manual", data={
        "name_ok": "yes", "mobile_ok": "yes", "reason": "Phone dead"})
    page = staff.post("/reset", follow_redirects=True).text   # still logged in
    assert "Demo reset" in page
    bags = db.execute("SELECT status FROM bags").fetchall()
    assert [bag["status"] for bag in bags] == ["loaded"] * 5
    assert db.execute("SELECT COUNT(*) FROM activity_log").fetchone()[0] == 5
    assert staff.get(f"/p/{old_link}").status_code == 404
    assert staff.get("/result").status_code == 302


def test_reset_needs_login_and_post(client, staff, db):
    assert staff.get("/reset").status_code == 405
    staff.post("/logout")
    before = db.execute("SELECT link_token FROM passengers").fetchone()[0]
    client.post("/reset")
    assert db.execute("SELECT link_token FROM passengers").fetchone()[0] == before


# ---------- Printed tags ----------

def test_twenty_tags(staff):
    page = staff.get("/print-tags").text
    assert page.count("data:image/png;base64,") == 20
    assert "LS-001" in page and "LS-020" in page and "LS-021" not in page


# ---------- Photo cleanup ----------

def test_cleanup_deletes_only_old_photos(staff, db):
    def set_age(bag_id, days):
        old_time = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        db.execute("UPDATE bags SET tagged_at = ? WHERE id = ?", (old_time, bag_id))

    set_age(1, 11)
    set_age(2, 9)
    db.commit()
    photos = {bag["id"]: app.config["UPLOAD_FOLDER"] / bag["photo"]
              for bag in db.execute("SELECT id, photo FROM bags")}

    folders = (app.config["DATABASE"], app.config["UPLOAD_FOLDER"])
    assert cleanup.delete_old_photos(*folders) == 1
    assert not photos[1].exists() and photos[2].exists()
    assert db.execute("SELECT COUNT(*) FROM bags").fetchone()[0] == 5   # records stay
    assert cleanup.delete_old_photos(*folders) == 0

    # Pages still open without the photo
    link = db.execute("SELECT link_token FROM passengers WHERE id = 1").fetchone()[0]
    for page in ["/bag/1", "/next-stop", "/verify?tag=LS-001", f"/p/{link}"]:
        assert staff.get(page).status_code == 200
    assert staff.get("/bag/1/photo").status_code == 404
