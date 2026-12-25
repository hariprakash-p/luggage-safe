"""Phase 2 tests: tagging, photos and the passenger page."""

import io

import pytest
from PIL import Image

from app import app


def make_photo(**save_options):
    """A small real JPEG, held in memory."""
    memory_file = io.BytesIO()
    Image.new("RGB", (80, 60), "blue").save(memory_file, format="JPEG", **save_options)
    memory_file.seek(0)
    return memory_file


def tag(client, tag_number="LS-006", passenger_id=5, photo=None, file_name="bag.jpg"):
    return client.post("/tag", data={
        "passenger_id": passenger_id,
        "tag_number": tag_number,
        "photo": (photo or make_photo(), file_name),
    })


def photo_count():
    return len(list(app.config["UPLOAD_FOLDER"].iterdir()))


def test_tagging_needs_login(client, db):
    assert tag(client).location == "/login"
    assert db.execute("SELECT COUNT(*) FROM bags").fetchone()[0] == 5


def test_tag_a_bag(staff, db):
    response = tag(staff, tag_number=" ls-006 ")   # small letters and spaces are fine
    assert response.status_code == 302
    bag = db.execute("SELECT * FROM bags WHERE tag_number = 'LS-006'").fetchone()
    assert (bag["passenger_id"], bag["status"]) == (5, "loaded")
    assert (app.config["UPLOAD_FOLDER"] / bag["photo"]).exists()
    log = db.execute("SELECT * FROM activity_log ORDER BY id DESC").fetchone()
    assert (log["action"], log["bag_id"], log["staff_id"]) == ("TAG", bag["id"], 1)


def test_one_passenger_can_have_several_bags(staff, db):
    tag(staff, "LS-006")
    tag(staff, "LS-007")
    query = "SELECT COUNT(*) FROM bags WHERE passenger_id = 5"
    assert db.execute(query).fetchone()[0] == 2


def test_duplicate_tag_is_refused(staff, db):
    response = tag(staff, "LS-001")
    assert response.status_code == 400
    assert "already used" in response.text
    assert db.execute("SELECT COUNT(*) FROM bags").fetchone()[0] == 5
    assert photo_count() == 5   # the refused photo was not left behind


def test_bad_forms_are_refused(staff, db):
    assert "should look like" in tag(staff, "HELLO").text
    assert "choose a passenger" in tag(staff, passenger_id=999).text
    no_photo = staff.post("/tag", data={"passenger_id": 5, "tag_number": "LS-006"})
    assert "take a photo" in no_photo.text
    assert db.execute("SELECT COUNT(*) FROM bags").fetchone()[0] == 5


def test_fake_and_broken_images_are_refused(staff):
    fake = io.BytesIO(b"<script>alert(1)</script>")
    cut_in_half = io.BytesIO(make_photo().read()[:400])
    assert "not a photo" in tag(staff, photo=fake).text
    assert "not a photo" in tag(staff, photo=cut_in_half).text
    assert photo_count() == 5


def test_too_big_upload_is_refused(staff):
    huge = io.BytesIO(b"0" * (app.config["MAX_CONTENT_LENGTH"] + 1))
    assert tag(staff, photo=huge).status_code == 413


def test_photo_is_renamed_and_hidden_details_removed(staff, db):
    details = Image.Exif()
    details[0x010F] = "SecretPhoneBrand"
    tag(staff, photo=make_photo(exif=details), file_name="../../my name.jpg")
    name = db.execute("SELECT photo FROM bags WHERE tag_number = 'LS-006'").fetchone()[0]
    assert len(name) == 36 and name.endswith(".jpg")
    with Image.open(app.config["UPLOAD_FOLDER"] / name) as saved:
        assert len(saved.getexif()) == 0


STAFF_PAGES = ["/", "/tag", "/bag/1", "/bag/1/manual", "/next-stop", "/verify",
               "/verify?tag=LS-001", "/log", "/more", "/offline", "/offline/data"]


@pytest.mark.parametrize("address", STAFF_PAGES)
def test_staff_never_see_passenger_codes(staff, db, address):
    page = staff.get(address).text
    for person in db.execute("SELECT * FROM passengers"):
        assert person["link_token"] not in page
        assert person["qr_token"] not in page
        assert person["otp"] not in page
        assert f"{person['otp'][:3]} {person['otp'][3:]}" not in page


def test_staff_see_that_sms_was_sent(staff):
    page = staff.get("/bag/1").text
    assert "SMS sent to Arun Kumar" in page and "ending 0001" in page
    assert "5550010001" not in page


def test_demo_phone_shows_sms_after_tagging(staff, db):
    link = db.execute("SELECT link_token FROM passengers WHERE id = 5").fetchone()[0]
    assert "No messages yet" in staff.get("/demo-phone/5").text
    tag(staff, "LS-006")
    page = staff.get("/demo-phone/5").text
    assert "LS-006" in page and f"/p/{link}" in page
    assert "Karthik Raja" in staff.get("/demo-phone").text
    assert staff.get("/demo-phone/999").status_code == 404


def test_passenger_page_has_a_way_back(client, db):
    link = db.execute("SELECT link_token FROM passengers WHERE id = 1").fetchone()[0]
    assert 'class="back" href="/demo-phone/1"' in client.get(f"/p/{link}").text


def test_demo_phone_can_be_switched_off(client, db, monkeypatch):
    link = db.execute("SELECT link_token FROM passengers").fetchone()[0]
    monkeypatch.setattr("app.DEMO_MODE", False)
    assert client.get("/demo-phone").status_code == 404
    assert client.get("/demo-phone/1").status_code == 404
    assert "demo-phone" not in client.get("/login").text
    assert "demo-phone" not in client.get(f"/p/{link}").text


def test_passenger_page_shows_only_their_things(client, db):
    arun = db.execute("SELECT * FROM passengers WHERE pnr = 'KT4821'").fetchone()
    response = client.get(f"/p/{arun['link_token']}")   # no login needed
    page = response.text
    assert "LS-001" in page and "LS-002" in page and "LS-003" not in page
    assert "Sriperumbudur" in page
    assert f"{arun['otp'][:3]} {arun['otp'][3:]}" in page
    assert "data:image/png;base64," in page
    assert arun["qr_token"] not in page
    assert response.headers["Cache-Control"] == "no-store"


def test_wrong_link_is_not_found(client):
    assert client.get("/p/guess").status_code == 404


def test_photos_are_private(client, db):
    link = db.execute("SELECT link_token FROM passengers WHERE pnr = 'KT4821'").fetchone()[0]
    assert client.get("/bag/1/photo").status_code == 302          # staff only
    assert client.get(f"/p/{link}/photo/1").status_code == 200    # own bag
    assert client.get(f"/p/{link}/photo/3").status_code == 404    # someone else's bag
