/* feedback.js - lets staff feel and hear a result without staring at the phone.

   Vibration works on Android. iPhones do not allow web pages to vibrate, so
   there the colour does the job. Only a wrong bag makes a sound, because
   passengers may be sleeping. */

function alarm() {
  const audio = new AudioContext();
  for (const start of [0, 0.25, 0.5]) {         // three short beeps
    const beep = audio.createOscillator();
    beep.type = "square";
    beep.frequency.value = 440;
    const volume = audio.createGain();
    volume.gain.value = 0.15;
    beep.connect(volume).connect(audio.destination);
    beep.start(audio.currentTime + start);
    beep.stop(audio.currentTime + start + 0.15);
  }
}

function giveFeedback(kind) {
  // Milliseconds: vibrate, pause, vibrate...
  const patterns = {
    scan: [50],
    match: [200],
    warning: [150, 100, 150],
    mismatch: [400, 100, 400, 100, 400],
  };
  if (navigator.vibrate) navigator.vibrate(patterns[kind]);
  if (kind === "mismatch") alarm();
}

// The normal result page writes its result on the <body> tag
if (document.body.dataset.result) giveFeedback(document.body.dataset.result);
