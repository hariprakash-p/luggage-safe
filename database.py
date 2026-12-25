"""
database.py - creates the tables and fills them with demo data.

Run this file on its own to wipe everything and start fresh:
    python database.py
"""

import secrets
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw
from werkzeug.security import generate_password_hash

# Folder that this file is in. All other paths start from here.
BASE_FOLDER = Path(__file__).parent
DATABASE_FILE = BASE_FOLDER / "luggage.db"
UPLOAD_FOLDER = BASE_FOLDER / "uploads"


# ---------------------------------------------------------------
# 1. TABLES
# ---------------------------------------------------------------

TABLES = """
CREATE TABLE IF NOT EXISTS staff (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL,
    pin_hash  TEXT NOT NULL              -- scrambled PIN, never the real one
);

CREATE TABLE IF NOT EXISTS trips (
    id          INTEGER PRIMARY KEY,
    operator    TEXT NOT NULL,
    route       TEXT NOT NULL,
    bus_number  TEXT NOT NULL,
    trip_date   TEXT NOT NULL,
    sync_key    TEXT NOT NULL            -- random; changes when the demo is reset
);

CREATE TABLE IF NOT EXISTS stops (
    id          INTEGER PRIMARY KEY,
    trip_id     INTEGER NOT NULL REFERENCES trips(id),
    name        TEXT NOT NULL,
    stop_order  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS passengers (
    id          INTEGER PRIMARY KEY,
    trip_id     INTEGER NOT NULL REFERENCES trips(id),
    stop_id     INTEGER NOT NULL REFERENCES stops(id),   -- drop point
    name        TEXT NOT NULL,
    pnr         TEXT NOT NULL UNIQUE,
    mobile      TEXT NOT NULL,           -- 10 digits, given when booking
    seat        TEXT NOT NULL,
    link_token  TEXT NOT NULL UNIQUE,    -- opens the private page
    qr_token    TEXT NOT NULL UNIQUE,    -- the only thing inside the QR
    otp         TEXT NOT NULL,           -- 6 digits
    UNIQUE (trip_id, seat)
);

CREATE TABLE IF NOT EXISTS bags (
    id              INTEGER PRIMARY KEY,
    trip_id         INTEGER NOT NULL REFERENCES trips(id),
    passenger_id    INTEGER NOT NULL REFERENCES passengers(id),
    tag_number      TEXT NOT NULL,
    photo           TEXT,                -- file name; empty after cleanup
    status          TEXT NOT NULL DEFAULT 'loaded'
                    CHECK (status IN ('loaded', 'released')),
    wrong_attempts  INTEGER NOT NULL DEFAULT 0,
    tagged_at       TEXT NOT NULL,
    released_at     TEXT,
    UNIQUE (trip_id, tag_number)         -- blocks duplicate tags on a trip
);

CREATE TABLE IF NOT EXISTS activity_log (
    id          INTEGER PRIMARY KEY,
    trip_id     INTEGER NOT NULL REFERENCES trips(id),
    bag_id      INTEGER REFERENCES bags(id),
    staff_id    INTEGER NOT NULL REFERENCES staff(id),
    action      TEXT NOT NULL,           -- TAG, RELEASE, MISMATCH, MANUAL_RELEASE
    details     TEXT,
    created_at  TEXT NOT NULL
);

-- Offline scans the server has already handled. If a phone sends the same
-- scan twice, we find it here and do not count it again.
CREATE TABLE IF NOT EXISTS offline_scans (
    scan_id   TEXT PRIMARY KEY,          -- random id made by the phone
    ok        INTEGER NOT NULL,          -- 1 = fine, 0 = needs attention
    message   TEXT NOT NULL
);
"""

# Listed so that a table is always emptied before the table it points to.
TABLE_NAMES = ["offline_scans", "activity_log", "bags", "passengers", "stops", "trips", "staff"]


# ---------------------------------------------------------------
# 2. DEMO DATA (every name and number here is made up)
# ---------------------------------------------------------------

DEMO_STAFF_NAMES = ["Murugan", "Selvi"]


def load_demo_staff():
    """Return the staff as (name, PIN). The PINs are not in the code, because
    anyone can read the code on GitHub. The first start makes random PINs and
    keeps them in demo_pins.txt, which is never uploaded."""
    pin_file = BASE_FOLDER / "demo_pins.txt"
    new_pins = [f"{name} {secrets.randbelow(10000):04}" for name in DEMO_STAFF_NAMES]
    try:
        # "x" means: create the file, but only if it is not there yet
        with pin_file.open("x") as file:
            file.write("\n".join(new_pins))
    except FileExistsError:
        pass

    # Another copy of the app may still be writing the file, so wait for it
    for _ in range(100):
        staff = [tuple(line.split()) for line in pin_file.read_text().splitlines()]
        if [len(" ".join(person)) for person in staff] == [len(line) for line in new_pins]:
            return staff
        time.sleep(0.05)
    raise RuntimeError("demo_pins.txt is not complete. Delete it and luggage.db, "
                       "then start again.")


DEMO_STAFF = load_demo_staff()

DEMO_STOPS = ["Sriperumbudur", "Poonamallee", "Koyambedu"]

# (name, PNR, seat, drop stop, booking mobile)
# Real Indian mobile numbers never start with 5, so these belong to nobody.
DEMO_PASSENGERS = [
    ("Arun Kumar", "KT4821", "1A", "Sriperumbudur", "5550010001"),
    ("Divya Raman", "KT4822", "1B", "Sriperumbudur", "5550010002"),
    ("Farhan Ali", "KT4823", "2A", "Poonamallee", "5550010003"),
    ("Grace Mary", "KT4824", "2B", "Koyambedu", "5550010004"),
    ("Karthik Raja", "KT4825", "3A", "Koyambedu", "5550010005"),
    ("Lakshmi Devi", "KT4826", "3B", "Poonamallee", "5550010006"),
    ("Naveen Babu", "KT4827", "4A", "Koyambedu", "5550010007"),
    ("Priya Shankar", "KT4828", "4B", "Sriperumbudur", "5550010008"),
]

# (tag number, PNR of the owner, bag colour for the placeholder image)
# Arun has two bags, to show that one passenger can have several.
DEMO_BAGS = [
    ("LS-001", "KT4821", "#3566b8"),
    ("LS-002", "KT4821", "#4b5563"),
    ("LS-003", "KT4822", "#a855a5"),
    ("LS-004", "KT4823", "#c77d2e"),
    ("LS-005", "KT4824", "#2f8f83"),
]


# ---------------------------------------------------------------
# 3. SMALL HELPERS
# ---------------------------------------------------------------

def connect(database_file=DATABASE_FILE):
    """Open the database. Rows can be read by name, e.g. row["seat"]."""
    connection = sqlite3.connect(database_file)
    connection.row_factory = sqlite3.Row
    # SQLite only checks REFERENCES rules if we switch this on.
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def time_now():
    """Current time as text, e.g. 2026-12-25 18:30:00."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def make_otp():
    """Six random digits. Kept as text so that 004512 keeps its zeros."""
    return "".join(secrets.choice("0123456789") for _ in range(6))


def draw_placeholder_bag(colour, upload_folder):
    """Draw a simple suitcase, save it, and return its random file name."""
    picture = Image.new("RGB", (600, 600), "#eef2f8")
    pen = ImageDraw.Draw(picture)

    # Handle, wheels, body, then two darker stripes on the body
    pen.rounded_rectangle((230, 90, 370, 220), radius=24, outline="#374151", width=16)
    pen.ellipse((180, 490, 230, 540), fill="#374151")
    pen.ellipse((370, 490, 420, 540), fill="#374151")
    pen.rounded_rectangle((140, 170, 460, 510), radius=40, fill=colour)
    pen.line((230, 200, 230, 480), fill="#26324a", width=8)
    pen.line((370, 200, 370, 480), fill="#26324a", width=8)

    file_name = secrets.token_hex(16) + ".jpg"
    picture.save(Path(upload_folder) / file_name, quality=85)
    return file_name


# ---------------------------------------------------------------
# 4. CREATE AND RESET
# ---------------------------------------------------------------

def add_demo_data(connection, upload_folder):
    """Fill empty tables with one trip, 8 passengers and 5 bags."""
    now = time_now()

    for name, pin in DEMO_STAFF:
        connection.execute(
            "INSERT INTO staff (name, pin_hash) VALUES (?, ?)",
            (name, generate_password_hash(pin)),
        )

    # lastrowid gives us the id SQLite chose for the new row
    trip_id = connection.execute(
        "INSERT INTO trips (operator, route, bus_number, trip_date, sync_key) VALUES (?, ?, ?, ?, ?)",
        ("Kaveri Night Travels", "Vellore to Chennai", "TN 00 LS 2026", now[:10], secrets.token_hex(16)),
    ).lastrowid

    # Dictionaries let us look up an id later by stop name or PNR
    stop_ids = {}
    for order, stop_name in enumerate(DEMO_STOPS, start=1):
        stop_ids[stop_name] = connection.execute(
            "INSERT INTO stops (trip_id, name, stop_order) VALUES (?, ?, ?)",
            (trip_id, stop_name, order),
        ).lastrowid

    passenger_ids = {}
    for name, pnr, seat, stop_name, mobile in DEMO_PASSENGERS:
        passenger_ids[pnr] = connection.execute(
            """INSERT INTO passengers
               (trip_id, stop_id, name, pnr, mobile, seat, link_token, qr_token, otp)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (trip_id, stop_ids[stop_name], name, pnr, mobile, seat,
             secrets.token_urlsafe(24), secrets.token_urlsafe(24), make_otp()),
        ).lastrowid

    staff_id = connection.execute("SELECT id FROM staff ORDER BY id").fetchone()["id"]
    for tag_number, pnr, colour in DEMO_BAGS:
        photo = draw_placeholder_bag(colour, upload_folder)
        bag_id = connection.execute(
            """INSERT INTO bags (trip_id, passenger_id, tag_number, photo, tagged_at)
               VALUES (?, ?, ?, ?, ?)""",
            (trip_id, passenger_ids[pnr], tag_number, photo, now),
        ).lastrowid
        connection.execute(
            """INSERT INTO activity_log
               (trip_id, bag_id, staff_id, action, details, created_at)
               VALUES (?, ?, ?, 'TAG', 'Demo bag', ?)""",
            (trip_id, bag_id, staff_id, now),
        )


def reset_database(database_file=DATABASE_FILE, upload_folder=UPLOAD_FOLDER):
    """Delete all data and bag photos, then add the demo data again."""
    upload_folder = Path(upload_folder)
    upload_folder.mkdir(exist_ok=True)
    old_photos = list(upload_folder.glob("*.jpg"))

    connection = connect(database_file)
    connection.executescript(TABLES)   # does nothing if the tables exist
    for table in TABLE_NAMES:
        connection.execute(f"DELETE FROM {table}")
    add_demo_data(connection, upload_folder)
    # Nothing is saved until we commit. Until then other phones still see
    # the old data, so nobody ever sees a half-empty trip.
    connection.commit()
    connection.close()

    for photo in old_photos:
        photo.unlink(missing_ok=True)


if __name__ == "__main__":
    reset_database()
    print("Database is ready with fresh demo data.")
