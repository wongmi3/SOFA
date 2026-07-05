/* analysis.js — performance breakdowns + pre-trade score correlation */

let META = null;
const A = {
  trade_type: "live",
  date_from: "",
  date_to: "",
  dims: [
    ["setup_type", "By setup"],
    ["session", "By session"],
    ["direction", "By direction"],
    ["emotional_state", "By emotion"],
    ["mistake", "By mistake"],
    ["root_cause", "By root cause"],
    ["dow", "By day of week"],
    ["hour", "By hour"],
  ],
  charts: {},
};

document.addEventListener("DOMContentLoaded", async () => {
  META = await loadMeta();
  document.querySelectorAll("#type-toggle button").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll("#type-toggle button").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      A.trade_type = b.dataset.v;
      loadAll();
    })
  );
  renderSkeleton();
  loadAll();
});

function filterQS() {
  return { trade_type: A.trade_type, date_from: A.date_from, date_to: A.date_to };
}

function renderSkeleton() {
  document.getElementById("an-root").innerHTML = `
    <div class="filter-bar">
      <label class="field">From <input type="date" id="an-from" value="${A.date_from}"></label>
      <label class="field">To <input type="date" id="an-to" value="${A.date_to}"></label>
      <button type="button" class="btn btn-ghost btn-sm" id="an-clear">Clear</button>
    </div>
    <div class="grid" style="grid-template-columns: 1fr 1fr">
      ${A.dims.map(([key, label]) => `
        <div class="card" id="bd-${key}">
          <h3>${label}</h3>
          <div id="bd-body-${key}"></div>
        </div>`).join("")}
      <div class="card" style="grid-column: 1 / -1" id="ht-card">
        <h3>Hold-time discipline — are you holding losers longer than winners?</h3>
        <div id="ht-body"></div>
      </div>
      <div class="card" style="grid-column: 1 / -1">
        <h3>Pre-trade score vs outcome — is the checker predictive?</h3>
        <div class="two-col">
          <div class="chart-box"><canvas id="sc-buckets"></canvas></div>
          <div class="chart-box"><canvas id="sc-scatter"></canvas></div>
        </div>
        <div class="muted mt" style="font-size:12.5px" id="sc-note"></div>
      </div>
    </div>`;
  document.getElementById("an-from").addEventListener("change", (e) => { A.date_from = e.target.value; loadAll(); });
  document.getElementById("an-to").addEventListener("change", (e) => { A.date_to = e.target.value; loadAll(); });
  document.getElementById("an-clear").addEventListener("click", () => {
    A.date_from = A.date_to = "";
    document.getElementById("an-from").value = "";
    document.getElementById("an-to").value = "";
    loadAll();
  });
}

function loadAll() {
  for (const [key] of A.dims) loadBreakdown(key);
  loadHoldTime();
  loadScore();
}

/* ── hold-time discipline (from the Gamma-Magnet terminal) ── */
async function loadHoldTime() {
  const box = document.getElementById("ht-body");
  const h = await api.get(`/api/stats/hold-time${qs(filterQS())}`);
  A.charts["ht-scatter"]?.destroy();
  if (!h.n) {
    box.innerHTML = `<div class="muted" style="font-size:12.5px">No closed trades with exit times yet — log exit timestamps to unlock this.</div>`;
    return;
  }
  const fmtMin = (v) => (v == null ? "—" : v < 90 ? `${v.toFixed(1)} min` : `${(v / 60).toFixed(1)} h`);
  box.innerHTML = `
    ${h.discipline_failure ? `
      <div class="pill pill-red" style="width:100%;justify-content:center;padding:8px;margin-bottom:12px;white-space:normal">
        ⏱ TIME-EXIT DISCIPLINE FAILURE — avg losing hold (${fmtMin(h.avg_loss_hold)}) is longer than avg winning hold
        (${fmtMin(h.avg_win_hold)}). You are holding losers longer than winners.</div>` : ""}
    <div class="two-col">
      <div class="tiles" style="grid-template-columns:repeat(3,1fr);align-content:start">
        <div class="tile"><div class="label">Avg win hold</div><div class="value pos" style="font-size:18px">${fmtMin(h.avg_win_hold)}</div></div>
        <div class="tile"><div class="label">Avg loss hold</div><div class="value ${h.discipline_failure ? "neg" : ""}" style="font-size:18px">${fmtMin(h.avg_loss_hold)}</div></div>
        <div class="tile"><div class="label">Median hold</div><div class="value" style="font-size:18px">${fmtMin(h.median_hold)}</div></div>
      </div>
      <div class="chart-box" style="height:220px"><canvas id="ht-scatter"></canvas></div>
    </div>`;
  A.charts["ht-scatter"] = new Chart(document.getElementById("ht-scatter"), {
    type: "scatter",
    data: { datasets: [{
      data: h.points.map(([hold, r]) => ({ x: hold, y: r })),
      backgroundColor: h.points.map(([, r]) => (r >= 0 ? CLR.green : CLR.red)),
      pointRadius: 3,
    }]},
    options: {
      maintainAspectRatio: false,
      scales: {
        x: { title: { display: true, text: "hold time (min)" }, type: "logarithmic" },
        y: { title: { display: true, text: "R multiple" } },
      },
    },
  });
}

/* ── breakdown tables ── */
async function loadBreakdown(key) {
  const body = document.getElementById(`bd-body-${key}`);
  try {
    const rows = await api.get(`/api/stats/breakdown${qs({ by: key, ...filterQS() })}`);
    if (!rows.length) {
      body.innerHTML = `<div class="muted" style="font-size:12.5px">No data</div>`;
      return;
    }
    const maxAbs = Math.max(...rows.map((r) => Math.abs(r.expectancy ?? 0)), 0.001);
    body.innerHTML = `<table class="tbl">
      <thead><tr><th></th><th class="num">N</th><th class="num">WR</th><th class="num">Exp</th><th style="width:34%"></th></tr></thead>
      <tbody>${rows.map((r) => {
        const exp = r.expectancy ?? 0;
        const w = Math.min(100, (Math.abs(exp) / maxAbs) * 100);
        return `<tr>
          <td>${esc(r.value)}</td>
          <td class="num muted">${r.n}</td>
          <td class="num">${fmtPct(r.win_rate)}</td>
          <td class="num ${pnlCls(exp)}">${fmtR(exp)}</td>
          <td><div style="height:8px;border-radius:4px;width:${w}%;background:${exp >= 0 ? CLR.green : CLR.red};opacity:.7"></div></td>
        </tr>`;
      }).join("")}</tbody></table>`;
  } catch (e) {
    body.innerHTML = `<div class="muted">${esc(e.message)}</div>`;
  }
}

/* ── score correlation ── */
async function loadScore() {
  const data = await api.get(`/api/stats/score-correlation${qs(filterQS())}`);
  const note = document.getElementById("sc-note");
  for (const id of ["sc-buckets", "sc-scatter"]) A.charts[id]?.destroy();

  if (!data.buckets.length) {
    note.textContent = "No trades with a pre-trade score yet — score your setups before entry and log the number with each trade.";
    return;
  }
  note.textContent = "If the checker works, expectancy should rise with score — consider skipping anything below your threshold.";

  A.charts["sc-buckets"] = new Chart(document.getElementById("sc-buckets"), {
    type: "bar",
    data: {
      labels: data.buckets.map((b) => `${b.label} (n=${b.n})`),
      datasets: [{
        label: "Expectancy (R)",
        data: data.buckets.map((b) => b.expectancy),
        backgroundColor: data.buckets.map((b) => ((b.expectancy ?? 0) >= 0 ? CLR.greenDim : CLR.redDim)),
        borderColor: data.buckets.map((b) => ((b.expectancy ?? 0) >= 0 ? CLR.green : CLR.red)),
        borderWidth: 1.5,
      }],
    },
    options: {
      maintainAspectRatio: false,
      scales: { y: { ticks: { callback: (v) => v + "R" } } },
      plugins: { tooltip: { callbacks: {
        label: (c) => `exp ${fmtR(c.parsed.y)} · WR ${fmtPct(data.buckets[c.dataIndex].win_rate)}`,
      } } },
    },
  });

  A.charts["sc-scatter"] = new Chart(document.getElementById("sc-scatter"), {
    type: "scatter",
    data: {
      datasets: [{
        data: data.points.map(([s, r]) => ({ x: s, y: r })),
        backgroundColor: data.points.map(([, r]) => (r >= 0 ? CLR.green : CLR.red)),
        pointRadius: 3,
      }],
    },
    options: {
      maintainAspectRatio: false,
      scales: {
        x: { title: { display: true, text: "pre-trade score" }, min: 0, max: 10 },
        y: { title: { display: true, text: "R multiple" } },
      },
    },
  });
}
