/* playbook.js — setup cards, detail view with tickable checklist, CRUD */

let META = null;

document.addEventListener("DOMContentLoaded", async () => {
  META = await loadMeta();
  document.getElementById("pb-new").addEventListener("click", () => openPbForm(null));
  loadGrid();
});

/* ── card grid ── */
async function loadGrid() {
  const root = document.getElementById("pb-root");
  const entries = await api.get("/api/playbook");
  if (!entries.length) {
    root.innerHTML = `<div class="empty">No setups yet. A playbook is your contract with yourself:<br>if it's not written here, you don't trade it.</div>`;
    return;
  }
  root.innerHTML = `<div class="pb-grid">${entries.map(pbCard).join("")}</div>`;
  root.querySelectorAll(".pb-card").forEach((el) =>
    el.addEventListener("click", () => openDetail(Number(el.dataset.id)))
  );
  entries.forEach((e) => drawSparkline(`spark-${e.id}`, e.stats.sparkline || []));
}

function statusPill(s) {
  const cls = { active: "pill-green", testing: "pill-amber", retired: "pill-muted" }[s] || "pill-muted";
  return `<span class="pill ${cls}">${esc(s)}</span>`;
}

/* Auto lifecycle suggestion (Observing <10 → Testing 10–19 → Active ≥20 & WR>55% → retire <40%) */
function lifecycleBadge(e) {
  const s = e.stats && e.stats.suggested_status;
  if (!s) return "";
  const cls = { observing: "pill-muted", testing: "pill-amber", active: "pill-green", retire: "pill-red" }[s.stage] || "pill-muted";
  const mismatch =
    (s.stage === "active" && e.status !== "active") ||
    (s.stage === "retire" && e.status !== "retired");
  return `<span class="pill ${cls}" title="Auto-computed from live trades" style="${mismatch ? "outline:1px dashed currentColor;" : ""}">⚙ ${esc(s.label)}</span>`;
}

function pbCard(e) {
  const s = e.stats || {};
  return `
  <div class="card pb-card" data-id="${e.id}">
    <div class="pb-name">${esc(e.name)} ${statusPill(e.status)}</div>
    <div class="muted" style="font-size:12px;margin-top:2px">${esc(e.setup_type)}</div>
    <div style="margin-top:6px">${lifecycleBadge(e)}</div>
    <div class="pb-stats">
      <span class="muted">N<b>${s.n ?? 0}</b></span>
      <span class="muted">WR<b>${fmtPct(s.win_rate)}</b></span>
      <span class="muted">Exp<b class="${pnlCls(s.expectancy)}">${fmtR(s.expectancy)}</b></span>
      <span class="muted">Σ<b class="${pnlCls(s.total_r)}">${fmtR(s.total_r)}</b></span>
    </div>
    <canvas id="spark-${e.id}" height="36" style="width:100%;margin-top:10px"></canvas>
  </div>`;
}

function drawSparkline(canvasId, data) {
  const c = document.getElementById(canvasId);
  if (!c || data.length < 2) return;
  new Chart(c, {
    type: "line",
    data: { labels: data.map((_, i) => i), datasets: [{
      data, borderColor: data[data.length - 1] >= 0 ? CLR.green : CLR.red,
      borderWidth: 1.4, pointRadius: 0, fill: false, tension: 0.2,
    }]},
    options: { maintainAspectRatio: false, scales: { x: { display: false }, y: { display: false } },
               plugins: { tooltip: { enabled: false } } },
  });
}

/* ── detail view ── */
async function openDetail(id) {
  const e = await api.get(`/api/playbook/${id}`);
  const s = e.stats || {};
  const root = document.getElementById("pb-root");
  const section = (label, text) =>
    text ? `<div class="form-section">${label}</div><div style="white-space:pre-wrap;font-size:13.5px">${esc(text)}</div>` : "";

  root.innerHTML = `
  <button type="button" class="btn btn-ghost btn-sm" id="pb-back">‹ All setups</button>
  <div class="card mt">
    <div class="row" style="justify-content:space-between">
      <h2 style="margin:0;font-size:18px">${esc(e.name)} ${statusPill(e.status)} ${lifecycleBadge(e)}</h2>
      <div class="row">
        <button type="button" class="btn btn-sm" id="pb-edit">Edit</button>
        <button type="button" class="btn btn-danger btn-sm" id="pb-del">Delete</button>
      </div>
    </div>
    <div class="tiles mt">
      <div class="tile"><div class="label">Trades</div><div class="value">${s.n ?? 0}</div></div>
      <div class="tile"><div class="label">Win rate</div><div class="value">${fmtPct(s.win_rate)}</div>
        <div class="sub">last 20: ${fmtPct(s.last20_win_rate)}</div></div>
      <div class="tile"><div class="label">Expectancy</div><div class="value ${pnlCls(s.expectancy)}">${fmtR(s.expectancy)}</div>
        <div class="sub">last 20: ${fmtR(s.last20_expectancy)}</div></div>
      <div class="tile"><div class="label">Total R</div><div class="value ${pnlCls(s.total_r)}">${fmtR(s.total_r)}</div></div>
    </div>
    ${section("Thesis — why this works", e.thesis)}
    ${section("Market context", e.market_context)}
    <div class="form-section">Entry checklist <span class="muted" style="text-transform:none;letter-spacing:0">— tick before you click</span></div>
    <div class="checklist" id="pb-check">
      ${(e.entry_rules || []).map((r, i) => `
        <label><input type="checkbox" data-i="${i}"> <span>${esc(r)}</span></label>`).join("") || '<span class="muted">No rules written yet</span>'}
    </div>
    <div class="row mt">
      <span class="pill pill-muted" id="pb-check-state">0 / ${(e.entry_rules || []).length}</span>
      <button type="button" class="btn btn-ghost btn-sm" id="pb-check-reset">Reset</button>
    </div>
    ${section("Exit rules", e.exit_rules)}
    ${section("Invalidation — when the idea is wrong", e.invalidation)}
    ${section("Risk guidance", e.risk_guidance)}
    ${e.rule_version_info ? `
      <div class="form-section">Rule version</div>
      <div class="mono" style="font-size:12.5px">${esc(e.rule_version_info.version)} · ${esc(e.rule_version_info.status)} ·
      ${esc(e.rule_version_info.hypothesis || "")}</div>` : ""}
    <div class="form-section">Example charts</div>
    <div class="shots" id="pb-shots">${pbShotsHtml(e.attachments)}</div>
    <div class="row mt">
      <label class="btn btn-sm">＋ Add example<input type="file" accept="image/png,image/jpeg,image/webp" style="display:none" id="pb-upload"></label>
    </div>
    ${e.lessons && e.lessons.length ? `
      <div class="form-section">Linked lessons</div>
      ${e.lessons.map((l) => `
        <div class="card lesson-card ${esc(l.status)} mt" style="margin-top:8px">
          <div class="lesson-title">${esc(l.title)} <span class="pill pill-muted">${esc(l.status)}</span></div>
          <div class="lesson-body">${esc(l.body)}</div>
        </div>`).join("")}` : ""}
  </div>`;

  document.getElementById("pb-back").addEventListener("click", loadGrid);
  document.getElementById("pb-edit").addEventListener("click", () => openPbForm(e));
  document.getElementById("pb-del").addEventListener("click", async () => {
    if (!confirm(`Delete setup "${e.name}"? Trades keep their setup tag; only the playbook entry is removed.`)) return;
    await api.del(`/api/playbook/${id}`);
    toast("Setup deleted");
    loadGrid();
  });

  const boxes = () => [...document.querySelectorAll("#pb-check input")];
  document.getElementById("pb-check").addEventListener("change", () => {
    const done = boxes().filter((b) => b.checked).length;
    boxes().forEach((b) => b.closest("label").classList.toggle("done", b.checked));
    const pill = document.getElementById("pb-check-state");
    pill.textContent = `${done} / ${boxes().length}`;
    pill.className = "pill " + (done === boxes().length && done > 0 ? "pill-green" : "pill-muted");
    if (done === boxes().length && done > 0) toast("Checklist complete — take the trade if it's still there ✓");
  });
  document.getElementById("pb-check-reset").addEventListener("click", () => {
    boxes().forEach((b) => { b.checked = false; b.closest("label").classList.remove("done"); });
    document.getElementById("pb-check-state").textContent = `0 / ${boxes().length}`;
    document.getElementById("pb-check-state").className = "pill pill-muted";
  });

  document.getElementById("pb-upload").addEventListener("change", async (ev) => {
    const file = ev.target.files[0];
    if (!file) return;
    try {
      await api.upload(`/api/playbook/${id}/screenshots`, file);
      const fresh = await api.get(`/api/playbook/${id}`);
      document.getElementById("pb-shots").innerHTML = pbShotsHtml(fresh.attachments);
      bindPbShots(id);
      toast("Example added");
    } catch (err) { toast(err.message, "err"); }
  });
  bindPbShots(id);
}

function pbShotsHtml(atts) {
  if (!atts || !atts.length) return `<span class="muted" style="font-size:12px">Add annotated Bookmap screenshots of textbook occurrences</span>`;
  return atts.map((a) => `
    <span class="shot" data-aid="${a.id}">
      <img src="/screenshots/${esc(a.filename)}" alt="">
      <button type="button" class="shot-del" title="Remove">✕</button>
    </span>`).join("");
}

function bindPbShots(id) {
  document.querySelectorAll("#pb-shots .shot").forEach((el) => {
    el.querySelector("img").addEventListener("click", () => lightbox(el.querySelector("img").src));
    el.querySelector(".shot-del").addEventListener("click", async (ev) => {
      ev.stopPropagation();
      await api.del(`/api/screenshots/${el.dataset.aid}`);
      el.remove();
    });
  });
}

/* ── create / edit form ── */
function openPbForm(e) {
  const isEdit = !!e;
  e = e || {};
  const modal = openModal(`
    <h2>${isEdit ? `Edit ${esc(e.name)}` : "New playbook setup"}</h2>
    <form id="pb-form">
      <div class="form-grid">
        <label class="field span-2">Name <input name="name" value="${esc(e.name || "")}" required placeholder="e.g. Absorption fade at PDL"></label>
        <label class="field">Setup tag
          <input name="setup_type" list="dl-pbsetup" value="${esc(e.setup_type || "")}" required placeholder="links journal trades">
          <datalist id="dl-pbsetup">${META.setup_types.map((s) => `<option value="${esc(s)}">`).join("")}</datalist>
        </label>
        <label class="field">Status
          <select name="status">${options(["testing", "active", "retired"], e.status || "testing", null)}</select>
        </label>
        <label class="field span-4">Thesis — why does this make money? <textarea name="thesis">${esc(e.thesis || "")}</textarea></label>
        <label class="field span-4">Market context — when does it work? <textarea name="market_context">${esc(e.market_context || "")}</textarea></label>
        <label class="field span-4">Entry rules — one per line <textarea name="entry_rules" rows="6">${esc((e.entry_rules || []).join("\n"))}</textarea></label>
        <label class="field span-2">Exit rules <textarea name="exit_rules">${esc(e.exit_rules || "")}</textarea></label>
        <label class="field span-2">Invalidation <textarea name="invalidation">${esc(e.invalidation || "")}</textarea></label>
        <label class="field span-2">Risk guidance <textarea name="risk_guidance">${esc(e.risk_guidance || "")}</textarea></label>
        <label class="field span-2">Rule version <input name="rule_version" value="${esc(e.rule_version || "")}" placeholder="e.g. v1.1 (optional)"></label>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn" id="pbf-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Save" : "Create"}</button>
      </div>
    </form>`);

  modal.querySelector("#pbf-cancel").addEventListener("click", closeModal);
  modal.querySelector("#pb-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.target;
    const payload = {
      name: f.name.value.trim(),
      setup_type: f.setup_type.value.trim(),
      status: f.status.value,
      thesis: f.thesis.value,
      market_context: f.market_context.value,
      entry_rules: f.entry_rules.value.split("\n").map((s) => s.trim()).filter(Boolean),
      exit_rules: f.exit_rules.value,
      invalidation: f.invalidation.value,
      risk_guidance: f.risk_guidance.value,
      rule_version: f.rule_version.value.trim() || null,
    };
    try {
      if (isEdit) {
        await api.put(`/api/playbook/${e.id}`, payload);
        toast("Setup saved");
        closeModal();
        openDetail(e.id);
      } else {
        const created = await api.post("/api/playbook", payload);
        toast("Setup created");
        closeModal();
        openDetail(created.id);
      }
    } catch (err) {
      toast(err.message, "err", 6000);
    }
  });
}
