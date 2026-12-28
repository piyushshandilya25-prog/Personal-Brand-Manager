const $ = (s) => document.querySelector(s);
let tab = "professional";
const INTAKE = {
  professional: ["Professional journey",
    "Tell me about your roles, projects, accomplishments, skills and goals. Numbers and outcomes help."],
  personal: ["About me",
    "Music and singing, biking, travel, what you like and dislike, stories, and what you do NOT want to share."],
};

function esc(s) { return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
function toast(m, err) { const e = $("#msg"); e.textContent = m; e.className = err ? "err" : ""; e.style.display = "block"; clearTimeout(toast.t); toast.t = setTimeout(() => (e.style.display = "none"), 5000); }
async function api(path, opts = {}) {
  if (opts.body && !(opts.body instanceof FormData)) { opts.headers = { "Content-Type": "application/json" }; opts.body = JSON.stringify(opts.body); }
  const r = await fetch("/api" + path, opts);
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new Error((data && data.detail) || r.statusText);
  return data;
}

// ---------- navigation ----------
document.querySelectorAll("#nav button").forEach((b) => (b.onclick = () => show(b.dataset.t)));
function show(t) {
  tab = t;
  document.querySelectorAll("#nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  const intake = t === "professional" || t === "personal";
  $("#tab-intake").classList.toggle("hide", !intake);
  ["review", "profile", "aspirations", "plan", "approval", "publishing", "insights", "timeline"]
    .forEach((x) => $("#tab-" + x).classList.toggle("hide", t !== x));
  if (intake) { $("#intake-title").textContent = INTAKE[t][0]; $("#intake-hint").textContent = INTAKE[t][1]; loadSources(); }
  if (t === "review") loadFacts();
  if (t === "profile") loadProfile();
  if (t === "timeline") loadEvents();
  if (window.FLOW && window.FLOW[t]) window.FLOW[t]();
  location.hash = t;
  refreshStatus();
}

async function refreshStatus() {
  const s = await api("/status");
  $("#llm").textContent = s.llm_configured ? `LLM: ${s.provider} / ${s.model}` : "LLM key missing (set it in .env)";
  $("#rc").textContent = s.counts.facts_proposed ? `(${s.counts.facts_proposed})` : "";
}

// ---------- intake ----------
$("#save-note").onclick = async () => {
  const text = $("#note").value.trim();
  if (!text) return;
  try {
    const kind = $("#mic").dataset.used ? "voice" : "text";
    const { id } = await api("/sources/text", { method: "POST", body: { pillar: tab, text, kind } });
    $("#note").value = ""; $("#mic").dataset.used = "";
    await extract(id); loadSources();
  } catch (e) { toast(e.message, true); }
};

async function extract(id) {
  toast("Extracting facts...");
  try { const r = await api(`/sources/${id}/extract`, { method: "POST" }); toast(`${r.facts} facts proposed. Review them in "Review facts".`); }
  catch (e) { toast("Extraction failed: " + e.message, true); }
  refreshStatus();
}

$("#upload").onclick = async () => {
  const files = [...$("#file").files];
  if (!files.length) return;
  $("#upload").disabled = true;
  for (const f of files) {
    $("#up-status").textContent = `Uploading ${f.name}...`;
    const fd = new FormData(); fd.append("file", f); fd.append("pillar", tab);
    try {
      const r = await api("/sources/upload", { method: "POST", body: fd });
      if (r.error) toast(`${f.name}: ${r.error}`, r.status === "failed");
      if (r.chars > 0 && r.status !== "failed") { $("#up-status").textContent = `Extracting ${f.name}...`; await extract(r.id); }
    } catch (e) { toast(`${f.name}: ${e.message}`, true); }
  }
  $("#file").value = ""; $("#up-status").textContent = ""; $("#upload").disabled = false; loadSources();
};

// Voice: browser speech recognition (English). Transcript lands in the text box so it can be edited before saving.
let rec = null;
$("#mic").onclick = () => {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { toast("This browser has no speech recognition. Use Chrome or Edge, or upload an audio file.", true); return; }
  const btn = $("#mic");
  if (rec) { rec.stop(); return; }
  rec = new SR(); rec.lang = "en-US"; rec.continuous = true; rec.interimResults = false;
  const base = $("#note").value ? $("#note").value.trimEnd() + " " : "";
  let got = "";
  rec.onresult = (ev) => { got = ""; for (const r of ev.results) got += r[0].transcript + " "; $("#note").value = base + got.trim(); };
  rec.onstart = () => { btn.classList.add("rec"); btn.textContent = "⏹ Stop"; $("#mic-status").textContent = "Listening..."; btn.dataset.used = "1"; };
  rec.onend = () => { btn.classList.remove("rec"); btn.textContent = "🎤 Speak"; $("#mic-status").textContent = ""; rec = null; };
  rec.onerror = (e) => toast("Mic error: " + e.error, true);
  rec.start();
};

async function loadSources() {
  const rows = (await api("/sources")).filter((r) => r.pillar === tab);
  $("#sources").innerHTML = rows.length ? `<table>${rows.map((r) =>
    `<tr><td>${esc(r.name)}</td><td><span class="tag">${r.kind}</span></td><td>${r.chars} chars</td><td>${r.facts} facts</td>
     <td>${r.status === "failed" ? `<span style="color:var(--bad)">${esc(r.error || "failed")}</span>` : esc(r.error || r.status)}</td>
     <td>${r.chars > 0 ? `<button class="b sec" onclick="reExtract(${r.id})">${r.facts ? "Re-extract" : "Extract"}</button>` : ""}</td></tr>`).join("")}</table>`
    : '<p class="mute">Nothing yet.</p>';
}
window.reExtract = async (id) => { await extract(id); loadSources(); };

// ---------- review ----------
["f-status", "f-pillar"].forEach((id) => ($("#" + id).onchange = loadFacts));
async function loadFacts() {
  const q = new URLSearchParams({ status: $("#f-status").value });
  if ($("#f-pillar").value) q.set("pillar", $("#f-pillar").value);
  const rows = await api("/facts?" + q);
  window._facts = rows;
  $("#facts").innerHTML = rows.length ? rows.map((f) => `
    <div class="fact" data-id="${f.id}">
      <span class="tag">${f.pillar}</span><span class="tag">${esc(f.category)}</span>
      <span class="tag ${f.privacy}">${f.privacy}</span>
      <span class="mute">${f.origin === "user" ? "added by you" : `confidence ${Math.round(f.confidence * 100)}% · ${esc(f.source_name || "")}`}</span>
      <textarea class="txt" rows="2">${esc(f.content)}</textarea>
      <div class="row" style="margin:0">
        <select class="priv" style="width:auto">${["public_ok", "ask_first", "private"].map((p) => `<option ${p === f.privacy ? "selected" : ""}>${p}</option>`).join("")}</select>
        <button class="b ok" onclick="setFact(${f.id},'confirmed')">Confirm</button>
        <button class="b bad" onclick="setFact(${f.id},'rejected')">Reject</button>
        ${f.status !== "proposed" ? `<button class="b sec" onclick="setFact(${f.id},'proposed')">Reopen</button>` : ""}
      </div>
    </div>`).join("") : '<p class="mute">No facts here.</p>';
}
async function patch(id, status) {
  const el = document.querySelector(`.fact[data-id="${id}"]`);
  await api("/facts/" + id, { method: "PATCH", body: { status, content: el.querySelector(".txt").value, privacy: el.querySelector(".priv").value } });
}
window.setFact = async (id, status) => { try { await patch(id, status); loadFacts(); refreshStatus(); } catch (e) { toast(e.message, true); } };
$("#confirm-all").onclick = async () => {
  if (!confirm("Confirm every fact currently shown?")) return;
  try { for (const f of window._facts) await patch(f.id, "confirmed"); } catch (e) { toast(e.message, true); }
  loadFacts(); refreshStatus();
};
$("#nf-add").onclick = async () => {
  const content = $("#nf-content").value.trim(); if (!content) return;
  try { await api("/facts", { method: "POST", body: { pillar: $("#nf-pillar").value, content } }); $("#nf-content").value = ""; toast("Fact added (confirmed)."); } catch (e) { toast(e.message, true); }
};

// ---------- profile ----------
$("#gen").onclick = async () => {
  $("#gen").disabled = true; $("#gen-status").textContent = "Generating...";
  try { const r = await api("/profile/generate", { method: "POST" }); toast(`Profile v${r.number} created from ${r.facts_used} facts (${r.facts_held_back} held back).`); loadProfile(); }
  catch (e) { toast(e.message, true); }
  $("#gen").disabled = false; $("#gen-status").textContent = "";
};
const list = (a) => (a && a.length ? `<ul>${a.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : '<p class="mute">None.</p>');
async function loadProfile() {
  const p = await api("/profile");
  if (!p) { $("#profile").innerHTML = '<p class="mute">No profile yet. Confirm some facts, then generate.</p>'; return; }
  const d = p.profile, v = d.voice_guide || {};
  $("#profile").innerHTML = `
    <div class="card"><h2>Profile v${p.number} <span class="mute">· ${p.fact_count} facts · ${esc(p.created_at)}</span></h2></div>
    <div class="card"><h2>Professional summary</h2><p>${esc(d.professional_summary) || "-"}</p><h2>Skills</h2>${list(d.skills)}</div>
    <div class="card"><h2>Personal summary</h2><p>${esc(d.personal_summary) || "-"}</p></div>
    <div class="card"><h2>Signature stories</h2>${(d.signature_stories || []).map((s) => `<p><b>${esc(s.title)}</b> <span class="tag">${esc(s.pillar)}</span><br>${esc(s.hook)}<br><span class="mute">Lesson: ${esc(s.lesson)}</span></p>`).join("") || '<p class="mute">None.</p>'}</div>
    <div class="card"><h2>Content themes</h2>${(d.content_themes || []).map((t) => `<p><b>${esc(t.theme)}</b> <span class="tag">${esc(t.pillar)}</span><br><span class="mute">${esc(t.why)}</span></p>`).join("") || '<p class="mute">None.</p>'}</div>
    <div class="card"><h2>Voice guide</h2><p>${esc(v.tone)}</p><b>Do</b>${list(v.do)}<b>Don't</b>${list(v.dont)}<b>Sample phrases</b>${list(v.sample_phrases)}</div>
    <div class="card"><h2>Gaps: questions to strengthen your profile</h2>${list(d.gaps)}</div>`;
}

// ---------- timeline ----------
async function loadEvents() {
  const ev = await api("/events?limit=300");
  $("#events").innerHTML = "<tr><th>Time (UTC)</th><th>Actor</th><th>Event</th><th>Detail</th></tr>" + ev.map((e) =>
    `<tr><td>${esc(e.ts.replace("T", " ").slice(0, 19))}</td><td>${esc(e.actor)}</td><td>${esc(e.type)}${e.entity_id ? ` #${e.entity_id}` : ""}</td>
     <td class="mute">${esc(e.detail ? JSON.stringify(e.detail).slice(0, 160) : "")}</td></tr>`).join("");
}

window.addEventListener("load", () => {
  const h = location.hash.slice(1);
  show(document.querySelector(`#nav button[data-t="${h}"]`) ? h : "professional");
});
