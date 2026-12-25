/* forms.js - stops a double tap from sending the same form twice.

   Without this, the first tap releases the bag and the second tap then shows
   "Already released", which would confuse the staff. */

document.addEventListener("submit", function (event) {
  if (event.defaultPrevented) return;              // cancelled, or sent by offline.js
  if (event.target.dataset.sent) event.preventDefault();
  event.target.dataset.sent = "yes";
});

// Coming back with the Back button: let the forms be used again
window.addEventListener("pageshow", function () {
  document.querySelectorAll("form").forEach(function (form) { delete form.dataset.sent; });
});
