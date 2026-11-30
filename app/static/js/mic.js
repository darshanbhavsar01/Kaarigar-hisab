// In-app mic, only for phones without Wispr Flow (turned off with IN_APP_MIC=false).
// A deliberate exception to "inline scripts under 10 lines". In Python terms: one click
// handler that records up to 30 s from the microphone into a list of chunks, then puts
// the recording into the hidden #mic-form file input and submits that form. HTMX posts
// it to /compose/audio and shows the reply like a typed sentence. Nothing is kept here.
(() => {
  const btn = document.getElementById("mic-btn");
  if (!btn) return;
  if (!window.MediaRecorder || !navigator.mediaDevices) { btn.hidden = true; return; }
  const idle = btn.textContent;
  let recorder = null, timer = null;
  btn.addEventListener("click", async () => {
    if (recorder) { recorder.stop(); return; }  // second tap = stop early
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true }).catch(() => null);
    if (!stream) return;  // she said no to the microphone
    const chunks = [];
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (e) => chunks.push(e.data);
    recorder.onstop = () => {
      clearTimeout(timer);
      stream.getTracks().forEach((t) => t.stop());
      const type = (recorder.mimeType || "audio/webm").split(";")[0];
      recorder = null; btn.textContent = idle;
      const files = new DataTransfer();
      files.items.add(new File(chunks, "voice." + (type.includes("mp4") ? "mp4" : "webm"), { type }));
      document.getElementById("mic-file").files = files.files;
      document.getElementById("mic-form").requestSubmit();
    };
    recorder.start();
    btn.textContent = btn.dataset.stop;
    timer = setTimeout(() => recorder && recorder.stop(), 30000);
  });
})();
