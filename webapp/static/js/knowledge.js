/* knowledge.js — lessons lifecycle, AI reviews, rule versions */

let META = null;
const K = { tab: "lessons", filters: { status: "", category: "" } };

document.addEventListener("DOMContentLoaded", async () => {
  META = await loadMeta();
  renderActions();
  document.querySelectorAll("#kn-tabs .tab").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll("#kn-tabs .tab").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      K.tab = b.dataset.tab;
      renderTab();
    })
  );
  renderTab();
});

function renderActions() {
  const box = document.getElementById("kn-actions");
  box.innerHTML = `<button type="button" class="btn btn-primary" id="kn-new">＋ New lesson</button>`;
  if (META.ai.enabled) {
    box.innerHTML = `<button type="button" class="btn" id="kn-run">✦ Run weekly review</button>` + box.innerHTML;
    document.getElementById("kn-run").addEventListener("click", runWeeklyReview);
  }
  document.getElementById("kn-new").addEventListener("click", () => openLessonForm(null));
}

function renderTab() {
  if (K.tab === "lessons") loadLessons();
  else if (K.tab === "reviews") loadReviews();
  else loadRules();
}

/* ── Lessons tab ── */
async function loadLessons() {
  const root = document.getElementById("kn-root");
  const lessons = await api.get(`/api/lessons${qs(K.filters)}`);
  const filterBar = `
    <div class="filter-bar">
      <label class="field">Status
        <select id="kf-status">${options(["proposed", "hypothesis", "validated", "retired"], K.filters.status, "All")}</select>
      </label>
      <label class="field">Category
        <select id="kf-cat">${options(META.lesson_categories, K.filters.category, "All")}</select>
      </label>
    </div>`;
  if (!lessons.length) {
    root.innerHTML = filterBar + `<div class="empty">No lessons${K.filters.status || K.filters.category ? " match the filter" : " yet"}.<br>
      Lessons are how this system gains experience: write what the market taught you,<br>
      or let the AI propose lessons from your trades (✦ Run weekly review).</div>`;
  } else {
    root.innerHTML = filterBar + `<div class="grid">${lessons.map(lessonCard).join("")}</div>`;
    bindLessonActions(root, lessons);
  }
  document.getElementById("kf-status").addEventListener("change", (e) => { K.filters.status = e.target.value; loadLessons(); });
  document.getElementById("kf-cat").addEventListener("change", (e) => { K.filters.category = e.target.value; loadLessons(); });
}

function lessonCard(l) {
  const statusPill = {
    proposed: `<span class="pill pill-amber">✦ proposed</span>`,
    hypothesis: `<span class="pill pill-accent">hypothesis</span>`,
    validated: `<span class="pill pill-green">validated</span>`,
    retired: `<span class="pill pill-muted">retired</span>`,
  }[l.status] || "";
  const evidence = (l.linked_trade_ids || []).length
    ? `<span class="pill pill-muted" title="Evidence trades">#${l.linked_trade_ids.join(", #")}</span>` : "";
  const actions = {
    proposed: `<button type="button" class="btn btn-sm btn-primary" data-act="accept">Accept</button>
               <button type="button" class="btn btn-sm btn-danger" data-act="reject">Reject</button>`,
    hypothesis: `<button type="button" class="btn btn-sm" data-act="promote">↑ Promote to rule</button>
                 <button type="button" class="btn btn-sm" data-act="validate">✓ Mark validated</button>
                 <button type="button" class="btn btn-sm btn-ghost" data-act="retire">Retire</button>`,
    validated: `${l.rule_version ? "" : `<button type="button" class="btn btn-sm" data-act="promote">↑ Promote to rule</button>`}
                <button type="button" class="btn btn-sm btn-ghost" data-act="retire">Retire</button>`,
    retired: `<button type="button" class="btn btn-sm btn-ghost" data-act="delete">Delete</button>`,
  }[l.status] || "";
  return `
  <div class="card lesson-card ${esc(l.status)}" data-id="${l.id}">
    <div class="lesson-title">${esc(l.title)} ${statusPill}
      <span class="pill pill-muted">${esc(l.category)}</span>
      ${l.linked_setup ? `<span class="pill pill-muted">${esc(l.linked_setup)}</span>` : ""}
      ${l.rule_version ? `<span class="pill pill-green" title="Promoted to rule">${esc(l.rule_version)}</span>` : ""}
    </div>
    <div class="lesson-body">${esc(l.body)}</div>
    <div class="lesson-foot">
      ${actions}
      <button type="button" class="btn btn-sm btn-ghost" data-act="edit">Edit</button>
      ${evidence}
      <span class="muted" style="font-size:11px;margin-left:auto">${esc(l.source)} · ${esc((l.created_at || "").slice(0, 10))}</span>
    </div>
  </div>`;
}

function bindLessonActions(root, lessons) {
  root.querySelectorAll(".lesson-card [data-act]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const id = Number(btn.closest(".lesson-card").dataset.id);
      const lesson = lessons.find((l) => l.id === id);
      const act = btn.dataset.act;
      try {
        if (act === "accept") { await api.post(`/api/lessons/${id}/accept`); toast("Lesson accepted → hypothesis"); }
        else if (act === "reject") { await api.post(`/api/lessons/${id}/reject`); toast("Proposal rejected"); }
        else if (act === "validate") { await api.put(`/api/lessons/${id}`, { status: "validated" }); toast("Marked validated ✓"); }
        else if (act === "retire") { await api.put(`/api/lessons/${id}`, { status: "retired" }); toast("Lesson retired"); }
        else if (act === "delete") { if (!confirm("Delete this lesson permanently?")) return; await api.del(`/api/lessons/${id}`); toast("Deleted"); }
        else if (act === "edit") { openLessonForm(lesson); return; }
        else if (act === "promote") { openPromoteForm(lesson); return; }
        loadLessons();
      } catch (e) { toast(e.message, "err", 5000); }
    })
  );
}

function openLessonForm(l) {
  const isEdit = !!l;
  l = l || {};
  const modal = openModal(`
    <h2>${isEdit ? "Edit lesson" : "New lesson"}</h2>
    <form id="ls-form">
      <div class="form-grid">
        <label class="field span-4">Title <input name="title" value="${esc(l.title || "")}" required
          placeholder="e.g. Don't fade delta divergence in the first 5 min after the open"></label>
        <label class="field span-4">The lesson — what happened, why, and what to do differently
          <textarea name="body" rows="4" required>${esc(l.body || "")}</textarea></label>
        <label class="field">Category
          <select name="category">${options(META.lesson_categories, l.category || "execution", null)}</select></label>
        <label class="field">Linked setup
          <input name="linked_setup" list="dl-lsetup" value="${esc(l.linked_setup || "")}" placeholder="optional">
          <datalist id="dl-lsetup">${META.setup_types.map((s) => `<option value="${esc(s)}">`).join("")}</datalist></label>
        <label class="field span-2">Evidence trade IDs <input name="linked_trade_ids"
          value="${esc((l.linked_trade_ids || []).join(", "))}" placeholder="e.g. 12, 15, 23"></label>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn" id="ls-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Save" : "Add lesson"}</button>
      </div>
    </form>`);
  modal.querySelector("#ls-cancel").addEventListener("click", closeModal);
  modal.querySelector("#ls-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    const payload = {
      title: f.title.value.trim(),
      body: f.body.value.trim(),
      category: f.category.value,
      linked_setup: f.linked_setup.value.trim() || null,
      linked_trade_ids: f.linked_trade_ids.value.split(",").map((s) => parseInt(s, 10)).filter((n) => !isNaN(n)),
    };
    try {
      if (isEdit) await api.put(`/api/lessons/${l.id}`, payload);
      else await api.post("/api/lessons", payload);
      toast(isEdit ? "Lesson saved" : "Lesson added ✓");
      closeModal();
      loadLessons();
    } catch (err) { toast(err.message, "err", 6000); }
  });
}

async function openPromoteForm(l) {
  const rules = await api.get("/api/rules");
  const suggested = `v1.${rules.length}`;
  const modal = openModal(`
    <h2>Promote to rule — deploy this lesson as a live rule change</h2>
    <p class="muted" style="font-size:13px">Creates a new entry in <b>rule_versions</b> with status
      <i>testing</i>. Tag your next trades with this version, then let the 20-trade check decide
      if the change survives.</p>
    <form id="pr-form">
      <div class="form-grid">
        <label class="field">Version <input name="version" value="${suggested}" required></label>
        <label class="field span-3">Hypothesis
          <input name="hypothesis" value="${esc(l.title)}" required></label>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn" id="pr-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">Deploy rule</button>
      </div>
    </form>`);
  modal.querySelector("#pr-cancel").addEventListener("click", closeModal);
  modal.querySelector("#pr-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api.post(`/api/lessons/${l.id}/promote`, {
        version: e.target.version.value.trim(),
        hypothesis_override: e.target.hypothesis.value.trim(),
      });
      toast("Rule deployed — tag your next trades with it");
      closeModal();
      loadLessons();
    } catch (err) { toast(err.message, "err", 6000); }
  });
}

/* ── AI Reviews tab ── */
async function loadReviews() {
  const root = document.getElementById("kn-root");
  if (!META.ai.enabled) {
    root.innerHTML = `<div class="empty">The guru engine is offline.<br><br>
      <span class="mono">export ANTHROPIC_API_KEY="sk-ant-..."</span><br>
      then restart <span class="mono">python3 run_web.py</span> to enable AI reviews.<br><br>
      Manual fallback still works: <span class="mono">python3 monitor.py review</span> → paste into Claude.</div>`;
    return;
  }
  try {
    const reviews = await api.get("/api/ai/reviews");
    if (!reviews.length) {
      root.innerHTML = `<div class="empty">No AI reviews yet. Hit <b>✦ Run weekly review</b> after you've logged some live trades —<br>Claude will look for patterns and propose lessons.</div>`;
      return;
    }
    root.innerHTML = `<div class="grid">${reviews.map(reviewCard).join("")}</div>`;
    root.querySelectorAll("[data-rev]").forEach((el) =>
      el.addEventListener("click", () => {
        const body = document.getElementById(`rev-body-${el.dataset.rev}`);
        body.style.display = body.style.display === "none" ? "block" : "none";
      })
    );
  } catch (e) {
    root.innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }
}

function reviewCard(r) {
  const resp = r.response || {};
  const nLessons = (resp.lessons || []).length;
  return `
  <div class="card">
    <div class="row" style="justify-content:space-between;cursor:pointer" data-rev="${r.id}">
      <div>
        <span class="pill ${r.review_type === "weekly" ? "pill-accent" : "pill-muted"}">${esc(r.review_type)}</span>
        ${r.trade_id ? `<span class="pill pill-muted">trade #${r.trade_id}</span>` : ""}
        <b style="margin-left:6px">${esc((r.created_at || "").slice(0, 16))}</b>
      </div>
      <span class="muted">${nLessons ? `${nLessons} lesson${nLessons > 1 ? "s" : ""} proposed · ` : ""}${esc(r.model || "")}</span>
    </div>
    <div id="rev-body-${r.id}" style="display:none" class="mt">
      ${resp.summary ? `<div style="white-space:pre-wrap;font-size:13.5px">${esc(resp.summary)}</div>` : ""}
      ${resp.metrics_assessment ? `<div class="form-section">Metrics assessment</div><div style="white-space:pre-wrap;font-size:13px" class="muted">${esc(resp.metrics_assessment)}</div>` : ""}
      ${resp.assessment ? `<div style="white-space:pre-wrap;font-size:13.5px">${esc(resp.assessment)}</div>` : ""}
      ${(resp.rule_adherence || []).length ? `<div class="form-section">Rule adherence</div>` +
        resp.rule_adherence.map((ra) => `<div style="font-size:13px">${ra.followed ? "✓" : "✗"} ${esc(ra.rule)}${ra.comment ? ` — <span class="muted">${esc(ra.comment)}</span>` : ""}</div>`).join("") : ""}
      ${(resp.rule_change_suggestions || []).length ? `<div class="form-section">Rule change suggestions</div>` +
        resp.rule_change_suggestions.map((s) => `<div style="font-size:13px">• ${esc(s.description)} <span class="muted">${esc(s.expected_impact || "")}</span></div>`).join("") : ""}
    </div>
  </div>`;
}

async function runWeeklyReview() {
  const btn = document.getElementById("kn-run");
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span> Reviewing… (this can take a minute)`;
  try {
    const res = await api.post("/api/ai/weekly-review");
    const n = (res.lessons_created || []).length;
    toast(`Review complete — ${n} lesson${n === 1 ? "" : "s"} proposed`, "ok", 6000);
    K.tab = "lessons";
    document.querySelectorAll("#kn-tabs .tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === "lessons"));
    K.filters.status = "proposed";
    renderTab();
  } catch (e) {
    toast(e.message, "err", 8000);
  } finally {
    btn.disabled = false;
    btn.innerHTML = "✦ Run weekly review";
  }
}

/* ── Rules tab ── */
async function loadRules() {
  const root = document.getElementById("kn-root");
  const rules = await api.get("/api/rules");
  if (!rules.length) {
    root.innerHTML = `<div class="empty">No rule versions yet.<br>Promote a validated lesson to create your first tracked rule change.</div>`;
    return;
  }
  root.innerHTML = `<div class="card"><table class="tbl">
    <thead><tr><th>Version</th><th>Status</th><th>Hypothesis</th>
      <th class="num">BT WR</th><th class="num">BT Exp</th>
      <th class="num">Live WR</th><th class="num">Live Exp</th><th class="num">Live N</th><th>Deployed</th></tr></thead>
    <tbody>${rules.map((r) => `
      <tr>
        <td class="mono">${esc(r.version)}</td>
        <td>${statusPillRule(r.status)}</td>
        <td style="max-width:340px">${esc(r.hypothesis || "")}</td>
        <td class="num">${fmtPct(r.backtest_oos_wr)}</td>
        <td class="num">${r.backtest_oos_exp != null ? fmtR(r.backtest_oos_exp) : "—"}</td>
        <td class="num">${fmtPct(r.live_wr)}</td>
        <td class="num">${r.live_exp != null ? fmtR(r.live_exp) : "—"}</td>
        <td class="num">${r.live_n_trades ?? 0}</td>
        <td class="muted">${esc((r.deployed_at || "").slice(0, 10))}</td>
      </tr>`).join("")}</tbody></table></div>`;
}

function statusPillRule(s) {
  const cls = { active: "pill-green", testing: "pill-amber", retired: "pill-muted" }[s] || "pill-muted";
  return `<span class="pill ${cls}">${esc(s || "—")}</span>`;
}
