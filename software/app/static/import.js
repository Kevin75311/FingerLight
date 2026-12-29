/* Finger_Light import page -- for a phone or laptop on the same network as the Pi.
 * Uploads go as the raw request body with an X-Filename header (no multipart: the
 * server is stdlib-only).  The job list refreshes every 1.5 s while anything runs. */
"use strict";

const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const KIND = { musicxml: "MusicXML", midi: "MIDI", sheet: "sheet music (OMR)", audio: "audio", link: "link", "?": "" };
const LABEL = { queued: "waiting", running: "working", done: "ready", failed: "failed" };

let timer = null;

async function send(body, headers) {
  const r = await fetch("/api/import", { method: "POST", headers, body });
  let j = {};
  try { j = await r.json(); } catch (e) { /* not JSON */ }
  if (!j.ok) alert(j.error || ("upload failed (" + r.status + ")"));
  refresh();
}

function upload(file) {
  if (!file) return;
  send(file, { "X-Filename": encodeURIComponent(file.name), "Content-Type": "application/octet-stream" });
}

$("#file").addEventListener("change", (e) => { upload(e.target.files[0]); e.target.value = ""; });
const drop = $("#drop");
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
drop.addEventListener("drop", (e) => upload(e.dataTransfer.files[0]));

$("#go").addEventListener("click", () => {
  const url = $("#url").value.trim();
  if (!url) return;
  $("#url").value = "";
  send(JSON.stringify({ url }), { "Content-Type": "application/json" });
});
$("#url").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#go").click(); });

function render(jobs) {
  if (!jobs.length) { $("#jobs").innerHTML = '<p class="empty">Nothing imported yet.</p>'; return; }
  $("#jobs").innerHTML = jobs.map((j) => {
    const busy = j.status === "queued" || j.status === "running";
    let detail = "";
    if (j.status === "done") {
      detail = '<div class="detail">' + j.notes + " notes · " + esc(KIND[j.kind] || j.kind) +
        " · now in the Library</div>" +
        (j.warnings.length ? '<div class="detail">' + j.warnings.slice(0, 3).map(esc).join("<br>") + "</div>" : "") +
        '<div class="detail" style="margin-top:8px">' +
        (j.has_midi ? '<a href="/api/imports/' + esc(j.id) + '/midi">MIDI (with fingering)</a>' : "") +
        (j.has_lightscore ? '<a href="/api/imports/' + esc(j.id) + '/lightscore">light-score</a>' : "") + "</div>";
    } else if (j.status === "failed") {
      detail = '<div class="detail err">' + esc(j.error) + "</div>";
    } else {
      detail = '<div class="detail">' + esc(j.stage) + '</div><div class="bar"><i></i></div>';
    }
    return '<div class="job"><div class="top"><div class="name">' + esc(j.title || j.source) +
      '</div><div class="st ' + j.status + '">' + LABEL[j.status] + "</div></div>" + detail + "</div>";
  }).join("");
  clearTimeout(timer);
  if (jobs.some((j) => j.status === "queued" || j.status === "running")) timer = setTimeout(refresh, 1500);
}

async function refresh() {
  try { render(await (await fetch("/api/imports")).json()); }
  catch (e) { clearTimeout(timer); timer = setTimeout(refresh, 4000); }
}
refresh();
