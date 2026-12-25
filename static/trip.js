/* trip.js - finds a passenger while you type a name, seat or PNR. */

const searchBox = document.getElementById("search");

searchBox.addEventListener("input", function () {
  const wanted = searchBox.value.trim().toLowerCase();
  let found = 0;
  document.querySelectorAll(".passengers li").forEach(function (row) {
    const matches = row.dataset.search.toLowerCase().includes(wanted);
    row.hidden = !matches;
    if (matches) found = found + 1;
  });
  document.getElementById("no-match").hidden = found > 0;
});
