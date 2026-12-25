"""Extra detailed checks: attacks, many phones at once, photos and small details."""

import io
import re
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

import database
from app import app, load_secret_key, make_qr_image


def owner(db, pnr="KT4821"):
    return db.execute("SELECT * FROM passengers WHERE pnr = ?", (pnr,)).fetchone()


def bag(db, tag_number="LS-001"):
    return db.execute("SELECT * FROM bags WHERE tag_number = ?", (tag_number,)).fetchone()


def count(db, action):
    return db.execute("SELECT COUNT(*) FROM activity_log WHERE action = ?", (action,)).fetchone()[0]


def login(staff_number=1):
    """A new phone, logged in as staff member 1 or 2."""
    phone = app.test_client()
    phone.post("/login", data={"staff_id": staff_number,
                               "pin": database.DEMO_STAFF[staff_number - 1][1]})
    return phone


def picture(file_format="JPEG", size=(80, 60), **save_options):
    memory_file = io.BytesIO()
    Image.new("RGB", size, "blue").save(memory_file, format=file_format, **save_options)
    memory_file.seek(0)
    return memory_file


def tag(client, tag_number="LS-006", photo=None):
    return client.post("/tag", data={"passenger_id": 5, "tag_number": tag_number,
                                     "photo": (photo or picture(), "bag.jpg")})


def at_the_same_time(action, times):
    """Do the same thing from many phones at once."""
    phones = [login() for _ in range(times)]
    with ThreadPoolExecutor(times) as pool:
        return list(pool.map(action, phones))


# ---------- Who can open what ----------

PUBLIC_PAGES = {"static", "login", "service_worker", "passenger_page",
                "passenger_photo", "demo_phone"}


def test_every_other_page_needs_login(client):
    """Goes through all pages by itself, so a new page can't be forgotten."""
    checked = 0
    for rule in app.url_map.iter_rules():
        if rule.endpoint in PUBLIC_PAGES or rule.endpoint == "logout":
            continue
        address = re.sub("<int:[a-z_]+>", "1", rule.rule)
        for method in rule.methods & {"GET", "POST"}:
            response = client.open(address, method=method)
            assert response.location == "/login", f"{method} {address}"
            checked += 1
    assert checked >= 15


def test_changed_login_cookie_is_refused(staff):
    cookie = staff.get_cookie("session")
    assert cookie.http_only and cookie.same_site == "Lax"
    staff.set_cookie("session", cookie.value[:-4] + "AAAA")
    assert staff.get("/").location == "/login"


def test_login_page_does_not_show_pins(client):
    page = client.get("/login").text
    for name, pin in database.DEMO_STAFF:
        assert name in page and pin not in page


def test_logout_needs_a_button_press(staff):
    assert staff.get("/logout").status_code == 405   # a plain link can't do it
    assert staff.get("/").status_code == 200


# ---------- Attacks ----------

SQL_ATTACK = "' OR 1=1 --"


def test_sql_attacks_do_nothing(client, db):
    client.post("/login", data={"staff_id": SQL_ATTACK, "pin": SQL_ATTACK})
    assert client.get("/").location == "/login"
    assert client.get(f"/p/{SQL_ATTACK}").status_code == 404
    phone = login()
    phone.post("/verify", data={"tag_number": SQL_ATTACK, "code": SQL_ATTACK * 3})
    phone.post("/verify", data={"tag_number": "LS-001", "code": SQL_ATTACK * 3})
    assert bag(db)["status"] == "loaded"
    assert db.execute("SELECT COUNT(*) FROM bags").fetchone()[0] == 5


def test_typed_html_is_shown_as_plain_text(staff):
    attack = "<script>alert(1)</script>"
    for page in [staff.get("/verify", query_string={"tag": attack}).text,
                 tag(staff, attack).text]:
        assert "<script>alert" not in page.lower()


def test_project_files_cannot_be_downloaded(client):
    for path in ["/static/../app.py", "/static/..%2f..%2fluggage.db", "/luggage.db",
                 "/secret_key.txt", "/uploads/", "/static/%2e%2e/secret_key.txt"]:
        assert client.get(path).status_code == 404, path


@pytest.mark.parametrize("address", ["/bag/{}", "/bag/{}/photo", "/bag/{}/manual",
                                     "/demo-phone/{}", "/p/x/photo/{}", "/next-stop?stop={}"])
def test_huge_numbers_do_not_crash(staff, address):
    assert staff.get(address.format("9" * 30)).status_code in (200, 404)


def test_privacy_headers_on_every_page(staff, db):
    for address in ["/", "/log", "/bag/1/photo", "/demo-phone/1", f"/p/{owner(db)['link_token']}"]:
        headers = staff.get(address).headers
        assert headers["Cache-Control"] == "no-store"
        assert headers["Referrer-Policy"] == "same-origin"


# ---------- Codes ----------

def test_codes_are_random_and_different(db):
    people = db.execute("SELECT * FROM passengers").fetchall()
    codes = [person[kind] for person in people for kind in ("link_token", "qr_token")]
    assert len(set(codes)) == 16                      # no code is used twice
    assert all(len(code) == 32 for code in codes)
    assert all(re.fullmatch("[0-9]{6}", person["otp"]) for person in people)


def test_qr_holds_only_the_random_code(client, db):
    person = owner(db)
    page = client.get(f"/p/{person['link_token']}").text
    assert make_qr_image(person["qr_token"]) in page   # exactly this, nothing added


def test_otp_can_be_typed_with_a_space(staff, db):
    otp = owner(db)["otp"]
    staff.post("/verify", data={"tag_number": "LS-001", "code": f"{otp[:3]} {otp[3:]}"})
    assert bag(db)["status"] == "released"


def test_link_is_https_through_the_tunnel(client):
    page = client.get("/demo-phone/1", headers={"X-Forwarded-Proto": "https",
                                                "Host": "demo.example"}).text
    assert "https://demo.example/p/" in page


# ---------- Many phones at the same moment ----------

def test_two_phones_cannot_release_one_bag_twice(client, db):
    code = owner(db)["qr_token"]
    pages = at_the_same_time(lambda phone: phone.post(
        "/verify", data={"tag_number": "LS-001", "code": code}, follow_redirects=True).text, 8)
    assert sum("Correct bag" in page for page in pages) == 1
    assert sum("Already released" in page for page in pages) == 7
    assert count(db, "RELEASE") == 1


def test_many_phones_do_not_get_extra_otp_tries(client, db):
    wrong = "111111" if owner(db)["otp"] != "111111" else "222222"
    at_the_same_time(lambda phone: phone.post(
        "/verify", data={"tag_number": "LS-001", "code": wrong}), 12)
    assert bag(db)["wrong_attempts"] == 5 and count(db, "MISMATCH") == 5


def test_two_phones_cannot_use_one_tag(client, db):
    answers = at_the_same_time(lambda phone: tag(phone).status_code, 6)
    assert sorted(answers) == [302] + [400] * 5
    assert len(list(app.config["UPLOAD_FOLDER"].iterdir())) == 6   # 5 demo + 1 new


def test_same_scan_synced_twice_at_once_counts_once(client, db):
    data = {"sync_key": db.execute("SELECT sync_key FROM trips").fetchone()[0], "staff_id": 1,
            "scans": [{"id": "one", "tag": "LS-001", "kind": "qr", "handed_over": True,
                       "code": owner(db)["qr_token"], "time_ms": 0}]}
    answers = at_the_same_time(lambda phone: phone.post("/offline/sync", json=data).json, 6)
    assert all(answer["results"][0]["ok"] for answer in answers)
    assert count(db, "RELEASE") == 1 and count(db, "MISMATCH") == 0


# ---------- Photos ----------

@pytest.mark.parametrize("file_format, accepted", [
    ("JPEG", True), ("PNG", True), ("WEBP", True), ("GIF", False), ("BMP", False)])
def test_photo_types(staff, file_format, accepted):
    assert (tag(staff, photo=picture(file_format)).status_code == 302) is accepted


def test_big_photo_is_made_smaller(staff, db):
    tag(staff, photo=picture(size=(4000, 3000)))
    with Image.open(app.config["UPLOAD_FOLDER"] / bag(db, "LS-006")["photo"]) as saved:
        assert saved.size == (1200, 900)


def test_sideways_photo_is_turned_upright(staff, db):
    sideways = Image.Exif()
    sideways[0x0112] = 6          # the phone's note that says "turn me"
    tag(staff, photo=picture(size=(80, 60), exif=sideways))
    with Image.open(app.config["UPLOAD_FOLDER"] / bag(db, "LS-006")["photo"]) as saved:
        assert saved.size == (60, 80)


# ---------- A whole trip ----------

def test_whole_trip_from_first_to_last_bag(staff, db):
    selvi = login(2)
    rows = db.execute("""SELECT tag_number, qr_token, stops.name AS stop FROM bags
                         JOIN passengers ON passengers.id = passenger_id
                         JOIN stops ON stops.id = stop_id
                         ORDER BY stop_order, tag_number""").fetchall()
    for row in rows:
        # Without choosing, the page opens the next stop that still has bags
        page = selvi.get("/next-stop").text
        assert row["tag_number"] in page
        assert re.search(r'aria-current=true>' + row["stop"], page)
        selvi.post("/verify", data={"tag_number": row["tag_number"], "code": row["qr_token"]})
    trip = selvi.get("/").text
    assert "5 of 5 bags handed over" in trip and "All bags on this trip are released" in trip
    assert selvi.get("/log?show=RELEASE").text.count("Selvi") >= 5   # her name, not Murugan's
    assert "All your bags are collected" in staff.get(f"/p/{owner(db)['link_token']}").text


def test_released_bag_cannot_be_released_by_hand(staff, db):
    staff.post("/verify", data={"tag_number": "LS-001", "code": owner(db)["qr_token"]})
    page = staff.post("/bag/1/manual", follow_redirects=True, data={
        "name_ok": "yes", "mobile_ok": "yes", "reason": "Phone dead"}).text
    assert "Already released" in page and count(db, "MANUAL_RELEASE") == 0


def test_very_long_reason_is_cut(staff, db):
    staff.post("/bag/1/manual", data={"name_ok": "yes", "mobile_ok": "yes", "reason": "a" * 5000})
    saved = db.execute("SELECT details FROM activity_log ORDER BY id DESC").fetchone()[0]
    assert saved == "a" * 200


def test_secret_key_is_never_read_half_written(tmp_path, monkeypatch):
    """Two copies of the app can start at the same moment on a web host.
    The second must wait for the key, or nobody can log in on that copy."""
    monkeypatch.setattr(database, "BASE_FOLDER", tmp_path)
    key_file = tmp_path / "secret_key.txt"
    key_file.write_text("")                      # the first copy just made the file
    threading.Timer(0.3, key_file.write_text, ["a" * 64]).start()   # ...and fills it
    assert load_secret_key() == "a" * 64

    key_file.unlink()
    new_key = load_secret_key()       # a normal first start
    assert len(new_key) == 64
    assert load_secret_key() == new_key


def test_staff_pins_are_made_on_first_start(tmp_path, monkeypatch):
    """The PINs are not in the code. They are made once and then kept."""
    monkeypatch.setattr(database, "BASE_FOLDER", tmp_path)
    staff = database.load_demo_staff()
    assert [name for name, pin in staff] == database.DEMO_STAFF_NAMES
    assert all(re.fullmatch(r"[0-9]{4}", pin) for name, pin in staff)
    assert database.load_demo_staff() == staff

    # The second copy of the app waits if the file is only half written
    pin_file = tmp_path / "demo_pins.txt"
    finished = pin_file.read_text()
    pin_file.write_text(finished[:-2])
    threading.Timer(0.3, pin_file.write_text, [finished]).start()
    assert database.load_demo_staff() == staff
