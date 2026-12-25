"""
cleanup.py - deletes bag photos older than 10 days, to protect privacy.

Run it by hand, or once a day with Windows Task Scheduler:
    python cleanup.py

Only the photos go. The bag records and the activity log stay.
"""

from datetime import datetime, timedelta
from pathlib import Path

import database

KEEP_DAYS = 10


def delete_old_photos(database_file=database.DATABASE_FILE,
                      upload_folder=database.UPLOAD_FOLDER):
    """Delete old photos and return how many were deleted."""
    upload_folder = Path(upload_folder)
    # Times are saved as "2026-12-25 18:30:00", so comparing them as text
    # puts them in the right order.
    cutoff = (datetime.now() - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d %H:%M:%S")

    connection = database.connect(database_file)
    old_bags = connection.execute(
        "SELECT id, photo FROM bags WHERE photo IS NOT NULL AND tagged_at < ?", (cutoff,)
    ).fetchall()

    for bag in old_bags:
        # missing_ok: no error if the file is already gone
        (upload_folder / bag["photo"]).unlink(missing_ok=True)
        connection.execute("UPDATE bags SET photo = NULL WHERE id = ?", (bag["id"],))

    connection.commit()
    connection.close()
    return len(old_bags)


if __name__ == "__main__":
    count = delete_old_photos()
    print(f"Deleted {count} photos older than {KEEP_DAYS} days.")
