// Phases 2-5: aspirations, plan, approval inbox, publishing, insights. Uses helpers from app.js.
const PLATFORMS = ["linkedin", "instagram", "youtube"];
const FORMATS = { linkedin: ["text", "image"], instagram: ["image", "carousel", "reel"], youtube: ["video", "short"] };
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const val = (el, sel) => el.querySelector(sel).value;
const busy = async (btn, fn) => { btn.disabled = true; try { await fn(); } catch (e) { toast(e.message, true); } btn.disabled = false; };
const when = (s) => (s ? s.replace("T", " ") : "unscheduled");
window.FLOW = {};

// ---------------- Aspirations + settings ----------------
FLOW.aspirations = async function () {
  const [list, s] = await Promise.all([api("/aspirations"), api("/settings")]);
  $("#asp-list").innerHTML = list.length ? list.map((a) => `<div class="fact"><span class="tag">${a.pillar}</span><span class="tag">${a.platform || "any platform"}</span>
    ${esc(a.goal)} <span class="mute">${a.audience ? "· audience: " + esc(a.audience) : ""}</span>
    <button class="b sec" style="float:right" onclick="archiveAsp(${a.id})">Remove</button></div>`).join("") : '<p class="mute">None yet.</p>';
  $("#cad").innerHTML = PLATFORMS.map((p) => { const c = s.cadence[p] || { per_week: 0, days: [], time: "09:00" };
    return `<div class="row" data-p="${p}"><b style="width:90px">${p}</b>
      <label>posts/week <input type="text" class="pw" value="${c.per_week}" style="width:55px"></label>
      ${DAYS.map((d) => `<label><input type="checkbox" class="day" value="${d}" ${c.days.includes(d) ? "checked" : ""}>${d}</label>`).join(" ")}
      <label>at <input type="text" class="tm" value="${c.time}" style="width:62px"></label></div>`; }).join("");
  $("#s-weeks").value = s.horizon_weeks; $("#s-budget").value = s.time_budget_hours; $("#s-constraints").value = s.constraints || "";
  $("#s-warn").textContent = s.capacity_warning || "";
};
window.archiveAsp = async (id) => { await api("/aspirations/" + id, { method: "DELETE" }); FLOW.aspirations(); };
$("#as-add").onclick = (e) => busy(e.target, async () => {
  const goal = $("#as-goal").value.trim(); if (!goal) return;
  await api("/aspirations", { method: "POST", body: { pillar: $("#as-pillar").value, platform: $("#as-platform").value || null, goal, audience: $("#as-aud").value || null } });
  $("#as-goal").value = ""; $("#as-aud").value = ""; FLOW.aspirations();
});
$("#s-save").onclick = (e) => busy(e.target, async () => {
  const cadence = {};
  document.querySelectorAll("#cad .row").forEach((r) => { cadence[r.dataset.p] = { per_week: parseFloat(val(r, ".pw")) || 0, days: [...r.querySelectorAll(".day:checked")].map((x) => x.value), time: val(r, ".tm") }; });
  const r = await api("/settings", { method: "PUT", body: { cadence, horizon_weeks: parseInt($("#s-weeks").value), time_budget_hours: parseFloat($("#s-budget").value), constraints: $("#s-constraints").value } });
  $("#s-warn").textContent = r.warning || ""; toast("Saved.");
});

// ---------------- Plan ----------------
FLOW.plan = async function () {
  const sel = $("#ni-format"); sel.innerHTML = FORMATS[$("#ni-platform").value].map((f) => `<option>${f}</option>`).join("");
  const p = await api("/plan");
  if (!p) { $("#plan-title").textContent = "No plan yet. Add aspirations, generate a profile, then generate a plan."; $("#plan-items").innerHTML = ""; return; }
  $("#plan-title").textContent = `Plan v${p.plan.version} · ${p.plan.reason || ""} · built on profile v${p.plan.profile_version ?? "?"}  (${p.versions.length} version${p.versions.length > 1 ? "s" : ""})`;
  $("#plan-items").innerHTML = PLATFORMS.map((pl) => {
    const items = p.items.filter((i) => i.platform === pl);
    return `<div class="card"><h2>${pl} <span class="mute">${items.length} items</span></h2>${items.map(itemCard).join("") || '<p class="mute">Nothing planned.</p>'}</div>`;
  }).join("");
};
$("#ni-platform").onchange = () => ($("#ni-format").innerHTML = FORMATS[$("#ni-platform").value].map((f) => `<option>${f}</option>`).join(""));
function itemCard(i) {
  const editable = ["proposed", "accepted", "drafted", "failed"].includes(i.status);
  return `<div class="fact" data-id="${i.id}">
    <span class="tag">${i.status}</span><span class="tag">${i.pillar}</span><span class="tag">${i.format}</span>${i.locked ? '<span class="tag">locked</span>' : ""}
    <span class="mute">${i.origin === "user" ? "added by you · " : ""}${esc(i.theme || "")}</span>
    <input type="text" class="t" value="${esc(i.title)}" ${editable ? "" : "disabled"} style="margin:6px 0">
    <div class="mute">${esc(i.angle || "")}</div>
    ${i.rationale ? `<div class="mute"><i>Why: ${esc(i.rationale)}</i></div>` : ""}
    ${i.rejection_reason ? `<div class="mute">Rejected: ${esc(i.rejection_reason)}</div>` : ""}
    <div class="row">
      <input type="datetime-local" class="w" value="${i.scheduled_at || ""}" ${editable ? "" : "disabled"} style="width:auto">
      <select class="f" style="width:auto" ${editable ? "" : "disabled"}>${FORMATS[i.platform].map((f) => `<option ${f === i.format ? "selected" : ""}>${f}</option>`).join("")}</select>
      <label><input type="checkbox" class="lk" ${i.locked ? "checked" : ""}> lock</label>
      ${editable ? `<button class="b sec" onclick="saveItem(${i.id})">Save edits</button>` : ""}
      ${i.status === "proposed" ? `<button class="b ok" onclick="setItem(${i.id},'accepted')">Accept</button>` : ""}
      ${["proposed", "accepted"].includes(i.status) ? `<button class="b bad" onclick="rejectItem(${i.id})">Reject</button>
        <button class="b sec" onclick="regenItem(${i.id})">Regenerate</button>` : ""}
      ${["proposed", "accepted", "drafted", "failed"].includes(i.status) ? `<button class="b" onclick="openItem(${i.id})">${i.draft_id ? "Open draft" : "Write post"}</button>` : ""}
      ${i.status === "rejected" ? `<button class="b sec" onclick="setItem(${i.id},'proposed')">Reopen</button>` : ""}
    </div></div>`;
}
const itemEl = (id) => document.querySelector(`.fact[data-id="${id}"]`);
window.saveItem = (id) => api("/plan/items/" + id, { method: "PATCH", body: { title: val(itemEl(id), ".t"), scheduled_at: val(itemEl(id), ".w") || null, format: val(itemEl(id), ".f"), locked: itemEl(id).querySelector(".lk").checked } }).then(() => { toast("Saved."); FLOW.plan(); }).catch((e) => toast(e.message, true));
window.setItem = (id, status) => api("/plan/items/" + id, { method: "PATCH", body: { status } }).then(FLOW.plan).catch((e) => toast(e.message, true));
window.rejectItem = (id) => { const reason = prompt("Why reject? (optional; the planner learns from this)") ; if (reason === null) return; api("/plan/items/" + id, { method: "PATCH", body: { status: "rejected", reason } }).then(FLOW.plan).catch((e) => toast(e.message, true)); };
window.regenItem = (id) => { const instruction = prompt("Any steer for the new idea? (optional)"); if (instruction === null) return; toast("Regenerating..."); api(`/plan/items/${id}/regenerate`, { method: "POST", body: { instruction } }).then(FLOW.plan).catch((e) => toast(e.message, true)); };
window.openItem = (id) => { window._focusItem = id; show("approval"); };
$("#plan-gen").onclick = (e) => busy(e.target, async () => { toast("Planning... this can take a minute."); const r = await api("/plan/generate", { method: "POST", body: { instruction: $("#plan-instr").value } }); toast(`Plan v${r.version}: ${r.added} new items, ${r.carried} kept.`); FLOW.plan(); });
$("#more-btn").onclick = (e) => busy(e.target, async () => { toast("Thinking of more..."); const r = await api("/plan/items/suggest", { method: "POST", body: { platform: $("#more-platform").value || null, count: parseInt($("#more-n").value) || 3, instruction: $("#more-instr").value } }); toast(`${r.added} items added.`); FLOW.plan(); });
$("#ni-add").onclick = (e) => busy(e.target, async () => { const title = $("#ni-title").value.trim(); if (!title) return; await api("/plan/items", { method: "POST", body: { platform: $("#ni-platform").value, format: $("#ni-format").value, title, scheduled_at: $("#ni-when").value || null } }); $("#ni-title").value = ""; FLOW.plan(); });

// ---------------- Approval inbox ----------------
const FIELDS = {
  linkedin: [["text", "Post text", "area"], ["hashtags", "Hashtags (comma separated)", "line"]],
  instagram: [["caption", "Caption", "area"], ["hashtags", "Hashtags (comma separated)", "line"], ["alt_text", "Alt text", "line"]],
  youtube: [["title", "Title", "line"], ["description", "Description", "area"], ["tags", "Tags (comma separated)", "line"], ["visibility", "Visibility", "line"]],
};
const mediaState = {};
FLOW.approval = async function () {
  const p = await api("/plan");
  const items = (p ? p.items : []).filter((i) => ["accepted", "drafted", "approved", "scheduled", "failed", "proposed"].includes(i.status) && (i.draft_id || i.status !== "proposed" || i.id === window._focusItem));
  if (!items.length) { $("#inbox").innerHTML = '<div class="card"><p class="mute">Nothing to review. Accept items in the Plan tab, then press "Write post".</p></div>'; return; }
  const cards = await Promise.all(items.map(inboxCard));
  $("#inbox").innerHTML = cards.join("");
  if (window._focusItem) { const el = document.getElementById("it" + window._focusItem); if (el) el.scrollIntoView(); window._focusItem = null; }
};
async function inboxCard(i) {
  const drafts = i.draft_id ? await api(`/items/${i.id}/drafts`) : [];
  const d = drafts[0];
  const head = `<span class="tag">${i.status}</span><span class="tag">${i.platform}</span><span class="tag">${i.format}</span> <b>${esc(i.title)}</b> <span class="mute">· ${when(i.scheduled_at)}</span>`;
  if (!d) return `<div class="card" id="it${i.id}">${head}<p class="mute">${esc(i.angle || "")}</p>
    <div class="row"><input type="text" id="gi${i.id}" placeholder="Optional steer for the writer" style="flex:1">
    <button class="b" onclick="genDraft(${i.id},this)">Write it for me</button>
    <button class="b sec" onclick="ownDraft(${i.id})">I'll write it myself</button></div></div>`;
  const ids = (mediaState[i.id] ??= d.payload.media_ids || []);
  const f = FIELDS[i.platform].map(([k, label, kind]) => { let v = d.payload[k] ?? ""; if (Array.isArray(v)) v = v.join(", ");
    return `<label class="mute">${label}</label>` + (kind === "area" ? `<textarea data-k="${k}" style="min-height:130px">${esc(v)}</textarea>` : `<input type="text" data-k="${k}" value="${esc(v)}">`); }).join("");
  const approved = d.approval && ["approved", "scheduled", "posted"].includes(i.status);
  const checks = d.checks.map((c) => `<li style="color:var(--${c.level === "error" ? "bad" : "warn"})">${c.level === "error" ? "Blocker" : "Warning"}: ${esc(c.msg)}</li>`).join("");
  const preview = Object.values(d.rendered).filter((x) => typeof x === "string" || Array.isArray(x)).map((x) => (Array.isArray(x) ? x.join(", ") : x)).join("\n\n");
  return `<div class="card" id="it${i.id}" data-id="${i.id}" data-platform="${i.platform}">
    ${head}<span class="mute"> · draft v${d.version} by ${d.author}</span>
    ${approved ? `<p style="color:var(--ok)"><b>Approved</b> (fingerprint ${d.approval.payload_hash.slice(0, 10)}) for ${when(i.scheduled_at)}. Editing below voids this approval.</p>` : ""}
    ${f}
    <div class="row"><span class="mute">Images:</span><span id="md${i.id}">${ids.map((m) => `<img src="/api/media/${m}/file" style="height:48px;border-radius:4px;margin-right:4px">`).join("")}</span>
      <input type="file" accept="image/*" onchange="addMedia(${i.id},this)">${ids.length ? `<button class="b sec" onclick="clearMedia(${i.id})">Remove images</button>` : ""}
      <span class="mute">Location data (EXIF) is removed from images on upload.</span></div>
    ${checks ? `<ul>${checks}</ul>` : '<p class="mute">All checks passed.</p>'}
    <details><summary class="mute">Exact text that will be posted</summary><pre style="white-space:pre-wrap;background:#f6f7f9;padding:10px;border-radius:6px">${esc(preview)}</pre></details>
    <div class="row">
      <button class="b sec" onclick="saveDraft(${i.id},this)">Save my edits</button>
      <input type="text" id="gi${i.id}" placeholder="Ask the writer to change something..." style="flex:1;min-width:200px">
      <button class="b sec" onclick="genDraft(${i.id},this)">Revise with agent</button>
    </div>
    <div class="row">
      <input type="datetime-local" id="ap${i.id}" value="${i.scheduled_at || ""}" style="width:auto">
      <label><input type="checkbox" id="pn${i.id}"> post now</label>
      <input type="text" id="an${i.id}" placeholder="Approval note (optional)" style="flex:1">
      <button class="b ok" onclick="approve(${d.id},${i.id},this)">Approve this exact version</button>
    </div></div>`;
}
window.genDraft = (id, btn) => busy(btn, async () => { toast("Writing..."); await api(`/items/${id}/drafts/generate`, { method: "POST", body: { instruction: $("#gi" + id).value } }); mediaState[id] = undefined; FLOW.approval(); });
window.ownDraft = (id) => api(`/items/${id}/drafts`, { method: "POST", body: { payload: {} } }).then(FLOW.approval).catch((e) => toast(e.message, true));
function collect(id) {
  const card = document.getElementById("it" + id), pl = card.dataset.platform, payload = { media_ids: mediaState[id] || [] };
  card.querySelectorAll("[data-k]").forEach((el) => { const k = el.dataset.k; payload[k] = ["hashtags", "tags"].includes(k) ? el.value.split(",").map((x) => x.trim()).filter(Boolean) : el.value; });
  return payload;
}
window.saveDraft = (id, btn) => busy(btn, async () => { await api(`/items/${id}/drafts`, { method: "POST", body: { payload: collect(id) } }); toast("Saved as a new version."); FLOW.approval(); });
window.addMedia = async (id, input) => { const fd = new FormData(); fd.append("file", input.files[0]); try { const r = await api("/media", { method: "POST", body: fd }); (mediaState[id] ??= []).push(r.id); await api(`/items/${id}/drafts`, { method: "POST", body: { payload: collect(id) } }); FLOW.approval(); } catch (e) { toast(e.message, true); } };
window.clearMedia = async (id) => { mediaState[id] = []; await api(`/items/${id}/drafts`, { method: "POST", body: { payload: collect(id) } }); FLOW.approval(); };
window.approve = (did, id, btn) => busy(btn, async () => {
  // Save any unsaved edits first so that what is approved is exactly what is on screen.
  const saved = await api(`/items/${id}/drafts`, { method: "POST", body: { payload: collect(id) } });
  const r = await api(`/drafts/${saved.draft_id}/approve`, { method: "POST", body: { notes: $("#an" + id).value, post_now: $("#pn" + id).checked, scheduled_at: $("#ap" + id).value || null } });
  toast("Approved for " + r.scheduled_at); FLOW.approval();
});

// ---------------- Publishing ----------------
FLOW.publishing = async function () {
  const [s, conns, jobs] = await Promise.all([api("/settings"), api("/connections"), api("/jobs")]);
  $("#dry").checked = s.dry_run; $("#kill").checked = s.kill_switch;
  $("#conns").innerHTML = Object.entries(conns).map(([k, v]) => `<div class="fact"><b>${k}</b>: ${esc(v)} ${k === "linkedin" && !v.startsWith("LINKEDIN_") ? '<a class="b sec" style="text-decoration:none;padding:4px 10px;border-radius:6px" href="/auth/linkedin/start">Connect LinkedIn</a>' : ""}</div>`).join("");
  $("#jobs").innerHTML = jobs.length ? jobs.map((j) => `<div class="fact"><span class="tag">${j.status}</span><span class="tag">${j.platform}</span>${j.mode ? `<span class="tag">${j.mode}</span>` : ""}
    <b>${esc(j.title)}</b> <span class="mute">· ${when(j.scheduled_at)}${j.attempts ? " · attempts " + j.attempts : ""}</span>
    ${j.error ? `<div style="color:var(--bad)">${esc(j.error)}</div>` : ""}
    ${j.external_url ? `<div><a href="${esc(j.external_url)}" target="_blank">${esc(j.external_url)}</a> ${j.verified ? `<span class="tag ${j.verified === "mismatch" ? "private" : ""}">verified: ${j.verified}</span> <span class="mute">${esc(j.verify_note || "")}</span>` : ""}</div>` : ""}
    ${j.status === "needs_confirm" ? '<div class="mute">This was due while the app was not running. It will not post until you confirm.</div>' : ""}
    ${j.package ? `<details><summary class="mute">Post-ready package</summary><pre style="white-space:pre-wrap;background:#f6f7f9;padding:10px;border-radius:6px">${esc(Object.values(j.package.content).map((x) => (Array.isArray(x) ? x.join(", ") : x)).join("\n\n"))}</pre>${j.package.media.map((m) => `<div class="mute">Image: ${esc(m.path)}</div>`).join("")}</details>` : ""}
    <div class="row">
      ${["queued", "needs_confirm", "failed"].includes(j.status) ? `<button class="b" onclick="jobAct(${j.id},'run')">${j.status === "failed" ? "Retry" : "Post now"}</button>` : ""}
      ${["manual", "dry_run", "queued", "needs_confirm", "failed"].includes(j.status) ? `<button class="b sec" onclick="markPosted(${j.id})">I posted it by hand</button><button class="b sec" onclick="jobAct(${j.id},'cancel')">Cancel</button>` : ""}
    </div></div>`).join("") : '<p class="mute">No approved posts yet.</p>';
};
$("#dry").onchange = () => api("/settings", { method: "PUT", body: { dry_run: $("#dry").checked } }).then(() => toast($("#dry").checked ? "Dry run ON" : "LIVE posting enabled for configured connectors")).catch((e) => toast(e.message, true));
$("#kill").onchange = () => api("/settings", { method: "PUT", body: { kill_switch: $("#kill").checked } }).then(() => toast($("#kill").checked ? "Publishing paused" : "Publishing resumed"));
window.jobAct = async (id, act) => { try { const r = await api(`/jobs/${id}/${act}`, { method: "POST" }); if (r && r.status) toast(`Job: ${r.status}${r.error ? " - " + r.error : ""}`, r.status === "failed"); } catch (e) { toast(e.message, true); } FLOW.publishing(); };
window.markPosted = async (id) => { const url = prompt("Link to the post (optional):"); if (url === null) return; await api(`/jobs/${id}/mark-posted`, { method: "POST", body: { url } }); FLOW.publishing(); };

// ---------------- Insights ----------------
FLOW.insights = async function () {
  const d = await api("/insights"), e = d.ever;
  const step = (n, v) => `<div style="flex:1;min-width:110px;text-align:center"><div style="font-size:26px;font-weight:600">${v}</div><div class="mute">${n}</div></div>`;
  $("#ins").innerHTML = `<div class="card"><h2>Funnel (all time)</h2><div class="row" style="margin:0">${step("ideas", e.ideas_proposed)}${step("drafted", e.drafted)}${step("approved", e.approved)}${step("posted", e.posted)}${step("rejected", e.rejected)}</div></div>
   <div class="card"><h2>Right now</h2><div class="row" style="margin:0">${Object.entries(d.funnel_now).filter(([, v]) => v).map(([k, v]) => `<span class="tag">${k}: ${v}</span>`).join("") || '<span class="mute">Empty</span>'}</div></div>
   <div class="card"><h2>Posted content matches approved content?</h2>${Object.entries(d.verification).map(([k, v]) => `<span class="tag ${k === "mismatch" ? "private" : ""}">${k}: ${v}</span>`).join("") || '<span class="mute">Nothing posted yet.</span>'}
     <p class="mute">"unverifiable" means the platform does not let the app read the post back, or it was posted by hand.</p></div>
   <div class="card"><h2>What you reject (the planner reads this)</h2>${d.rejections.map((r) => `<div class="fact"><span class="tag">${r.platform}</span>${esc(r.title)} <span class="mute">${esc(r.reason || "no reason given")}</span></div>`).join("") || '<p class="mute">Nothing rejected.</p>'}</div>`;
};
