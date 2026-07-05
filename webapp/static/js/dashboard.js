/* dashboard.js — stat tiles, equity curve, PnL calendar, recent trades, lessons */

let META = null;
const D = {
  trade_type: "live",
  equityMode: "r",
  cal: (() => { const n = new Date(); return { y: n.getFullYear(), m: n.getMonth() + 1 }; })(),
  chart: null,
};

document.addEventListener("DOMContentLoaded", async () => {
  META = await loadMeta();
  document.querySelectorAll("#type-toggle button").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll("#type-toggle button").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      D.trade_type = b.dataset.v;
      refresh();
    })
  );
  renderSkeleton();
  refresh();
});

function renderSkeleton() {
  document.getElementById("dash-root").innerHTML = `
    <div class="tiles" id="d-tiles"></div>
    <div class="grid mt" style="grid-template-columns: 3fr 2fr">
      <div class="card">
        <div class="row" style="justify-content:space-between">
          <h3 style="margin:0">Equity curve</h3>
          <div class="seg" id="eq-mode">
            <button type="button" data-v="r" class="active">R</button>
            <button type="button" data-v="$">$</button>
          </div>
        </div>
        <div class="chart-box mt"><canvas id="eq-chart"></canvas></div>
      </div>
      <div class="card">
        <div class="cal-head">
          <button type="button" class="btn btn-ghost btn-sm" id="cal-prev">‹</button>
          <span class="cal-title" id="cal-title"></span>
          <button type="button" class="btn btn-ghost btn-sm" id="cal-next">›</button>
        </div>
        <div class="cal-grid" id="cal-grid"></div>
      </div>
    </div>
    <div class="two-col mt">
      <div class="card">
        <h3>Recent trades</h3>
        <div id="d-recent"></div>
      </div>
      <div class="grid" style="align-content:start">
        <div class="card" id="d-twenty"></div>
        <div class="card">
          <h3>Active lessons</h3>
          <div id="d-lessons"></div>
        </div>
        <div id="d-ai-nudge"></div>
      </div>
    </div>`;
  document.querySelectorAll("#eq-mode button").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll("#eq-mode button").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      D.equityMode = b.dataset.v;
      loadEquity();
    })
  );
  document.getElementById("cal-prev").addEventListener("click", () => shiftMonth(-1));
  document.getElementById("cal-next").addEventListener("click", () => shiftMonth(1));
}

function refresh() {
  loadTiles();
  loadEquity();
  loadCalendar();
  loadRecent();
  loadTwenty();
  loadLessons();
  window.mountDashAI?.();   // Phase 7 hook — weekly review nudge
}

/* ── weekly review nudge (guru engine) ── */
window.mountDashAI = async function () {
  if (!META || !META.ai.enabled) return;
  const box = document.getElementById("d-ai-nudge");
  if (!box) return;
  try {
    const s = await api.get("/api/ai/status");
    const last = s.last_weekly_review ? new Date(s.last_weekly_review.replace(" ", "T")) : null;
    const stale = !last || (Date.now() - last.getTime()) > 7 * 24 * 3600 * 1000;
    if (!stale) { box.innerHTML = ""; return; }
    box.innerHTML = `
      <div class="card" style="border-color:rgba(245,180,69,0.4)">
        <div class="row" style="justify-content:space-between">
          <span>✦ ${last ? "It's been over a week since your last AI review." : "Your guru engine hasn't reviewed any trades yet."}</span>
          <a class="btn btn-sm btn-primary" href="/knowledge">Run weekly review</a>
        </div>
      </div>`;
  } catch (_) { box.innerHTML = ""; }
};

/* ── tiles ── */
async function loadTiles() {
  const s = await api.get(`/api/stats/summary${qs({ trade_type: D.trade_type })}`);
  const sub = document.getElementById("dash-sub");
  const tiles = document.getElementById("d-tiles");
  if (!s.n) {
    sub.textContent = "No trades yet — log your first in the Journal";
    tiles.innerHTML = "";
    return;
  }
  sub.textContent = `${s.n} ${D.trade_type} trades · ${(s.first_trade || "").slice(0, 10)} → ${(s.last_trade || "").slice(0, 10)}`;
  const streak = s.current_streak && s.current_streak.n
    ? `${s.current_streak.n} ${s.current_streak.kind === "win" ? "wins" : "losses"}` : "—";
  const tile = (label, value, cls = "", sub2 = "") => `
    <div class="tile"><div class="label">${label}</div>
    <div class="value ${cls}">${value}</div>${sub2 ? `<div class="sub">${sub2}</div>` : ""}</div>`;
  tiles.innerHTML =
    tile("Net PnL", s.net_dollars != null ? fmtMoney(s.net_dollars) : "—", pnlCls(s.net_dollars)) +
    tile("Total R", fmtR(s.total_r), pnlCls(s.total_r)) +
    tile("Win rate", fmtPct(s.win_rate), "", `${s.wins}W / ${s.losses}L${s.scratches ? ` / ${s.scratches}S` : ""}`) +
    tile("Expectancy", fmtR(s.expectancy), pnlCls(s.expectancy),
         s.n < 30 ? `⚠ small sample (n=${s.n})` : "per trade") +
    tile("Profit factor", s.profit_factor != null ? fmtNum(s.profit_factor) : "—",
         s.profit_factor > 1 ? "pos" : "neg") +
    tile("Max drawdown", s.max_drawdown_r != null ? fmtR(-s.max_drawdown_r) : "—",
         s.max_drawdown_r > 0 ? "neg" : "", "peak-to-trough R") +
    tile("Avg win / loss", `${fmtNum(s.avg_win_r, 1)} / ${fmtNum(s.avg_loss_r, 1)}`, "", "R multiples") +
    tile("Streak", streak, s.current_streak?.kind === "win" ? "pos" : s.current_streak?.kind === "loss" ? "neg" : "",
         `max ${s.max_win_streak}W · ${s.max_loss_streak}L`);
}

/* ── equity curve ── */
async function loadEquity() {
  const e = await api.get(`/api/stats/equity${qs({ trade_type: D.trade_type })}`);
  const useDollars = D.equityMode === "$" && e.cum_dollars;
  const series = useDollars ? e.cum_dollars : e.cum_r;
  const last = series.length ? series[series.length - 1] : 0;
  const ctx = document.getElementById("eq-chart");
  if (D.chart) D.chart.destroy();
  D.chart = new Chart(ctx, {
    type: "line",
    data: {
      labels: e.timestamps.map((t) => t.slice(0, 10)),
      datasets: [{
        data: series,
        borderColor: last >= 0 ? CLR.green : CLR.red,
        backgroundColor: last >= 0 ? CLR.greenDim : CLR.redDim,
        fill: true, pointRadius: 0, borderWidth: 1.6, tension: 0.1,
      }],
    },
    options: {
      maintainAspectRatio: false,
      interaction: { intersect: false, mode: "index" },
      scales: {
        x: { ticks: { maxTicksLimit: 6, maxRotation: 0 }, grid: { display: false } },
        y: { ticks: { callback: (v) => (useDollars ? "$" + v.toLocaleString() : v + "R") } },
      },
      plugins: { tooltip: { callbacks: { label: (c) => (useDollars ? fmtMoney(c.parsed.y) : fmtR(c.parsed.y)) } } },
    },
  });
}

/* ── calendar ── */
function shiftMonth(d) {
  D.cal.m += d;
  if (D.cal.m < 1) { D.cal.m = 12; D.cal.y--; }
  if (D.cal.m > 12) { D.cal.m = 1; D.cal.y++; }
  loadCalendar();
}

async function loadCalendar() {
  const { y, m } = D.cal;
  const data = await api.get(`/api/stats/calendar${qs({ year: y, month: m, trade_type: D.trade_type })}`);
  document.getElementById("cal-title").textContent =
    new Date(y, m - 1, 1).toLocaleString("en", { month: "long", year: "numeric" });
  const first = new Date(y, m - 1, 1);
  const days = new Date(y, m, 0).getDate();
  const lead = (first.getDay() + 6) % 7; // Monday first
  let html = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((d) => `<div class="cal-dow">${d}</div>`).join("");
  for (let i = 0; i < lead; i++) html += `<div></div>`;
  for (let d = 1; d <= days; d++) {
    const key = `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const v = data[key];
    if (!v) { html += `<div class="cal-cell empty"><span>${d}</span></div>`; continue; }
    const basis = v.dollars != null ? v.dollars : v.r;
    const cls = basis > 0 ? "win" : basis < 0 ? "loss" : "";
    const label = v.dollars != null ? fmtMoney(v.dollars) : fmtR(v.r);
    html += `<div class="cal-cell ${cls}" title="${v.n} trades · ${label}">
      <span>${d}</span><span class="cal-pnl ${pnlCls(basis)}">${label}</span></div>`;
  }
  document.getElementById("cal-grid").innerHTML = html;
}

/* ── recent trades ── */
async function loadRecent() {
  const data = await api.get(`/api/trades${qs({ trade_type: D.trade_type, limit: 6 })}`);
  const box = document.getElementById("d-recent");
  if (!data.trades.length) {
    box.innerHTML = `<div class="empty">Nothing logged yet</div>`;
    return;
  }
  box.innerHTML = `<table class="tbl"><tbody>` + data.trades.map((t) => `
    <tr style="cursor:pointer" onclick="location.href='/journal'">
      <td>${esc((t.timestamp_entry || "").slice(5, 16))}</td>
      <td><span class="pill pill-${t.direction === "short" ? "short" : "long"}">${(t.direction || "?")[0].toUpperCase()}</span>
          ${esc(t.instrument || "")} <span class="muted">${esc(t.setup_type || "")}</span></td>
      <td class="num ${pnlCls(t.r_multiple)}">${fmtR(t.r_multiple)}</td>
      <td class="num ${pnlCls(t.pnl_dollars)}">${t.pnl_dollars != null ? fmtMoney(t.pnl_dollars) : ""}</td>
    </tr>`).join("") + `</tbody></table>`;
}

/* ── twenty-trade check ── */
async function loadTwenty() {
  const box = document.getElementById("d-twenty");
  const c = await api.get("/api/stats/twenty-check");
  if (!c.eligible && c.reason) {
    box.innerHTML = `<h3>20-trade check</h3><div class="muted" style="font-size:13px">${esc(c.reason)}</div>`;
    return;
  }
  const ok = c.verdict === "SCALE UP ELIGIBLE";
  box.innerHTML = `<h3>20-trade check</h3>
    <div class="row" style="justify-content:space-between">
      <span class="pill ${ok ? "pill-green" : "pill-amber"}">${esc(c.verdict)}</span>
      <span class="mono muted">WR ${fmtPct(c.win_rate)} · ${fmtR(c.expectancy)} · maxL ${c.max_consec_losses}</span>
    </div>`;
}

/* ── active lessons ── */
async function loadLessons() {
  const box = document.getElementById("d-lessons");
  try {
    const lessons = await api.get("/api/lessons");
    const active = lessons.filter((l) => l.status === "hypothesis" || l.status === "validated").slice(0, 5);
    const proposed = lessons.filter((l) => l.status === "proposed").length;
    if (!active.length && !proposed) {
      box.innerHTML = `<div class="muted" style="font-size:13px">No lessons yet — they accumulate from your reviews on the <a href="/knowledge">Knowledge</a> page.</div>`;
      return;
    }
    box.innerHTML =
      (proposed ? `<div class="mt" style="margin-top:0"><a href="/knowledge" class="pill pill-amber">✦ ${proposed} proposed lesson${proposed > 1 ? "s" : ""} awaiting review</a></div>` : "") +
      active.map((l) => `
        <div class="mt" style="margin-top:10px">
          <div style="font-weight:600;font-size:13px">${l.status === "validated" ? "✓" : "◌"} ${esc(l.title)}</div>
          <div class="muted" style="font-size:12px">${esc(l.category)}${l.linked_setup ? " · " + esc(l.linked_setup) : ""}</div>
        </div>`).join("");
  } catch (_) {
    box.innerHTML = `<div class="muted" style="font-size:13px">—</div>`;
  }
}
