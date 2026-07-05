/* today.js — daily loop: clocks, risk guardrails, session checklist,
   game plan builder (Claude vision), pre-trade advisor + position sizing */

let META = null;
const T = {
  levels: [],          // [{price, type, note}]
  plan: null,          // current game plan record
  todayKey: new Date().toISOString().slice(0, 10),
};

document.addEventListener("DOMContentLoaded", async () => {
  META = await loadMeta();
  startClocks();
  loadRisk();
  loadChecklist();
  await loadPlan();
  renderAdvisor();
  loadIdeas();
  renderEod();
  setInterval(loadRisk, 60_000);
});

/* ── end-of-day debrief ── */
function renderEod() {
  const box = document.getElementById("td-eod-body");
  box.innerHTML = META.ai.enabled
    ? `<div class="row">
        <button type="button" class="btn btn-primary" id="eod-run">✦ Run EOD debrief</button>
        <span class="muted" style="font-size:12.5px">After the close: plan adherence, process grade, best/worst decision, tomorrow's focus</span>
      </div><div id="eod-result"></div>`
    : `<span class="pill pill-muted">AI off — set ANTHROPIC_API_KEY to enable</span>`;
  document.getElementById("eod-run")?.addEventListener("click", runEod);
}

async function runEod() {
  const btn = document.getElementById("eod-run");
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span> Debriefing…`;
  try {
    const res = await api.post("/api/today/eod-review");
    const r = res.response || {};
    const gradeCls = { A: "pill-green", B: "pill-accent", C: "pill-amber", F: "pill-red" }[r.process_grade] || "pill-muted";
    document.getElementById("eod-result").innerHTML = `
      <div class="form-section">✦ Debrief</div>
      <div class="row">
        <span class="pill ${gradeCls}" style="font-size:14px;padding:5px 12px">Process: ${esc(r.process_grade || "?")}</span>
        ${(res.lessons_created || []).length ? `<a class="pill pill-amber" href="/knowledge">✦ ${res.lessons_created.length} lesson${res.lessons_created.length > 1 ? "s" : ""} proposed</a>` : ""}
      </div>
      <div class="mt" style="white-space:pre-wrap;font-size:13px">${esc(r.summary || "")}</div>
      <dl class="kv mt" style="grid-template-columns:150px 1fr">
        <dt>Plan adherence</dt><dd style="font-family:inherit">${esc(r.plan_adherence || "—")}</dd>
        <dt class="pos">Best decision</dt><dd style="font-family:inherit">${esc(r.best_decision || "—")}</dd>
        <dt class="neg">Worst decision</dt><dd style="font-family:inherit">${esc(r.worst_decision || "—")}</dd>
      </dl>
      ${r.tomorrow_focus ? `<div class="mt pill pill-accent" style="white-space:normal;width:100%;justify-content:center;padding:8px">🎯 Tomorrow: ${esc(r.tomorrow_focus)}</div>` : ""}`;
  } catch (e) {
    toast(e.message, "err", 6000);
  } finally {
    btn.disabled = false;
    btn.innerHTML = "✦ Run EOD debrief";
  }
}

/* ── clocks ── */
function startClocks() {
  const fmt = (tz) =>
    new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  const tick = () => {
    const now = new Date();
    document.getElementById("td-clock-hkt").textContent = "HKT " + fmt("Asia/Hong_Kong").format(now);
    document.getElementById("td-clock-et").textContent = "ET " + fmt("America/New_York").format(now);
    document.getElementById("td-date").textContent =
      now.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  };
  tick();
  setInterval(tick, 1000);
}

/* ── risk guardrails ── */
async function loadRisk() {
  const box = document.getElementById("td-risk");
  const r = await api.get("/api/today/risk");
  const pct = Math.min((r.loss_r_used / r.limit_r) * 100, 100);
  const barColor = pct >= 66 ? "var(--red)" : pct >= 33 ? "var(--amber)" : "var(--green)";
  let alert = "";
  if (r.status === "stop")
    alert = `<div class="pill pill-red" style="width:100%;justify-content:center;padding:8px">🛑 DAILY LOSS LIMIT HIT — stop trading, close everything</div>`;
  else if (r.status === "caution")
    alert = `<div class="pill pill-amber" style="width:100%;justify-content:center;padding:8px">⚠ ${fmtNum(r.loss_r_used, 1)}R drawn — one trade left before the ${r.limit_r}R limit</div>`;
  if (r.consecutive_losses >= r.consecutive_loss_break)
    alert += `<div class="pill pill-amber" style="width:100%;justify-content:center;padding:8px;margin-top:6px">⏸ ${r.consecutive_losses} losses in a row — take a 30-minute break</div>`;

  box.innerHTML = `<h3>Risk guardrails</h3>
    <div class="tiles" style="grid-template-columns:repeat(4,1fr)">
      <div class="tile"><div class="label">Day PnL</div><div class="value ${pnlCls(r.total_r)}">${fmtR(r.total_r)}</div></div>
      <div class="tile"><div class="label">Trades</div><div class="value">${r.n}</div></div>
      <div class="tile"><div class="label">Win rate</div><div class="value">${fmtPct(r.win_rate)}</div></div>
      <div class="tile"><div class="label">Consec. losses</div><div class="value ${r.consecutive_losses >= 2 ? "neg" : ""}">${r.consecutive_losses}</div></div>
    </div>
    <div class="mt">
      <div class="row" style="justify-content:space-between;font-size:11px;color:var(--muted)">
        <span>Daily loss limit</span><span class="mono">${fmtNum(r.loss_r_used, 1)} / ${r.limit_r} R</span>
      </div>
      <div style="height:6px;background:var(--surface-2);border-radius:3px;margin-top:4px">
        <div style="height:100%;width:${pct}%;border-radius:3px;background:${barColor};transition:width .3s"></div>
      </div>
    </div>
    ${alert ? `<div class="mt">${alert}</div>` : ""}`;
}

/* ── session checklist (ticks persist per-day in localStorage) ── */
async function loadChecklist() {
  const box = document.getElementById("td-checklist");
  const items = await api.get("/api/today/checklist");
  const key = `sofa-checklist-${T.todayKey}`;
  const saved = JSON.parse(localStorage.getItem(key) || "{}");
  box.innerHTML = `<h3>Session timeline</h3><div class="checklist">` +
    items.map((it, i) => `
      <label class="${saved[i] ? "done" : ""}">
        <input type="checkbox" data-i="${i}" ${saved[i] ? "checked" : ""}>
        <span><span class="pill pill-amber" style="margin-right:6px">${esc(it.time)}</span>${esc(it.text)}</span>
      </label>`).join("") +
    `</div><div class="muted mt" style="font-size:11px">Edit the timeline in config.py → TODAY_CHECKLIST</div>`;
  box.querySelectorAll("input").forEach((cb) =>
    cb.addEventListener("change", () => {
      saved[cb.dataset.i] = cb.checked;
      localStorage.setItem(key, JSON.stringify(saved));
      cb.closest("label").classList.toggle("done", cb.checked);
    })
  );
}

/* ── game plan ── */
async function loadPlan() {
  T.plan = await api.get("/api/today/gameplan");
  if (T.plan.exists) T.levels = T.plan.key_levels || [];
  renderPlanForm();
  if (T.plan.exists && T.plan.response) renderPlanResult(T.plan.response);
}

const LEVEL_TYPES = ["HVN", "LVN", "Iceberg", "Stop-cluster", "Other"];
const LEVEL_CLS = { HVN: "pill-amber", LVN: "pill-accent", Iceberg: "pill-green", "Stop-cluster": "pill-red", Other: "pill-muted" };

function renderPlanForm() {
  const p = T.plan.exists ? T.plan : {};
  const v = (k) => esc(p[k] ?? "");
  document.getElementById("td-plan-body").innerHTML = `
    <div class="form-grid">
      <label class="field">Instrument
        <input id="gp-instrument" list="dl-gp-instr" value="${v("instrument")}" placeholder="NQ">
        <datalist id="dl-gp-instr">${META.instruments.map((i) => `<option value="${esc(i)}">`).join("")}</datalist>
      </label>
      <label class="field">VIX <input id="gp-vix" value="${v("vix")}" placeholder="18.5"></label>
      <label class="field">Pre-market range <input id="gp-range" value="${v("premarket_range")}" placeholder="23880–23950"></label>
      <label class="field">Mental state (1–10) <input id="gp-mental" type="number" min="1" max="10" value="${p.mental_state ?? ""}"></label>
      <label class="field span-2">Overnight / macro <input id="gp-overnight" value="${v("overnight")}" placeholder="ES +0.4%, CPI at 20:30 HKT…"></label>
      <label class="field span-2">Key events today <input id="gp-events" value="${v("events")}" placeholder="FOMC minutes 02:00 HKT"></label>
      <label class="field span-2">Yesterday's close context <input id="gp-yesterday" value="${v("yesterday")}" placeholder="Rejected the 24000 HVN, closed weak"></label>
      <label class="field span-2">Anything affecting mindset <input id="gp-mindset" value="${v("mindset")}" placeholder="slept well, no distractions"></label>
    </div>

    <div class="form-section">Bookmap key levels <span class="muted" style="text-transform:none;letter-spacing:0">— type the EXACT prices you read from the axis</span></div>
    <div class="row">
      <input id="gp-lv-price" placeholder="23920" style="width:110px" >
      <select id="gp-lv-type" style="width:130px">${LEVEL_TYPES.map((t) => `<option>${t}</option>`).join("")}</select>
      <input id="gp-lv-note" placeholder="note (optional)" style="flex:1;min-width:100px">
      <button type="button" class="btn btn-sm" id="gp-lv-add">＋ Add level</button>
    </div>
    <div class="row mt" id="gp-levels"></div>

    <div class="form-section">Bookmap screenshot</div>
    <div class="shots" id="gp-shots">${gpShotsHtml()}</div>
    <div class="row mt">
      <label class="btn btn-sm">＋ Attach heatmap screenshot
        <input type="file" accept="image/png,image/jpeg,image/webp" style="display:none" id="gp-upload"></label>
      <span class="muted" style="font-size:11.5px">Claude reads the heatmap with vision — your typed prices override what it sees on the axis</span>
    </div>

    <div class="modal-foot" style="justify-content:flex-start">
      ${META.ai.enabled
        ? `<button type="button" class="btn btn-primary" id="gp-generate">✦ Generate game plan</button>`
        : `<span class="pill pill-muted">AI off — set ANTHROPIC_API_KEY to generate plans</span>`}
      <button type="button" class="btn" id="gp-save">Save draft</button>
      <span class="muted" style="font-size:11.5px" id="gp-status">${T.plan.exists ? "Saved plan for today" : "No plan saved yet"}</span>
    </div>
    <div id="gp-result"></div>`;

  renderLevels();
  document.getElementById("gp-lv-add").addEventListener("click", addLevel);
  document.getElementById("gp-lv-price").addEventListener("keydown", (e) => { if (e.key === "Enter") addLevel(); });
  document.getElementById("gp-lv-note").addEventListener("keydown", (e) => { if (e.key === "Enter") addLevel(); });
  document.getElementById("gp-save").addEventListener("click", async () => {
    await api.post("/api/today/gameplan", planPayload());
    toast("Game plan draft saved");
    document.getElementById("gp-status").textContent = "Saved plan for today";
  });
  document.getElementById("gp-generate")?.addEventListener("click", generatePlan);
  document.getElementById("gp-upload").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      await api.post("/api/today/gameplan", planPayload());   // plan row must exist first
      await api.upload("/api/today/gameplan/screenshots", file);
      T.plan = await api.get("/api/today/gameplan");
      document.getElementById("gp-shots").innerHTML = gpShotsHtml();
      bindGpShots();
      toast("Screenshot attached");
    } catch (err) { toast(err.message, "err"); }
  });
  bindGpShots();
}

function gpShotsHtml() {
  const atts = (T.plan && T.plan.attachments) || [];
  if (!atts.length) return `<span class="muted" style="font-size:12px">None attached</span>`;
  return atts.map((a) => `
    <span class="shot" data-aid="${a.id}">
      <img src="/screenshots/${esc(a.filename)}" alt="">
      <button type="button" class="shot-del" title="Remove">✕</button>
    </span>`).join("");
}

function bindGpShots() {
  document.querySelectorAll("#gp-shots .shot").forEach((el) => {
    el.querySelector("img").addEventListener("click", () => lightbox(el.querySelector("img").src));
    el.querySelector(".shot-del").addEventListener("click", async () => {
      await api.del(`/api/screenshots/${el.dataset.aid}`);
      el.remove();
    });
  });
}

function addLevel() {
  const price = document.getElementById("gp-lv-price").value.trim();
  if (!price) return;
  T.levels.push({ price, type: document.getElementById("gp-lv-type").value, note: document.getElementById("gp-lv-note").value.trim() });
  document.getElementById("gp-lv-price").value = "";
  document.getElementById("gp-lv-note").value = "";
  renderLevels();
}

function renderLevels() {
  const box = document.getElementById("gp-levels");
  if (!T.levels.length) { box.innerHTML = `<span class="muted" style="font-size:12px">No levels yet — HVN, LVN, icebergs, stop clusters</span>`; return; }
  box.innerHTML = T.levels.map((l, i) => `
    <span class="pill ${LEVEL_CLS[l.type] || "pill-muted"}" style="font-size:12px">
      <span class="mono">${esc(l.price)}</span>&nbsp;${esc(l.type)}${l.note ? ` · ${esc(l.note)}` : ""}
      <button type="button" class="btn-ghost" data-i="${i}" style="border:none;background:none;color:inherit;cursor:pointer;padding:0 0 0 4px">✕</button>
    </span>`).join("");
  box.querySelectorAll("button").forEach((b) =>
    b.addEventListener("click", () => { T.levels.splice(Number(b.dataset.i), 1); renderLevels(); }));
}

function planPayload() {
  return {
    instrument: document.getElementById("gp-instrument").value.trim(),
    key_levels: T.levels,
    vix: document.getElementById("gp-vix").value.trim(),
    premarket_range: document.getElementById("gp-range").value.trim(),
    overnight: document.getElementById("gp-overnight").value.trim(),
    events: document.getElementById("gp-events").value.trim(),
    yesterday: document.getElementById("gp-yesterday").value.trim(),
    mental_state: document.getElementById("gp-mental").value ? Number(document.getElementById("gp-mental").value) : null,
    mindset: document.getElementById("gp-mindset").value.trim(),
  };
}

async function generatePlan() {
  const mental = document.getElementById("gp-mental").value;
  if (mental && Number(mental) < 6 && !confirm(`Mental state ${mental}/10 is below 6 — the rule says skip today. Generate anyway?`)) return;
  const btn = document.getElementById("gp-generate");
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span> Building plan… (up to a minute)`;
  try {
    T.plan = await api.post("/api/today/gameplan/generate", planPayload());
    renderPlanResult(T.plan.response);
    toast("Game plan ready ✓", "ok", 5000);
  } catch (e) {
    toast(e.message, "err", 8000);
  } finally {
    btn.disabled = false;
    btn.innerHTML = "✦ Generate game plan";
  }
}

function renderPlanResult(r) {
  if (!r) return;
  const verdictCls = { GO: "pill-green", WAIT: "pill-amber", NO_TRADE: "pill-red" }[r.verdict] || "pill-muted";
  const biasCls = r.bias === "long" ? "pill-long" : r.bias === "short" ? "pill-short" : "pill-muted";
  document.getElementById("gp-result").innerHTML = `
    <div class="form-section">✦ Today's plan</div>
    <div class="row">
      <span class="pill ${verdictCls}" style="font-size:14px;padding:6px 14px">${esc(r.verdict)}</span>
      <span class="pill ${biasCls}">${esc((r.bias || "").toUpperCase())}</span>
      <span class="muted" style="font-size:12.5px">${esc(r.verdict_reason || "")}</span>
    </div>
    <div class="mt" style="white-space:pre-wrap;font-size:13px">${esc(r.heatmap_analysis || "")}</div>
    ${(r.key_levels || []).length ? `
      <div class="form-section">Key levels</div>
      <table class="tbl"><thead><tr><th>Price</th><th>Type</th><th>On touch</th><th></th></tr></thead><tbody>
        ${r.key_levels.map((l) => `<tr>
          <td class="mono">${esc(l.price)}</td>
          <td><span class="pill ${LEVEL_CLS[l.type] || "pill-muted"}">${esc(l.type)}</span></td>
          <td style="white-space:normal">${esc(l.expectation)}</td>
          <td>${l.high_conviction ? '<span class="pill pill-green">★ high conviction</span>' : ""}</td>
        </tr>`).join("")}</tbody></table>` : ""}
    ${(r.setups || []).length ? `
      <div class="form-section">Setup watchlist</div>
      ${r.setups.map((s) => `
        <div class="card mt" style="margin-top:8px;padding:12px 14px">
          <div class="row">
            <span class="pill ${s.direction === "short" ? "pill-short" : "pill-long"}">${esc(s.direction.toUpperCase())}</span>
            <b class="mono">${esc(s.level)}</b>
          </div>
          <div style="font-size:13px;margin-top:6px">Trigger: ${esc(s.trigger)}</div>
          <div style="font-size:13px" class="neg">Invalid: ${esc(s.invalidation)}</div>
        </div>`).join("")}` : ""}
    ${(r.playbook_flags || []).length ? `
      <div class="form-section">Lesson flags for today</div>
      ${r.playbook_flags.map((f) => `<div style="font-size:13px">✦ ${esc(f)}</div>`).join("")}` : ""}
    ${r.discipline_reminder ? `
      <div class="mt pill pill-amber" style="width:100%;justify-content:center;padding:8px;white-space:normal">
        ${esc(r.discipline_reminder)}</div>` : ""}`;
}

/* ── pre-trade advisor + sizing ── */
function renderAdvisor() {
  document.getElementById("td-advisor-body").innerHTML = `
    <div class="form-grid">
      <label class="field">Instrument
        <input id="id-instrument" list="dl-id-instr" placeholder="NQ">
        <datalist id="dl-id-instr">${META.instruments.map((i) => `<option value="${esc(i)}">`).join("")}</datalist>
      </label>
      <label class="field">Direction <select id="id-direction">${options(["long", "short"], "long", null)}</select></label>
      <label class="field">Setup
        <input id="id-setup" list="dl-id-setup" placeholder="stop_hunt_reversal">
        <datalist id="dl-id-setup">${META.setup_types.map((s) => `<option value="${esc(s)}">`).join("")}</datalist>
      </label>
      <label class="field">Conviction <select id="id-conviction">${options(["high", "medium", "low"], "medium", null)}</select></label>
      <label class="field">Entry <input id="id-entry" type="number" step="any"></label>
      <label class="field">Stop <input id="id-stop" type="number" step="any"></label>
      <label class="field">Target <input id="id-target" type="number" step="any"></label>
      <label class="field">1-min ATR <input id="id-atr" type="number" step="any" placeholder="e.g. 12.5"></label>
      <label class="field span-4">What the tape shows right now
        <textarea id="id-tape" rows="2" placeholder="Large bid absorbing at 23920, CVD turning positive, sellers exhausted…"></textarea></label>
    </div>

    <div class="form-section">Position size &amp; trade simulation</div>
    <div class="row">
      <label class="field" style="width:130px">Capital ($)
        <input id="id-capital" type="number" step="any" value="${localStorage.getItem("sofa-capital") || META.account_size}">
      </label>
      <label class="field" style="width:100px">Risk %
        <input id="id-riskpct" type="number" step="0.1" min="0.1" max="10" value="${localStorage.getItem("sofa-riskpct") || (META.risk_pct * 100)}">
      </label>
      <label class="field" style="width:140px">$ / point / unit
        <input id="id-ppp" type="number" step="any" value="1">
      </label>
      <span class="row" id="id-ppp-presets">
        <button type="button" class="btn btn-sm btn-ghost" data-v="1">Stock $1</button>
        ${Object.entries(META.point_values).map(([k, v]) => `<button type="button" class="btn btn-sm btn-ghost" data-v="${v}">${esc(k)} $${v}</button>`).join("")}
      </span>
    </div>
    <div class="tiles mt" style="grid-template-columns:repeat(4,1fr)" id="id-size-out"></div>
    <div class="mt" id="id-sim"></div>

    <div class="modal-foot" style="justify-content:flex-start">
      ${META.ai.enabled
        ? `<button type="button" class="btn btn-primary" id="id-grade">✦ Grade this idea</button>`
        : `<span class="pill pill-muted">AI off — sizing calculator still works</span>`}
    </div>
    <div id="id-result"></div>
    <div class="form-section">Today's graded ideas</div>
    <div id="id-history"><span class="muted" style="font-size:12.5px">None yet</span></div>`;

  ["id-entry", "id-stop", "id-target", "id-atr", "id-ppp", "id-capital", "id-riskpct"].forEach((id) =>
    document.getElementById(id).addEventListener("input", calcSize));
  document.getElementById("id-direction").addEventListener("change", calcSize);
  document.getElementById("id-capital").addEventListener("input", (e) => localStorage.setItem("sofa-capital", e.target.value));
  document.getElementById("id-riskpct").addEventListener("input", (e) => localStorage.setItem("sofa-riskpct", e.target.value));
  document.querySelectorAll("#id-ppp-presets button").forEach((b) =>
    b.addEventListener("click", () => { document.getElementById("id-ppp").value = b.dataset.v; calcSize(); }));
  document.getElementById("id-grade")?.addEventListener("click", gradeIdea);
  calcSize();
}

function calcSize() {
  const entry = parseFloat(document.getElementById("id-entry").value);
  const stop = parseFloat(document.getElementById("id-stop").value);
  const target = parseFloat(document.getElementById("id-target").value);
  const atr = parseFloat(document.getElementById("id-atr").value);
  const ppp = parseFloat(document.getElementById("id-ppp").value) || 1;
  const capital = parseFloat(document.getElementById("id-capital").value) || META.account_size;
  const riskPct = (parseFloat(document.getElementById("id-riskpct").value) || META.risk_pct * 100) / 100;
  const riskCap = capital * riskPct;

  const stopDist = !isNaN(entry) && !isNaN(stop) ? Math.abs(entry - stop) : (!isNaN(atr) ? atr * 0.5 : NaN);
  const contracts = !isNaN(stopDist) && stopDist > 0 ? Math.floor(riskCap / (stopDist * ppp)) : null;
  const nominal = contracts != null && !isNaN(entry) ? contracts * entry * ppp : null;
  const frenchStop = !isNaN(entry) && !isNaN(atr)
    ? (document.getElementById("id-direction").value === "short" ? entry + atr * 0.5 : entry - atr * 0.5) : null;
  const marginAlert = nominal != null && nominal > capital * 4;

  const tile = (label, val, cls = "", sub = "") =>
    `<div class="tile"><div class="label">${label}</div><div class="value ${cls}" style="font-size:18px">${val}</div>${sub ? `<div class="sub">${sub}</div>` : ""}</div>`;

  let nominalSub = "";
  if (nominal != null) nominalSub = marginAlert ? "⚠ > 4× capital" : "";
  else if (isNaN(entry)) nominalSub = "enter entry price";
  else if (contracts == null) nominalSub = "enter stop or ATR";

  document.getElementById("id-size-out").innerHTML =
    tile("Risk capital", fmtMoney(riskCap).replace("+", ""), "", `${(riskPct * 100).toFixed(1)}% of ${fmtMoney(capital).replace("+", "")}`) +
    tile("Size", contracts != null ? contracts : "—", marginAlert ? "neg" : "pos",
         contracts != null ? `risking ${fmtMoney(contracts * stopDist * ppp).replace("+", "")}` : "enter stop or ATR") +
    tile("French stop (0.5×ATR)", frenchStop != null ? frenchStop.toFixed(2) : "—", "",
         frenchStop != null ? "gamma-terminal style" : "enter entry + ATR") +
    tile("Nominal value", nominal != null ? fmtMoney(nominal).replace("+", "") : "—",
         marginAlert ? "neg" : "", nominalSub);

  renderSim(entry, stop, target, contracts, ppp);
}

/* Scenario simulation: $ P&L at the planned stop and at each R target */
function renderSim(entry, stop, target, contracts, ppp) {
  const box = document.getElementById("id-sim");
  if (isNaN(entry) || isNaN(stop) || contracts == null || contracts <= 0 || entry === stop) {
    box.innerHTML = `<span class="muted" style="font-size:12px">Enter entry, stop and size inputs to simulate outcomes at the stop and each target.</span>`;
    return;
  }
  const dir = document.getElementById("id-direction").value;
  const sign = dir === "short" ? -1 : 1;
  const riskPts = Math.abs(entry - stop);
  const dollars = (r) => r * riskPts * contracts * ppp;
  const price = (r) => entry + sign * riskPts * r;

  const rows = [{ label: "🛑 Stop hit", r: -1 }];
  for (const r of [1, 1.5, 2, 3]) rows.push({ label: `${r}R target`, r });
  let targetNote = "";
  if (!isNaN(target)) {
    const rT = (sign * (target - entry)) / riskPts;
    rows.push({ label: "🎯 Your target", r: rT, isTarget: true });
    rows.sort((a, b) => a.r - b.r);
    targetNote = `Planned R:R = <b class="${rT >= 1.5 ? "pos" : "neg"}">${rT.toFixed(2)} : 1</b>${rT < 1.5 ? " — below the 1.5:1 rule" : ""}`;
  }

  box.innerHTML = `
    <table class="tbl">
      <thead><tr><th>Scenario</th><th class="num">Price</th><th class="num">R</th><th class="num">P&amp;L ($)</th></tr></thead>
      <tbody>${rows.map((row) => `
        <tr${row.isTarget ? ' style="background:rgba(124,140,248,0.07)"' : ""}>
          <td>${row.label}${row.isTarget ? "" : ""}</td>
          <td class="num">${price(row.r).toFixed(2)}</td>
          <td class="num ${pnlCls(row.r)}">${fmtR(row.r)}</td>
          <td class="num ${pnlCls(row.r)}">${fmtMoney(dollars(row.r))}</td>
        </tr>`).join("")}
      </tbody>
    </table>
    <div class="muted mt" style="font-size:11.5px">${targetNote}${targetNote ? " · " : ""}Gross P&amp;L for ${contracts} unit${contracts === 1 ? "" : "s"} — commissions not included.</div>`;
}

function ideaPayload() {
  const num = (id) => { const v = document.getElementById(id).value; return v === "" ? null : Number(v); };
  return {
    instrument: document.getElementById("id-instrument").value.trim(),
    direction: document.getElementById("id-direction").value,
    entry_price: num("id-entry"),
    stop_price: num("id-stop"),
    target_price: num("id-target"),
    setup_type: document.getElementById("id-setup").value.trim(),
    conviction: document.getElementById("id-conviction").value,
    tape_read: document.getElementById("id-tape").value.trim(),
    atr: num("id-atr"),
  };
}

async function gradeIdea() {
  const btn = document.getElementById("id-grade");
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span> Grading…`;
  try {
    const idea = await api.post("/api/today/ideas/grade", ideaPayload());
    renderIdeaResult(idea);
    loadIdeas();
  } catch (e) {
    toast(e.message, "err", 8000);
  } finally {
    btn.disabled = false;
    btn.innerHTML = "✦ Grade this idea";
  }
}

function renderIdeaResult(idea) {
  const r = idea.response || {};
  const gradeCls = { "A+": "pill-green", B: "pill-accent", C: "pill-amber", "No-Trade": "pill-red" }[r.grade] || "pill-muted";
  const verdictCls = { GO: "pill-green", WAIT: "pill-amber", SKIP: "pill-red" }[r.verdict] || "pill-muted";
  document.getElementById("id-result").innerHTML = `
    <div class="form-section">✦ Claude's read</div>
    <div class="row">
      <span class="pill ${gradeCls}" style="font-size:14px;padding:5px 12px">Grade ${esc(r.grade || "?")}</span>
      <span class="pill ${verdictCls}" style="font-size:14px;padding:5px 12px">${esc(r.verdict || "?")}</span>
      <span class="pill pill-muted">size: ${esc(r.size_guidance || "—")}</span>
    </div>
    <div class="mt" style="font-size:13px;white-space:pre-wrap">${esc(r.reason || "")}</div>
    <div class="mt" style="font-size:13px;white-space:pre-wrap" class="muted">${esc(r.tape_assessment || "")}</div>
    <dl class="kv mt">
      <dt>Entry zone</dt><dd>${esc(r.entry_zone || "—")}</dd>
      <dt>Invalidation</dt><dd>${esc(r.invalidation || "—")}</dd>
      <dt>Target</dt><dd>${esc(r.target || "—")}</dd>
    </dl>
    ${r.playbook_flag ? `<div class="mt pill pill-amber" style="white-space:normal">✦ ${esc(r.playbook_flag)}</div>` : ""}
    <div class="row mt">
      ${r.verdict !== "SKIP" ? `<button type="button" class="btn btn-primary btn-sm" id="id-take" data-id="${idea.id}">Log as trade →</button>` : ""}
      <button type="button" class="btn btn-ghost btn-sm" id="id-skip" data-id="${idea.id}">Skipped it</button>
    </div>`;
  document.getElementById("id-take")?.addEventListener("click", () => takeIdea(idea.id));
  document.getElementById("id-skip")?.addEventListener("click", async () => {
    await api.post(`/api/today/ideas/${idea.id}/skip`);
    toast("Marked skipped");
    loadIdeas();
  });
}

async function takeIdea(iid) {
  try {
    const res = await api.post(`/api/today/ideas/${iid}/take`);
    toast(`Logged as trade #${res.trade_id} — complete exit & review in the Journal`, "ok", 6000);
    loadRisk();
    loadIdeas();
  } catch (e) { toast(e.message, "err"); }
}

async function loadIdeas() {
  const box = document.getElementById("id-history");
  const ideas = await api.get("/api/today/ideas");
  if (!ideas.length) { box.innerHTML = `<span class="muted" style="font-size:12.5px">None yet</span>`; return; }
  box.innerHTML = `<table class="tbl"><tbody>` + ideas.map((i) => `
    <tr>
      <td class="muted mono" style="font-size:11.5px">${esc((i.created_at || "").slice(11, 16))}</td>
      <td><span class="pill pill-${i.direction === "short" ? "short" : "long"}">${(i.direction || "?")[0].toUpperCase()}</span>
          ${esc(i.instrument || "")} <span class="muted">${esc(i.setup_type || "")}</span></td>
      <td class="mono">${i.entry_price ?? ""}</td>
      <td><span class="pill ${({ "A+": "pill-green", B: "pill-accent", C: "pill-amber", "No-Trade": "pill-red" })[i.grade] || "pill-muted"}">${esc(i.grade || "—")}</span></td>
      <td>${esc(i.verdict || "")}</td>
      <td class="muted">${i.status === "taken" ? `→ trade #${i.trade_id}` : esc(i.status)}</td>
    </tr>`).join("") + `</tbody></table>`;
}
