"""
app.py - the web pages of Luggage Safe.

Start it with:
    python app.py
Then open http://127.0.0.1:5000
"""

import base64
import hashlib
import io
import re
import secrets
import time
import sqlite3
from datetime import datetime
from functools import wraps
from pathlib import Path

import qrcode
from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, send_from_directory, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash

import database
from photos import save_photo

MAX_PHOTO_MB = 12
TAG_PATTERN = r"LS-[0-9]{3}"   # LS- and three digits, e.g. LS-006
# True shows the "passenger's phone" page, which holds the private links.
# It is only for presenting. A real product must send a real SMS instead.
DEMO_MODE = True
MAX_OTP_ATTEMPTS = 5           # wrong OTPs allowed for each bag

app = Flask(__name__)
app.config["DATABASE"] = database.DATABASE_FILE
app.config["UPLOAD_FOLDER"] = database.UPLOAD_FOLDER
app.config["TEMPLATES_AUTO_RELOAD"] = True      # show template edits on refresh
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"   # other sites can't post as our staff
# Flask refuses bigger uploads. The extra 1 MB is for the other form fields.
app.config["MAX_CONTENT_LENGTH"] = (MAX_PHOTO_MB + 1) * 1024 * 1024

# When a phone opens the app through an https tunnel, this lets Flask know
# the page is https, so the link in the Demo SMS starts with https too.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1)


def load_secret_key():
    """Flask signs the login cookie with this key, so nobody can fake one.
    We make a random key once and keep it in a file, so that restarting
    the app does not log everyone out."""
    key_file = database.BASE_FOLDER / "secret_key.txt"
    try:
        # "x" means: create the file, but only if it is not there yet
        with key_file.open("x") as file:
            file.write(secrets.token_hex(32))
    except FileExistsError:
        pass

    # If two copies of the app start at the same moment, the other one may
    # still be writing the key. So wait until all 64 letters are there.
    for _ in range(100):
        key = key_file.read_text()
        if len(key) == 64:
            return key
        time.sleep(0.05)
    raise RuntimeError("secret_key.txt is not complete. Delete it and start again.")


app.secret_key = load_secret_key()


# ---------------------------------------------------------------
# DATABASE CONNECTION
# ---------------------------------------------------------------

def get_db():
    """Open the database once per page request. "g" is Flask's box for
    things that should last only until the current request ends."""
    if "db" not in g:
        g.db = database.connect(app.config["DATABASE"])
    return g.db


@app.teardown_appcontext
def close_db(error):
    """Flask calls this by itself when a request ends."""
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


# ---------------------------------------------------------------
# LOGIN
# ---------------------------------------------------------------

def login_required(page):
    """Write @login_required above a page to make it staff only."""
    @wraps(page)
    def checked_page(*args, **kwargs):
        # g.staff is available to the page and to its template
        g.staff = get_db().execute(
            "SELECT id, name FROM staff WHERE id = ?", (session.get("staff_id"),)
        ).fetchone()
        if g.staff is None:
            return redirect(url_for("login"))
        return page(*args, **kwargs)
    return checked_page


@app.route("/login", methods=["GET", "POST"])
def login():
    db = get_db()

    if request.method == "POST":
        staff = db.execute(
            "SELECT * FROM staff WHERE id = ?", (request.form.get("staff_id"),)
        ).fetchone()
        pin = request.form.get("pin", "")

        if staff and check_password_hash(staff["pin_hash"], pin):
            session.clear()
            session["staff_id"] = staff["id"]
            return redirect(url_for("trip"))
        flash("Wrong PIN. Please try again.")

    staff_list = db.execute("SELECT id, name FROM staff ORDER BY name").fetchall()
    return render_template("login.html", staff_list=staff_list, demo_mode=DEMO_MODE)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------
# TRIP SCREEN
# ---------------------------------------------------------------

@app.template_filter("nice_time")
def nice_time(saved_time):
    """Turn "2026-12-25 18:30:00" into "25 Dec, 6:30 PM".
    In a template: {{ bag.released_at|nice_time }}"""
    moment = datetime.strptime(saved_time, "%Y-%m-%d %H:%M:%S")
    clock = moment.strftime("%I:%M %p").lstrip("0")
    return f"{moment.day} {moment.strftime('%b')}, {clock}"


@app.template_filter("nice_date")
def nice_date(saved_date):
    """Turn "2026-12-25" into "25 Dec 2026"."""
    moment = datetime.strptime(saved_date, "%Y-%m-%d")
    return f"{moment.day} {moment.strftime('%b %Y')}"


def get_trip():
    """The demo has only one trip, so we take the newest one."""
    return get_db().execute("SELECT * FROM trips ORDER BY id DESC LIMIT 1").fetchone()


@app.route("/")
@login_required
def trip():
    db = get_db()
    trip_row = get_trip()

    # LEFT JOIN keeps stops that have no bags. COUNT then gives 0 for them.
    stops = db.execute(
        """SELECT stops.id, stops.name, COUNT(bags.id) AS bags_total,
                  COUNT(CASE WHEN bags.status = 'loaded' THEN 1 END) AS bags_left
           FROM stops
           LEFT JOIN passengers ON passengers.stop_id = stops.id
           LEFT JOIN bags ON bags.passenger_id = passengers.id
           WHERE stops.trip_id = ?
           GROUP BY stops.id
           ORDER BY stops.stop_order""",
        (trip_row["id"],),
    ).fetchall()

    passengers = db.execute(
        """SELECT passengers.id, passengers.name, passengers.pnr, passengers.seat,
                  stops.name AS stop_name
           FROM passengers
           JOIN stops ON stops.id = passengers.stop_id
           WHERE passengers.trip_id = ?
           ORDER BY passengers.seat""",
        (trip_row["id"],),
    ).fetchall()

    bags = db.execute(
        "SELECT * FROM bags WHERE trip_id = ? ORDER BY tag_number", (trip_row["id"],)
    ).fetchall()

    # Group the bags by owner: {passenger id: [bag, bag, ...]}
    bags_by_passenger = {}
    for bag in bags:
        bags_by_passenger.setdefault(bag["passenger_id"], []).append(bag)

    released_count = sum(1 for bag in bags if bag["status"] == "released")

    return render_template(
        "trip.html",
        trip=trip_row,
        stops=stops,
        passengers=passengers,
        bags_by_passenger=bags_by_passenger,
        total_count=len(bags),
        released_count=released_count,
    )


# ---------------------------------------------------------------
# TAG A BAG
# ---------------------------------------------------------------

def add_log(trip_id, bag_id, action, details=""):
    """Add one line to the activity log for the staff member logged in."""
    get_db().execute(
        """INSERT INTO activity_log
           (trip_id, bag_id, staff_id, action, details, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (trip_id, bag_id, g.staff["id"], action, details, database.time_now()),
    )


def save_bag(trip_id, passenger_id, tag_number, photo_file):
    """Check the form and save the bag.
    Returns (bag id, None) if it worked, or (None, error message)."""
    db = get_db()

    passenger = db.execute(
        "SELECT id FROM passengers WHERE id = ? AND trip_id = ?", (passenger_id, trip_id)
    ).fetchone()
    if passenger is None:
        return None, "Please choose a passenger."
    if not re.fullmatch(TAG_PATTERN, tag_number):
        return None, "The tag number should look like LS-006."
    if not photo_file:
        return None, "Please take a photo of the bag."

    photo_name = save_photo(photo_file, app.config["UPLOAD_FOLDER"])
    if photo_name is None:
        return None, "That file is not a photo. Please use a JPG, PNG or WEBP image."

    try:
        bag_id = db.execute(
            """INSERT INTO bags (trip_id, passenger_id, tag_number, photo, tagged_at)
               VALUES (?, ?, ?, ?, ?)""",
            (trip_id, passenger_id, tag_number, photo_name, database.time_now()),
        ).lastrowid
    except sqlite3.IntegrityError:
        # The UNIQUE rule in the bags table refused a tag that is already used.
        # The database checks this, so it holds even if two staff save together.
        (Path(app.config["UPLOAD_FOLDER"]) / photo_name).unlink()
        return None, f"Tag {tag_number} is already used on this trip. Use a new tag."

    add_log(trip_id, bag_id, "TAG")
    db.commit()
    return bag_id, None


@app.route("/tag", methods=["GET", "POST"])
@login_required
def tag_bag():
    trip_id = get_trip()["id"]
    chosen_passenger = request.args.get("passenger", "")
    tag_number = ""
    status_code = 200

    if request.method == "POST":
        chosen_passenger = request.form.get("passenger_id", "")
        tag_number = request.form.get("tag_number", "").strip().upper()
        bag_id, error = save_bag(
            trip_id, chosen_passenger, tag_number, request.files.get("photo")
        )
        if error is None:
            return redirect(url_for("bag_page", bag_id=bag_id, saved=1))
        flash(error)
        status_code = 400   # tells the browser that the form was not accepted

    passengers = get_db().execute(
        "SELECT id, name, pnr, seat FROM passengers WHERE trip_id = ? ORDER BY seat",
        (trip_id,),
    ).fetchall()
    page = render_template(
        "tag.html", passengers=passengers, chosen_passenger=chosen_passenger,
        tag_number=tag_number, max_photo_mb=MAX_PHOTO_MB,
    )
    return page, status_code


def get_bag(bag_id):
    """One bag with its owner, stop and bus. Shows "not found" if missing."""
    bag = get_db().execute(
        """SELECT bags.*, passengers.name, passengers.seat, passengers.mobile,
                  passengers.link_token, passengers.qr_token, passengers.otp,
                  stops.id AS stop_id, stops.name AS stop_name, trips.bus_number
           FROM bags
           JOIN passengers ON passengers.id = bags.passenger_id
           JOIN stops ON stops.id = passengers.stop_id
           JOIN trips ON trips.id = bags.trip_id
           WHERE bags.id = ?""",
        (bag_id,),
    ).fetchone()
    if bag is None:
        abort(404)
    return bag


@app.route("/bag/<int:bag_id>")
@login_required
def bag_page(bag_id):
    """One bag. Staff only see that an SMS was sent, never the link in it."""
    return render_template("bag.html", bag=get_bag(bag_id))


def send_photo(file_name):
    """Send a photo from the uploads folder, or "not found" if it is gone."""
    if file_name is None:
        abort(404)
    return send_from_directory(app.config["UPLOAD_FOLDER"], file_name)


@app.route("/bag/<int:bag_id>/photo")
@login_required
def staff_photo(bag_id):
    bag = get_db().execute("SELECT photo FROM bags WHERE id = ?", (bag_id,)).fetchone()
    if bag is None:
        abort(404)
    return send_photo(bag["photo"])


# ---------------------------------------------------------------
# NEXT STOP
# ---------------------------------------------------------------

@app.route("/next-stop")
@login_required
def next_stop():
    db = get_db()
    trip_id = get_trip()["id"]
    stops = db.execute(
        "SELECT id, name FROM stops WHERE trip_id = ? ORDER BY stop_order", (trip_id,)
    ).fetchall()
    bags = db.execute(
        """SELECT bags.*, passengers.name, passengers.seat, passengers.stop_id
           FROM bags JOIN passengers ON passengers.id = bags.passenger_id
           WHERE bags.trip_id = ?
           ORDER BY bags.tag_number""",
        (trip_id,),
    ).fetchall()

    # Which stop did the staff tap? type=int turns the text "2" into 2.
    wanted_id = request.args.get("stop", type=int)
    chosen = next((stop for stop in stops if stop["id"] == wanted_id), None)
    if chosen is None:
        # Nothing tapped yet: open the first stop that still has bags to unload
        busy_stops = {bag["stop_id"] for bag in bags if bag["status"] == "loaded"}
        chosen = next((stop for stop in stops if stop["id"] in busy_stops), stops[0])

    bags_here = [bag for bag in bags if bag["stop_id"] == chosen["id"]]
    bags_to_unload = [bag for bag in bags_here if bag["status"] == "loaded"]
    return render_template(
        "next_stop.html", stops=stops, chosen=chosen, bags=bags_to_unload,
        released_count=len(bags_here) - len(bags_to_unload),
    )


# ---------------------------------------------------------------
# VERIFY AND RELEASE
# ---------------------------------------------------------------

# kind of result: (colour of the screen, big title)
RESULT_SCREENS = {
    "released": ("match", "Correct bag"),
    "mismatch": ("mismatch", "Do not release"),
    "already_released": ("warning", "Already released"),
    "otp_locked": ("warning", "OTP locked"),
}


def same_code(typed, real):
    """Compare two codes in constant time, so that the time taken gives no
    hint about how much of the code was right."""
    return secrets.compare_digest(typed.encode(errors="replace"), real.encode())


def lock_database():
    """Make other staff phones wait until this check is finished. Without it,
    two phones could release one bag twice or get extra OTP tries."""
    get_db().execute("BEGIN IMMEDIATE")


def release(bag, action, details, released_at=None):
    """Mark the bag as released and write it in the log. The time is now,
    unless an offline phone released the bag earlier."""
    get_db().execute(
        "UPDATE bags SET status = 'released', released_at = ? WHERE id = ?",
        (released_at or database.time_now(), bag["id"]),
    )
    add_log(bag["trip_id"], bag["id"], action, details)
    return "released", "Hand over this bag."


def check_code(bag, code):
    """Compare the passenger's code with the bag's owner.
    Returns (result name, text for the screen)."""
    db = get_db()

    if bag["status"] == "released":
        return "already_released", f"This bag was released on {nice_time(bag['released_at'])}."

    # Six digits means an OTP. Anything else came from a QR code.
    if re.fullmatch(r"[0-9]{6}", code):
        if bag["wrong_attempts"] >= MAX_OTP_ATTEMPTS:
            return "otp_locked", "Too many wrong OTPs. Scan the QR or release manually."
        if same_code(code, bag["otp"]):
            return release(bag, "RELEASE", "OTP matched")

        attempts = bag["wrong_attempts"] + 1
        db.execute("UPDATE bags SET wrong_attempts = ? WHERE id = ?", (attempts, bag["id"]))
        add_log(bag["trip_id"], bag["id"], "MISMATCH",
                f"Wrong OTP, try {attempts} of {MAX_OTP_ATTEMPTS}")
        return "mismatch", (f"Wrong OTP for this bag. "
                            f"Tries left: {MAX_OTP_ATTEMPTS - attempts}.")

    if same_code(code, bag["qr_token"]):
        return release(bag, "RELEASE", "QR matched")

    # Wrong QR. If it belongs to someone else on this trip, tell the staff who.
    other = db.execute(
        "SELECT seat FROM passengers WHERE qr_token = ? AND trip_id = ?",
        (code, bag["trip_id"]),
    ).fetchone()
    if other:
        text = f"This QR belongs to seat {other['seat']}. It is not their bag."
        add_log(bag["trip_id"], bag["id"], "MISMATCH", f"QR of seat {other['seat']}")
    else:
        text = "This QR is not from this trip."
        add_log(bag["trip_id"], bag["id"], "MISMATCH", "Unknown QR")
    return "mismatch", text


def show_result(bag, outcome):
    """Remember the result, then move to the result page. Because of this
    move, refreshing the page can never send the same code twice."""
    name, text = outcome
    session["result"] = {"name": name, "text": text, "bag_id": bag["id"]}
    return redirect(url_for("result"))


@app.route("/verify", methods=["GET", "POST"])
@login_required
def verify():
    if request.method == "POST":
        lock_database()   # must come before we read the bag

    tag_number = request.values.get("tag_number") or request.values.get("tag", "")
    tag_number = tag_number.strip().upper()
    bag = None
    if tag_number:
        found = get_db().execute(
            "SELECT id FROM bags WHERE trip_id = ? AND tag_number = ?",
            (get_trip()["id"], tag_number),
        ).fetchone()
        if found:
            bag = get_bag(found["id"])
        else:
            flash(f"No bag with tag {tag_number} on this trip.")

    if bag and request.method == "POST":
        code = request.form.get("code", "").replace(" ", "")
        # Real QR tokens are 32 letters long. Short text is a typing slip, or
        # the bag tag scanned by mistake, so it does not cost an OTP try.
        if len(code) < 20 and not re.fullmatch(r"[0-9]{6}", code):
            flash("Please scan the passenger's QR, or type all 6 digits of the OTP.")
        else:
            outcome = check_code(bag, code)
            get_db().commit()
            return show_result(bag, outcome)
    elif bag and bag["status"] == "released":
        return show_result(bag, check_code(bag, ""))   # warn before asking for a code

    attempts_left = MAX_OTP_ATTEMPTS - bag["wrong_attempts"] if bag else 0
    return render_template("verify.html", bag=bag, tag_number=tag_number,
                           attempts_left=attempts_left, max_attempts=MAX_OTP_ATTEMPTS)


def tidy_mobile(number):
    """Keep only the digits, without the +91 or 0 that people add in front."""
    digits = re.sub(r"[^0-9]", "", number)
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return digits


@app.route("/bag/<int:bag_id>/manual", methods=["GET", "POST"])
@login_required
def manual_release(bag_id):
    """For a passenger who cannot show a code, e.g. the phone is dead."""
    if request.method == "POST":
        lock_database()
    bag = get_bag(bag_id)
    if bag["status"] == "released":
        return show_result(bag, check_code(bag, ""))

    if request.method == "POST":
        # Staff see the booked name and mobile number, compare them with what
        # the passenger shows and says, and tick each one that matches.
        name_ok = request.form.get("name_ok") == "yes"
        mobile_ok = request.form.get("mobile_ok") == "yes"
        reason = request.form.get("reason", "").strip()

        if request.form.get("refuse") == "yes":
            add_log(bag["trip_id"], bag["id"], "MISMATCH",
                    "Manual release refused: details did not match")
            get_db().commit()
            return show_result(bag, ("mismatch", "The passenger's details do not match the booking."))

        if not (name_ok and mobile_ok):
            flash("Tick both the name and the mobile number. The bag was not released.")
        elif not reason:
            flash("Please enter a reason. The bag was not released.")
        else:
            outcome = release(bag, "MANUAL_RELEASE", reason[:200])
            get_db().commit()
            return show_result(bag, outcome)

    return render_template("manual.html", bag=bag)


@app.route("/result")
@login_required
def result():
    saved = session.get("result")
    if saved is None:
        return redirect(url_for("verify"))
    kind, title = RESULT_SCREENS[saved["name"]]
    return render_template("result.html", kind=kind, title=title,
                           text=saved["text"], bag=get_bag(saved["bag_id"]))


# ---------------------------------------------------------------
# MORE: ACTIVITY LOG, PRINTED TAGS, RESET
# ---------------------------------------------------------------

# action saved in the database: words shown on the screen
ACTION_LABELS = {
    "TAG": "Tagged",
    "RELEASE": "Released",
    "MISMATCH": "Mismatch",
    "MANUAL_RELEASE": "Manual release",
}
PRINTED_TAG_COUNT = 20


@app.route("/more")
@login_required
def more():
    return render_template("more.html")


@app.route("/log")
@login_required
def activity_log():
    chosen = request.args.get("show")
    if chosen not in ACTION_LABELS:
        chosen = None   # show everything

    entries = get_db().execute(
        """SELECT activity_log.*, staff.name AS staff_name,
                  bags.tag_number, passengers.seat
           FROM activity_log
           JOIN staff ON staff.id = activity_log.staff_id
           JOIN bags ON bags.id = activity_log.bag_id
           JOIN passengers ON passengers.id = bags.passenger_id
           WHERE activity_log.trip_id = ?
           ORDER BY activity_log.id DESC""",
        (get_trip()["id"],),
    ).fetchall()
    if chosen:
        entries = [entry for entry in entries if entry["action"] == chosen]

    return render_template("log.html", entries=entries, labels=ACTION_LABELS, chosen=chosen)


@app.route("/print-tags")
@login_required
def print_tags():
    tags = []
    for number in range(1, PRINTED_TAG_COUNT + 1):
        tag_number = f"LS-{number:03d}"   # 7 becomes LS-007
        tags.append({"number": tag_number, "qr_image": make_qr_image(tag_number)})
    return render_template("print_tags.html", tags=tags)


@app.route("/reset", methods=["POST"])   # POST only, so a plain link can't reset
@login_required
def reset_demo():
    database.reset_database(app.config["DATABASE"], app.config["UPLOAD_FOLDER"])
    session.pop("result", None)   # that result was about a deleted bag
    flash("Demo reset. The 5 sample bags are back.", "good")
    return redirect(url_for("trip"))


# ---------------------------------------------------------------
# OFFLINE MODE
#
# 1. /offline/data gives the staff phone the trip, with a FINGERPRINT of each
#    passenger's QR. OTPs, QR tokens and mobile numbers are never sent.
# 2. The phone checks scans by itself and saves them (static/offline.js).
# 3. /offline/sync receives the saved scans and checks every one again.
# ---------------------------------------------------------------

def fingerprint(text):
    """SHA-256: easy to calculate, impossible to turn back into the text.
    Safe for our long random QR tokens. It would NOT be safe for an OTP,
    because all 1 million OTPs can be tried in seconds."""
    return hashlib.sha256(text.encode()).hexdigest()


@app.route("/offline")
@login_required
def offline():
    return render_template("offline.html")


@app.route("/sw.js")
def service_worker():
    # Served from the top folder, because a service worker can only look
    # after pages that are in its own folder or below it.
    return send_from_directory(app.static_folder, "sw.js")


@app.route("/offline/data")
@login_required
def offline_data():
    db = get_db()
    trip_row = get_trip()
    stops = db.execute(
        "SELECT id, name FROM stops WHERE trip_id = ? ORDER BY stop_order", (trip_row["id"],)
    ).fetchall()
    passengers = db.execute(
        "SELECT id, name, seat, stop_id, qr_token FROM passengers WHERE trip_id = ?",
        (trip_row["id"],),
    ).fetchall()
    bags = db.execute(
        "SELECT * FROM bags WHERE trip_id = ? ORDER BY tag_number", (trip_row["id"],)
    ).fetchall()

    # We list every field by hand, so that no secret can slip in by accident.
    return jsonify({
        "sync_key": trip_row["sync_key"],
        "staff_id": g.staff["id"],
        "staff_name": g.staff["name"],
        "route": trip_row["route"],
        "stops": [{"id": stop["id"], "name": stop["name"]} for stop in stops],
        "passengers": [{
            "id": person["id"],
            "name": person["name"],
            "seat": person["seat"],
            "stop_id": person["stop_id"],
            "fingerprint": fingerprint(person["qr_token"]),
        } for person in passengers],
        "bags": [{
            "tag": bag["tag_number"],
            "passenger_id": bag["passenger_id"],
            "photo_url": url_for("staff_photo", bag_id=bag["id"]) if bag["photo"] else None,
            "released": nice_time(bag["released_at"]) if bag["released_at"] else None,
        } for bag in bags],
    })


def scan_text(scan, key):
    """Read one text field of a scan. Never trust what a phone sends."""
    return str(scan.get(key, "")).encode(errors="replace").decode().strip()[:200]


def scan_time(scan):
    """The phone sends its time in milliseconds. A missing, broken or future
    time becomes "now"."""
    now = datetime.now()
    try:
        moment = min(datetime.fromtimestamp(scan["time_ms"] / 1000), now)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        moment = now
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def check_offline_scan(bag, scan):
    """Check one saved scan again on the server.
    Returns (is everything fine?, message for the staff)."""
    tag = bag["tag_number"]
    when = scan_time(scan)
    note = f"Offline, {nice_time(when)}: "

    def problem(text):
        add_log(bag["trip_id"], bag["id"], "MISMATCH", note + text)
        return False, f"{tag}: {text}"

    # The phone showed red and kept the bag. We only need to log it.
    if scan.get("handed_over") is not True:
        add_log(bag["trip_id"], bag["id"], "MISMATCH", note + "wrong QR, not released")
        return True, f"{tag}: mismatch logged"

    if bag["status"] == "released":
        return problem("handed over again, but it was already released on "
                       + nice_time(bag["released_at"]))

    if scan.get("kind") == "manual":
        reason = scan_text(scan, "reason")
        if not reason or scan.get("id_checked") is not True:
            return problem("handed over without a reason or ID check")
        if not same_code(tidy_mobile(scan_text(scan, "mobile")), bag["mobile"]):
            return problem(f"handed over, but the mobile number did not match. Reason: {reason}")
        release(bag, "MANUAL_RELEASE", note + reason, when)
        return True, f"{tag}: manual release confirmed"

    if not same_code(scan_text(scan, "code"), bag["qr_token"]):
        return problem("handed over, but the QR did not match")
    release(bag, "RELEASE", note + "QR matched", when)
    return True, f"{tag}: release confirmed"


@app.route("/offline/sync", methods=["POST"])
@login_required
def offline_sync():
    data = request.get_json(silent=True)
    scans = data.get("scans") if isinstance(data, dict) else None
    if not isinstance(scans, list) or not all(isinstance(scan, dict) for scan in scans):
        return jsonify({"error": "The saved scans could not be read."}), 400

    db = get_db()
    lock_database()
    trip_row = get_trip()
    if data.get("sync_key") != trip_row["sync_key"]:
        return jsonify({"error": "These scans are from an old trip. "
                                 "Clear this phone and download again."}), 409
    if data.get("staff_id") != g.staff["id"]:
        # The log must name the person who really handed over the bags
        return jsonify({"error": "Another staff member made these scans. "
                                 "They must log in to sync them."}), 409

    results = []
    for scan in scans:
        scan_id = scan_text(scan, "id")
        done = db.execute(
            "SELECT ok, message FROM offline_scans WHERE scan_id = ?", (scan_id,)
        ).fetchone()
        if done:
            ok, message = bool(done["ok"]), done["message"]   # sent twice: same answer
        else:
            tag = scan_text(scan, "tag")
            found = db.execute(
                "SELECT id FROM bags WHERE trip_id = ? AND tag_number = ?",
                (trip_row["id"], tag),
            ).fetchone()
            if found:
                ok, message = check_offline_scan(get_bag(found["id"]), scan)
            else:
                ok, message = False, f"{tag}: no such bag on this trip"
            db.execute("INSERT INTO offline_scans (scan_id, ok, message) VALUES (?, ?, ?)",
                       (scan_id, ok, message))
        results.append({"id": scan_id, "ok": ok, "message": message})

    db.commit()
    return jsonify({"results": results})


# ---------------------------------------------------------------
# PASSENGER PAGE (no login: the secret is the random token in the link)
# ---------------------------------------------------------------

def make_qr_image(text):
    """Draw a QR code and return it as text that fits in <img src="...">."""
    memory_file = io.BytesIO()
    qrcode.make(text).save(memory_file, format="PNG")
    return "data:image/png;base64," + base64.b64encode(memory_file.getvalue()).decode()


@app.route("/p/<link_token>")
def passenger_page(link_token):
    db = get_db()
    passenger = db.execute(
        """SELECT passengers.*, stops.name AS stop_name,
                  trips.route, trips.operator, trips.bus_number
           FROM passengers
           JOIN stops ON stops.id = passengers.stop_id
           JOIN trips ON trips.id = passengers.trip_id
           WHERE passengers.link_token = ?""",
        (link_token,),
    ).fetchone()
    if passenger is None:
        abort(404)

    bags = db.execute(
        "SELECT * FROM bags WHERE passenger_id = ? ORDER BY tag_number", (passenger["id"],)
    ).fetchall()
    bags_left = sum(1 for bag in bags if bag["status"] == "loaded")

    return render_template(
        "passenger.html", passenger=passenger, bags=bags, bags_left=bags_left,
        qr_image=make_qr_image(passenger["qr_token"]), demo_mode=DEMO_MODE,
    )


@app.route("/demo-phone")
@app.route("/demo-phone/<int:passenger_id>")
def demo_phone(passenger_id=None):
    """Stands in for the passenger's phone and shows the SMS they would get."""
    if not DEMO_MODE:
        abort(404)
    db = get_db()

    if passenger_id is None:
        passengers = db.execute(
            "SELECT id, name, seat FROM passengers WHERE trip_id = ? ORDER BY seat",
            (get_trip()["id"],),
        ).fetchall()
        return render_template("demo_phone.html", person=None, passengers=passengers)

    person = db.execute(
        """SELECT passengers.id, passengers.name, passengers.link_token,
                  stops.name AS stop_name, trips.bus_number
           FROM passengers
           JOIN stops ON stops.id = passengers.stop_id
           JOIN trips ON trips.id = passengers.trip_id
           WHERE passengers.id = ?""",
        (passenger_id,),
    ).fetchone()
    if person is None:
        abort(404)
    bags = db.execute(
        "SELECT tag_number, tagged_at FROM bags WHERE passenger_id = ? ORDER BY id DESC",
        (passenger_id,),
    ).fetchall()
    link = url_for("passenger_page", link_token=person["link_token"], _external=True)
    return render_template("demo_phone.html", person=person, bags=bags, link=link)


@app.route("/p/<link_token>/photo/<int:bag_id>")
def passenger_photo(link_token, bag_id):
    # The bag must belong to the owner of this link. Otherwise changing the
    # number in the address would show other people's bags.
    bag = get_db().execute(
        """SELECT bags.photo FROM bags
           JOIN passengers ON passengers.id = bags.passenger_id
           WHERE bags.id = ? AND passengers.link_token = ?""",
        (bag_id, link_token),
    ).fetchone()
    if bag is None:
        abort(404)
    return send_photo(bag["photo"])


# ---------------------------------------------------------------
# PRIVACY AND ERROR PAGES
# ---------------------------------------------------------------

@app.after_request
def add_privacy_headers(response):
    # Never tell other websites the address of a private page
    response.headers["Referrer-Policy"] = "same-origin"
    # Don't leave private pages and photos in the browser's saved files
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(404)
@app.errorhandler(OverflowError)   # a number in the address too big for SQLite
def page_not_found(error):
    return render_template("error.html", title="Page not found",
                           text="Please check the link and try again."), 404


@app.errorhandler(413)
def photo_too_big(error):
    return render_template("error.html", title="Photo is too big",
                           text=f"Please use a photo smaller than {MAX_PHOTO_MB} MB."), 413


if __name__ == "__main__":
    # First run: create the database with demo data.
    if not database.DATABASE_FILE.exists():
        database.reset_database()
    # Debug mode stays off: it is unsafe once the app is opened to a phone.
    app.run(host="127.0.0.1", port=5000)
