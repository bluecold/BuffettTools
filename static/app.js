"use strict";
const $ = s => document.querySelector(s);
const state = {
  results: [], errors: [], sortKey: "verdict", sortDir: -1,
  poller: null, resources: [], resKind: "", lastFocus: null, openTicker: null, compare: [], changes: null, scan: null,
};
let watchlist = [];
try { watchlist = JSON.parse(localStorage.getItem("buffett_watchlist") || "[]"); } catch (e) { watchlist = []; }
/* La lista vive en data/watchlist.json; el navegador guarda una copia por si el servidor no responde.
   SYNCED ausente = hay estrellas solo en el navegador (versión anterior o fallo al guardar): se suman al cargar. */
const SYNCED = "buffett_watchlist_synced";
let watchQueue = Promise.resolve(), watchPending = 0;
function store(key, value) {
  try { if (value == null) localStorage.removeItem(key); else localStorage.setItem(key, value); } catch (e) { /* navegador sin almacenamiento */ }
}
function isSynced() { try { return localStorage.getItem(SYNCED) === "1"; } catch (e) { return true; } }
function watchRequest(change) {
  const opts = change && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(change) };
  return fetch("/api/watchlist", opts || undefined).then(async x => {
    const d = await x.json();
    if (!x.ok) throw new Error(x.status === 404 ? "reinicia la app (iniciar.bat) para activar el guardado en archivo" : d.error);
    return d.tickers;
  });
}
function refreshWatchViews() { applyFilters(); renderWatch(); renderChanges(); }
/* De uno en uno y en orden; la respuesta solo se aplica si no hay más cambios esperando. */
function syncWatch(change) {
  store("buffett_watchlist", JSON.stringify(watchlist));
  watchPending++;
  watchQueue = watchQueue.then(() => watchRequest(change)).then(tickers => {
    $("#watchError").textContent = "";
    if (watchPending > 1) return;
    watchlist = tickers;
    store("buffett_watchlist", JSON.stringify(watchlist));
    store(SYNCED, "1");
    refreshWatchViews();
  }).catch(e => {
    store(SYNCED, null);
    $("#watchError").textContent = `No se pudo guardar en el archivo: ${e.message}. Las estrellas quedan por ahora solo en este navegador.`;
  }).finally(() => { watchPending--; });
  return watchQueue;
}
const loadWatch = () => syncWatch(!isSynced() && watchlist.length ? { add: watchlist } : null);

const fmt = (x, d = 2) => x == null || isNaN(x) ? "—" : Number(x).toLocaleString("es-ES", { maximumFractionDigits: d, minimumFractionDigits: d });
const fmtScore = s => s == null || isNaN(s) ? "—" : fmt(s, 1);
const pct = x => x == null || isNaN(x) ? "—" : (x * 100).toFixed(1).replace(".", ",") + "\u00a0%";
const moneyB = x => x == null ? "—" : (Math.abs(x) >= 1e9 ? (x / 1e9).toFixed(1).replace(".", ",") + "\u00a0mil\u00a0M$" : Math.abs(x) >= 1e6 ? (x / 1e6).toFixed(0) + "\u00a0M$" : fmt(x, 0));
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const scoreCls = s => s == null ? "lo" : s >= 70 ? "hi" : s >= 50 ? "mid" : "lo";

/* Antigüedad en días de calendario; las fechas del servidor vienen en hora local. */
const STALE_DAYS = 3, VERY_STALE_DAYS = 30;
function daysOld(iso, now = new Date()) {
  const d = new Date(iso || NaN);
  if (isNaN(d)) return null;
  const midnight = x => Date.UTC(x.getFullYear(), x.getMonth(), x.getDate());
  return Math.max(0, Math.round((midnight(now) - midnight(d)) / 864e5));
}
const agoText = n => n == null ? "fecha desconocida" : n === 0 ? "hoy" : n === 1 ? "ayer" : `hace ${n} días`;
function dateText(iso, now) {
  const d = new Date(iso || NaN);
  return isNaN(d) ? "s/d" : `${d.toLocaleDateString("es-ES", { day: "numeric", month: "short", year: "numeric" })} (${agoText(daysOld(iso, now))})`;
}
/* Los precios se reutilizan hasta 12 h: manda el más antiguo, no la hora del escaneo. */
const oldestPrice = (results, fallback) =>
  results.map(r => r.priceFetchedAt).filter(Boolean).sort()[0] || fallback;
function staleText(iso, now) {
  const n = daysOld(iso, now);
  if (n == null || n < STALE_DAYS) return "";
  return n >= VERY_STALE_DAYS
    ? `Estos precios son de hace ${n} días. Margen de seguridad, P/E y veredictos pueden haber cambiado mucho, y quizá haya cuentas nuevas: actualiza antes de sacar conclusiones.`
    : `Estos precios son de hace ${n} días: el margen de seguridad, el P/E y algún veredicto pueden haber cambiado.`;
}

function sparkline(closes) {
  if (!closes || closes.length < 3) return "—";
  const w = 84, h = 24, min = Math.min(...closes), max = Math.max(...closes), rng = (max - min) || 1;
  const pts = closes.map((c, i) => `${(i / (closes.length - 1) * w).toFixed(1)},${(h - 2 - (c - min) / rng * (h - 4)).toFixed(1)}`).join(" ");
  const up = closes[closes.length - 1] >= closes[0];
  return `<svg class="spark" width="${w}" height="${h}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${up ? "#7fb069" : "#e07a5f"}" stroke-width="1.6"/></svg>`;
}

function yearChange(r) {
  if (r.priceChange52w != null && !isNaN(r.priceChange52w)) return r.priceChange52w;
  const c = r.closes1yWeekly || [];
  if (c.length < 2 || !c[0]) return null;
  return c[c.length - 1] / c[0] - 1;
}

/* ---------- escaneo ---------- */
function setScanningUI(running) {
  const btn = $("#btnScan");
  btn.disabled = running;
  btn.textContent = running ? "Escaneando…" : (state.results.length ? "▶ Escanear de nuevo" : "▶ Escanear");
  $("#btnCancel").style.display = running ? "inline-block" : "none";
  $("#progWrap").style.display = running ? "block" : "none";
}

async function startScan() {
  setScanningUI(true);
  $("#progBar").style.width = "0%";
  $("#scanStatus").textContent = "Iniciando escaneo…";
  const r = await fetch("/api/scan/start", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ preset: $("#preset").value, tickers: $("#customTickers").value.trim() || null })
  }).then(x => x.json()).catch(() => null);
  if (!r) {
    setScanningUI(false);
    $("#scanStatus").textContent = "Error: no se pudo conectar con el servidor local.";
    return;
  }
  if (r.started === false && r.reason) {
    $("#scanStatus").textContent = r.reason;
  }
  clearInterval(state.poller);
  state.poller = setInterval(pollScan, 1500);
  pollScan();
}

async function cancelScan() {
  $("#btnCancel").disabled = true;
  await fetch("/api/scan/cancel", { method: "POST" }).catch(() => null);
  $("#scanStatus").textContent = "Cancelando escaneo…";
  $("#btnCancel").disabled = false;
}

async function pollScan() {
  const s = await fetch("/api/scan/status").then(x => x.json()).catch(() => null);
  if (!s) {
    clearInterval(state.poller);
    setScanningUI(false);
    $("#scanStatus").textContent = "Error: se perdió la conexión con el servidor.";
    return;
  }
  const pctDone = s.total ? Math.round(s.done / s.total * 100) : 0;
  $("#progBar").style.width = pctDone + "%";
  if (s.running) {
    setScanningUI(true);
    $("#scanStatus").textContent = `Escaneando… ${s.done}/${s.total} (${s.current}) — ${pctDone} %`;
    return;
  }
  clearInterval(state.poller);
  setScanningUI(false);
  if (s.error) {
    $("#scanStatus").textContent = "Error: " + s.error;
    return;
  }
  $("#scanStatus").textContent = "Escaneo terminado.";
  loadResult(true);
}

/* También al volver a la pestaña: puede llevar días abierta. */
function renderAge() {
  const s = state.scan;
  if (!s) return;
  const text = staleText(s.priceDate);
  $("#staleBox").style.display = text ? "flex" : "none";
  $("#staleText").textContent = text;
}
function refreshScan() {
  const s = state.scan;
  $("#customTickers").value = s.custom ? s.tickers.join(" ") : "";
  if (s.preset) $("#preset").value = s.preset;
  $("#scanPanel").scrollIntoView();
  startScan();
}

async function loadResult(fresh) {
  const data = await fetch("/api/scan/result").then(x => x.json()).catch(() => null);
  if (!data || !data.results || !data.results.length) return;
  state.results = data.results;
  state.errors = data.errors || data.results.filter(r => r.status !== "ok");
  $("#resultsSection").style.display = "block";
  state.scan = { preset: data.preset, custom: data.custom, tickers: data.results.map(r => r.ticker),
                 priceDate: oldestPrice(data.results, data.generatedAt) };
  renderAge();
  if (fresh || !$("#scanStatus").textContent.startsWith("Error:")) {
    $("#scanStatus").textContent = `Último escaneo: ${dateText(data.generatedAt)} · ${data.ok ?? data.results.length} empresas analizadas de ${data.total ?? "?"} (${data.custom ? "tus tickers" : "preset " + (data.preset || "")}).`;
  }
  state.changes = data.changes || null;
  renderChanges(); fillSectors(); renderStats(); renderErrors(); updateSortHeaders(); applyFilters(); renderWatch();
}

async function quickAnalyze() {
  const inp = $("#quickTicker");
  const sym = inp.value.trim().toUpperCase();
  if (!sym) return;
  const btn = $("#btnQuickAnalyze");
  btn.disabled = true;
  $("#quickStatus").textContent = `Consultando ${sym} en SEC EDGAR + Yahoo…`;
  try {
    const resp = await fetch("/api/analyze/" + encodeURIComponent(sym));
    const r = await resp.json();
    if (!resp.ok || r.status !== "ok") {
      $("#quickStatus").textContent = `No se pudo analizar ${sym}: ${r.error || "no encontrado"}`;
      return;
    }
    $("#quickStatus").textContent = `${r.ticker} cargado.`;
    const idx = state.results.findIndex(x => x.ticker === r.ticker);
    if (idx >= 0) state.results[idx] = r; else state.results.push(r);
    openDetail(r.ticker);
  } catch (e) {
    $("#quickStatus").textContent = "Error de conexión al analizar " + sym;
  } finally {
    btn.disabled = false;
  }
}

/* ---------- render principal ---------- */
function renderStats() {
  const ok = state.results.filter(r => r.status === "ok");
  const n = b => ok.filter(r => r.bucket === b).length;
  const top = [...ok].sort((a, b) => (b.score || 0) - (a.score || 0))[0];
  $("#stats").innerHTML = [
    [ok.length, "empresas analizadas"],
    [n("excelente") + n("interesante"), "interesantes a seguir"],
    [n("excelente"), "excelentes para seguir de cerca"],
    [n("observar"), "en observación"],
    [n("descartar") + n("poco") + n("too_hard"), "descartadas / demasiado difíciles"],
    [top ? `${top.ticker} (${fmt(top.score, 0)})` : "—", "mejor puntuación"],
  ].map(([v, l]) => `<div class="stat"><div class="n">${esc(v)}</div><div class="l">${l}</div></div>`).join("");
}

function renderErrors() {
  const wrap = $("#errorsWrap");
  if (!state.errors.length) {
    wrap.style.display = "none";
    return;
  }
  wrap.style.display = "block";
  $("#errorsSummary").textContent = `${state.errors.length} ticker${state.errors.length === 1 ? "" : "s"} con error en el escaneo`;
  $("#errorsList").innerHTML = state.errors.map(e =>
    `<li><b>${esc(e.ticker)}</b>: ${esc(e.error || "error desconocido")}</li>`).join("");
}

function fillSectors() {
  const sel = $("#fSector"), cur = sel.value;
  const sectors = [...new Set(state.results.map(r => r.sector).filter(Boolean))].sort();
  sel.innerHTML = `<option value="">Todos</option>` + sectors.map(s => `<option ${s === cur ? "selected" : ""}>${esc(s)}</option>`).join("");
}

function updateSortHeaders() {
  document.querySelectorAll("th[data-sort]").forEach(th => {
    const k = th.dataset.sort;
    const base = th.dataset.label || th.textContent.replace(/[⇅▲▼]/g, "").trim();
    th.dataset.label = base;
    if (k === state.sortKey) {
      th.classList.add("sorted");
      th.setAttribute("aria-sort", state.sortDir === 1 ? "ascending" : "descending");
      th.textContent = base + (state.sortDir === 1 ? " ▲" : " ▼");
    } else {
      th.classList.remove("sorted");
      th.setAttribute("aria-sort", "none");
      th.textContent = base + " ⇅";
    }
  });
}

// Orden por categoría: mejor primero con sortDir -1; dentro de cada una, siempre por score descendente.
const BUCKET_RANK = { excelente: 6, interesante: 5, observar: 4, poco: 3, descartar: 2, too_hard: 1 };
// Filtros por indicador: [id del desplegable, valor de la empresa que se compara]
const statusOf = (r, k) => r.indicators?.[k]?.status || "s/d";
const INDICATOR_FILTERS = [
  ["fMoat", r => statusOf(r, "moatTrend")], ["fRetained", r => statusOf(r, "retainedDollar")],
  ["fBuyback", r => statusOf(r, "buybacks")],
  ["fAccounting", r => r.indicators?.accounting?.flags?.length ? "con alertas" : statusOf(r, "accounting")],
];
function filtered() {
  const txt = $("#fText").value.trim().toLowerCase();
  const sec = $("#fSector").value, bucket = $("#fBucket").value;
  const minS = Number($("#fScore").value), maxPE = $("#fPE").value ? Number($("#fPE").value) : null;
  const onlyMos = $("#fMOS").checked;
  const byIndicator = INDICATOR_FILTERS.map(([id, get]) => [$("#" + id).value, get]).filter(([v]) => v);
  let rows = state.results.filter(r => {
    if (r.status !== "ok") return false;
    if (txt && !(r.ticker + " " + (r.name || "")).toLowerCase().includes(txt)) return false;
    if (sec && r.sector !== sec) return false;
    if (bucket && r.bucket !== bucket) return false;
    if (minS > 0 && (r.score ?? -1) < minS) return false;  // con mínimo 0 se ven también las que no tienen nota
    if (maxPE != null && !(r.valuation && r.valuation.pe != null && r.valuation.pe <= maxPE)) return false;
    if (onlyMos && !(r.valuation && r.valuation.marginOfSafetyLow > 0)) return false;
    if (!byIndicator.every(([v, get]) => get(r) === v)) return false;
    return true;
  });
  const key = state.sortKey, dir = state.sortDir;
  const val = r => key === "roic" ? r.agg?.roicMedian5 : key === "fcfy" ? r.valuation?.fcfYieldNorm
    : key === "pe" ? r.valuation?.pe : key === "mos" ? r.valuation?.marginOfSafetyLow
    : key === "price" ? r.price : key === "ticker" ? r.ticker
    : key === "verdict" ? BUCKET_RANK[r.bucket] ?? 0 : r.score;
  rows.sort((a, b) => {
    const va = val(a), vb = val(b);
    if (typeof va === "string") return dir * va.localeCompare(vb);
    if (va == null) return 1; if (vb == null) return -1;
    return dir * (va - vb) || (b.score ?? -1) - (a.score ?? -1);
  });
  return rows;
}

function applyFilters() {
  const rows = filtered();
  $("#countLabel").textContent = `${rows.length} de ${state.results.filter(r => r.status === "ok").length} empresas`;
  $("#tbody").innerHTML = rows.map(r => {
    const v = r.valuation || {}, yc = yearChange(r);
    const on = watchlist.includes(r.ticker) ? " on" : "";
    return `<tr data-ticker="${esc(r.ticker)}" tabindex="0">
      <td><span class="ticker">${esc(r.ticker)}</span>${r.dataQuality?.level === "baja" ? ` <span title="Datos incompletos: ${esc(r.dataQuality.critical.join("; "))}">⚠</span>` : ""}</td>
      <td style="max-width:220px;overflow:hidden;text-overflow:ellipsis" title="${esc(r.name)}">${esc(r.name)}</td>
      <td>${fmt(r.price)}</td>
      <td><span class="score ${scoreCls(r.score)}">${fmtScore(r.score)}</span></td>
      <td style="text-align:left"><span class="chip ${esc(r.bucket || "")}">${esc(r.verdict || "")}</span></td>
      <td>${pct(r.agg?.roicMedian5)}</td>
      <td>${pct(v.fcfYieldNorm)}</td>
      <td>${v.pe != null ? fmt(v.pe, 1) : "—"}</td>
      <td>${pct(v.marginOfSafetyLow)}</td>
      <td>${sparkline(r.closes1yWeekly)}<span class="small">${yc == null ? "" : (yc >= 0 ? "+" : "") + pct(yc)}</span></td>
      <td><button class="star${on}" data-star="${esc(r.ticker)}" title="Seguir" aria-label="Seguir ${esc(r.ticker)}">★</button></td>
    </tr>`;
  }).join("") || `<tr><td colspan="11" style="text-align:left;color:var(--muted)">Ninguna empresa cumple los filtros. Baja el score mínimo o pulsa «Limpiar filtros».</td></tr>`;
}

function clearFilters() {
  $("#fText").value = "";
  $("#fSector").value = "";
  $("#fBucket").value = "";
  $("#fScore").value = "0";
  $("#fScoreVal").textContent = "0";
  $("#fPE").value = "";
  $("#fMOS").checked = false;
  INDICATOR_FILTERS.forEach(([id]) => { $("#" + id).value = ""; });
  applyFilters();
}

/* ---------- detalle ---------- */
function qualityText(q) {
  if (!q) return "s/d";
  const gaps = [...(q.critical || []), ...(q.minor || [])];
  return q.level + (gaps.length ? " — " + gaps.join("; ") : "");
}
function foreignText(f) {
  const n = f.sharesPerListed;
  return [f.standard, f.currency === "USD" ? "" : `1 ${f.currency} = ${fmt(f.fx, 4)} $`,
    n == null ? "proporción del ADR desconocida" : n === 1 ? "1 título = 1 acción" : `1 ADR = ${fmt(n, n % 1 ? 2 : 0)} acciones`].filter(Boolean).join(" · ");
}
function subBar(label, v) {
  return `<div class="sub"><span>${label}</span><div class="bar"><div style="width:${v ?? 0}%"></div></div><b>${v != null ? fmt(v, 1) : "s/d"}</b></div>`;
}

function checklist(r) {
  const a = r.agg || {}, v = r.valuation || {}, s = r.subs || {};
  const item = (t, txt) => `<div class="check"><b>${t}</b><span>${txt}</span></div>`;
  return [
    item("1 · Círculo de competencia (carta 1996)",
      r.tooHardReasons && r.tooHardReasons.length ? (r.bucket === "too_hard" ? "Motivos «too hard»: " : "Límites de este análisis: ") + r.tooHardReasons.map(esc).join(" ") :
      `Datos anuales sólidos (${a.nYears} años, ${a.firstYear}-${a.lastYear}). Aun así: ¿entiendes el negocio lo bastante para imaginarlo en 10 años? Solo tú puedes responderlo.`),
    item("2 · Cómo gana dinero y clientes",
      `Ingresos año ${a.lastYear}: ${moneyB((r.years || []).slice(-1)[0]?.revenue)}. Márgenes medianos 5a: bruto ${pct(a.grossMarginMedian5)}, operativo ${pct(a.operatingMarginMedian5)}, neto ${pct(a.netMarginMedian5)}. (El «por qué pagan» hay que leerlo en el 10-K.)`),
    item("3 · Foso — proxy cuantitativo (carta 2007)",
      `Foso: <b>${esc(r.moatProxy || "—")}</b>. ${r.kind === "bank" || r.kind === "insurer" ? "" : `ROIC mediano 5a ${pct(a.roicMedian5)} · `}ROE ${pct(a.roeMedian5)} · calidad/foso ${s.calidadMoat != null ? fmt(s.calidadMoat, 1) : "s/d"}/100. Rentabilidad persistente = evidencia de foso; verifica si se ensancha (precios, cuota, marca…).`),
    item("4 · Capital, deuda sensata y owner earnings", !isGeneral(r)
      ? `Se usa el método ${esc(r.kindLabel || "")}: ${r.kind === "utility" ? `su FCF negativo suele ser inversión en red y no puntúa. Deuda/EBITDA ${a.debtToEbitdaMedian5 != null ? fmt(a.debtToEbitdaMedian5, 1) + "×" : "s/d"} · cobertura ${a.interestCoverageMedian5 != null ? fmt(a.interestCoverageMedian5, 1) + "×" : "s/d"}, con umbrales propios.` : "el FCF y la deuda/EBITDA industriales no describen este negocio."} Balance ${s.balance != null ? fmt(s.balance, 1) : "s/d"}/100 (detalle arriba).`
      : `FCF positivo ${pct(a.fcfPositiveRatio5)} de los últimos 5 años · conversión FCF/beneficio ${pct(a.fcfConversionMedian5)} · margen FCF ${pct(a.fcfMarginMedian5)}. Deuda/EBITDA ${a.debtToEbitdaMedian5 != null ? fmt(a.debtToEbitdaMedian5, 1) + "×" : "s/d"} · cobertura de intereses ${a.interestCoverageMedian5 != null ? fmt(a.interestCoverageMedian5, 1) + "×" : "s/d"}.`),
    item("5 · Dirección (proxies)",
      `Retribución en acciones: ${pct(a.sbcToRevenueMedian5)} de los ingresos · evolución de acciones/año: ${pct(a.sharesCagr)} (negativo = recompras) · gestión ${s.gestion != null ? fmt(s.gestion, 1) : "s/d"}/100. La franqueza y la asignación de capital requieren leer la carta anual.`),
    item("6 · Valor intrínseco (rango) y margen de seguridad",
      v.range && v.range.valid
        ? `Rango por acción: conservador ${fmt(v.range.low)} $ · central ${fmt(v.range.base)} $ · optimista ${fmt(v.range.high)} $ frente a precio ${fmt(r.price)} $. Margen de seguridad (conservador): <b>${pct(v.marginOfSafetyLow)}</b>. P/E normalizado ${v.pe != null ? fmt(v.pe, 1) : "s/d"}, FCF yield normalizado ${pct(v.fcfYieldNorm)}.`
        : `Sin rango de valor (${esc(v.range?.reason || "owner earnings insuficientes")}). P/E ${v.pe != null ? fmt(v.pe, 1) : "s/d"}.`),
    item("7 · Riesgos de pérdida permanente (carta 2002)",
      r.risks && r.risks.length ? `<span class="risk">${r.risks.map(esc).join(" ")} Derivados, concentración y cambios tecnológicos no se ven en estos ratios: revisa el apartado de riesgos del 10-K.</span>`
        : "Sin alertas cuantitativas de deuda/volatilidad. Aun así, revisa riesgos del 10-K (derivados, cliente único, tecnología)."),
    item("8 · Test de los 10 años",
      `Consistencia ${s.consistenciaOwner != null ? fmt(s.consistenciaOwner, 1) : "s/d"}/100 · crecimiento de ingresos 5a ${pct(a.revenueCagr5)} · beneficio positivo ${pct(a.niPositiveRatio5)} de años. Pregunta clave: ¿serías feliz teniéndola si el mercado cerrara 5 años?`),
  ].join("");
}

const isCyclical = r => r.kind === "cyclical" || r.kind === "homebuilder";
const isGeneral = r => r.kind === "industrial" || isCyclical(r);
function sectorBlock(r) {
  const m = r.sectorMetrics || {}, v = r.valuation || {};
  const kv = rows => `<div class="kv">${rows.map(([k, x]) => `<span>${k}</span><b>${x}</b>`).join("")}</div>`;
  if (r.kind === "bank" || r.kind === "insurer") return `<h3>Método ${esc(r.kindLabel)}</h3>` + kv([
    ["ROE común (mediana 5a)", pct(m.roeCommonMedian5)], ["Patrimonio / activos", pct(m.equityToAssets)],
    ["Valor contable por acción", fmt(m.bookValuePerShare) + " $"], ["Crecimiento del valor contable", pct(m.bvpsCagr5)],
    ["P/VC", fmt(v.priceToBook)], ["ROE que descuenta el precio", pct(v.impliedRoe)]]);
  if (r.kind === "utility") return `<h3>Método utility regulada</h3>` + kv([
    ["ROE común (mediana 5a)", pct(m.roeCommonMedian5)], ["ROE que descuenta el precio", pct(v.impliedRoe)],
    ["P/VC", fmt(v.priceToBook)], ["Valor contable por acción", fmt(m.bookValuePerShare) + " $"],
    ["Crecimiento del beneficio/acción", pct(m.epsCagr)], ["Crecimiento del valor contable", pct(m.bvpsCagr5)],
    ["Dividendo / beneficio", pct(m.payoutMedian5)], ["Deuda / capital", pct(m.debtToCapital)]]) +
    `<p class="small">Su FCF negativo suele ser inversión en red que el regulador remunera, por eso no puntúa. Si el ROE que descuenta el precio supera con holgura al que obtiene, el precio ya da por hecho mucho crecimiento. El riesgo regulatorio y de incendios no se ve en estos datos.</p>`;
  if (r.kind === "reit") return `<h3>Método REIT</h3>` + kv([
    ["P/FFO", fmt(v.priceToFfo, 1)], ["FFO por acción (último año)", fmt(m.ffoPerShare) + " $"],
    ["Crecimiento FFO/acción", pct(m.ffoPerShareCagr5)], ["Dividendo / FFO", pct(m.payoutFfoMedian5)],
    ["Deuda / activos", pct(m.debtToAssets)]]) + `<p class="small">FFO aproximado: beneficio + amortización − plusvalías etiquetadas (mediana de 3 años en P/FFO).</p>`;
  const b = m.bookRange || {};
  const builder = r.kind !== "homebuilder" || !m.years ? "" : `<h3>Contraste con el valor contable</h3>` + kv([
    ["P/VC", fmt(v.priceToBook)], ["Valor contable por acción", fmt(m.bookValuePerShare) + " $"],
    [`ROE medio desde ${m.roeFrom ?? "s/d"}`, pct(m.roeLong)], [`Peor año (${m.worstRoeYear ?? "s/d"}), ROE`, pct(m.worstRoe)],
    ["Valor según ROE medio", b.valid ? `${fmt(b.low, 0)}–${fmt(b.high, 0)} $` : "s/d"]]) +
    `<p class="small">${m.coversBust ? "El ROE medio incluye la crisis de 2008." : "Su historial no incluye la crisis de 2008."} Su activo es suelo y viviendas: en una crisis se deprecia, y el suelo controlado con opciones no se ve en estos datos.</p>`;
  const cycle = !isCyclical(r) ? "" : builder + `<h3>Ciclo</h3>` + (m.years ? kv([
    ["Parte del ciclo", esc(m.phase || "s/d")], ["Margen operativo actual", pct(m.operatingMarginNow)],
    [`Mediana de ${m.years} años`, pct(m.operatingMarginMid)], ["Peor margen neto", pct(m.worstNetMargin)],
    ["Beneficio a mitad de ciclo", moneyB(m.netIncomeNormal)], ["Owner earnings a mitad de ciclo", moneyB(m.ownerEarningsNormal)]]) +
    `<p class="small">La puntuación usa medianas de 10 años. P/E, FCF yield y DCF toman el menor entre el beneficio reciente y el de mitad de ciclo.</p>`
    : `<p class="small">Menos de 7 años de datos: se puntúa con 5 años, sin normalizar por el ciclo.</p>`);
  const s = v.sensitivity;
  if (!s) return cycle;
  const g = v.impliedGrowth;
  const implied = g == null ? "" : `<p>El precio actual descuenta un crecimiento de los owner earnings de <b>${g > 0.399 ? "más del 40 %" : g < -0.199 ? "menos del −20 %" : pct(g)}</b> anual durante 10 años (descuento 9 %). Ingresos, últimos 5 años: ${pct(r.agg?.revenueCagr5)}. ¿Es razonable?</p>`;
  return cycle + `<h3>¿Qué está descontando el precio?</h3>${implied}
    <div class="tablewrap"><table><thead><tr><th style="text-align:left">Crecimiento \\ descuento</th>${s.discount.map(d => `<th>${pct(d)}</th>`).join("")}</tr></thead>
    <tbody>${s.values.map((row, i) => `<tr><td>${pct(s.growth[i])}</td>${row.map(x => `<td class="${x >= r.price ? "pos" : ""}">${fmt(x, 0)} $</td>`).join("")}</tr>`).join("")}</tbody></table></div>
    <p class="small">Valor por acción según los supuestos; en verde, los que superan el precio (${fmt(r.price)} $). Crecimiento terminal 2,5 %.</p>`;
}

/* Indicadores complementarios (buffett/indicators.py): informativos, no puntúan. */
function indicatorsBlock(r) {
  const x = r.indicators;
  if (!x || !x.moatTrend) return "";
  const { moatTrend: t, retainedDollar: d, ownerEarnings: o, buybacks: b, accounting: a } = x;
  const item = (title, i, detail) => `<div class="check"><b>${title}: ${i.status ? esc(i.status) : "s/d"}</b><span>${i.status && detail ? detail + " " : ""}${esc(i.note)}</span></div>`;
  return `<h3>Indicadores complementarios (no puntúan)</h3>` +
    item("Tendencia del foso (carta 2007)", t, (t.items || []).map(i => `${esc(i.label)} ${pct(i.before)} → ${pct(i.now)}`).join(" · ") + ".") +
    item("Dólar retenido (Owner’s Manual)", d, `Entre ${d.spanFrom} y ${d.spanTo} ganó ${moneyB(d.earned)} y repartió ${moneyB(d.distributed)}. Beneficio típico: ${moneyB(d.earningsFirst)} (${d.from}-${d.from + 2}) → ${moneyB(d.earningsLast)} (${d.to - 2}-${d.to}).` +
      (d.return == null ? "" : ` Cada dólar retenido añadió <b>${fmt(d.return)} $</b> de beneficio anual.`)) +
    item("Owner earnings (carta 1986)", o, `Restando toda la inversión: ${moneyB(o.strict)} (${pct(o.strictYield)} de la capitalización). Restando solo el mantenimiento estimado: <b>${moneyB(o.maintenance)}</b> (${pct(o.maintenanceYield)}).`) +
    item("Precio de las recompras", b, `Último año: ${moneyB(b.spentLast)}. Precio medio de 12 meses: ${fmt(b.avgPrice)} $.`) +
    (!a ? "" : item("Alertas contables", a, (a.flags || []).map(g => `<span class="risk">${esc(g.text[0].toUpperCase() + g.text.slice(1))}: ${g.before == null ? "" : pct(g.before) + " → "}${pct(g.now)} ${esc(g.unit)}${g.roic == null ? "" : ` (ROIC ${pct(g.roic)})`}.</span>`).join(" ")));
}

function valBar(r) {
  const v = r.valuation || {}, rng = v.range;
  if (!rng || !rng.valid || !r.price) return "";
  const vals = [rng.low, rng.base, rng.high, r.price].filter(x => x > 0);
  const min = Math.min(...vals) * 0.85, max = Math.max(...vals) * 1.12, span = max - min || 1;
  const posNum = x => Math.max(0, Math.min(100, (x - min) / span * 100));
  const left = Math.min(posNum(rng.low), posNum(rng.high));
  const width = Math.max(2, posNum(rng.high) - posNum(rng.low));
  return `<h3>Rango de valor intrínseco por acción (${rng.method === "roe_pb" ? "valor contable × P/VC justificado por el ROE" : "DCF de owner earnings"})</h3>
    <div class="valbar" role="img" aria-label="Rango de valor intrínseco de ${fmt(rng.low)} a ${fmt(rng.high)} dólares frente a precio ${fmt(r.price)} dólares">
      <div class="rng" style="left:${left.toFixed(1)}%;width:${width.toFixed(1)}%"></div>
      <div class="prc" style="left:${posNum(r.price).toFixed(1)}%"></div>
    </div>
    <div class="vallegend">
      <span>Conservador: <b>${fmt(rng.low)} $</b></span>
      <span>Central: <b>${fmt(rng.base)} $</b></span>
      <span>Optimista: <b>${fmt(rng.high)} $</b></span>
      <span class="valprc">Precio: <b>${fmt(r.price)} $</b></span>
    </div>
    <p class="small">Banda verde = conservador→optimista · línea dorada = precio actual · ${rng.method === "roe_pb" ? "ROE usado " + pct(rng.roeUsed) + " (máx. 20 %)" : "crecimiento usado " + pct(rng.growthUsed)}.</p>`;
}

function openDetail(ticker) {
  const r = state.results.find(x => x.ticker === ticker);
  if (!r) return;
  state.openTicker = ticker;
  const s = r.subs || {};
  const rows10 = (r.years || []).slice(-10).map(y =>
    `<tr><td style="text-align:left">${y.year}</td><td>${moneyB(y.revenue)}</td><td>${moneyB(y.netIncome)}</td><td>${moneyB(y.fcf)}</td><td>${moneyB(y.ownerEarnings)}</td><td>${r.kind === "bank" || r.kind === "insurer" ? "—" : pct(y.roic)}</td><td>${pct(y.netMargin)}</td></tr>`).join("");
  const secId = r.cik || r.ticker;
  showDrawer(`
    <button class="ghost" id="btnClose">✕ Cerrar</button>
    <button class="ghost" id="btnFichaHelp">? Cómo leer esta ficha</button>
    <h2>${esc(r.ticker)} <span style="color:var(--muted);font-size:1rem">${esc(r.name)}</span></h2>
    <p><span class="chip ${esc(r.bucket || "")}">${esc(r.verdict || "")}</span>
       <span class="score ${scoreCls(r.score)}">${fmtScore(r.score)}/100</span>
       <button class="secondary" id="btnStarDetail">${watchlist.includes(r.ticker) ? "★ Siguiendo" : "☆ Seguir activo"}</button>
       <button class="secondary" id="btnCmpDetail"></button></p>
    <div class="kv">
      <span>Sector</span><b>${esc(r.sector || "s/d")}</b>
      <span>Precio</span><b>${fmt(r.price)} ${esc(r.currency || "USD")}</b>
      <span>Fecha del precio</span><b>${esc(dateText(r.priceFetchedAt || state.scan?.priceDate))}</b>
      <span>Máx/mín 52 sem.</span><b>${fmt(r.fiftyTwoWeekHigh)} / ${fmt(r.fiftyTwoWeekLow)}</b>
      <span>Capitalización aprox.</span><b>${r.marketCapApprox ? moneyB(r.marketCapApprox) : "—"}</b>
      <span>Datos</span><b>${esc(r.fundamentalsAsOf || "")}</b>
      ${r.foreign ? `<span>Emisor extranjero</span><b>${esc(foreignText(r.foreign))}</b>` : ""}
      <span>Calidad de datos</span><b>${esc(qualityText(r.dataQuality))}</b>
      <span>Foso</span><b>${esc(r.moatProxy || "—")}</b>
    </div>
    <h3>Puntuación por bloques</h3>
    ${subBar("Calidad / foso", s.calidadMoat)}${subBar("Consistencia · owner earnings", s.consistenciaOwner)}
    ${subBar("Balance", s.balance)}${subBar("Valoración", s.valoracion)}
    ${subBar("Gestión (proxies)", s.gestion)}${subBar("Crecimiento", s.crecimiento)}
    ${valBar(r)}
    ${sectorBlock(r)}
    ${indicatorsBlock(r)}
    <h3>Checklist Buffett (8 pasos)</h3>
    ${checklist(r)}
    <h3>Serie anual (${r.foreign ? esc(r.foreign.form) + ", convertida a USD" : "10-K, USD"})</h3>
    <div class="tablewrap"><table><thead><tr><th style="text-align:left">Año</th><th>Ingresos</th><th>Beneficio</th><th>FCF</th><th>Owner earn.</th><th>ROIC</th><th>Margen neto</th></tr></thead>
    <tbody>${rows10}</tbody></table></div>
    <h3>Evolución en tus escaneos</h3>
    <div id="histBox" class="small">Cargando…</div>
    <h3>Memo listo para tu IA (master prompt de hft.md + datos reales)</h3>
    <textarea id="memoText" rows="16" readonly>${esc(r.memoPrompt || "")}</textarea>
    <p><button id="btnMemo" class="secondary">⧉ Copiar memo</button>
    <a href="https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${encodeURIComponent(secId)}&type=${esc(r.foreign?.form || "10-K")}" target="_blank" rel="noopener">Leer sus ${esc(r.foreign?.form || "10-K")} en la SEC ↗</a></p>
    <p class="small">Label Buffett: «${esc(r.verdict || "")}». Esto no es una recomendación de compra/venta.</p>`);
  $("#btnFichaHelp").onclick = () => openGuide("g-ficha", ticker);
  loadHistory(ticker);
  const cmpBtn = $("#btnCmpDetail");
  const cmpText = () => {
    cmpBtn.textContent = state.compare.includes(ticker) ? "⇄ Quitar de comparar" : "⇄ Comparar";
    cmpBtn.disabled = !state.compare.includes(ticker) && state.compare.length >= 3;
  };
  cmpBtn.onclick = () => { toggleCompare(ticker); cmpText(); };
  cmpText();
  $("#btnStarDetail").onclick = () => {
    toggleWatch(r.ticker);
    $("#btnStarDetail").textContent = watchlist.includes(r.ticker) ? "★ Siguiendo" : "☆ Seguir activo";
  };
  $("#btnMemo").onclick = async () => {
    const btn = $("#btnMemo");
    try { await navigator.clipboard.writeText(r.memoPrompt || ""); }
    catch (e) { $("#memoText").select(); document.execCommand("copy"); }
    btn.textContent = "✓ Copiado";
    setTimeout(() => { btn.textContent = "⧉ Copiar memo"; }, 1800);
  };
}

function showDrawer(html, wide = false) {
  const drawer = $("#drawer");
  if (!drawer.classList.contains("open")) state.lastFocus = document.activeElement;
  drawer.innerHTML = html;
  drawer.scrollTop = 0;
  drawer.classList.toggle("wide", wide);
  drawer.classList.add("open");
  drawer.setAttribute("aria-hidden", "false");
  $("#scrim").classList.add("open");
  document.body.style.overflow = "hidden";
  $("#btnClose").onclick = closeDetail;
  $("#btnClose").focus();
}

function closeDetail() {
  const drawer = $("#drawer");
  if (!drawer.classList.contains("open")) return;
  drawer.classList.remove("open");
  drawer.setAttribute("aria-hidden", "true");
  $("#scrim").classList.remove("open");
  document.body.style.overflow = "";
  state.openTicker = null;
  if (state.lastFocus && typeof state.lastFocus.focus === "function") state.lastFocus.focus();
}

/* ---------- guía de uso ---------- */
const RECIPES = {
  mejoran: { fMoat: "se ensancha", fAccounting: "sin alertas" },
  margen: { fScore: "70", fMOS: true },
  esperar: { fScore: "70", fBucket: "observar" },
  revisar: { fBucket: "interesante", fAccounting: "con alertas" },
};
function applyRecipe(name) {
  if (!state.results.length) {
    closeDetail();
    $("#scanPanel").scrollIntoView();
    $("#scanStatus").textContent = "Primero haz un escaneo; después podrás aplicar los filtros de la guía.";
    return;
  }
  clearFilters();
  for (const [id, v] of Object.entries(RECIPES[name])) {
    if (typeof v === "boolean") $("#" + id).checked = v; else $("#" + id).value = v;
  }
  $("#fScoreVal").textContent = $("#fScore").value;
  applyFilters();
  closeDetail();
  $("#fText").closest(".panel").scrollIntoView();
}
/* section: ancla inicial; backTo: ticker de la ficha a la que volver. */
function openGuide(section, backTo) {
  state.openTicker = null;
  showDrawer(`<button class="ghost" id="btnClose">✕ Cerrar</button>
    ${backTo ? `<button class="ghost" id="btnBack">← Volver a ${esc(backTo)}</button>` : ""}
    <h2>Guía de uso</h2>${$("#guideTpl").innerHTML}`, true);
  const drawer = $("#drawer");
  const go = id => drawer.querySelector("#" + id)?.scrollIntoView({ block: "start" });
  if (backTo) $("#btnBack").onclick = () => openDetail(backTo);
  drawer.querySelectorAll("[data-goto]").forEach(b => b.onclick = () => go(b.dataset.goto));
  drawer.querySelectorAll("[data-recipe]").forEach(b => b.onclick = () => applyRecipe(b.dataset.recipe));
  if (section) go(section);
}

/* ---------- comparador ---------- */
function toggleCompare(t) {
  if (state.compare.includes(t)) state.compare = state.compare.filter(x => x !== t);
  else if (state.compare.length < 3) state.compare.push(t);
  renderCompareBar();
}
function renderCompareBar() {
  $("#compareBar").style.display = state.compare.length ? "flex" : "none";
  $("#compareNames").textContent = state.compare.join(" · ") + (state.compare.length < 2 ? " (elige otra)" : "");
  $("#btnCompare").disabled = state.compare.length < 2;
}
function openCompare() {
  const rs = state.compare.map(t => state.results.find(x => x.ticker === t)).filter(Boolean);
  if (rs.length < 2) return;
  const num = d => x => fmt(x, d);
  // [etiqueta, valor, formato, mejor: 1 = mayor, -1 = menor, 0 = sin comparar]
  const lines = [
    ["Veredicto", r => r.verdict, x => x, 0], ["Método", r => r.kindLabel, x => x, 0],
    ["Calidad de datos", r => r.dataQuality?.level, x => x, 0],
    ["Precio", r => r.price, num(2), 0], ["Score", r => r.score, num(1), 1],
    ["Calidad / foso", r => r.subs?.calidadMoat, num(1), 1], ["Consistencia", r => r.subs?.consistenciaOwner, num(1), 1],
    ["Balance", r => r.subs?.balance, num(1), 1], ["Valoración", r => r.subs?.valoracion, num(1), 1],
    ["Gestión", r => r.subs?.gestion, num(1), 1], ["Crecimiento", r => r.subs?.crecimiento, num(1), 1],
    ["ROIC 5a", r => isGeneral(r) ? r.agg?.roicMedian5 : null, pct, 1], ["ROE 5a", r => r.agg?.roeMedian5, pct, 1],
    ["Margen neto 5a", r => r.agg?.netMarginMedian5, pct, 1], ["Ingresos, crec. 5a", r => r.agg?.revenueCagr5, pct, 1],
    ["Deuda/EBITDA 5a", r => r.kind === "bank" || r.kind === "insurer" ? null : r.agg?.debtToEbitdaMedian5, num(1), -1],
    ["Acciones/año", r => r.agg?.sharesCagr, pct, -1],
    ["P/E", r => r.valuation?.pe, num(1), -1], ["FCF yield", r => r.valuation?.fcfYieldNorm, pct, 1],
    ["P/VC", r => r.valuation?.priceToBook, num(2), -1], ["P/FFO", r => r.valuation?.priceToFfo, num(1), -1],
    ["Margen de seguridad", r => r.valuation?.marginOfSafetyLow, pct, 1],
    ["Crecimiento descontado", r => r.valuation?.impliedGrowth, pct, -1],
  ];
  const body = lines.map(([label, get, f, dir]) => {
    const vals = rs.map(get), nums = vals.filter(x => typeof x === "number");
    if (vals.every(x => x == null)) return "";
    const best = dir && nums.length > 1 && new Set(nums).size > 1 ? (dir > 0 ? Math.max(...nums) : Math.min(...nums)) : null;
    return `<tr><td style="text-align:left">${label}</td>${vals.map(x =>
      `<td class="${best != null && x === best ? "best" : ""}">${x == null ? "—" : esc(f(x))}</td>`).join("")}</tr>`;
  }).join("");
  const mixed = new Set(rs.map(r => r.kind)).size > 1;
  showDrawer(`<button class="ghost" id="btnClose">✕ Cerrar</button><h2>Comparación</h2>
    ${mixed ? `<p class="warnbox">Estas empresas usan métodos distintos: los scores no son directamente comparables.</p>` : ""}
    <div class="tablewrap"><table><thead><tr><th></th>${rs.map(r => `<th>${esc(r.ticker)}</th>`).join("")}</tr></thead><tbody>${body}</tbody></table></div>
    <p class="small">En verde, el mejor valor de cada fila. No es una recomendación de compra/venta.</p>`, true);
}

/* ---------- cambios entre escaneos ---------- */
const REASONS = {
  veredicto: c => `${esc(c.from.verdict)} → <b>${esc(c.to.verdict)}</b>`,
  margen_positivo: c => `<b>margen de seguridad positivo</b> (${pct(c.from.mos)} → ${pct(c.to.mos)})`,
  margen_negativo: c => `pierde el margen de seguridad (${pct(c.from.mos)} → ${pct(c.to.mos)})`,
  caida_precio: c => `precio ${pct(c.to.price / c.from.price - 1)}`,
};
function renderChanges() {
  const ch = state.changes, panel = $("#changesPanel");
  panel.style.display = ch && ch.compared ? "block" : "none";
  if (!ch || !ch.compared) return;
  const line = c => `<div class="change ${watchlist.includes(c.ticker) ? "watched" : ""}">
    <a href="#" data-open="${esc(c.ticker)}"><b>${esc(c.ticker)}</b></a> ${esc(c.name || "")} — ${c.reasons.map(k => REASONS[k](c)).join(" · ")}
    <span class="small">score ${fmtScore(c.from.score)} → ${fmtScore(c.to.score)} · desde ${esc(c.since.slice(0, 10))}</span></div>`;
  const mine = ch.items.filter(c => watchlist.includes(c.ticker)), rest = ch.items.filter(c => !watchlist.includes(c.ticker));
  $("#changesBody").innerHTML =
    (ch.methodChanged ? `<p class="warnbox">El método de puntuación cambió entre ambos escaneos: parte de los cambios se debe al método, no a las empresas.</p>` : "") +
    (mine.length ? `<h3>★ En tu lista de seguimiento</h3>${mine.map(line).join("")}` : `<p class="small">Sin novedades en tu lista de seguimiento.</p>`) +
    (rest.length ? `<details><summary>Otras empresas (${rest.length})</summary>${rest.map(line).join("")}</details>` : "");
}
async function loadHistory(ticker) {
  const d = await fetch("/api/history/" + encodeURIComponent(ticker)).then(x => x.json()).catch(() => null);
  const box = $("#histBox");
  if (!box || state.openTicker !== ticker) return;
  // Escaneos seguidos del mismo día con idéntico resultado: basta el último.
  const same = (a, b) => b && a.date.slice(0, 10) === b.date.slice(0, 10) && ["verdict", "score", "price", "mos"].every(k => a[k] === b[k]);
  const s = (d?.series || []).filter((h, i, all) => !same(h, all[i + 1]));
  box.innerHTML = s.length ? `<div class="tablewrap"><table><thead><tr><th style="text-align:left">Escaneo</th><th style="text-align:left">Veredicto</th><th>Score</th><th>Precio</th><th>Margen seg.</th></tr></thead><tbody>${s.slice(-12).reverse().map(h =>
    `<tr><td>${esc(h.date.slice(0, 10))}</td><td>${esc(h.verdict)}</td><td>${fmtScore(h.score)}</td><td>${fmt(h.price)}</td><td>${pct(h.mos)}</td></tr>`).join("")}</tbody></table></div>`
    : `<p class="small">Aún no hay escaneos guardados de esta empresa.</p>`;
}

/* ---------- watchlist ---------- */
function toggleWatch(t) {
  const on = watchlist.includes(t);
  watchlist = on ? watchlist.filter(x => x !== t) : [...watchlist, t];
  refreshWatchViews();
  syncWatch(on ? { remove: [t] } : { add: [t] });
}
function renderWatch() {
  const box = $("#watchBody");
  if (!watchlist.length) {
    box.innerHTML = `<p class="small">Todavía no has marcado ninguna estrella. Marca ★ en la tabla para construir tu lista de seguimiento.</p>`;
    return;
  }
  const rows = watchlist.map(t => {
    const r = state.results.find(x => x.ticker === t);
    if (!r) return `<div style="margin:.3rem 0"><span class="chip">${esc(t)}</span> <span class="small">(pendiente de escanear)</span> <button class="star on" data-star="${esc(t)}" aria-label="Quitar ${esc(t)}">★</button></div>`;
    return `<div style="margin:.3rem 0"><span class="score ${scoreCls(r.score)}">${fmtScore(r.score)}</span>
      <b>${esc(r.ticker)}</b> ${esc(r.name || "")} — ${esc(r.verdict || "")}
      ${r.price ? `· ${fmt(r.price)} $` : ""} · <a href="#" data-open="${esc(r.ticker)}">ver análisis</a>
      <button class="star on" data-star="${esc(r.ticker)}" aria-label="Quitar ${esc(r.ticker)}">★</button></div>`;
  }).join("");
  box.innerHTML = rows;
}
function download(name, content, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ---------- recursos hft.md ---------- */
async function fetchResources() {
  const data = await fetch("/api/resources").then(x => x.json()).catch(() => null);
  if (!data) return;
  state.resources = data.items || [];
  renderResources();
}

function renderResources() {
  const itemsAll = state.resources;
  const count = k => k ? itemsAll.filter(i => i.kind === k).length : itemsAll.length;
  const kinds = [
    ["", `Todos (${count("")})`],
    ["prompt", `Prompts (${count("prompt")})`],
    ["skill", `Skills (${count("skill")})`],
    ["agent", `Agents (${count("agent")})`],
    ["writing", `Escritos (${count("writing")})`],
    ["letter", `Cartas (${count("letter")})`],
    ["meeting", `Meetings (${count("meeting")})`],
  ];
  $("#kindChips").innerHTML = kinds.map(([k, l]) =>
    `<button class="kchip ${state.resKind === k ? "on" : ""}" data-kind="${k}">${l}</button>`).join("");
  document.querySelectorAll(".kchip").forEach(b => b.onclick = () => { state.resKind = b.dataset.kind; renderResources(); });
  const q = ($("#resSearch").value || "").trim().toLowerCase();
  const items = itemsAll.filter(i =>
    (!state.resKind || i.kind === state.resKind) &&
    (!q || (i.title + " " + (i.summary || "") + " " + (i.by || "")).toLowerCase().includes(q)));
  $("#resGrid").innerHTML = items.slice(0, 200).map(i => `
    <div class="card">
      <span class="chip">${esc(i.kind)}${i.stars ? " · " + esc(i.stars) + " ★" : ""}${i.year ? " · " + esc(i.year) : ""}</span>
      <h4>${esc(i.title)}</h4>
      <p><b>${esc(i.by || "")}</b> — ${esc(i.summary || "")}</p>
      <p class="small">${esc(i.licence || "")}</p>
      ${i.url ? `<a href="${esc(i.url)}" target="_blank" rel="noopener">Abrir ↗</a>` : ""}
      ${i.prompt ? `<details><summary>Ver prompt</summary><pre class="prompt">${esc(i.prompt)}</pre>
        <button class="secondary" data-copyprompt="${esc(i.id)}">⧉ Copiar prompt</button></details>` : ""}
    </div>`).join("") || `<p class="small">Sin resultados.</p>`;
  document.querySelectorAll("[data-copyprompt]").forEach(b => b.onclick = async () => {
    const it = state.resources.find(x => x.id === b.dataset.copyprompt);
    if (!it) return;
    try { await navigator.clipboard.writeText(it.prompt); b.textContent = "✓ Copiado"; setTimeout(() => { b.textContent = "⧉ Copiar prompt"; }, 1800); } catch (e) {}
  });
}

/* ---------- eventos ---------- */
$("#btnScan").onclick = startScan;
$("#btnCancel").onclick = cancelScan;
$("#btnQuickAnalyze").onclick = quickAnalyze;
$("#quickTicker").addEventListener("keydown", e => { if (e.key === "Enter") quickAnalyze(); });
$("#customTickers").addEventListener("keydown", e => { if (e.key === "Enter") startScan(); });
["fText", "fSector", "fBucket", "fMOS", ...INDICATOR_FILTERS.map(([id]) => id)].forEach(id => $("#" + id).addEventListener("input", applyFilters));
$("#fScore").addEventListener("input", () => { $("#fScoreVal").textContent = $("#fScore").value; applyFilters(); });
$("#fPE").addEventListener("input", applyFilters);
$("#btnClearFilters").onclick = clearFilters;
$("#btnRefresh").onclick = refreshScan;
document.addEventListener("visibilitychange", () => { if (!document.hidden) renderAge(); });
document.querySelectorAll("th[data-sort]").forEach(th => th.onclick = () => {
  const k = th.dataset.sort;
  if (state.sortKey === k) state.sortDir *= -1; else { state.sortKey = k; state.sortDir = -1; }
  updateSortHeaders();
  applyFilters();
});
$("#tbody").addEventListener("click", e => {
  const star = e.target.closest("[data-star]");
  if (star) { e.stopPropagation(); toggleWatch(star.dataset.star); return; }
  const tr = e.target.closest("tr[data-ticker]");
  if (tr) openDetail(tr.dataset.ticker);
});
$("#tbody").addEventListener("keydown", e => {
  if (e.key !== "Enter" && e.key !== " ") return;
  if (e.target.closest("button")) return;
  const tr = e.target.closest("tr[data-ticker]");
  if (tr) { e.preventDefault(); openDetail(tr.dataset.ticker); }
});
$("#watchBody").addEventListener("click", e => {
  const star = e.target.closest("[data-star]"); if (star) { toggleWatch(star.dataset.star); return; }
  const a = e.target.closest("[data-open]"); if (a) { e.preventDefault(); openDetail(a.dataset.open); }
});
$("#changesBody").addEventListener("click", e => {
  const a = e.target.closest("[data-open]"); if (a) { e.preventDefault(); openDetail(a.dataset.open); }
});
document.querySelectorAll("[data-guide]").forEach(b => b.onclick = () => openGuide());
$("#btnCompare").onclick = openCompare;
$("#btnCompareClear").onclick = () => { state.compare = []; renderCompareBar(); };
$("#scrim").onclick = closeDetail;
document.addEventListener("keydown", e => { if (e.key === "Escape") closeDetail(); });
$("#btnCSV").onclick = () => {
  const rows = filtered();
  const q = v => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const head = "ticker,nombre,sector,precio,score,veredicto,roic5,pe,fcfYield,margenSeguridadCons,tendenciaFoso,dolarRetenido,precioRecompras,alertasContables";
  const csv = head + "\n" + rows.map(r => [
    q(r.ticker), q(r.name), q(r.sector), r.price ?? "",
    r.score ?? "", q(r.verdict), r.agg?.roicMedian5 ?? "",
    r.valuation?.pe ?? "", r.valuation?.fcfYieldNorm ?? "", r.valuation?.marginOfSafetyLow ?? "",
    q(statusOf(r, "moatTrend")), q(statusOf(r, "retainedDollar")), q(statusOf(r, "buybacks")),
    q((r.indicators?.accounting?.flags || []).map(g => g.text).join("; ") || statusOf(r, "accounting"))
  ].join(",")).join("\n");
  download("buffett-lens.csv", "\uFEFF" + csv, "text/csv;charset=utf-8");
};
$("#btnWatchMD").onclick = () => {
  const lines = ["# Activos a seguir — Buffett Lens", "", ...watchlist.map(t => {
    const r = state.results.find(x => x.ticker === t);
    return r ? `- **${r.ticker}** (${r.name}) — Score ${fmtScore(r.score)}/100 · ${r.verdict || ""} · Precio ${fmt(r.price)} $ · Margen seg. (cons.) ${pct(r.valuation?.marginOfSafetyLow)}`
             : `- **${t}** (pendiente de escanear)`;
  }), "", "_Generado por Buffett Lens · herramienta educativa, no asesoramiento. Datos SEC EDGAR + Yahoo._"];
  download("activos-a-seguir.md", lines.join("\n"), "text/markdown;charset=utf-8");
};
$("#btnWatchClear").onclick = () => {
  const remove = watchlist;
  watchlist = [];
  refreshWatchViews();
  syncWatch({ remove });
};
$("#resSearch").addEventListener("input", renderResources);

/* ---------- init ---------- */
async function init() {
  renderWatch();
  loadWatch();
  fetchResources();
  await loadResult(false);
  const s = await fetch("/api/scan/status").then(x => x.json()).catch(() => null);
  if (s && s.running) {
    setScanningUI(true);
    clearInterval(state.poller);
    state.poller = setInterval(pollScan, 1500);
    pollScan();
  }
}
init();
