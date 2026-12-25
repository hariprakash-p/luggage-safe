/* passenger.js - keeps the bag status fresh without losing the QR.

   Every 20 seconds we fetch this same page in the background. If there is no
   network, the page simply stays as it is, so the QR is always on the screen. */

const live = document.getElementById("live");
const networkNote = document.getElementById("network-note");

async function refresh() {
  try {
    const response = await fetch(location.href);
    if (!response.ok) return;
    const html = await response.text();
    const newPage = new DOMParser().parseFromString(html, "text/html");
    const newLive = newPage.getElementById("live").innerHTML;
    if (newLive !== live.innerHTML) live.innerHTML = newLive;
    networkNote.hidden = true;
  } catch (error) {
    networkNote.hidden = false;   // fetch failed: no network
  }
}

setInterval(refresh, 20000);
