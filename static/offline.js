/* offline.js - releases bags without network, then syncs with the server.

   Two things are saved in the browser (localStorage keeps text by name):
     "trip"  - the trip downloaded from /offline/data
     "scans" - scans that the server has not seen yet

   The phone never has the passengers' real codes, only a fingerprint of each
   QR. The server checks every scan again during sync, and its answer wins. */

const CACHE_NAME = "luggage-safe-offline";
const PAGE_FILES = [
  "/offline",
  "/static/style.css",
  "/static/icon.svg",
  "/static/fonts/BarlowCondensed-ExtraBold.woff2",
  "/static/feedback.js",
  "/static/forms.js",
  "/static/scan.js",
  "/static/offline.js",
  "/static/vendor/html5-qrcode.min.js",
];

function byId(id) { return document.getElementById(id); }

// ---------- Saving in the browser ----------

function load(name) { return JSON.parse(localStorage.getItem(name)); }
function save(name, value) { localStorage.setItem(name, JSON.stringify(value)); }

let trip = load("trip");          // null if nothing is downloaded
let chosenBag = null;
let chosenStopId = null;
let syncing = false;
let serverReached = true;         // did our last call to the server work?

function savedScans() { return load("scans") || []; }

function addScan(details) {
  const scan = Object.assign({
    id: crypto.randomUUID(),      // lets the server notice a scan sent twice
    tag: chosenBag.tag,
    time_ms: Date.now(),
  }, details);
  save("scans", savedScans().concat(scan));
}

// ---------- Looking things up in the trip ----------

function findBag(tag) {
  return trip.bags.find(function (bag) { return bag.tag === tag; });
}
function ownerOf(bag) {
  return trip.passengers.find(function (person) { return person.id === bag.passenger_id; });
}

/* When was this bag released? Returns null if it is still on the bus.
   Looks at the server's data and at the scans waiting on this phone. */
function releasedTime(bag) {
  if (bag.released) return bag.released;
  const scan = savedScans().find(function (s) { return s.tag === bag.tag && s.handed_over; });
  return scan ? new Date(scan.time_ms).toLocaleString() : null;
}

/* The same SHA-256 fingerprint that the server makes in app.py */
async function fingerprint(text) {
  const bytes = new TextEncoder().encode(text);
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(hash))
    .map(function (byte) { return byte.toString(16).padStart(2, "0"); })
    .join("");
}

// ---------- Showing things ----------

function showMessage(text) {
  byId("message").textContent = text;
  byId("message").hidden = !text;
}

function showView(name) {
  for (const view of ["view-list", "view-check", "view-manual", "view-result"]) {
    byId(view).hidden = view !== name;
  }
  // While checking a bag, give it the whole screen
  byId("top-part").hidden = name !== "view-list";
  if (name !== "view-result") document.body.dataset.result = "";
  closeCamera();
  window.scrollTo(0, 0);
}

function closeCamera() {
  stopScanner();                  // from scan.js
  byId("scan-message").textContent = "";
  document.querySelectorAll("[data-scan-into]").forEach(function (button) {
    if (button.dataset.label) button.innerHTML = button.dataset.label;
  });
}

function showResult(kind, title, text) {
  byId("result-box").className = "result " + kind;
  byId("result-sign").textContent = { match: "✓", mismatch: "✕", warning: "!" }[kind];
  byId("result-title").textContent = title;
  byId("result-text").textContent = text;
  byId("result-tag").textContent = chosenBag.tag;
  drawPage();
  showView("view-result");
  document.body.dataset.result = kind;   // colours the whole screen
  giveFeedback(kind);                    // from feedback.js
}

/* textContent (never innerHTML) is used for names, so they can't act as HTML */
function makeElement(tagName, className, text) {
  const element = document.createElement(tagName);
  element.className = className;
  element.textContent = text;
  return element;
}

function drawPage() {
  const waiting = savedScans().length;
  const online = navigator.onLine && serverReached;
  const network = online ? "Network available" : "No network";
  byId("status").textContent = network + (waiting ? ", " + waiting + " waiting to sync" : "");
  byId("status").classList.toggle("is-offline", !online);
  byId("sync-button").hidden = waiting === 0;
  byId("work").hidden = !trip;
  byId("download-text").textContent = trip ? "Update trip" : "Download trip";
  byId("download-button").classList.toggle("light", Boolean(trip));
  byId("trip-info").textContent = trip
    ? trip.route + ", downloaded " + new Date(trip.downloaded_ms).toLocaleString() + " by " + trip.staff_name
    : "Nothing is downloaded on this phone yet.";
  if (trip) drawBagList();
}

function drawBagList() {
  if (!trip.stops.some(function (stop) { return stop.id === chosenStopId; })) {
    chosenStopId = trip.stops[0].id;
  }

  byId("stop-picker").replaceChildren(...trip.stops.map(function (stop) {
    const button = makeElement("button", stop.id === chosenStopId ? "active" : "", stop.name);
    button.type = "button";
    button.addEventListener("click", function () { chosenStopId = stop.id; drawBagList(); });
    return button;
  }));

  const bags = trip.bags.filter(function (bag) {
    return ownerOf(bag).stop_id === chosenStopId && !releasedTime(bag);
  });
  byId("list-title").textContent = bags.length
    ? bags.length + (bags.length === 1 ? " bag" : " bags") + " to unload here"
    : "No bags to unload here";

  byId("bag-list").replaceChildren(...bags.map(function (bag) {
    const card = makeElement("div", "card unload", "");
    if (bag.photo_url) {
      const photo = document.createElement("img");
      photo.src = bag.photo_url;
      photo.alt = "Bag " + bag.tag;
      card.append(photo);
    }
    const details = document.createElement("div");
    const button = makeElement("button", "small-button", "Verify");
    button.type = "button";
    button.prepend(byId("scan-icon").content.cloneNode(true));
    button.addEventListener("click", function () { openBag(bag); });
    details.append(
      makeElement("strong", "", bag.tag),
      makeElement("small", "", ownerOf(bag).name + ", seat " + ownerOf(bag).seat),
      button
    );
    card.append(details);
    return card;
  }));
}

// ---------- Checking a bag ----------

function openBag(bag) {
  chosenBag = bag;
  const time = releasedTime(bag);
  if (time) {
    showResult("warning", "Already released", "This bag was released on " + time + ".");
    return;
  }
  byId("check-photo").hidden = !bag.photo_url;
  if (bag.photo_url) byId("check-photo").src = bag.photo_url;
  byId("check-tag").textContent = bag.tag;
  byId("check-seat").textContent = "Seat " + ownerOf(bag).seat;
  byId("manual-tag").textContent = bag.tag;
  byId("manual-owner").textContent = ownerOf(bag).name;
  byId("manual-seat").textContent = "Seat " + ownerOf(bag).seat;
  byId("manual-form").reset();
  showView("view-check");
}

byId("tag-form").addEventListener("submit", function (event) {
  event.preventDefault();         // stay on this page; there is no network
  const tag = byId("tag").value.trim().toUpperCase();
  const bag = findBag(tag);
  byId("tag").value = "";
  showMessage(bag ? "" : "No bag with tag " + tag + " in the downloaded trip.");
  if (bag) openBag(bag);
});

async function checkQr(code) {
  if (code.length < 20) {
    showMessage("That is not a passenger QR. Please scan the QR on the passenger's phone.");
    return;
  }
  showMessage("");
  if (releasedTime(chosenBag)) { openBag(chosenBag); return; }

  const scanned = await fingerprint(code);
  const matches = scanned === ownerOf(chosenBag).fingerprint;
  // Save first. If saving fails, an error stops us before the green screen.
  addScan({ kind: "qr", code: code, handed_over: matches });

  if (matches) {
    showResult("match", "Correct bag", "Hand over this bag. Saved on this phone.");
  } else {
    const other = trip.passengers.find(function (p) { return p.fingerprint === scanned; });
    showResult("mismatch", "Do not release", other
      ? "This QR belongs to seat " + other.seat + ". It is not their bag."
      : "This QR is not from this trip.");
  }
  sync();
}

byId("qr-form").addEventListener("submit", function (event) {
  event.preventDefault();
  const code = byId("qr-code").value;
  byId("qr-code").value = "";
  checkQr(code).catch(function () {
    showMessage("The scan could not be saved. Do not release the bag yet.");
  });
});

byId("manual-form").addEventListener("submit", function (event) {
  event.preventDefault();
  const digits = byId("manual-mobile").value.replace(/[^0-9]/g, "");
  if (digits.length < 10) { showMessage("Please enter all 10 digits of the mobile number."); return; }
  if (!byId("manual-reason").value.trim()) { showMessage("Please enter a reason."); return; }
  showMessage("");
  if (releasedTime(chosenBag)) { openBag(chosenBag); return; }

  try {
    addScan({
      kind: "manual",
      handed_over: true,
      mobile: byId("manual-mobile").value,
      reason: byId("manual-reason").value,
      id_checked: byId("manual-id").checked,
    });
  } catch (error) {
    showMessage("This could not be saved. Do not release the bag yet.");
    return;
  }
  showResult("warning", "Not checked yet", "Saved. The mobile number will be checked at the next sync.");
  sync();
});

document.querySelectorAll("[data-go]").forEach(function (button) {
  button.addEventListener("click", function () { showMessage(""); showView(button.dataset.go); });
});

// ---------- Talking to the server ----------

const LOGIN_MESSAGE = "Please log in again, then come back here to sync. Your scans are safe on this phone.";

async function download() {
  const response = await fetch("/offline/data");
  serverReached = true;
  if (response.redirected) { showMessage(LOGIN_MESSAGE); return; }
  if (!response.ok) throw new Error("server problem");
  const newTrip = await response.json();

  // Keep a copy of this page and the bag photos for later
  const photos = newTrip.bags.map(function (bag) { return bag.photo_url; }).filter(Boolean);
  const cache = await caches.open(CACHE_NAME);
  await cache.addAll(PAGE_FILES.concat(photos));

  newTrip.downloaded_ms = Date.now();
  save("trip", newTrip);
  trip = newTrip;
  drawPage();
}

async function sync() {
  const scans = savedScans();
  if (syncing || scans.length === 0) return;
  syncing = true;
  try {
    const response = await fetch("/offline/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sync_key: trip.sync_key, staff_id: trip.staff_id, scans: scans }),
    });
    serverReached = true;
    if (response.redirected) { showMessage(LOGIN_MESSAGE); return; }
    const answer = await response.json();
    if (!response.ok) { showMessage(answer.error); return; }

    // Remember releases the server confirmed
    for (const result of answer.results) {
      const scan = scans.find(function (s) { return s.id === result.id; });
      if (result.ok && scan.handed_over) {
        findBag(scan.tag).released = new Date(scan.time_ms).toLocaleString();
      }
    }
    save("trip", trip);

    // Delete the synced scans, and with them the passengers' codes. Scans
    // made while we were waiting for the answer stay in the list.
    const doneIds = answer.results.map(function (result) { return result.id; });
    save("scans", savedScans().filter(function (s) { return !doneIds.includes(s.id); }));

    const problems = answer.results.filter(function (result) { return !result.ok; });
    if (problems.length) {
      showMessage("Needs attention: " + problems.map(function (p) { return p.message; }).join(". "));
    }
    drawPage();
    await download();             // get the newest status from the server
  } catch (error) {
    // No network. The scans stay saved and we try again later.
    serverReached = false;
  } finally {
    syncing = false;
    drawPage();
  }
}

byId("download-button").addEventListener("click", async function () {
  const button = byId("download-button");
  button.disabled = true;
  showMessage("");
  await sync();
  try {
    await download();
  } catch (error) {
    serverReached = false;
    drawPage();
    showMessage("Could not download. Please check the network and try again.");
  }
  button.disabled = false;
});

byId("sync-button").addEventListener("click", async function () {
  await sync();
  if (savedScans().length && byId("message").hidden) {
    showMessage("Still no network. Your scans are safe on this phone.");
  }
});

byId("clear-button").addEventListener("click", async function () {
  const waiting = savedScans().length;
  const question = waiting
    ? waiting + " scans are NOT synced and will be lost forever. Clear anyway?"
    : "Remove the trip and photos from this phone?";
  if (!confirm(question)) return;
  localStorage.removeItem("trip");
  localStorage.removeItem("scans");
  await caches.delete(CACHE_NAME);
  trip = null;
  showMessage("");
  showView("view-list");
  drawPage();
});

// ---------- Start ----------

window.addEventListener("online", function () { serverReached = true; drawPage(); sync(); });
window.addEventListener("offline", drawPage);
setInterval(sync, 30000);         // in case the browser misses the network coming back

async function startServiceWorker() {
  try {
    await navigator.serviceWorker.register("/sw.js");   // see sw.js
  } catch (error) {
    showMessage("This browser cannot reopen this page without network. Use Chrome with an https link, or keep this page open.");
  }
}
startServiceWorker();
drawPage();
sync();
