/* SENTRIX - dashboard logic (vanilla JS) */
(() => {
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => document.querySelectorAll(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const N = window.SAMPLES || 8;

  const state = { running: false, mode: null, tab: "live", lastAlertId: null, muted: false, audio: null, knownPresent: false, door: null,
                  scanning: false, feedOn: { live: false, register: false }, lastError: "", alarmTimer: null };

  async function api(url, opts = {}) {
    const r = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
    if (r.status === 401) { location.href = "/login"; throw new Error("Session expired"); }
    let data = {};
    try { data = await r.json(); } catch (_) { /* no body */ }
    if (!r.ok) throw new Error(data.error || r.statusText);
    return data;
  }

  function toast(msg, type = "") {
    const el = document.createElement("div");
    el.className = "toast " + type;
    el.textContent = msg;
    $("#toasts").appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  /* ---------- clock ---------- */
  function tick() {
    const d = new Date();
    $("#clockTime").textContent = d.toLocaleTimeString([], { hour12: false });
    $("#clockDate").textContent = d.toLocaleDateString([], { weekday: "short", year: "numeric", month: "short", day: "numeric" });
  }
  tick(); setInterval(tick, 1000);

  /* ---------- audio (siren) ---------- */
  function ensureAudio() {
    try {
      state.audio = state.audio || new (window.AudioContext || window.webkitAudioContext)();
      if (state.audio.state === "suspended") state.audio.resume();
    } catch (_) { /* audio not available */ }
  }
  function playSiren() {
    if (state.muted || !state.audio) return;
    const ctx = state.audio, t0 = ctx.currentTime;
    for (let i = 0; i < 24; i++) {
      const o = ctx.createOscillator(), g = ctx.createGain(), t = t0 + i * 0.3;
      o.type = "sawtooth";
      o.frequency.setValueAtTime(i % 2 ? 700 : 1000, t);
      g.gain.setValueAtTime(0.18, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + 0.28);
      o.connect(g); g.connect(ctx.destination);
      o.start(t); o.stop(t + 0.29);
    }
  }
  function playAccessChime() {
    if (state.muted || !state.audio) return;
    const ctx = state.audio, t0 = ctx.currentTime;
    [660, 880].forEach((frequency, i) => {
      const t = t0 + i * 0.16, o = ctx.createOscillator(), g = ctx.createGain();
      o.type = "sine";
      o.frequency.setValueAtTime(frequency, t);
      g.gain.setValueAtTime(0.1, t);
      g.gain.exponentialRampToValueAtTime(0.001, t + 0.14);
      o.connect(g); g.connect(ctx.destination);
      o.start(t); o.stop(t + 0.15);
    });
  }
  $("#muteBtn").onclick = () => {
    state.muted = !state.muted;
    $("#muteBtn").classList.toggle("muted", state.muted);
    $("#muteBtn").textContent = state.muted ? "🔕" : "🔔";
  };

  /* ---------- tabs ---------- */
  async function switchTab(name) {
    if (state.running || state.scanning) { state.scanning = false; await stopCamera(); }
    state.tab = name;
    $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
    $$(".view").forEach((v) => v.classList.toggle("active", v.id === "tab-" + name));
    if (name === "admin") { loadPeople(); }
    if (name === "access") loadLogs();
    if (name === "alerts") loadAlerts();
  }
  $$(".tab").forEach((t) => (t.onclick = () => switchTab(t.dataset.tab)));

  /* ---------- camera control ---------- */
  function setFeed(mode, on) {
    if (state.feedOn[mode] === on) return;
    state.feedOn[mode] = on;
    const img = mode === "live" ? $("#liveFeed") : $("#regFeed");
    const ph = mode === "live" ? $("#livePlaceholder") : $("#regPlaceholder");
    if (on) { img.src = "/video_feed?t=" + Date.now(); img.hidden = false; ph.hidden = true; }
    else { img.removeAttribute("src"); img.hidden = true; ph.hidden = false; }
  }

  function syncUI(s) {
    const door = s.door === undefined ? state.door : s.door;
    state.door = door;
    const liveOn = s.running && s.mode === "live";
    const regOn = s.running && s.mode === "register";
    setFeed("live", liveOn);
    setFeed("register", regOn);
    $("#liveStart").hidden = liveOn; $("#liveStop").hidden = !liveOn;
    $("#liveHud").hidden = !liveOn; $("#liveScan").hidden = !liveOn;
    $("#fpsLabel").textContent = s.fps + " FPS";
    $("#regOpen").hidden = regOn; $("#regClose").hidden = !regOn;
    $("#faceGuide").hidden = !regOn;
    const pill = $("#camPill");
    pill.classList.toggle("on", s.running);
    pill.querySelector("b").textContent = s.running ? "CAMERA ONLINE" : "CAMERA OFFLINE";
    const entry = door && door.entry;
    const doorOpen = !!(door && door.is_open);
    $("#closeDoor").hidden = !doorOpen;
    const doorState = $("#doorState");
    if (entry && doorOpen) {
      doorState.hidden = false;
      doorState.classList.remove("closed");
      doorState.textContent = `SIMULATED DOOR OPEN — ${entry.full_name} since ${entry.created_at}`;
    } else if (entry && entry.door_closed_at) {
      doorState.hidden = false;
      doorState.classList.add("closed");
      doorState.textContent = `DOOR CLOSED — ${entry.door_closed_at}`;
    } else {
      doorState.hidden = true;
    }
    if (!liveOn) { $("#grantedBanner").hidden = true; }
  }

  async function startCamera(mode) {
    ensureAudio();
    await api("/api/camera/start", { method: "POST", body: JSON.stringify({ mode }) });
    state.running = true; state.mode = mode;
    syncUI({ running: true, mode, fps: 0 });
  }
  async function stopCamera() {
    try { await api("/api/camera/stop", { method: "POST" }); } catch (_) { /* ignore */ }
    state.running = false;
    syncUI({ running: false, mode: state.mode, fps: 0 });
    renderDetections([]);
    $("#instruction").hidden = true;
  }

  $("#liveStart").onclick = async () => { try { await startCamera("live"); } catch (e) { toast(e.message, "err"); } };
  $("#liveStop").onclick = stopCamera;
  $("#regOpen").onclick = async () => { try { await startCamera("register"); } catch (e) { toast(e.message, "err"); } };
  $("#regClose").onclick = () => { state.scanning = false; stopCamera(); };
  $("#closeDoor").onclick = async () => {
    $("#closeDoor").disabled = true;
    try {
      const result = await api("/api/door/close", { method: "POST" });
      syncUI({ running: state.running, mode: state.mode, fps: 0, door: result.door });
      toast("Door closed. Close time saved.", "ok");
      if (state.tab === "access") loadLogs();
      refreshStats();
    } catch (e) {
      toast(e.message, "err");
    } finally {
      $("#closeDoor").disabled = false;
    }
  };

  /* ---------- live status polling ---------- */
  function renderDetections(faces) {
    $("#stFaces").textContent = faces.length;
    const ul = $("#detList");
    if (!faces.length) { ul.innerHTML = '<li class="empty">No faces in view</li>'; return; }
    ul.innerHTML = faces.map((f) => f.known
      ? `<li><i></i><span>${esc(f.name)}<br><small>ID ${esc(f.id_number)}</small></span><em>${Math.round(f.score * 100)}%</em></li>`
      : `<li class="bad"><i></i><span>Unregistered person</span><em>INTRUDER</em></li>`).join("");
  }

  function handleFaces(s) {
    const live = s.running && s.mode === "live";
    const faces = live ? s.faces : [];
    renderDetections(faces);
    const known = faces.filter((f) => f.known);
    const intruderPresent = faces.some((f) => !f.known);
    const gb = $("#grantedBanner");
    const door = s.door || state.door;
    const entry = door && door.entry;
    const hasAccess = live && known.length > 0 && !intruderPresent;
    if (hasAccess && !state.knownPresent) playAccessChime();
    if (door && door.is_open && entry) {
      gb.hidden = false;
      gb.textContent = `ACCESS GRANTED! ${entry.full_name} — DOOR OPENING (SIMULATED)`;
    } else if (hasAccess) {
      gb.hidden = false;
      const closed = entry && entry.door_closed_at ? " — DOOR CLOSED" : "";
      gb.textContent = "ACCESS GRANTED! " + known.map((f) => `${f.name} (ID ${f.id_number})`).join(", ") + closed;
    } else if (live && intruderPresent) {
      gb.hidden = false;
      gb.textContent = "ACCESS HELD — UNREGISTERED PERSON PRESENT";
    } else gb.hidden = true;
    state.knownPresent = hasAccess;
  }

  function handleAlert(s) {
    const a = s.latest_alert;
    if (!a || a.id === state.lastAlertId) return;
    state.lastAlertId = a.id;
    if (a.age > 8) return;                       // old alert from before this page was opened
    $("#alarmText").textContent = `${a.message} at ${a.time}`;
    $("#alarmBanner").hidden = false;
    $("#liveWrap").classList.add("alarm");
    clearTimeout(state.alarmTimer);
    state.alarmTimer = setTimeout(() => { $("#alarmBanner").hidden = true; $("#liveWrap").classList.remove("alarm"); }, 6000);
    playSiren();
    toast("INTRUDER ALARM: " + a.message, "err");
    refreshStats();
    if (state.tab === "alerts") loadAlerts();
  }

  async function pollStatus() {
    try {
      const s = await api("/api/status");
      const wasRunning = state.running;
      state.running = s.running; state.mode = s.mode;
      syncUI(s);
      handleFaces(s);
      handleAlert(s);
      if (s.error && s.error !== state.lastError) { state.lastError = s.error; toast(s.error, "err"); }
      if (wasRunning && !s.running) state.scanning = false;
    } catch (_) { /* server busy */ }
    setTimeout(pollStatus, 700);
  }

  /* ---------- stats ---------- */
  async function refreshStats() {
    try {
      const s = await api("/api/stats");
      $("#stPersons").textContent = s.persons;
      $("#stEntries").textContent = s.entries_today;
      $("#stAlerts").textContent = s.alerts_today;
      $("#alertBadge").textContent = s.alerts_total;
      $("#dbPill b").textContent = "DB: " + s.db.toUpperCase();
      $("#tgStatus").textContent = s.telegram ? "Telegram alerts are ENABLED. Security receives the intruder photo." : "Telegram alerts are not configured. The siren and logs still work.";
      $("#recentList").innerHTML = s.recent.length
        ? s.recent.map((r) => `<li><i></i><span>${esc(r.full_name)}<br><small>ID ${esc(r.id_number)}</small></span><em>${esc(r.created_at.slice(11, 19))}</em></li>`).join("")
        : '<li class="empty">No entries yet</li>';
    } catch (_) { /* ignore */ }
  }
  refreshStats(); setInterval(refreshStats, 4000);

  /* ---------- register: guided scan ---------- */
  const STEPS = ["Look straight at the camera", "Turn your head slightly to the left", "Turn your head slightly to the right",
                 "Tilt your head up a little", "Tilt your head down a little", "Look straight again", "Smile", "Neutral face, look straight"];
  const setStatus = (msg, cls = "") => { const el = $("#regStatus"); el.textContent = msg; el.className = "status " + cls; };
  const setProgress = (n) => { $("#progressFill").style.width = (n / N) * 100 + "%"; $("#progressText").textContent = `${n} / ${N} samples saved`; };
  function flash() { const f = $("#flash"); f.classList.remove("go"); void f.offsetWidth; f.classList.add("go"); }
  function scanUI(on) {
    $("#scanBtn").hidden = on; $("#cancelBtn").hidden = !on; $("#progressBox").hidden = !on;
    ["#regName", "#regId", "#regRole"].forEach((id) => ($(id).disabled = on));
  }

  async function startScan() {
    const full_name = $("#regName").value.trim(), id_number = $("#regId").value.trim(), role = $("#regRole").value.trim();
    if (!full_name || !id_number) return setStatus("Enter the full name and ID number first.", "err");
    setStatus("");
    try {
      if (!(state.running && state.mode === "register")) { await startCamera("register"); await sleep(1200); }
    } catch (e) { return setStatus(e.message, "err"); }

    state.scanning = true; scanUI(true); setProgress(0);
    let saved = 0, fatal = false;
    for (let i = 0; i < N && state.scanning && !fatal; i++) {
      const inst = $("#instruction");
      inst.hidden = false; inst.textContent = `${i + 1}/${N}  ${STEPS[i % STEPS.length]}`;
      await sleep(1600);
      let ok = false;
      for (let t = 0; t < 15 && !ok && state.scanning; t++) {
        try {
          await api("/api/admin/capture", { method: "POST", body: JSON.stringify({ full_name, id_number, role }) });
          ok = true; saved++; flash(); setProgress(saved); setStatus("");
        } catch (e) {
          setStatus(e.message, "err");
          if (/already/i.test(e.message)) { fatal = true; break; }
          await sleep(600);
        }
      }
      if (!ok) break;
    }
    const cancelled = !state.scanning;
    state.scanning = false; scanUI(false); $("#instruction").hidden = true;
    if (saved === N) {
      toast(`${full_name} registered successfully.`, "ok");
      setStatus(`${full_name} (ID ${id_number}) registered with ${N} face samples.`, "ok");
      ["#regName", "#regId", "#regRole"].forEach((id) => ($(id).value = ""));
      await stopCamera();
    } else if (saved > 0) {
      setStatus(`${cancelled ? "Cancelled" : "Stopped"}: ${saved} of ${N} samples saved. Scan again to add more.`, "err");
    }
    loadPeople(); refreshStats();
  }
  $("#scanBtn").onclick = startScan;
  $("#cancelBtn").onclick = () => { state.scanning = false; };

  /* ---------- people ---------- */
  let people = [];
  async function loadPeople() {
    try { people = await api("/api/persons"); } catch (_) { return; }
    $("#peopleCount").textContent = people.length + " registered";
    const g = $("#peopleGrid");
    if (!people.length) { g.innerHTML = '<div class="empty-state">No one is registered yet. Add the first person above.</div>'; return; }
    g.innerHTML = people.map((p) => `
      <div class="person">
        ${p.photo ? `<img class="photo" src="/photos/${esc(p.photo)}?v=${p.samples}" alt="">`
                  : `<div class="avatar">${esc(p.full_name.charAt(0).toUpperCase())}</div>`}
        <h4>${esc(p.full_name)}</h4>
        <span class="idn">ID ${esc(p.id_number)}</span>
        <small class="role">${esc(p.role || "No role set")} · ${p.samples} samples</small>
        <span class="tag ${p.active ? "on" : "off"}">${p.active ? "ACCESS ALLOWED" : "ACCESS REVOKED"}</span>
        <div class="row-actions">
          <button class="btn sm" data-edit="${p.id}">Edit</button>
          <button class="btn danger sm" data-del="${p.id}">Delete</button>
        </div>
      </div>`).join("");
    g.querySelectorAll("[data-edit]").forEach((b) => (b.onclick = () => openEdit(people.find((p) => p.id == b.dataset.edit))));
    g.querySelectorAll("[data-del]").forEach((b) => (b.onclick = () => deletePerson(people.find((p) => p.id == b.dataset.del))));
  }

  async function deletePerson(p) {
    if (!confirm(`Delete ${p.full_name} (ID ${p.id_number})? Their face data will be removed and they will be treated as an intruder.`)) return;
    try { await api("/api/persons/" + p.id, { method: "DELETE" }); toast("Person deleted.", "ok"); loadPeople(); refreshStats(); }
    catch (e) { toast(e.message, "err"); }
  }

  const dlg = $("#editDialog"); let editId = null;
  function openEdit(p) {
    editId = p.id;
    $("#editName").value = p.full_name; $("#editRole").value = p.role; $("#editActive").checked = !!p.active;
    $("#editIdLabel").textContent = `ID number: ${p.id_number} (cannot be changed)`;
    dlg.showModal();
  }
  $("#editCancel").onclick = () => dlg.close();
  $("#editForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/persons/" + editId, { method: "PUT", body: JSON.stringify({
        full_name: $("#editName").value, role: $("#editRole").value, active: $("#editActive").checked }) });
      dlg.close(); toast("Saved.", "ok"); loadPeople();
    } catch (err) { toast(err.message, "err"); }
  });

  $("#pwBtn").onclick = async () => {
    try {
      await api("/api/admin/password", { method: "POST", body: JSON.stringify({ current: $("#pwCurrent").value, new: $("#pwNew").value }) });
      $("#pwCurrent").value = ""; $("#pwNew").value = ""; toast("Password updated.", "ok");
    } catch (e) { toast(e.message, "err"); }
  };
  $("#tgTest").onclick = async () => {
    try { await api("/api/notify/test", { method: "POST" }); toast("Test message sent to Telegram.", "ok"); }
    catch (e) { toast(e.message, "err"); }
  };

  /* ---------- access log ---------- */
  function logQuery() {
    const p = new URLSearchParams();
    if ($("#logSearch").value.trim()) p.set("q", $("#logSearch").value.trim());
    if ($("#logDate").value) p.set("date", $("#logDate").value);
    return p.toString();
  }
  async function loadLogs() {
    const qs = logQuery();
    $("#logExport").href = "/api/access-logs/export" + (qs ? "?" + qs : "");
    try {
      const rows = await api("/api/access-logs" + (qs ? "?" + qs : ""));
      $("#logCount").textContent = rows.length + " entries";
      $("#logBody").innerHTML = rows.length
        ? rows.map((r) => `<tr><td>${esc(r.created_at)}</td><td>${r.door_closed_at ? esc(r.door_closed_at) : (r.door_open ? "Door open" : "—")}</td><td>${esc(r.id_number)}</td><td>${esc(r.full_name)}</td><td class="conf">${Math.round(r.score * 100)}%</td></tr>`).join("")
        : '<tr><td class="empty-row" colspan="5">No entries found</td></tr>';
    } catch (_) { /* ignore */ }
  }
  let logTimer;
  $("#logSearch").oninput = () => { clearTimeout(logTimer); logTimer = setTimeout(loadLogs, 300); };
  $("#logDate").onchange = loadLogs;
  $("#logClear").onclick = () => { $("#logSearch").value = ""; $("#logDate").value = ""; loadLogs(); };
  setInterval(() => { if (state.tab === "access") loadLogs(); }, 4000);

  /* ---------- intruder log ---------- */
  async function loadAlerts() {
    let rows = [];
    try { rows = await api("/api/alerts"); } catch (_) { return; }
    const g = $("#alertGrid");
    if (!rows.length) { g.innerHTML = '<div class="empty-state">No intruder alarms recorded.</div>'; return; }
    g.innerHTML = rows.map((a) => `
      <div class="alert-card">
        <img src="/snapshots/${esc(a.snapshot)}" alt="Intruder snapshot" data-zoom="/snapshots/${esc(a.snapshot)}">
        <div class="alert-body">
          <b>⚠ INTRUDER</b><span class="notified ${a.notified ? "" : "no"}">${a.notified ? "Security notified" : "Not sent"}</span>
          <small>${esc(a.created_at)}<br>${esc(a.message)}</small>
          <button class="btn danger sm" data-delalert="${a.id}">Delete</button>
        </div>
      </div>`).join("");
    g.querySelectorAll("[data-zoom]").forEach((i) => (i.onclick = () => {
      const box = document.createElement("div");
      box.className = "lightbox"; box.innerHTML = `<img src="${i.dataset.zoom}" alt="">`;
      box.onclick = () => box.remove(); document.body.appendChild(box);
    }));
    g.querySelectorAll("[data-delalert]").forEach((b) => (b.onclick = async () => {
      await api("/api/alerts/" + b.dataset.delalert, { method: "DELETE" }); loadAlerts(); refreshStats();
    }));
  }
  $("#clearAlerts").onclick = async () => {
    if (!confirm("Delete ALL intruder alerts and snapshots?")) return;
    await api("/api/alerts", { method: "DELETE" }); loadAlerts(); refreshStats();
  };

  pollStatus();
})();
