/** 实验室通用：内联 SVG 折线图与指标工具。 */
import { escapeHtml } from "./api.js";

const W = 640;
const H = 240;
const PAD = { l: 44, r: 16, t: 14, b: 28 };
const GRID_LINES = 4;
const PALETTE = ["#4493f8", "#3fb950", "#d29922", "#a371f7", "#f85149"];

export function seriesColor(i) {
  return PALETTE[i % PALETTE.length];
}

function bounds(series) {
  const ys = series.flatMap((s) => s.points.map((p) => p.y)).filter((v) => Number.isFinite(v));
  if (!ys.length) return null;
  let lo = Math.min(...ys);
  let hi = Math.max(...ys);
  if (hi - lo < 1e-6) {
    lo -= 0.01;
    hi += 0.01;
  }
  const pad = (hi - lo) * 0.12;
  return { lo: lo - pad, hi: hi + pad };
}

function xAt(i, n) {
  const inner = W - PAD.l - PAD.r;
  return PAD.l + (n <= 1 ? inner / 2 : (inner * i) / (n - 1));
}

function gridSvg(b, labels) {
  let out = "";
  for (let i = 0; i <= GRID_LINES; i += 1) {
    const v = b.lo + ((b.hi - b.lo) * i) / GRID_LINES;
    const y = PAD.t + (H - PAD.t - PAD.b) * (1 - i / GRID_LINES);
    out += `<line class="lab-grid" x1="${PAD.l}" x2="${W - PAD.r}" y1="${y}" y2="${y}"/>`;
    out += `<text class="lab-axis" x="${PAD.l - 6}" y="${y + 3}" text-anchor="end">${v.toFixed(3)}</text>`;
  }
  const n = labels.length;
  const step = Math.max(1, Math.ceil(n / 8));
  labels.forEach((lb, i) => {
    if (i % step) return;
    out += `<text class="lab-axis" x="${xAt(i, n)}" y="${H - 8}" text-anchor="middle">${escapeHtml(lb)}</text>`;
  });
  return out;
}

function seriesSvg(s, color, b, labels, idx) {
  const n = labels.length;
  const yOf = (v) => PAD.t + (H - PAD.t - PAD.b) * (1 - (v - b.lo) / (b.hi - b.lo));
  const pts = s.points
    .map((p) => ({ i: labels.indexOf(p.x), p }))
    .filter((o) => o.i >= 0 && Number.isFinite(o.p.y));
  if (!pts.length) return "";
  const coords = pts.map((o) => [xAt(o.i, n), yOf(o.p.y)]);
  const linePts = coords.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const baseY = (H - PAD.b).toFixed(1);
  const areaPts = `${coords[0][0].toFixed(1)},${baseY} ${linePts} ${coords[coords.length - 1][0].toFixed(1)},${baseY}`;
  const gradId = `labGrad_${idx}`;
  const dots = pts
    .map((o, k) => {
      const [cx, cy] = coords[k];
      const tip = `${s.name} @ ${o.p.x}: ${o.p.y.toFixed(4)}`;
      return `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="3.8" fill="${color}" stroke="#0d1117" stroke-width="1.5"><title>${escapeHtml(tip)}</title></circle>`;
    })
    .join("");
  return `<defs><linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0%" stop-color="${color}" stop-opacity="0.22"/><stop offset="100%" stop-color="${color}" stop-opacity="0.0"/>
  </linearGradient></defs>
  <polygon points="${areaPts}" fill="url(#${gradId})"/>
  <polyline fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" points="${linePts}"/>${dots}`;
}

function targetLineSvg(targetLine, b) {
  if (targetLine == null || !Number.isFinite(Number(targetLine))) return "";
  const t = Number(targetLine);
  if (t < b.lo || t > b.hi) return "";
  const y = PAD.t + (H - PAD.t - PAD.b) * (1 - (t - b.lo) / (b.hi - b.lo));
  return `<line x1="${PAD.l}" x2="${W - PAD.r}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}" stroke="#f85149" stroke-width="1.2" stroke-dasharray="5 4"/>
    <text class="lab-axis" x="${W - PAD.r - 4}" y="${(y - 4).toFixed(1)}" text-anchor="end" fill="#f85149">目标 ${t.toFixed(2)}</text>`;
}

function legendHtml(series) {
  return series
    .map((s, i) => `<span class="lab-legend-item"><i style="background:${seriesColor(i)}"></i>${escapeHtml(s.name)}</span>`)
    .join("");
}

/** series: [{name, points:[{x:string, y:number}]}]，返回 HTML 字符串。 */
export function renderLineChart(series, { targetLine = null } = {}) {
  const valid = (series || []).filter((s) => s.points && s.points.length);
  if (targetLine != null && Number.isFinite(Number(targetLine)) && valid.length) {
    valid.forEach((s) => s.points.forEach(() => {}));
  }
  const b = bounds(valid);
  if (!b) return `<div class="lab-empty">暂无趋势数据，请先运行评测</div>`;
  if (targetLine != null && Number.isFinite(Number(targetLine))) {
    const t = Number(targetLine);
    b.lo = Math.min(b.lo, t - 0.01);
    b.hi = Math.max(b.hi, t + 0.01);
  }
  const labels = [...new Set(valid.flatMap((s) => s.points.map((p) => p.x)))];
  const body = valid.map((s, i) => seriesSvg(s, seriesColor(i), b, labels, i)).join("");
  return `<div class="lab-legend">${legendHtml(valid)}</div>
    <svg class="lab-chart" viewBox="0 0 ${W} ${H}" role="img" preserveAspectRatio="xMidYMid meet">${gridSvg(b, labels)}${targetLineSvg(targetLine, b)}${body}</svg>`;
}

/** Δ 徽标：higherBetter 决定正负颜色。 */
export function deltaBadge(cur, base, { digits = 4, higherBetter = true, unit = "" } = {}) {
  if (cur == null || base == null || !Number.isFinite(Number(cur)) || !Number.isFinite(Number(base))) {
    return `<span class="lab-delta flat">基线缺失</span>`;
  }
  const d = Number(cur) - Number(base);
  if (Math.abs(d) < 1e-9) return `<span class="lab-delta flat">稳定</span>`;
  const good = higherBetter ? d > 0 : d < 0;
  const sign = d > 0 ? "+" : "";
  return `<span class="lab-delta ${good ? "up" : "down"}">${sign}${d.toFixed(digits)}${unit}</span>`;
}

export function pickMetric(metrics, ...names) {
  for (const n of names) {
    if (metrics && metrics[n] != null) return Number(metrics[n]);
  }
  return null;
}
