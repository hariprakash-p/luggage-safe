"""Tests for online.py, the start file for a web host.

online.py changes the app's settings, so it runs here in its own Python
program, inside a temporary copy of the project.
"""

import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).parent.parent

# Visits the app the way a web host does: over http, through "application"
SCRIPT = """
import database, online
from werkzeug.test import Client

connection = database.connect()
connection.execute("UPDATE bags SET tagged_at = '2026-01-01 00:00:00' WHERE id = 1")
connection.commit()

visitor = Client(online.application)
page = visitor.get("/login")
print("status", page.status_code)
print("robots", page.headers["X-Robots-Tag"])

answer = visitor.post("/login", data={"staff_id": 1, "pin": database.DEMO_STAFF[0][1]})
print("secure cookie", "Secure" in answer.headers["Set-Cookie"])

sms = visitor.get("/demo-phone/1").get_data(as_text=True)
print("https link", "https://localhost/p/" in sms, "http://" in sms)

photos = connection.execute("SELECT COUNT(photo) FROM bags").fetchone()[0]
print("photos left", photos, len(list(database.UPLOAD_FOLDER.glob("*.jpg"))))
"""


def test_online_start_file(tmp_path):
    copy = tmp_path / "copy"
    copy.mkdir()
    for name in ["app.py", "online.py", "database.py", "photos.py", "cleanup.py"]:
        shutil.copy(PROJECT / name, copy)
    shutil.copytree(PROJECT / "templates", copy / "templates")
    shutil.copytree(PROJECT / "static", copy / "static")

    result = subprocess.run([sys.executable, "-c", SCRIPT], cwd=copy,
                            capture_output=True, text=True)

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "status 200",
        "robots noindex",
        "secure cookie True",
        "https link True False",
        "photos left 4 4",       # the one old photo was deleted
    ]
