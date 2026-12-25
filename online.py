"""
online.py - starts Luggage Safe on a web host such as PythonAnywhere.

On your own computer, keep using app.py. The web host does not run app.py
directly. It imports "application" from this file instead.
"""

import os
import time
from datetime import date

# Web hosts often use UTC time, which is 5 hours 30 minutes behind India.
# tzset does not exist on Windows, so there we leave the clock alone.
if hasattr(time, "tzset"):
    os.environ["TZ"] = "Asia/Kolkata"
    time.tzset()

import database
from app import app
from cleanup import delete_old_photos

# Send the login cookie only over https
app.config["SESSION_COOKIE_SECURE"] = True

# First start: create the database with demo data
if not database.DATABASE_FILE.exists():
    database.reset_database()

last_cleanup = None


@app.before_request
def clean_photos_once_a_day():
    """A free host may not run cleanup.py daily, so the first visit of each
    day deletes the old photos."""
    global last_cleanup
    if last_cleanup != date.today():
        last_cleanup = date.today()
        delete_old_photos()


@app.after_request
def hide_from_search_engines(response):
    response.headers["X-Robots-Tag"] = "noindex"
    return response


def application(environ, start_response):
    """The host calls this for every page. Visitors always use https, but the
    host talks to Flask over http, so we say https here. Without this, the
    link in the Demo SMS would start with http and the camera would not open."""
    environ["HTTP_X_FORWARDED_PROTO"] = "https"
    return app(environ, start_response)
