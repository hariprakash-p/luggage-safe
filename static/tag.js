/* tag.js - shows the chosen photo and warns early if it is too big. */

const photoInput = document.getElementById("photo");
const preview = document.getElementById("preview");
const photoMessage = document.getElementById("photo-message");
const maxBytes = Number(photoInput.dataset.maxMb) * 1024 * 1024;

photoInput.addEventListener("change", function () {
  const file = photoInput.files[0];
  preview.hidden = true;
  photoMessage.textContent = "";
  if (!file) return;

  if (file.size > maxBytes) {
    photoMessage.textContent = "This photo is too big. Please take another one.";
    photoInput.value = "";
    return;
  }
  preview.src = URL.createObjectURL(file);
  preview.hidden = false;
});

// Block a second tap on Save while the photo is uploading
document.getElementById("tag-form").addEventListener("submit", function () {
  const button = document.getElementById("save-button");
  button.disabled = true;
  button.textContent = "Saving...";
});
