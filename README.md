# Luggage Safe

A verified luggage handover system for long-distance buses. Bus staff tag each
bag and take a photo. The passenger gets a private link with the photo, a QR
code and an OTP. The bag is released only when the code matches.

Made by **Hariprakash P**, **Keerthi Krishnan V** and **Varnika Balakrishnan SB**,
B.Tech Information Technology, VIT Vellore.

Student concept demo. Not affiliated with redBus. All passenger and staff names and
numbers in the app are made up.

Live demo: <https://luggagesafe.pythonanywhere.com>. You can open the passenger's
phone without a login. The staff PIN is given on request.

## 1. Set up (once)

You need Python 3.10 or newer. Open PowerShell in the `luggage-safe` folder:

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 2. Run

```powershell
.venv\Scripts\python.exe app.py
```

Open http://localhost:5000 and log in. The first start makes a random PIN for each
demo staff member and saves it in `demo_pins.txt`. Press Ctrl+C in PowerShell to
stop the app.

The first run creates the database with demo data. To start fresh later, use
**More > Reset demo**, or run `.venv\Scripts\python.exe database.py`.

## 3. Open it on your phone

Phone cameras and offline mode need an **https** address. A free Cloudflare
quick tunnel gives you one without an account.

1. Install it once: `winget install Cloudflare.cloudflared`
2. Start the app as in step 2 and leave it running.
3. Open a **second** PowerShell window and run:

   ```powershell
   cloudflared tunnel --url http://localhost:5000
   ```

4. Open the `https://....trycloudflare.com` address it prints on your phone.
5. Log in, open **Verify**, press Scan and allow the camera.

Good to know:

- Anyone with the address can reach the app while the tunnel runs, and the demo
  PINs are short. Use only made-up data and press Ctrl+C when you finish.
- The address changes each time. Download the trip for offline mode again
  whenever it changes.
- Open the app through the https address on the staff phone too. The link in
  the SMS uses the same address as the page you are on.
- If the camera does not open, every scan can be typed instead. Only the
  passenger's QR in offline mode must be scanned.

### Put it online, so others can test it

The tunnel works only while your computer is on. A free PythonAnywhere account
gives a link that stays. `online.py` is the start file for it.

1. Make a free account at <https://www.pythonanywhere.com>. Your username
   becomes the address: `https://USERNAME.pythonanywhere.com`.
2. Zip `app.py`, `online.py`, `database.py`, `photos.py`, `cleanup.py`,
   `requirements.txt`, `templates/` and `static/` in a folder called
   `luggage-safe`. Do **not** add `luggage.db`, `secret_key.txt`,
   `demo_pins.txt` or `uploads/`.
3. Upload the zip on the **Files** page. Then open a **Bash console** and run:

   ```bash
   unzip luggage-safe.zip
   mkvirtualenv --python=/usr/bin/python3.13 luggage
   pip install flask "qrcode[pil]"
   ```

4. On the **Web** page, add a new web app with **Manual configuration** and
   Python 3.13. Enter `luggage` as the virtualenv.
5. Open the WSGI file from the Web page and replace everything in it with:

   ```python
   import sys
   sys.path.insert(0, "/home/USERNAME/luggage-safe")
   from online import application
   ```

6. Turn on **Force HTTPS** and press **Reload**.
7. Open the site once. Then see the staff PINs in the Bash console:

   ```bash
   cat luggage-safe/demo_pins.txt
   ```

Good to know: everyone who tests shares the same demo data, so use only made-up
data. **More > Reset demo** starts again. A free web app stops after one month.
To keep it, log in and press **Run until 1 month from today** on the Web page.

## 4. Two-minute pitch script

**Before you start:** reset the demo and print the tags (More > Print luggage
tags). Fix LS-006 to a real bag. Use two phones: one for staff, one as the
passenger. On the passenger phone, open the same address and tap **Open the
passenger's phone** on the login page, then choose Karthik. Practise once, then
reset the demo.

| Time | Do this | Say this |
|---|---|---|
| 0:00 | Show the Trip screen | "On a night bus, anyone can walk off with any bag. Nobody checks. Luggage Safe makes the bus staff check every bag, and the passenger only has to show a code." |
| 0:20 | **+ Bag** next to Karthik, scan LS-006, take the photo, save | "Staff scan a tag, take one photo of the bag, and save. That is all the extra work at loading." |
| 0:45 | Show "SMS sent" on the staff phone. The SMS appears on the passenger phone within 5 seconds; tap its link | "The code goes only to the passenger. Staff never see it. There is no app to install." |
| 1:00 | **Next stop** > Koyambedu | "Before each stop, staff see exactly which bags to unload, with photos." |
| 1:10 | **Verify** LS-005, then scan Karthik's QR: red screen | "Wrong passenger. The bag stays, and the attempt is logged." |
| 1:25 | **Verify** LS-006, scan the same QR: green screen | "Right passenger. Released." |
| 1:35 | **More > Activity log** | "Every tag, release and mismatch is recorded with the staff name and time. That settles complaints." |
| 1:45 | Stay on this screen | "It also works without network on the highway, and there is a logged process for a dead phone. The operator's staff run it. redBus only provides the software." |

**Questions they may ask**

- *What if the phone is dead?* The passenger shows photo ID and says the booking
  mobile number. Staff compare both with the booking on screen, tick each one,
  and enter a reason. It is all logged with the staff name.
- *What if there is no network?* The staff phone holds a fingerprint of each QR,
  not the codes. It checks the QR by itself and syncs later.
- *Can someone guess an OTP?* Only 5 wrong tries are allowed for each bag.
- *What about privacy?* The QR holds only a random token. Location details are
  removed from photos, and a command deletes photos after 10 days.

## 5. Offline mode

1. With network, open **More > Offline mode** and press **Download trip**.
2. Turn on airplane mode. The page still opens, and QR scans still work.
3. Turn the network back on. Scans sync by themselves, or press **Sync now**.

The server checks every offline scan again. If something is wrong, the staff
see "Needs attention" and it goes in the activity log. OTPs do not work offline,
because an OTP is short enough to be guessed from its fingerprint.

## 6. Tests and photo cleanup

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe cleanup.py
```

`cleanup.py` deletes photos older than 10 days. It does not run by itself; use
Windows Task Scheduler to run it daily.

## 7. Files

| File | What it does |
|---|---|
| `app.py` | All the pages and checks |
| `database.py` | Tables, demo data and reset |
| `photos.py` | Checks, shrinks and renames uploaded photos |
| `cleanup.py` | Deletes old photos |
| `static/scan.js` | Camera scanning |
| `static/offline.js`, `static/sw.js` | Offline mode |
| `static/passenger.js` | Keeps the passenger page fresh |
| `templates/`, `static/style.css` | How the pages look |
| `static/forms.js` | Stops a double tap from sending a form twice |
| `online.py` | Starts the app on a web host such as PythonAnywhere |
| `tests/` | Automatic tests, one file for each phase, plus `test_details.py` |

Never share `secret_key.txt` or `demo_pins.txt`. They protect the staff login and
are made for you. `.gitignore` keeps them out of GitHub.

## 8. What a real product would still need

- Proper staff accounts instead of 4-digit PINs, with a limit on wrong PINs
- Real SMS instead of the demo phone page. Set `DEMO_MODE = False` in `app.py` to
  switch that page off. It has no login, so anyone with the address can open it.
- OTPs and mobile numbers encrypted in the database
- A proper web server and hosting instead of Flask's built-in one
- A rule of one staff phone per bus, because two offline phones cannot see each
  other's releases until they sync

QR scanning uses [html5-qrcode](https://github.com/mebjas/html5-qrcode). Its
licence is in `static/vendor/`.

## Font

The big sign lettering is Barlow Condensed, a free font (SIL Open Font License).
The file and its licence are in `static/fonts/`, so it also works offline.
