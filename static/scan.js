/* scan.js - reads a QR code with the camera and puts the text in a field.

   How a page uses it:
     <input id="tag_number">
     <button type="button" data-scan-into="tag_number">Scan</button>
     <div id="scanner"></div>
     <p id="scan-message"></p>

   Add data-submit to the button to send the form right after a scan.

   This only fills in the box. The server does all the real checking. */

let scanner = null;   // the camera that is running now, if any

async function stopScanner() {
  if (scanner) {
    const running = scanner;
    scanner = null;
    await running.stop();
    running.clear();
  }
}

async function startScanner(button) {
  const message = document.getElementById("scan-message");
  const input = document.getElementById(button.dataset.scanInto);
  message.textContent = "";
  message.className = "hint";            // red, for problems
  // Remember the button's own icon and words, so we can put them back later
  button.dataset.label = button.dataset.label || button.innerHTML;

  // Pressing the button again closes the camera
  if (scanner) {
    await stopScanner();
    button.innerHTML = button.dataset.label;
    return;
  }

  // Phones block the camera on plain http pages
  if (!window.isSecureContext) {
    message.textContent = "The camera needs an https page. Please type it instead.";
    return;
  }

  button.disabled = true;   // stops a double tap from opening two cameras
  const camera = new Html5Qrcode("scanner");
  try {
    await camera.start(
      { facingMode: "environment" },   // back camera
      { fps: 10, qrbox: 220 },
      async function (text) {
        if (!scanner) return;          // ignore extra reads while closing
        giveFeedback("scan");           // from feedback.js
        input.value = text.trim();
        input.dispatchEvent(new Event("change"));
        await stopScanner();
        button.innerHTML = button.dataset.label;
        message.textContent = "Scanned.";
        message.className = "hint fine";   // black: this is good news
        if ("submit" in button.dataset) input.form.requestSubmit();
      },
      function () {}                   // called when no code is in view yet
    );
    scanner = camera;
    button.textContent = "Close camera";
  } catch (error) {
    message.textContent = "Could not open the camera. Please type it instead.";
  }
  button.disabled = false;
}

document.querySelectorAll("[data-scan-into]").forEach(function (button) {
  button.addEventListener("click", function () { startScanner(button); });
});
