/* api.js — fetch helpers, formatting, toast, modal, shared meta */

const api = {
  async _req(url, opts = {}) {
    const res = await fetch(url, opts);
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try {
        const body = await res.json();
        if (body.detail) msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      } catch (_) {}
      throw new Error(msg);
    }
    return res.status === 204 ? null : res.json();
  },
  get: (url) => api._req(url),
  post: (url, body) => api._req(url, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}),
  }),
  put: (url, body) => api._req(url, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}),
  }),
  del: (url) => api._req(url, { method: "DELETE" }),
  upload: (url, file, caption = "") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("caption", caption);
    return api._req(url, { method: "POST", body: fd });
  },
};

/* ── meta (fixed lists + AI status), cached per page load ── */
let _metaPromise = null;
function loadMeta() {
  if (!_metaPromise) {
    _metaPromise = api.get("/api/meta").then((m) => {
      const pill = document.getElementById("ai-pill");
      if (pill) {
        if (m.ai.enabled) {
          pill.textContent = "AI ✦ " + m.ai.model.replace("claude-", "");
          pill.className = "pill pill-accent";
        } else {
          pill.textContent = "AI off";
          pill.title = "Set ANTHROPIC_API_KEY and restart to enable the guru engine";
        }
      }
      return m;
    });
  }
  return _metaPromise;
}
document.addEventListener("DOMContentLoaded", loadMeta);

/* ── formatting ── */
const fmtMoney = (v) => {
  if (v == null || isNaN(v)) return "—";
  const sign = v < 0 ? "-" : v > 0 ? "+" : "";
  return `${sign}$${Math.abs(v).toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
};
const fmtR = (v) => (v == null || isNaN(v) ? "—" : `${v > 0 ? "+" : ""}${Number(v).toFixed(2)}R`);
const fmtPct = (v) => (v == null || isNaN(v) ? "—" : `${(v * 100).toFixed(1)}%`);
const fmtNum = (v, d = 2) => (v == null || isNaN(v) ? "—" : Number(v).toFixed(d));
const pnlCls = (v) => (v == null || isNaN(v) || v === 0 ? "flat" : v > 0 ? "pos" : "neg");
const stars = (n) =>
  n ? `<span class="stars">${"★".repeat(n)}<span class="off">${"★".repeat(5 - n)}</span></span>` : "";
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/* ── toast ── */
function toast(msg, type = "ok", ms = 3200) {
  const root = document.getElementById("toast-root");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  root.appendChild(el);
  setTimeout(() => el.remove(), ms);
}

/* ── modal ── */
function openModal(html) {
  const root = document.getElementById("modal-root");
  root.innerHTML = `<div class="modal-backdrop"><div class="modal">${html}</div></div>`;
  root.querySelector(".modal-backdrop").addEventListener("mousedown", (e) => {
    if (e.target === e.currentTarget) closeModal();
  });
  return root.querySelector(".modal");
}
function closeModal() {
  document.getElementById("modal-root").innerHTML = "";
}

/* ── lightbox for screenshots ── */
function lightbox(src) {
  const el = document.createElement("div");
  el.className = "lightbox";
  el.innerHTML = `<img src="${esc(src)}">`;
  el.addEventListener("click", () => el.remove());
  document.body.appendChild(el);
}

/* ── chart.js defaults (dark theme) ── */
if (window.Chart) {
  const css = getComputedStyle(document.documentElement);
  Chart.defaults.color = css.getPropertyValue("--muted").trim();
  Chart.defaults.borderColor = css.getPropertyValue("--border").trim();
  Chart.defaults.font.family = css.getPropertyValue("--mono").trim() || "monospace";
  Chart.defaults.font.size = 11;
  Chart.defaults.plugins.legend.display = false;
}
const CLR = {
  green: "#2fd47e", red: "#ff5d6c", accent: "#7c8cf8", amber: "#f5b445",
  greenDim: "rgba(47,212,126,0.25)", redDim: "rgba(255,93,108,0.25)", accentDim: "rgba(124,140,248,0.22)",
};

/* build <option> list */
const options = (list, selected = "", blank = "") =>
  (blank !== null ? `<option value="">${blank}</option>` : "") +
  list.map((v) => `<option value="${esc(v)}" ${v === selected ? "selected" : ""}>${esc(v)}</option>`).join("");

/* querystring from object, skipping empty values */
const qs = (obj) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(obj)) if (v !== "" && v != null) p.set(k, v);
  const s = p.toString();
  return s ? `?${s}` : "";
};
