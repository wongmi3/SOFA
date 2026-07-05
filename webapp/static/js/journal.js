/* journal.js — trade list, filters, detail drawer, entry/edit form */

let META = null;
const state = {
  filters: { trade_type: "live", date_from: "", date_to: "", setup_type: "", session: "", outcome: "", mistake: "" },
  limit: 100,
  offset: 0,
};

document.addEventListener("DOMContentLoaded", async () => {
  META = await loadMeta();
  renderFilters();
  document.getElementById("jr-new").addEventListener("click", () => openTradeForm(null));
  await loadTrades();
});

/* ── filters ── */
function renderFilters() {
  const f = state.filters;
  document.getElementById("jr-filters").innerHTML = `
    <label class="field">Type
      <select name="trade_type">${options(["live", "backtest", "sim"], f.trade_type, null)}</select>
    </label>
    <label class="field">From <input type="date" name="date_from" value="${f.date_from}"></label>
    <label class="field">To <input type="date" name="date_to" value="${f.date_to}"></label>
    <label class="field">Setup
      <select name="setup_type">${options(META.setup_types, f.setup_type, "All")}</select>
    </label>
    <label class="field">Session
      <select name="session">${options(META.sessions, f.session, "All")}</select>
    </label>
    <label class="field">Outcome
      <select name="outcome">${options(META.outcomes, f.outcome, "All")}</select>
    </label>
    <label class="field">Mistake
      <select name="mistake">${options(META.mistakes, f.mistake, "All")}</select>
    </label>
    <button type="button" class="btn btn-ghost btn-sm" id="jr-clear">Clear</button>`;
  document.querySelectorAll("#jr-filters select, #jr-filters input").forEach((el) =>
    el.addEventListener("change", () => {
      state.filters[el.name] = el.value;
      state.offset = 0;
      loadTrades();
    })
  );
  document.getElementById("jr-clear").addEventListener("click", () => {
    state.filters = { trade_type: "live", date_from: "", date_to: "", setup_type: "", session: "", outcome: "", mistake: "" };
    renderFilters();
    loadTrades();
  });
}

/* ── list ── */
async function loadTrades() {
  const list = document.getElementById("jr-list");
  try {
    const data = await api.get(`/api/trades${qs({ ...state.filters, limit: state.limit, offset: state.offset })}`);
    document.getElementById("jr-count").textContent =
      `${data.total} trade${data.total === 1 ? "" : "s"}${state.filters.trade_type !== "live" ? ` · ${state.filters.trade_type}` : ""}`;
    if (!data.trades.length) {
      list.innerHTML = `<div class="empty">No trades yet.<br>Log your first trade with <b>＋ New trade</b> — every trade you journal makes the system smarter.</div>`;
      return;
    }
    list.innerHTML = data.trades.map(tradeCard).join("");
    list.querySelectorAll(".trade-card").forEach((el) =>
      el.addEventListener("click", () => openDrawer(Number(el.dataset.id)))
    );
    if (data.total > state.offset + data.trades.length) {
      const more = document.createElement("button");
      more.className = "btn mt";
      more.textContent = `Load more (${data.total - state.offset - data.trades.length} left)`;
      more.addEventListener("click", async () => {
        state.limit += 100;
        await loadTrades();
      });
      list.appendChild(more);
    }
  } catch (e) {
    list.innerHTML = `<div class="empty">Failed to load: ${esc(e.message)}</div>`;
  }
}

function tradeCard(t) {
  const pnl = t.pnl_dollars;
  const shots = (t.attachments || []).length;
  return `
  <div class="trade-card" data-id="${t.id}">
    <div class="tc-left">
      <div class="tc-main">
        <span class="pill pill-${t.direction === "short" ? "short" : "long"}">${(t.direction || "?").toUpperCase()}</span>
        <span class="tc-title">${esc(t.instrument || "—")}</span>
        ${t.setup_type ? `<span class="pill pill-accent">${esc(t.setup_type)}</span>` : ""}
        ${stars(t.star_rating)}
        ${t.setup_rating ? `<span class="pill pill-muted" title="Setup rating">S:${esc(t.setup_rating)}</span>` : ""}
        ${t.execution_rating ? `<span class="pill pill-muted" title="Execution rating">E:${esc(t.execution_rating)}</span>` : ""}
      </div>
      <div class="tc-meta">
        <span>${esc((t.timestamp_entry || "").slice(0, 16))}</span>
        ${t.session ? `<span>${esc(t.session)}</span>` : ""}
        ${t.account ? `<span>${esc(t.account)}</span>` : ""}
        ${t.emotional_state ? `<span>☺ ${esc(t.emotional_state)}</span>` : ""}
        ${t.mistake && t.mistake !== "No Mistake" ? `<span class="neg">✗ ${esc(t.mistake)}</span>` : ""}
        ${shots ? `<span>🖼 ${shots}</span>` : ""}
      </div>
    </div>
    <div class="tc-pnl">
      <div class="money ${pnlCls(pnl ?? t.pnl_ticks)}">${pnl != null ? fmtMoney(pnl) : (t.pnl_ticks != null ? fmtNum(t.pnl_ticks, 1) + " t" : "—")}</div>
      <div class="r-badge ${pnlCls(t.r_multiple)}">${fmtR(t.r_multiple)}</div>
    </div>
  </div>`;
}

/* ── detail drawer ── */
async function openDrawer(id) {
  const t = await api.get(`/api/trades/${id}`);
  const root = document.getElementById("modal-root");
  const kv = (label, val, mono = true) =>
    val == null || val === "" ? "" : `<dt>${label}</dt><dd${mono ? "" : ' style="font-family:inherit"'}>${val}</dd>`;
  const reasons = (label, text) =>
    text ? `<div class="form-section">${label}</div><div style="white-space:pre-wrap;font-size:13px">${esc(text)}</div>` : "";

  root.innerHTML = `
  <div class="drawer-backdrop"></div>
  <div class="drawer">
    <div class="drawer-head">
      <h2>
        <span class="pill pill-${t.direction === "short" ? "short" : "long"}">${(t.direction || "?").toUpperCase()}</span>
        ${esc(t.instrument || "Trade")} · ${esc(t.setup_type || "")}
      </h2>
      <button type="button" class="btn btn-ghost" id="dr-close">✕</button>
    </div>
    <div class="row" style="justify-content:space-between">
      <div>
        <span class="${pnlCls(t.pnl_dollars ?? t.pnl_ticks)}" style="font-size:22px;font-family:var(--mono);font-weight:800">
          ${t.pnl_dollars != null ? fmtMoney(t.pnl_dollars) : "—"}</span>
        <span class="r-badge ${pnlCls(t.r_multiple)}" style="font-size:18px;margin-left:10px">${fmtR(t.r_multiple)}</span>
      </div>
      <div>${stars(t.star_rating)}</div>
    </div>
    <div class="form-section">Details</div>
    <dl class="kv">
      ${kv("Entry", `${esc(String(t.entry_price ?? "—"))} @ ${esc((t.timestamp_entry || "").slice(0, 16))}`)}
      ${kv("Exit", t.exit_price != null ? `${t.exit_price} @ ${esc((t.timestamp_exit || "").slice(0, 16))}` : null)}
      ${kv("Stop", t.stop_price)}
      ${kv("Take profit", t.take_profit_price)}
      ${kv("Contracts", t.contracts)}
      ${kv("Costs", t.commission || t.fees ? `$${(t.commission || 0) + (t.fees || 0)}` : null)}
      ${kv("PnL ticks", t.pnl_ticks)}
      ${kv("Outcome", t.outcome)}
      ${kv("Session", t.session, false)}
      ${kv("Account", esc(t.account), false)}
      ${kv("Pre-trade score", t.pre_trade_score != null ? `${t.pre_trade_score}/10` : null)}
      ${kv("Emotion", esc(t.emotional_state), false)}
      ${kv("Mistake", esc(t.mistake), false)}
      ${kv("Root cause", esc(t.root_cause), false)}
      ${kv("Setup / Execution", t.setup_rating || t.execution_rating ? `${t.setup_rating || "—"} / ${t.execution_rating || "—"}` : null)}
      ${kv("Rule version", esc(t.rule_version), false)}
    </dl>
    ${reasons("Entry reason", t.entry_reason)}
    ${reasons("Exit reason", t.exit_reason)}
    ${reasons("Review notes", t.review_notes)}
    <div class="form-section">Screenshots</div>
    <div class="shots" id="dr-shots">${shotsHtml(t.attachments)}</div>
    <div class="row mt">
      <label class="btn btn-sm">＋ Add screenshot<input type="file" accept="image/png,image/jpeg,image/webp" style="display:none" id="dr-upload"></label>
    </div>
    <div class="modal-foot">
      <span id="dr-ai-slot"></span>
      <button type="button" class="btn btn-danger" id="dr-del">Delete</button>
      <button type="button" class="btn btn-primary" id="dr-edit">Edit</button>
    </div>
  </div>`;

  const close = () => (root.innerHTML = "");
  root.querySelector(".drawer-backdrop").addEventListener("click", close);
  document.getElementById("dr-close").addEventListener("click", close);
  document.getElementById("dr-edit").addEventListener("click", () => { close(); openTradeForm(t); });
  document.getElementById("dr-del").addEventListener("click", async () => {
    if (!confirm("Delete this trade permanently?")) return;
    await api.del(`/api/trades/${id}`);
    toast("Trade deleted");
    close();
    loadTrades();
  });
  document.getElementById("dr-upload").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      await api.upload(`/api/trades/${id}/screenshots`, file);
      const fresh = await api.get(`/api/trades/${id}`);
      document.getElementById("dr-shots").innerHTML = shotsHtml(fresh.attachments);
      bindShots(id);
      toast("Screenshot added");
      loadTrades();
    } catch (err) { toast(err.message, "err"); }
  });
  bindShots(id);
  window.mountTradeAI?.(t);   // Phase 7 hook — no-op until the guru engine lands
}

function shotsHtml(atts) {
  if (!atts || !atts.length) return `<span class="muted" style="font-size:12px">None yet</span>`;
  return atts.map((a) => `
    <span class="shot" data-aid="${a.id}">
      <img src="/screenshots/${esc(a.filename)}" alt="">
      <button type="button" class="shot-del" title="Remove">✕</button>
    </span>`).join("");
}

function bindShots(tradeId) {
  document.querySelectorAll("#dr-shots .shot").forEach((el) => {
    el.querySelector("img").addEventListener("click", () => lightbox(el.querySelector("img").src));
    el.querySelector(".shot-del").addEventListener("click", async (e) => {
      e.stopPropagation();
      await api.del(`/api/screenshots/${el.dataset.aid}`);
      el.remove();
      toast("Screenshot removed");
      loadTrades();
    });
  });
}

/* ── entry / edit form ── */
function openTradeForm(t) {
  const isEdit = !!t;
  t = t || {};
  const dt = (s) => (s ? s.slice(0, 16).replace(" ", "T") : "");
  const num = (v) => (v == null ? "" : v);

  const modal = openModal(`
    <h2>${isEdit ? `Edit trade #${t.id}` : "New trade"}</h2>
    <form id="trade-form">
      <div class="form-section">Trade</div>
      <div class="form-grid">
        <label class="field">Instrument
          <input name="instrument" list="dl-instr" value="${esc(t.instrument || "")}" placeholder="NQ">
          <datalist id="dl-instr">${META.instruments.map((i) => `<option value="${esc(i)}">`).join("")}</datalist>
        </label>
        <label class="field">Account
          <input name="account" list="dl-acct" value="${esc(t.account || "")}" placeholder="e.g. Lucid 50K">
          <datalist id="dl-acct">${META.accounts.map((a) => `<option value="${esc(a)}">`).join("")}</datalist>
        </label>
        <label class="field">Setup
          <input name="setup_type" list="dl-setup" value="${esc(t.setup_type || "")}" placeholder="delta_divergence">
          <datalist id="dl-setup">${META.setup_types.map((s) => `<option value="${esc(s)}">`).join("")}</datalist>
        </label>
        <label class="field">Direction
          <select name="direction">${options(["long", "short"], t.direction || "long", null)}</select>
        </label>
        <label class="field span-2">Entry time
          <input type="datetime-local" name="timestamp_entry" value="${dt(t.timestamp_entry) || new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16)}" required>
        </label>
        <label class="field span-2">Exit time
          <input type="datetime-local" name="timestamp_exit" value="${dt(t.timestamp_exit)}">
        </label>
        <label class="field">Session
          <select name="session">${options(META.sessions, t.session || "", "—")}</select>
        </label>
        <label class="field">Type
          <select name="trade_type">${options(["live", "backtest", "sim"], t.trade_type || "live", null)}</select>
        </label>
      </div>

      <div class="form-section">Prices &amp; size</div>
      <div class="form-grid">
        <label class="field">Entry price <input type="number" step="any" name="entry_price" value="${num(t.entry_price)}" required></label>
        <label class="field">Exit price <input type="number" step="any" name="exit_price" value="${num(t.exit_price)}"></label>
        <label class="field">Stop loss <input type="number" step="any" name="stop_price" value="${num(t.stop_price)}"></label>
        <label class="field">Take profit <input type="number" step="any" name="take_profit_price" value="${num(t.take_profit_price)}"></label>
        <label class="field">Contracts <input type="number" min="1" name="contracts" value="${t.contracts || 1}"></label>
        <label class="field">Commission (RT) <input type="number" step="any" name="commission" value="${num(t.commission ?? 0)}"></label>
        <label class="field">Other fees <input type="number" step="any" name="fees" value="${num(t.fees ?? 0)}"></label>
      </div>

      <div class="form-section">Result <span class="muted" style="text-transform:none;letter-spacing:0">— leave blank to auto-compute from prices</span></div>
      <div class="form-grid">
        <label class="field">PnL ($) <input type="number" step="any" name="pnl_dollars" value="${num(t.pnl_dollars)}"></label>
        <label class="field">R multiple <input type="number" step="any" name="r_multiple" value="${num(t.r_multiple)}"></label>
        <label class="field">PnL (ticks) <input type="number" step="any" name="pnl_ticks" value="${num(t.pnl_ticks)}"></label>
        <label class="field">Outcome <select name="outcome">${options(META.outcomes, t.outcome || "", "auto")}</select></label>
      </div>

      <div class="form-section">Review</div>
      <div class="form-grid">
        <label class="field">Pre-trade score <input type="number" min="0" max="10" step="0.5" name="pre_trade_score" value="${num(t.pre_trade_score)}"></label>
        <label class="field">Emotion <select name="emotional_state">${options(META.emotions, t.emotional_state || "", "—")}</select></label>
        <label class="field">Setup rating <select name="setup_rating">${options(META.grades, t.setup_rating || "", "—")}</select></label>
        <label class="field">Execution rating <select name="execution_rating">${options(META.grades, t.execution_rating || "", "—")}</select></label>
        <label class="field">Rating (1–5★) <select name="star_rating">${options(["1", "2", "3", "4", "5"], t.star_rating ? String(t.star_rating) : "", "—")}</select></label>
        <label class="field">Mistake <select name="mistake">${options(META.mistakes, t.mistake || "No Mistake", null)}</select></label>
        <label class="field">Root cause <select name="root_cause">${options(META.root_causes, t.root_cause || "", "—")}</select></label>
        <label class="field">Rule version <input name="rule_version" value="${esc(t.rule_version || "v1.0")}"></label>
        <label class="field span-2">Entry reason <textarea name="entry_reason">${esc(t.entry_reason || "")}</textarea></label>
        <label class="field span-2">Exit reason <textarea name="exit_reason">${esc(t.exit_reason || "")}</textarea></label>
        <label class="field span-4">Review notes <textarea name="review_notes">${esc(t.review_notes || "")}</textarea></label>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn" id="tf-cancel">Cancel</button>
        <button type="submit" class="btn btn-primary">${isEdit ? "Save changes" : "Log trade"}</button>
      </div>
    </form>`);

  modal.querySelector("#tf-cancel").addEventListener("click", closeModal);
  modal.querySelector("#trade-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = formPayload(e.target);
    try {
      if (isEdit) {
        // send only changed fields so untouched derived values recompute server-side
        const diff = {};
        for (const [k, v] of Object.entries(payload)) {
          const orig = t[k];
          const same = (orig == null && (v === "" || v == null)) || String(orig ?? "") === String(v ?? "");
          if (!same) diff[k] = v === "" ? null : v;
        }
        if (Object.keys(diff).length === 0) { closeModal(); return; }
        await api.put(`/api/trades/${t.id}`, diff);
        toast("Trade updated");
      } else {
        for (const k of Object.keys(payload)) if (payload[k] === "") delete payload[k];
        await api.post("/api/trades", payload);
        toast("Trade logged ✓");
      }
      closeModal();
      loadTrades();
    } catch (err) {
      toast(err.message, "err", 6000);
    }
  });
}

/* ── AI trade review (guru engine) ── */
window.mountTradeAI = function (t) {
  if (!META || !META.ai.enabled) return;
  const slot = document.getElementById("dr-ai-slot");
  if (!slot) return;
  slot.innerHTML = `<button type="button" class="btn btn-sm" id="dr-ai-btn">✦ AI review</button>`;
  document.getElementById("dr-ai-btn").addEventListener("click", async () => {
    const btn = document.getElementById("dr-ai-btn");
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner"></span> Reviewing…`;
    try {
      const res = await api.post(`/api/ai/trade-review/${t.id}`);
      renderTradeAIResult(t, res.response, res.lessons_created || []);
    } catch (e) {
      toast(e.message, "err", 8000);
    } finally {
      btn.disabled = false;
      btn.textContent = "✦ AI review";
    }
  });
};

function renderTradeAIResult(t, r, lessonsCreated) {
  const drawer = document.querySelector(".drawer");
  if (!drawer) return;
  let box = document.getElementById("dr-ai-result");
  if (!box) {
    box = document.createElement("div");
    box.id = "dr-ai-result";
    drawer.querySelector(".modal-foot").before(box);
  }
  const mistakes = (r.mistakes_identified || []).filter((m) => m !== "No Mistake");
  box.innerHTML = `
    <div class="form-section">✦ Claude's review</div>
    <div style="white-space:pre-wrap;font-size:13px">${esc(r.assessment || "")}</div>
    ${(r.rule_adherence || []).length ? `<div class="mt">` + r.rule_adherence.map((ra) => `
      <div style="font-size:12.5px">${ra.followed ? '<span class="pos">✓</span>' : '<span class="neg">✗</span>'}
        ${esc(ra.rule)}${ra.comment ? ` — <span class="muted">${esc(ra.comment)}</span>` : ""}</div>`).join("") + `</div>` : ""}
    <div class="row mt">
      ${r.suggested_execution_rating && r.suggested_execution_rating !== t.execution_rating
        ? `<button type="button" class="btn btn-sm" id="ai-apply-rating">Apply execution rating: ${esc(r.suggested_execution_rating)}</button>` : ""}
      ${mistakes.length && mistakes[0] !== t.mistake
        ? `<button type="button" class="btn btn-sm" id="ai-apply-mistake">Apply mistake: ${esc(mistakes[0])}</button>` : ""}
      ${r.root_cause && r.root_cause !== t.root_cause
        ? `<button type="button" class="btn btn-sm" id="ai-apply-cause">Apply root cause: ${esc(r.root_cause)}</button>` : ""}
      ${lessonsCreated.length
        ? `<a class="pill pill-amber" href="/knowledge">✦ ${lessonsCreated.length} lesson${lessonsCreated.length > 1 ? "s" : ""} proposed — review</a>` : ""}
    </div>`;
  document.getElementById("ai-apply-rating")?.addEventListener("click", async (e) => {
    await api.put(`/api/trades/${t.id}`, { execution_rating: r.suggested_execution_rating });
    e.target.remove();
    toast("Execution rating updated");
    loadTrades();
  });
  document.getElementById("ai-apply-mistake")?.addEventListener("click", async (e) => {
    await api.put(`/api/trades/${t.id}`, { mistake: mistakes[0] });
    e.target.remove();
    toast("Mistake updated");
    loadTrades();
  });
  document.getElementById("ai-apply-cause")?.addEventListener("click", async (e) => {
    await api.put(`/api/trades/${t.id}`, { root_cause: r.root_cause });
    e.target.remove();
    toast("Root cause updated");
    loadTrades();
  });
}

function formPayload(form) {
  const numeric = new Set(["entry_price", "exit_price", "stop_price", "take_profit_price",
    "contracts", "commission", "fees", "pnl_dollars", "r_multiple", "pnl_ticks",
    "pre_trade_score", "star_rating"]);
  const payload = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    let v = el.value;
    if (numeric.has(el.name)) v = v === "" ? "" : Number(v);
    payload[el.name] = v;
  }
  return payload;
}
