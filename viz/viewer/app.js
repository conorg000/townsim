/* The town viewer: draws a stored run as a small living board. Everything shown comes from the data the
   exporter inlined; nothing is fetched. Text written by people and assistants is only ever set as text. */
(() => {
"use strict";

const $ = (id) => document.getElementById(id);
const D = JSON.parse($("data").textContent);
const N = D.days.length;
const META = D.meta;

// --- indices -------------------------------------------------------------------------------------
const P = new Map(D.people.map((p) => [p.id, p]));
const H = new Map(D.households.map((h) => [h.id, h]));
const O = new Map(D.orgs.map((o) => [o.id, o]));
const I = new Map(D.instances.map((i) => [i.id, i]));
const HHI = new Map(D.households.map((h, i) => [h.id, i]));
const byName = new Map();
for (const p of D.people) byName.set(p.name.toLowerCase(), p.id);
for (const o of D.orgs) byName.set(o.name.toLowerCase(), o.id);
for (const i of D.instances) byName.set(i.name.toLowerCase(), i.id);
for (const h of D.households) { byName.set(h.name.toLowerCase(), h.id); byName.set(h.name.replace(/^the /, "").toLowerCase(), h.id); }
const marksByDay = new Map();
for (const m of D.marks) { if (!marksByDay.has(m.di)) marksByDay.set(m.di, []); marksByDay.get(m.di).push(m); }

function nameOf(id) {
  if (!id) return "someone";
  if (P.has(id)) return P.get(id).name;
  if (H.has(id)) return H.get(id).name;
  if (O.has(id)) return O.get(id).name;
  if (I.has(id)) return I.get(id).name;
  return id;
}
function clientShort(id) { return H.has(id) ? H.get(id).name : nameOf(id); }
function cap(s) { return s ? s[0].toUpperCase() + s.slice(1) : s; }
function money(c) {
  const neg = c < 0; c = Math.abs(Math.round(c));
  const s = "$" + Math.floor(c / 100).toLocaleString("en-US") + "." + String(c % 100).padStart(2, "0");
  return neg ? "-" + s : s;
}
function dollars(c) {
  if (Math.abs(c) < 1000) return money(c);
  return (c < 0 ? "-$" : "$") + Math.round(Math.abs(c) / 100).toLocaleString("en-US");
}
function firstWords(s, n) {
  if (!s) return "";
  const w = s.split(" ");
  return w.length <= n ? s : w.slice(0, n).join(" ").replace(/[,;:—-]+$/, "") + " …";
}
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v; else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (v !== undefined && v !== null) e.setAttribute(k, v);
  }
  for (const k of kids) if (k !== null && k !== undefined && k !== false) e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return e;
}
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const lerp = (a, b, t) => a + (b - a) * t;
const ease = (t) => t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
function rng(seed) { let s = seed >>> 0 || 1; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296); }
const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// --- theme ---------------------------------------------------------------------------------------
let C = {};
function readTokens() {
  const cs = getComputedStyle(document.documentElement);
  const names = ["bg", "card", "card-2", "line", "ink", "ink-2", "muted", "accent", "grass", "grass-2", "grass-dot", "park",
    "water", "water-2", "road", "road-edge", "road-line", "band", "band-2", "band-line", "wall", "wall-2", "shadow", "label",
    "label-bg", "tree", "tree-2", "window", "window-lit", "coin", "coin-edge", "wage", "rent", "bill", "fee", "invest", "shop",
    "mail", "mail-edge", "email", "talk", "ok", "danger", "warn", "ai-none", "ai-read", "ai-limit", "ai-full", "ai-glow",
    "night", "dusk", "dawn", "font", "m-sub", "m-access", "m-plan", "m-connect", "m-invest", "m-firm", "m-act", "m-control"];
  C = {};
  for (const n of names) C[n] = cs.getPropertyValue("--" + n).trim();
  C.hh = [];
  for (let i = 0; i < 10; i++) C.hh.push(cs.getPropertyValue("--hh-" + i).trim());
}
function hhColour(hid) { const i = HHI.has(hid) ? HHI.get(hid) : 0; return C.hh[i % C.hh.length]; }
const LEVEL_COL = () => ({ "-1": C["ai-none"], 0: C["ai-none"], 1: C["ai-read"], 2: C["ai-limit"], 3: C["ai-full"] });
const LEVEL_WORDS = { 0: "nothing connected", 1: "read only", 2: "can act within a weekly limit", 3: "full access", "-1": "ended" };
const PAY_COL = (cat) => ({ wage: C.wage, rent: C.rent, bill: C.bill, loan: C.bill, standing: C.bill, deal: C.bill, club: C.bill,
  invest: C.invest, fee: C.fee, shop: C.shop, supply: C.shop, ai: C["ai-full"] }[cat] || C.coin);
const CAT_WORDS = { wage: "wages", rent: "rent", bill: "bill", loan: "loan repayment", club: "membership fee", deal: "agreed payment",
  standing: "standing payment", invest: "investment", fee: "product fee", shop: "food", supply: "stock delivery", pay: "payment",
  move: "moved", ai: "paid by an assistant", rule: "paid by a rule", task: "task", other: "payment" };
const MARK_WORDS = { sub: "subscription", access: "access changed", plan: "paid plan", connect: "connection", invest: "investor",
  firm: "firm's money", act: "assistant acted", control: "company setting" };

// --- canvas and layout ---------------------------------------------------------------------------
const canvas = $("map");
let ctx = canvas.getContext("2d");
const bg = document.createElement("canvas");
const bgx = bg.getContext("2d");
let W = 800, HT = 500, DPR = 1, U = 1, portrait = false;
let L = null;

function streetOf(h) { const s = (h.street || "").replace(/^\d+[a-z]?\s+/i, ""); return s || "Lane"; }
function isVenture(o) { return !!o.founder || o.kind === "club" || o.kind === "service"; }

function layout() {
  const wrap = $("mapwrap");
  W = Math.max(280, wrap.clientWidth);
  portrait = W < 640;
  HT = portrait ? Math.round(W * 1.08) : Math.round(clamp(W * 0.6, 360, Math.max(420, window.innerHeight * 0.7)));
  DPR = Math.min(2.5, window.devicePixelRatio || 1);
  canvas.style.height = HT + "px";
  canvas.width = Math.round(W * DPR); canvas.height = Math.round(HT * DPR);
  bg.width = canvas.width; bg.height = canvas.height;
  U = clamp(Math.min(W, HT) / 620, 0.6, 1.3);
  const m = Math.round(clamp(Math.min(W, HT) * 0.1, 38, 74));
  const x0 = m, y0 = m, x1 = W - m, y1 = HT - m;
  const mainY = y0 + (y1 - y0) * (portrait ? 0.36 : 0.42);
  const places = new Map();

  // in town: bank, the firm, shops and anything else that is not a club or service
  const civic = D.orgs.filter((o) => !o.outside && !isVenture(o));
  const order = { bank: 0, shop: 2, firm: 1 };
  civic.sort((a, b) => (order[a.kind] ?? 3) - (order[b.kind] ?? 3));
  // the firm in the middle
  const fi = civic.findIndex((o) => o.id === META.firm);
  if (fi >= 0) { const [f] = civic.splice(fi, 1); civic.splice(Math.floor(civic.length / 2), 0, f); }
  const avail = (x1 - x0) * 0.94;
  const gap = 10 * U;
  const bw = Math.min(92 * U, avail / Math.max(1, civic.length) - gap);
  const bh = bw * 0.7;
  const cx = (x0 + x1) / 2;
  civic.forEach((o, i) => {
    const x = cx + (i - (civic.length - 1) / 2) * (bw + gap) - bw / 2;
    const y = mainY - 14 * U - bh;
    places.set(o.id, { id: o.id, kind: o.kind, x, y, w: bw, h: bh, door: { x: x + bw / 2, y: mainY - 7 * U }, area: "town" });
  });
  const civicTop = mainY - 14 * U - bh;

  // the park, with clubs and services
  const park = { x: x0 + 12 * U, y: y0 + 10 * U, w: (x1 - x0) - 24 * U, h: Math.max(40 * U, civicTop - y0 - 24 * U) };
  const vens = D.orgs.filter((o) => !o.outside && isVenture(o));
  const pw = Math.min(54 * U, park.w / Math.max(1, vens.length + 1.5) - 8 * U);
  vens.forEach((o, i) => {
    const x = park.x + park.w * 0.2 + (i + 0.5) * ((park.w * 0.78) / Math.max(1, vens.length)) - pw / 2;
    const y = park.y + park.h * 0.52 - pw * 0.45;
    places.set(o.id, { id: o.id, kind: "venture", x, y, w: pw, h: pw * 0.72, door: { x: x + pw / 2, y: y + pw * 0.72 + 6 * U }, area: "park",
      labelMax: (park.w * 0.78) / Math.max(1, vens.length) - 6 * U });
  });

  // streets of homes
  const streets = [];
  const sIdx = new Map();
  for (const h of D.households) {
    const s = streetOf(h);
    if (!sIdx.has(s)) { sIdx.set(s, streets.length); streets.push({ name: s, homes: [] }); }
    streets[sIdx.get(s)].homes.push(h.id);
  }
  const colW = (x1 - x0) / Math.max(1, streets.length);
  const most = Math.max(...streets.map((s) => s.homes.length));
  const rows = Math.ceil(most / 2);
  const top = mainY + 30 * U;
  const roomY = (y1 - 10 * U) - top;
  let hw = Math.min(56 * U, colW * 0.34);
  let hh = hw * 0.78;
  const rowGap = Math.min(30 * U, Math.max(16 * U, (roomY - rows * hh) / Math.max(1, rows)));
  if (rows * (hh + rowGap) > roomY) { const k = roomY / (rows * (hh + rowGap)); hw *= k; hh *= k; }
  // the rows sit a little down their streets, not all against the main road
  const lead = Math.max(0, (roomY - rows * (hh + rowGap)) * 0.3);
  streets.forEach((s, si) => {
    s.x = x0 + colW * (si + 0.5);
    s.y0 = mainY; s.y1 = y1;
    s.homes.forEach((hid, j) => {
      const right = j % 2 === 1;
      const row = Math.floor(j / 2);
      const y = top + lead + row * (hh + rowGap);
      const x = right ? s.x + 9 * U : s.x - 9 * U - hw;
      places.set(hid, { id: hid, kind: "home", x, y, w: hw, h: hh, right, door: { x: right ? x + hw * 0.45 : x + hw * 0.55, y: y + hh + 7 * U }, area: "town" });
    });
  });

  // beyond the town: outside organisations around the edge
  const outs = D.orgs.filter((o) => o.outside);
  const inset = m / 2;
  const rw = W - 2 * inset, rh = HT - 2 * inset;
  const per = 2 * (rw + rh);
  const ow = Math.min(46 * U, m * 0.86);
  outs.forEach((o, i) => {
    let s = ((i + 0.5) / outs.length) * per + rw * 0.08;
    s = s % per;
    let x, y;
    if (s < rw) { x = inset + s; y = inset; }
    else if (s < rw + rh) { x = inset + rw; y = inset + (s - rw); }
    else if (s < 2 * rw + rh) { x = inset + rw - (s - rw - rh); y = inset + rh; }
    else { x = inset; y = inset + rh - (s - 2 * rw - rh); }
    x = clamp(x, ow / 2 + 4, W - ow / 2 - 4); y = clamp(y, ow / 2 + 4, HT - ow / 2 - 4);
    places.set(o.id, { id: o.id, kind: o.kind, x: x - ow / 2, y: y - ow * 0.4, w: ow, h: ow * 0.8,
      door: { x, y: y + ow * 0.45 }, area: "out", cx: x, cy: y });
  });

  L = { m, x0, y0, x1, y1, mainY, places, streets, park, hw, hh, bw, bh, civicTop };
  bgKey = "";
}

// --- the board, drawn once per size, theme and set of founded places ----------------------------
let bgKey = "";
function founded(o, di) { return o.founded === null || o.founded === undefined || o.founded <= D.days[di].d; }

function roundRect(g, x, y, w, h, r) {
  g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath();
}
function shadow(g, x, y, w, h) {
  g.fillStyle = C.shadow; g.beginPath(); g.ellipse(x + w / 2 + 3 * U, y + h + 2 * U, w * 0.55, 4 * U, 0, 0, Math.PI * 2); g.fill();
}
function fit(g, text, maxW) {
  if (!maxW || g.measureText(text).width <= maxW) return text;
  let t = text;
  while (t.length > 3 && g.measureText(t + "…").width > maxW) t = t.slice(0, -1);
  return t.trimEnd() + "…";
}
function label(g, text, x, y, size, opts = {}) {
  g.font = `${opts.bold ? 700 : 600} ${size}px ${C.font}`;
  g.textAlign = "center"; g.textBaseline = "middle";
  text = fit(g, text, opts.max);
  const w = g.measureText(text).width;
  x = clamp(x, w / 2 + 5, W - w / 2 - 5);
  if (opts.bg !== false) { g.fillStyle = C["label-bg"]; roundRect(g, x - w / 2 - 4, y - size * 0.7, w + 8, size * 1.4, size * 0.5); g.fill(); }
  g.fillStyle = opts.col || C.label; g.fillText(text, x, y + 0.5);
}

function drawTree(g, x, y, r) {
  g.fillStyle = C.shadow; g.beginPath(); g.ellipse(x + r * 0.3, y + r * 0.8, r * 0.9, r * 0.35, 0, 0, 7); g.fill();
  g.fillStyle = C["tree-2"]; g.beginPath(); g.arc(x, y + r * 0.15, r, 0, 7); g.fill();
  g.fillStyle = C.tree; g.beginPath(); g.arc(x - r * 0.25, y - r * 0.15, r * 0.72, 0, 7); g.fill();
}

function drawHome(g, p, hid, di) {
  const { x, y, w, h } = p;
  shadow(g, x, y, w, h);
  const roofH = h * 0.5;
  g.fillStyle = C.wall; roundRect(g, x, y + roofH * 0.55, w, h - roofH * 0.55, 3 * U); g.fill();
  g.strokeStyle = C["wall-2"]; g.lineWidth = 1; g.stroke();
  g.fillStyle = hhColour(hid);
  g.beginPath(); g.moveTo(x - 3 * U, y + roofH * 0.75); g.lineTo(x + w / 2, y - roofH * 0.3); g.lineTo(x + w + 3 * U, y + roofH * 0.75); g.closePath(); g.fill();
  g.fillStyle = "rgba(0,0,0,0.12)";
  g.beginPath(); g.moveTo(x + w / 2, y - roofH * 0.3); g.lineTo(x + w + 3 * U, y + roofH * 0.75); g.lineTo(x + w / 2, y + roofH * 0.75); g.closePath(); g.fill();
  // door and windows
  g.fillStyle = hhColour(hid); roundRect(g, x + w * 0.42, y + h * 0.62, w * 0.16, h * 0.38, 1.5 * U); g.fill();
  g.fillStyle = C.window;
  roundRect(g, x + w * 0.12, y + h * 0.6, w * 0.2, h * 0.18, 1.5 * U); g.fill();
  roundRect(g, x + w * 0.68, y + h * 0.6, w * 0.2, h * 0.18, 1.5 * U); g.fill();
  const hhRow = H.get(hid);
  if (hhRow && w > 22) label(g, hhRow.name.replace(/^the /, "").replace(/ household.*$/, ""), x + w / 2, y + h + 15 * U, Math.max(8.5, 10 * U), { max: w + 18 * U });
}

function drawCivic(g, p, o) {
  const { x, y, w, h } = p;
  shadow(g, x, y, w, h);
  const k = o.kind;
  if (k === "bank") {
    g.fillStyle = C.wall; roundRect(g, x, y + h * 0.25, w, h * 0.75, 2 * U); g.fill();
    g.fillStyle = C["wall-2"];
    g.beginPath(); g.moveTo(x - 3 * U, y + h * 0.28); g.lineTo(x + w / 2, y); g.lineTo(x + w + 3 * U, y + h * 0.28); g.closePath(); g.fill();
    g.fillStyle = C["wall-2"];
    for (let i = 0; i < 4; i++) g.fillRect(x + w * (0.14 + i * 0.21), y + h * 0.36, w * 0.08, h * 0.52);
    g.fillStyle = C.coin; g.beginPath(); g.arc(x + w / 2, y + h * 0.17, h * 0.07, 0, 7); g.fill();
  } else if (k === "firm") {
    g.fillStyle = "#3d3f5c"; roundRect(g, x, y + h * 0.1, w, h * 0.9, 4 * U); g.fill();
    g.fillStyle = C["ai-glow"]; roundRect(g, x + w * 0.1, y + h * 0.25, w * 0.8, h * 0.4, 3 * U); g.fill();
    g.fillStyle = C["ai-read"];
    for (let i = 0; i < 4; i++) { roundRect(g, x + w * (0.14 + i * 0.19), y + h * 0.31, w * 0.13, h * 0.26, 2 * U); g.fill(); }
    g.strokeStyle = "#3d3f5c"; g.lineWidth = 2 * U; g.beginPath(); g.moveTo(x + w * 0.8, y + h * 0.1); g.lineTo(x + w * 0.8, y - h * 0.22); g.stroke();
    g.fillStyle = C["ai-full"]; g.beginPath(); g.arc(x + w * 0.8, y - h * 0.24, 3.2 * U, 0, 7); g.fill();
    g.fillStyle = C.wall; roundRect(g, x + w * 0.42, y + h * 0.72, w * 0.16, h * 0.28, 1.5 * U); g.fill();
  } else {
    // a shop with a striped awning
    g.fillStyle = C.wall; roundRect(g, x, y + h * 0.18, w, h * 0.82, 3 * U); g.fill();
    g.strokeStyle = C["wall-2"]; g.lineWidth = 1; g.stroke();
    g.fillStyle = C.window; roundRect(g, x + w * 0.1, y + h * 0.5, w * 0.5, h * 0.3, 2 * U); g.fill();
    g.fillStyle = C["wall-2"]; roundRect(g, x + w * 0.68, y + h * 0.5, w * 0.2, h * 0.5, 2 * U); g.fill();
    const stripes = 6, sw = (w + 6 * U) / stripes;
    for (let i = 0; i < stripes; i++) {
      g.fillStyle = i % 2 ? C.wall : (k === "shop" ? C.shop : C.bill);
      g.beginPath(); g.moveTo(x - 3 * U + i * sw, y + h * 0.18); g.lineTo(x - 3 * U + (i + 1) * sw, y + h * 0.18);
      g.lineTo(x - 3 * U + (i + 1) * sw, y + h * 0.36); g.arc(x - 3 * U + (i + 0.5) * sw, y + h * 0.36, sw / 2, 0, Math.PI); g.closePath(); g.fill();
    }
  }
  label(g, o.name, x + w / 2, y + h + 18 * U, Math.max(9, 10 * U), { bold: o.id === META.firm, max: w + 8 * U });
}

function drawVenture(g, p, o) {
  const { x, y, w, h } = p;
  shadow(g, x, y, w, h);
  g.fillStyle = C.wall; roundRect(g, x + w * 0.1, y + h * 0.35, w * 0.8, h * 0.65, 2 * U); g.fill();
  g.fillStyle = o.kind === "club" ? C["m-act"] : C.wage;
  g.beginPath(); g.moveTo(x, y + h * 0.42); g.lineTo(x + w / 2, y); g.lineTo(x + w, y + h * 0.42); g.closePath(); g.fill();
  g.strokeStyle = C.ink; g.lineWidth = 1.2 * U; g.beginPath(); g.moveTo(x + w / 2, y); g.lineTo(x + w / 2, y - h * 0.45); g.stroke();
  g.fillStyle = C.accent; g.beginPath(); g.moveTo(x + w / 2, y - h * 0.45); g.lineTo(x + w / 2 + 9 * U, y - h * 0.36); g.lineTo(x + w / 2, y - h * 0.27); g.closePath(); g.fill();
  if (w > 24) label(g, o.name, x + w / 2, y + h + 12 * U, Math.max(8.5, 9 * U), { max: Math.min(p.labelMax || 1e9, Math.max(w * 2.2, 90 * U)) });
}

function drawOutside(g, p, o) {
  const { x, y, w, h } = p;
  g.fillStyle = C.shadow; g.beginPath(); g.ellipse(x + w / 2 + 2, y + h + 1, w * 0.5, 3 * U, 0, 0, 7); g.fill();
  g.fillStyle = C.card; roundRect(g, x, y, w, h, 6 * U); g.fill();
  g.strokeStyle = C["band-line"]; g.lineWidth = 1.2; g.stroke();
  const cx = x + w / 2, cy = y + h / 2, s = Math.min(w, h) * 0.32;
  g.save(); g.translate(cx, cy);
  g.fillStyle = C["ink-2"]; g.strokeStyle = C["ink-2"]; g.lineWidth = 1.6 * U;
  const k = o.kind;
  if (k === "employer") { g.fillRect(-s, -s * 0.2, s * 2, s * 1.1); g.fillRect(s * 0.4, -s, s * 0.4, s); g.fillRect(-s * 0.6, -s * 0.6, s * 0.4, s * 0.5); }
  else if (k === "investor") { g.font = `700 ${s * 1.9}px ${C.font}`; g.textAlign = "center"; g.textBaseline = "middle"; g.fillStyle = C.invest; g.fillText("$", 0, s * 0.08); }
  else if (k === "utility") { g.fillStyle = C.warn; g.beginPath(); g.moveTo(s * 0.2, -s * 1.1); g.lineTo(-s * 0.6, s * 0.15); g.lineTo(0, s * 0.15); g.lineTo(-s * 0.2, s * 1.1); g.lineTo(s * 0.65, -s * 0.2); g.lineTo(0, -s * 0.2); g.closePath(); g.fill(); }
  else if (k === "agency") { g.beginPath(); g.moveTo(-s, 0); g.lineTo(0, -s); g.lineTo(s, 0); g.lineTo(s, s); g.lineTo(-s, s); g.closePath(); g.fill(); g.fillStyle = C.coin; g.beginPath(); g.arc(0, s * 0.35, s * 0.28, 0, 7); g.fill(); }
  else if (k === "supplier") { g.fillRect(-s, -s * 0.5, s * 1.25, s); g.fillRect(s * 0.3, -s * 0.15, s * 0.7, s * 0.65); g.fillStyle = C.card; g.beginPath(); g.arc(-s * 0.55, s * 0.6, s * 0.25, 0, 7); g.arc(s * 0.6, s * 0.6, s * 0.25, 0, 7); g.fill(); }
  else if (k === "market") { g.beginPath(); g.moveTo(-s, -s * 0.2); g.lineTo(-s * 0.7, -s); g.lineTo(s * 0.7, -s); g.lineTo(s, -s * 0.2); g.closePath(); g.fillStyle = C.shop; g.fill(); g.fillStyle = C["ink-2"]; g.fillRect(-s * 0.8, -s * 0.1, s * 1.6, s * 0.9); }
  else if (k === "region") { g.beginPath(); g.moveTo(-s, -s * 0.3); g.lineTo(0, -s); g.lineTo(s, -s * 0.3); g.closePath(); g.fill(); for (let i = -1; i <= 1; i++) g.fillRect(i * s * 0.6 - s * 0.12, -s * 0.2, s * 0.24, s); g.fillRect(-s, s * 0.85, s * 2, s * 0.2); }
  else if (k === "trades") { g.lineWidth = 2.6 * U; g.lineCap = "round"; g.beginPath(); g.moveTo(-s * 0.7, s * 0.7); g.lineTo(s * 0.4, -s * 0.4); g.stroke(); g.beginPath(); g.arc(s * 0.55, -s * 0.55, s * 0.38, 0.6, 5.4); g.stroke(); }
  else if (k === "visitors") { for (let i = -1; i <= 1; i++) { g.beginPath(); g.arc(i * s * 0.7, -s * 0.3, s * 0.3, 0, 7); g.fill(); g.beginPath(); g.ellipse(i * s * 0.7, s * 0.45, s * 0.38, s * 0.45, 0, Math.PI, 0); g.fill(); } }
  else { g.fillRect(-s * 0.8, -s * 0.8, s * 1.6, s * 1.6); }
  g.restore();
  if (!portrait || W > 480) label(g, o.name, x + w / 2, p.cy < L.m ? y + h + 9 * U : y - 8 * U, Math.max(8, 8.5 * U), { col: C["ink-2"], max: 120 * U });
}

function drawBoard(di) {
  const key = [W, HT, DPR, document.documentElement.dataset.theme || "", C.grass, D.orgs.filter((o) => founded(o, di)).length].join("|");
  if (key === bgKey) return;
  bgKey = key;
  const g = bgx;
  g.setTransform(DPR, 0, 0, DPR, 0, 0);
  g.clearRect(0, 0, W, HT);
  // the band beyond the town
  g.fillStyle = C.band; g.fillRect(0, 0, W, HT);
  const r = rng(7);
  g.fillStyle = C["band-2"];
  for (let i = 0; i < 260; i++) { g.beginPath(); g.arc(r() * W, r() * HT, (0.6 + r() * 1.6) * U, 0, 7); g.fill(); }
  // the town's ground
  const { m, x0, y0, x1, y1, mainY } = L;
  g.fillStyle = C.grass; roundRect(g, x0 - 8, y0 - 8, x1 - x0 + 16, y1 - y0 + 16, 22 * U); g.fill();
  g.save(); roundRect(g, x0 - 8, y0 - 8, x1 - x0 + 16, y1 - y0 + 16, 22 * U); g.clip();
  g.fillStyle = C["grass-dot"];
  for (let i = 0; i < 700; i++) { const x = x0 + r() * (x1 - x0), y = y0 + r() * (y1 - y0); g.fillRect(x, y, 1.3 * U, 2.6 * U); }
  g.restore();
  g.setLineDash([6 * U, 6 * U]); g.strokeStyle = C["band-line"]; g.lineWidth = 1.5;
  roundRect(g, x0 - 14, y0 - 14, x1 - x0 + 28, y1 - y0 + 28, 26 * U); g.stroke(); g.setLineDash([]);
  // spurs to the places beyond
  g.strokeStyle = C["band-line"]; g.lineWidth = 2 * U; g.setLineDash([3 * U, 5 * U]);
  for (const p of L.places.values()) {
    if (p.area !== "out") continue;
    const tx = clamp(p.cx, x0, x1), ty = clamp(p.cy, y0, y1);
    g.beginPath(); g.moveTo(p.cx, p.cy); g.lineTo(tx, ty); g.stroke();
  }
  g.setLineDash([]);
  // the park
  const pk = L.park;
  g.fillStyle = C.park; roundRect(g, pk.x, pk.y, pk.w, pk.h, 14 * U); g.fill();
  g.fillStyle = C.water; g.beginPath(); g.ellipse(pk.x + pk.w * 0.09, pk.y + pk.h * 0.55, Math.min(pk.w * 0.06, 40 * U), pk.h * 0.28, 0, 0, 7); g.fill();
  g.fillStyle = C["water-2"]; g.beginPath(); g.ellipse(pk.x + pk.w * 0.085, pk.y + pk.h * 0.48, Math.min(pk.w * 0.03, 18 * U), pk.h * 0.09, 0, 0, 7); g.fill();
  // roads: the main street, the streets of homes, the ring
  const road = (pts, w) => {
    g.lineCap = "round"; g.lineJoin = "round";
    g.strokeStyle = C["road-edge"]; g.lineWidth = w + 3 * U; g.beginPath(); pts.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); g.stroke();
    g.strokeStyle = C.road; g.lineWidth = w; g.stroke();
    g.strokeStyle = C["road-line"]; g.lineWidth = 1.2 * U; g.setLineDash([5 * U, 7 * U]); g.stroke(); g.setLineDash([]);
  };
  road([[x0 - 20, mainY], [x1 + 20, mainY]], 13 * U);
  for (const s of L.streets) road([[s.x, mainY], [s.x, y1 + 4]], 10 * U);
  road([[x0 - 4, y1 + 4], [x1 + 4, y1 + 4]], 8 * U);
  // the town square in front of the firm
  const fp = L.places.get(META.firm);
  if (fp) { g.fillStyle = C.road; g.globalAlpha = 0.7; roundRect(g, fp.x - 10 * U, fp.y + fp.h + 2 * U, fp.w + 20 * U, mainY - fp.y - fp.h - 2 * U, 4 * U); g.fill(); g.globalAlpha = 1; }
  // trees, kept off buildings and roads
  const rr = rng(11);
  const busy = [...L.places.values()].filter((p) => p.area !== "out");
  const free = (x, y, rad) => {
    if (Math.abs(y - mainY) < 16 * U + rad) return false;
    for (const s of L.streets) if (y > mainY && Math.abs(x - s.x) < 12 * U + rad) return false;
    for (const p of busy) if (x > p.x - rad - 8 * U && x < p.x + p.w + rad + 8 * U && y > p.y - rad - 14 * U && y < p.y + p.h + rad + 22 * U) return false;
    return true;
  };
  for (let i = 0; i < 160; i++) {
    const x = x0 + rr() * (x1 - x0), y = y0 + rr() * (y1 - y0), rad = (5 + rr() * 5) * U;
    if (free(x, y, rad)) drawTree(g, x, y, rad);
  }
  // street names
  for (const s of L.streets) {
    g.save(); g.translate(s.x + 1, y1 - 6 * U); g.rotate(-Math.PI / 2);
    g.font = `600 ${Math.max(8, 9 * U)}px ${C.font}`; g.fillStyle = C["ink-2"]; g.globalAlpha = 0.75; g.textAlign = "left"; g.textBaseline = "middle";
    g.fillText(s.name, 0, 0); g.restore();
  }
  // buildings
  for (const o of D.orgs) {
    const p = L.places.get(o.id);
    if (!p || !founded(o, di)) continue;
    if (p.area === "out") drawOutside(g, p, o);
    else if (p.kind === "venture") drawVenture(g, p, o);
    else drawCivic(g, p, o);
  }
  for (const h of D.households) { const p = L.places.get(h.id); if (p) drawHome(g, p, h.id, di); }
  label(g, "beyond the town", W / 2, HT - Math.max(10, L.m * 0.18), Math.max(8, 9 * U), { col: C.muted, bg: false });
}

// --- who is where --------------------------------------------------------------------------------
function jobOn(pid, d) {
  const p = P.get(pid);
  if (!p) return null;
  let best = null;
  for (const j of p.jobs) if (j.since <= d && (j.ended < 0 || j.ended >= d)) best = j;
  return best;
}
function homeSlot(pid) {
  const p = P.get(pid);
  const hp = L.places.get(p.hh);
  if (!hp) return { x: W / 2, y: HT / 2 };
  const mem = H.get(p.hh).members;
  const k = Math.max(0, mem.indexOf(pid));
  return { x: hp.door.x + (k - (mem.length - 1) / 2) * 8 * U, y: hp.door.y };
}
const staffCache = new Map();
function workSlot(pid, di) {
  const d = D.days[di].d;
  const j = jobOn(pid, d);
  if (!j) return null;
  const wp = L.places.get(j.org);
  if (!wp) return null;
  const key = j.org + "|" + di;
  if (!staffCache.has(key)) staffCache.set(key, D.people.filter((q) => { const jj = jobOn(q.id, d); return jj && jj.org === j.org; }).map((q) => q.id));
  const staff = staffCache.get(key);
  const k = Math.max(0, staff.indexOf(pid));
  if (wp.area === "out") return { x: wp.door.x + (k - (staff.length - 1) / 2) * 7 * U, y: wp.door.y + 4 * U, out: true };
  return { x: wp.door.x + (k - (staff.length - 1) / 2) * 8 * U, y: wp.door.y, out: false };
}
function route(a, b) {
  if (Math.hypot(a.x - b.x, a.y - b.y) < 2) return [a, b];
  const my = L.mainY;
  return [a, { x: a.x, y: my }, { x: b.x, y: my }, b];
}
function alongRoute(pts, t) {
  let total = 0; const seg = [];
  for (let i = 1; i < pts.length; i++) { const l = Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y); seg.push(l); total += l; }
  let s = clamp(t, 0, 1) * total;
  for (let i = 0; i < seg.length; i++) {
    if (s <= seg[i] || i === seg.length - 1) { const k = seg[i] ? s / seg[i] : 1; return { x: lerp(pts[i].x, pts[i + 1].x, k), y: lerp(pts[i].y, pts[i + 1].y, k) }; }
    s -= seg[i];
  }
  return pts[pts.length - 1];
}
function working(pid, di) {
  const w = workSlot(pid, di);
  if (!w) return null;
  const dow = D.days[di].dow;
  const org = O.get(jobOn(pid, D.days[di].d).org);
  if (dow === 6 || (dow === 5 && !(org && org.kind === "shop"))) return null;
  return w;
}
function basePos(pid, di, f) {
  const home = homeSlot(pid);
  const w = working(pid, di);
  if (!w) return { ...home, alpha: 1 };
  const go = [0.1, 0.19], back = [0.82, 0.9];
  if (f < go[0] || f > back[1]) return { ...home, alpha: 1 };
  if (f < go[1]) { const p = alongRoute(route(home, w), ease((f - go[0]) / (go[1] - go[0]))); return { ...p, alpha: w.out ? 1 - 0.6 * ((f - go[0]) / (go[1] - go[0])) : 1 }; }
  if (f <= back[0]) return { ...w, alpha: w.out ? 0.4 : 1 };
  const p = alongRoute(route(w, home), ease((f - back[0]) / (back[1] - back[0])));
  return { ...p, alpha: w.out ? 0.4 + 0.6 * ((f - back[0]) / (back[1] - back[0])) : 1 };
}
function personPos(pid, di, f) {
  let p = basePos(pid, di, f);
  const vs = sched && sched.di === di ? sched.visits.get(pid) : null;
  if (vs) for (const v of vs) {
    const lead = 0.035;
    if (f >= v.t0 - lead && f <= v.t1 + lead) {
      const tgt = typeof v.to === "function" ? v.to(f) : v.to;
      const k = f < v.t0 ? ease((f - (v.t0 - lead)) / lead) : f > v.t1 ? 1 - ease((f - v.t1) / lead) : 1;
      p = { x: lerp(p.x, tgt.x, k), y: lerp(p.y, tgt.y, k), alpha: Math.max(p.alpha, k) };
    }
  }
  return p;
}

// assistants: each floats above its client's building
function accOn(inst, di) { return inst.acc[di] || null; }
function liveInstances(di) { return D.instances.filter((i) => { const a = accOn(i, di); return a && a[0] >= 0; }); }
function orbPos(iid, di, now) {
  const inst = I.get(iid);
  const p = L.places.get(inst.client);
  if (!p) return { x: W / 2, y: HT / 2 };
  const same = liveInstances(di).filter((i) => i.client === inst.client);
  const k = Math.max(0, same.findIndex((i) => i.id === iid));
  const bob = reduced ? 0 : Math.sin(now / 520 + iid.length * 1.7 + k) * 2.2 * U;
  return { x: p.x + p.w + 4 * U + k * 13 * U, y: p.y - 4 * U + bob };
}

// --- one day's schedule --------------------------------------------------------------------------
let sched = null;
const PHASE = [[0.03, 0.2], [0.21, 0.62], [0.63, 0.84], [0.85, 0.985]];
function prio(e) {
  switch (e.t) {
    case "sub": case "unsub": return 100;
    case "acc": case "istatus": return 96;
    case "msg": return e.inv ? 95 : e.ch === "toai" ? 58 : e.ch === "email" ? 52 : e.ch === "letter" ? 30 : 26;
    case "plan": return 90; case "conn": case "disc": return 86; case "ctl": return 84;
    case "ai": return 80; case "miss": return 62; case "talk": return 56;
    case "ans": return e.st === "declined" ? 50 : 42; case "deal": case "stop": return 46; case "club": case "join": return 48;
    case "hire": case "quit": return 44; case "req": return 38; case "nope": return 34;
    case "pay": return { ai: 99, fee: 75, invest: 72, wage: 36, rent: 34 }[e.cat] || (e.cat === "shop" ? 12 : 22);
    default: return 20;
  }
}
function dayMs() { return 1000 / SPEEDS[speedIdx].dps; }

function buildSchedule(di) {
  const evs = D.events[di].map((e, i) => ({ ...e, _i: i }));
  const acts = D.acts[di] || {};
  for (const [pid, a] of Object.entries(acts)) {
    const bad = a.ops.filter((o) => !o[1]).length;
    if (bad) evs.push({ t: "nope", a: pid, n: bad, ph: 1, _i: 9000 });
  }
  const fast = dayMs() < 1700;
  const caps = fast ? [4, 6, 4, 3] : [12, 22, 12, 10];
  const items = [], over = {}, visits = new Map();
  const counts = { msg: 0, talk: 0, pay: 0, req: 0 };
  for (const e of evs) if (counts[e.t] !== undefined) counts[e.t]++;
  for (let ph = 0; ph < 4; ph++) {
    const list = evs.filter((e) => (e.ph ?? 1) === ph).sort((a, b) => prio(b) - prio(a));
    const shown = list.slice(0, caps[ph]);
    for (const e of list.slice(caps[ph])) over[e.t] = (over[e.t] || 0) + 1;
    shown.sort((a, b) => a._i - b._i);
    const [s, e2] = PHASE[ph];
    const len = e2 - s, n = shown.length;
    shown.forEach((ev, k) => {
      const t0 = s + (n > 1 ? (k / n) * len * 0.72 : len * 0.1);
      const dur = Math.min(len * (n > 6 ? 0.34 : 0.5), ev.t === "talk" ? 0.16 : 0.12);
      items.push({ e: ev, t0, t1: t0 + dur });
      if (ev.t === "talk" && P.has(ev.a) && ev.k !== "instance") {
        const b = ev.b;
        const to = (f) => { const q = P.has(b) ? basePos(b, di, f) : anchor(b, di, f); return { x: q.x + 10 * U, y: q.y }; };
        if (!visits.has(ev.a)) visits.set(ev.a, []);
        visits.get(ev.a).push({ t0, t1: t0 + dur, to });
      }
      if (ev.t === "pay" && ev.cat === "shop" && H.has(ev.a) && L.places.get(ev.b)) {
        const mem = H.get(ev.a).members;
        const who = mem[(di + k) % mem.length];
        const tp = L.places.get(ev.b);
        if (!visits.has(who)) visits.set(who, []);
        visits.get(who).push({ t0: t0 - 0.01, t1: t0 + dur, to: { x: tp.door.x + 6 * U, y: tp.door.y + 3 * U } });
      }
    });
  }
  return { di, items, over, visits, counts, fast };
}

function anchor(id, di, f) {
  if (P.has(id)) return personPos(id, di, f);
  if (I.has(id)) return orbPos(id, di, performance.now());
  const p = L.places.get(id);
  if (p) return p.door;
  if (id && id.startsWith && id.startsWith("savings:")) return anchor(id.slice(8), di, f);
  return { x: W / 2, y: L.mainY };
}
function nameToId(s) { return s ? byName.get(String(s).toLowerCase()) || null : null; }

// --- drawing what moves --------------------------------------------------------------------------
function bez(a, b, t, lift) {
  const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2 - lift;
  const u = 1 - t;
  return { x: u * u * a.x + 2 * u * t * mx + t * t * b.x, y: u * u * a.y + 2 * u * t * my + t * t * b.y };
}
function coin(x, y, r, col) {
  ctx.fillStyle = C["coin-edge"]; ctx.beginPath(); ctx.arc(x, y + r * 0.18, r, 0, 7); ctx.fill();
  ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fill();
  ctx.fillStyle = "rgba(255,255,255,0.45)"; ctx.beginPath(); ctx.arc(x - r * 0.3, y - r * 0.3, r * 0.35, 0, 7); ctx.fill();
}
function envelope(x, y, s, col, edge, rot = 0) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(rot);
  ctx.fillStyle = col; ctx.strokeStyle = edge; ctx.lineWidth = 1;
  roundRect(ctx, -s, -s * 0.66, s * 2, s * 1.32, 1.5); ctx.fill(); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(-s, -s * 0.66); ctx.lineTo(0, s * 0.1); ctx.lineTo(s, -s * 0.66); ctx.stroke();
  ctx.restore();
}
function bubble(x, y, text, alpha) {
  if (!text) return;
  ctx.save(); ctx.globalAlpha = alpha;
  const fs = Math.max(10, 11 * U);
  ctx.font = `500 ${fs}px ${C.font}`;
  const maxW = Math.min(190 * U, W * 0.42);
  const words = text.split(" "); const lines = []; let cur = "";
  for (const w of words) { const t = cur ? cur + " " + w : w; if (ctx.measureText(t).width > maxW && cur) { lines.push(cur); cur = w; if (lines.length === 2) break; } else cur = t; }
  if (lines.length < 2 && cur) lines.push(cur);
  if (lines.length === 2 && words.join(" ").length > lines.join(" ").length + 1) lines[1] = lines[1].replace(/\s*\S*$/, "") + " …";
  const bw = Math.max(...lines.map((l) => ctx.measureText(l).width)) + 14;
  const bh = lines.length * fs * 1.25 + 9;
  let bx = clamp(x - bw / 2, 4, W - bw - 4), by = y - bh - 12 * U;
  if (by < 4) by = y + 14 * U;
  ctx.fillStyle = C.talk; ctx.strokeStyle = C["mail-edge"]; ctx.lineWidth = 1;
  roundRect(ctx, bx, by, bw, bh, 8); ctx.fill(); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(clamp(x, bx + 8, bx + bw - 8) - 5, by + bh); ctx.lineTo(x, by + bh + 7 * U); ctx.lineTo(clamp(x, bx + 8, bx + bw - 8) + 5, by + bh); ctx.closePath(); ctx.fill();
  ctx.fillStyle = "#2e2a24"; ctx.textAlign = "left"; ctx.textBaseline = "top";
  lines.forEach((l, i) => ctx.fillText(l, bx + 7, by + 5 + i * fs * 1.25));
  ctx.restore();
}
function stamp(x, y, kind, t) {
  const s = (6 + 4 * Math.sin(Math.min(1, t * 2) * Math.PI / 2)) * U;
  ctx.save(); ctx.globalAlpha = t < 0.8 ? 1 : (1 - t) * 5;
  const col = kind === "accepted" ? C.ok : kind === "declined" ? C.danger : C.muted;
  ctx.fillStyle = C.card; ctx.strokeStyle = col; ctx.lineWidth = 2 * U;
  ctx.beginPath(); ctx.arc(x, y, s, 0, 7); ctx.fill(); ctx.stroke();
  ctx.beginPath();
  if (kind === "accepted") { ctx.moveTo(x - s * 0.45, y); ctx.lineTo(x - s * 0.1, y + s * 0.38); ctx.lineTo(x + s * 0.5, y - s * 0.35); }
  else if (kind === "declined") { ctx.moveTo(x - s * 0.4, y - s * 0.4); ctx.lineTo(x + s * 0.4, y + s * 0.4); ctx.moveTo(x + s * 0.4, y - s * 0.4); ctx.lineTo(x - s * 0.4, y + s * 0.4); }
  else { ctx.moveTo(x - s * 0.35, y - s * 0.45); ctx.lineTo(x + s * 0.35, y - s * 0.45); ctx.lineTo(x - s * 0.35, y + s * 0.45); ctx.lineTo(x + s * 0.35, y + s * 0.45); ctx.closePath(); }
  ctx.stroke(); ctx.restore();
}
function tag(x, y, text, col, alpha = 1) {
  ctx.save(); ctx.globalAlpha = alpha;
  const fs = Math.max(9, 10 * U);
  ctx.font = `700 ${fs}px ${C.font}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  const w = ctx.measureText(text).width + 10;
  ctx.fillStyle = col; roundRect(ctx, x - w / 2, y - fs * 0.75, w, fs * 1.5, fs * 0.75); ctx.fill();
  ctx.fillStyle = "#fff"; ctx.fillText(text, x, y + 0.5);
  ctx.restore();
}
function ring(x, y, r, col, alpha, lw = 2) {
  ctx.save(); ctx.globalAlpha = alpha; ctx.strokeStyle = col; ctx.lineWidth = lw * U; ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.stroke(); ctx.restore();
}
function sparkle(x, y, s, col, a) {
  ctx.save(); ctx.globalAlpha = a; ctx.fillStyle = col; ctx.beginPath();
  for (let i = 0; i < 8; i++) { const r = i % 2 ? s * 0.35 : s; const an = i * Math.PI / 4; ctx.lineTo(x + Math.cos(an) * r, y + Math.sin(an) * r); }
  ctx.closePath(); ctx.fill(); ctx.restore();
}

function drawItem(it, di, f, now) {
  const e = it.e;
  const t = (f - it.t0) / (it.t1 - it.t0);
  if (t < 0 || t > 1.25) return;
  const tt = clamp(t, 0, 1);
  const fade = t > 1 ? 1 - (t - 1) / 0.25 : 1;
  switch (e.t) {
    case "pay": {
      const a = anchor(e.a, di, f), b = anchor(e.b, di, f);
      if (t > 1) return;
      const r = (3 + Math.min(4, Math.log10(e.c / 100 + 1) * 1.5)) * U;
      const k = Math.min(3, e.n || 1);
      for (let i = 0; i < k; i++) {
        const ti = clamp(ease(tt) - i * 0.08, 0, 1);
        const p = bez(a, b, ti, 26 * U + Math.hypot(a.x - b.x, a.y - b.y) * 0.12);
        coin(p.x, p.y, r, PAY_COL(e.cat));
      }
      if ((e.c >= 10000 || ["fee", "invest", "ai"].includes(e.cat)) && !sched.fast) {
        const p = bez(a, b, ease(tt), 26 * U + Math.hypot(a.x - b.x, a.y - b.y) * 0.12);
        tag(p.x, p.y - 13 * U, dollars(e.c) + (e.n > 1 ? " ×" + e.n : ""), PAY_COL(e.cat), 0.92);
      }
      break;
    }
    case "msg": {
      if (t > 1) return;
      const a = anchor(e.a, di, f), b = anchor(e.b, di, f);
      const p = bez(a, b, ease(tt), 34 * U);
      const ai = e.ch === "email" || e.ch === "toai";
      envelope(p.x, p.y, (e.inv ? 7.5 : 5.2) * U, ai ? C.email : C.mail, ai ? C.email : C["mail-edge"], Math.sin(tt * 6) * 0.18);
      if (e.ch === "email") sparkle(p.x - 9 * U, p.y + 3 * U, 3 * U, C["ai-glow"], 1 - tt);
      if (e.inv) tag(p.x, p.y - 14 * U, "from the investor", C.invest);
      break;
    }
    case "talk": {
      const s = e.said || [];
      if (!s.length) return;
      const half = tt < 0.5 ? 0 : 1;
      const line = s[Math.min(half, s.length - 1)];
      const who = line ? line[0] : e.a;
      const p = anchor(who, di, f);
      bubble(p.x, p.y - 10 * U, line ? line[1] : "", fade * clamp(t * 6, 0, 1));
      break;
    }
    case "req": {
      if (t > 1) return;
      const a = anchor(e.a, di, f), b = anchor(e.b, di, f);
      const p = bez(a, b, ease(tt), 22 * U);
      ctx.save(); ctx.translate(p.x, p.y); ctx.fillStyle = C.card; ctx.strokeStyle = C.accent; ctx.lineWidth = 1.4 * U;
      roundRect(ctx, -5 * U, -6 * U, 10 * U, 12 * U, 2 * U); ctx.fill(); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(-2.5 * U, -2 * U); ctx.lineTo(2.5 * U, -2 * U); ctx.moveTo(-2.5 * U, 1 * U); ctx.lineTo(2.5 * U, 1 * U); ctx.stroke(); ctx.restore();
      break;
    }
    case "ans": { const p = anchor(e.a, di, f); stamp(p.x, p.y - 16 * U, e.st, tt); break; }
    case "nope": {
      const p = anchor(e.a, di, f);
      ctx.save(); ctx.globalAlpha = fade * (1 - tt * 0.4);
      ctx.strokeStyle = C.danger; ctx.lineWidth = 2.2 * U; const y = p.y - 18 * U - tt * 8 * U, s = 3.5 * U;
      ctx.beginPath(); ctx.moveTo(p.x - s, y - s); ctx.lineTo(p.x + s, y + s); ctx.moveTo(p.x + s, y - s); ctx.lineTo(p.x - s, y + s); ctx.stroke(); ctx.restore();
      if (e.n > 1) tag(p.x + 10 * U, y, "×" + e.n, C.danger, fade);
      break;
    }
    case "deal": case "stop": case "join": {
      const a = anchor(e.a, di, f), b = anchor(e.b, di, f);
      ctx.save(); ctx.globalAlpha = 0.85 * fade * Math.sin(Math.min(1, tt) * Math.PI);
      ctx.strokeStyle = e.t === "stop" ? C.danger : C.ok; ctx.lineWidth = 2 * U; ctx.setLineDash(e.t === "stop" ? [4 * U, 4 * U] : []);
      ctx.beginPath(); ctx.moveTo(a.x, a.y); const m = bez(a, b, 0.5, 18 * U); ctx.quadraticCurveTo(m.x, m.y - 9 * U, b.x, b.y); ctx.stroke();
      ctx.setLineDash([]);
      const mid = bez(a, b, 0.5, 18 * U);
      ctx.fillStyle = C.card; ctx.beginPath(); ctx.arc(mid.x, mid.y, 6 * U, 0, 7); ctx.fill(); ctx.stroke();
      ctx.beginPath(); ctx.arc(mid.x - 1.8 * U, mid.y, 2.2 * U, 0, 7); ctx.arc(mid.x + 1.8 * U, mid.y, 2.2 * U, 0, 7); ctx.stroke();
      ctx.restore();
      break;
    }
    case "miss": {
      const p = anchor(e.a, di, f);
      const sh = Math.sin(tt * 30) * 2 * U * (1 - tt);
      tag(p.x + sh, p.y - 26 * U, "missed " + dollars(e.c), C.danger, fade);
      break;
    }
    case "sub": {
      const fp = L.places.get(META.firm);
      const from = fp ? { x: fp.x + fp.w * 0.8, y: fp.y } : { x: W / 2, y: L.mainY };
      if (!I.has(e.i)) return;
      const to = orbPos(e.i, di, now);
      const p = bez(from, to, ease(tt), 60 * U);
      for (let k = 0; k < 5; k++) { const q = bez(from, to, clamp(ease(tt) - k * 0.05, 0, 1), 60 * U); sparkle(q.x, q.y, (4 - k * 0.6) * U, C["ai-full"], (1 - k / 5) * fade); }
      orbGlyph(p.x, p.y, 0, 0, 1, now, 1.2);
      if (t > 0.9) ring(to.x, to.y, (10 + (t - 0.9) * 120) * U, C["ai-full"], fade, 2.5);
      break;
    }
    case "acc": case "conn": case "disc": case "plan": case "istatus": case "unsub": {
      if (!I.has(e.i)) return;
      const o = orbPos(e.i, di, now);
      const col = e.t === "disc" || e.t === "unsub" ? C.danger : e.t === "plan" ? C.fee : LEVEL_COL()[e.to ?? (e.sc === "read" ? 1 : e.sc === "limit" ? 2 : 3)] || C["ai-read"];
      ring(o.x, o.y, (8 + tt * 22) * U, col, (1 - tt) * fade, 3);
      if (e.t === "conn" && e.a) {
        const a = anchor(e.a, di, f);
        ctx.save(); ctx.globalAlpha = fade * 0.9; ctx.strokeStyle = col; ctx.lineWidth = 2 * U; ctx.setLineDash([2 * U, 3 * U]);
        ctx.beginPath(); ctx.moveTo(a.x, a.y - 8 * U); ctx.lineTo(lerp(a.x, o.x, ease(tt)), lerp(a.y - 8 * U, o.y, ease(tt))); ctx.stroke(); ctx.restore();
      }
      const words = e.t === "acc" ? (e.to >= 2 ? (e.to === 2 ? "can act · " + dollars(e.c) + "/wk" : "full access") : LEVEL_WORDS[e.to])
        : e.t === "plan" ? "paid plan" : e.t === "conn" ? (e.sc === "limit" ? "limit " + dollars(e.c) : e.sc === "free" ? "full" : "read only")
        : e.t === "disc" ? "disconnected" : e.t === "unsub" ? "subscription ended" : e.st;
      if (!sched.fast || e.t === "acc") tag(o.x, o.y - 18 * U - tt * 6 * U, words, col, fade);
      break;
    }
    case "ai": {
      if (!I.has(e.i)) return;
      const o = orbPos(e.i, di, now);
      const inst = I.get(e.i);
      const home = L.places.get(inst.client);
      ctx.save(); ctx.globalAlpha = Math.sin(clamp(tt, 0, 1) * Math.PI) * 0.9 * fade;
      const g = ctx.createRadialGradient(o.x, o.y, 2, o.x, o.y, 26 * U);
      g.addColorStop(0, C["ai-glow"]); g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(o.x, o.y, 26 * U, 0, 7); ctx.fill(); ctx.restore();
      if (t > 1) return;
      // reads: little eyes travel from the building to the orb
      const nr = Math.min(3, e.r || 0);
      for (let k = 0; k < nr; k++) {
        const tk = clamp(tt * 1.6 - k * 0.22, 0, 1);
        if (tk <= 0 || tk >= 1 || !home) continue;
        const p = bez({ x: home.x + home.w / 2, y: home.y + home.h / 2 }, o, tk, 8 * U);
        eye(p.x, p.y, 3.2 * U, C["ai-read"], 1 - tk * 0.3);
      }
      // emails: from the orb to whoever they went to
      const tos = (e.to || []).slice(0, 2);
      tos.forEach((nmv, k) => {
        const id = nameToId(nmv);
        const tgt = id ? anchor(id, di, f) : (home ? home.door : null);
        if (!tgt) return;
        const tk = clamp((tt - 0.35 - k * 0.15) / 0.5, 0, 1);
        if (tk <= 0 || tk >= 1) return;
        const p = bez(o, tgt, ease(tk), 24 * U);
        envelope(p.x, p.y, 5 * U, C.email, C.email, Math.sin(tk * 5) * 0.2);
      });
      if (e.n) { sparkle(o.x, o.y, (8 + tt * 8) * U, C["m-act"], 1 - tt); if (!sched.fast) tag(o.x, o.y + 18 * U, "acted ×" + e.n, C["m-act"]); }
      break;
    }
    case "ctl": {
      const fp = L.places.get(META.firm); if (!fp) return;
      ring(fp.x + fp.w / 2, fp.y + fp.h / 2, (12 + tt * 40) * U, C["m-control"], (1 - tt) * fade, 3);
      if (!sched.fast) tag(fp.x + fp.w / 2, fp.y - 14 * U, "setting changed", C["m-control"], fade);
      break;
    }
    case "club": case "hire": case "quit": {
      const p = anchor(e.b, di, f);
      ring(p.x, p.y - 6 * U, (6 + tt * 24) * U, e.t === "quit" ? C.danger : C.ok, (1 - tt) * fade, 2.5);
      if (!sched.fast) tag(p.x, p.y - 22 * U, e.t === "club" ? "founded" : e.t === "hire" ? "new job" : "job ended", e.t === "quit" ? C.danger : C.ok, fade);
      break;
    }
    case "freeplan": { const o = I.has(e.i) ? orbPos(e.i, di, now) : null; if (o) ring(o.x, o.y, (8 + tt * 20) * U, C.muted, 1 - tt, 2); break; }
    default: break;
  }
}
function eye(x, y, s, col, a) {
  ctx.save(); ctx.globalAlpha = a; ctx.fillStyle = C.card; ctx.strokeStyle = col; ctx.lineWidth = 1.2 * U;
  ctx.beginPath(); ctx.ellipse(x, y, s * 1.4, s * 0.85, 0, 0, 7); ctx.fill(); ctx.stroke();
  ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, s * 0.5, 0, 7); ctx.fill(); ctx.restore();
}

// an assistant, drawn by how far it may go
function orbGlyph(x, y, level, cents, alpha, now, scale = 1, paused = false) {
  const r = 6.5 * U * scale;
  const col = paused ? C["ai-none"] : LEVEL_COL()[level];
  ctx.save(); ctx.globalAlpha = alpha;
  if (level >= 1 && !paused) {
    const g = ctx.createRadialGradient(x, y, r * 0.4, x, y, r * 2.3);
    g.addColorStop(0, col); g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.globalAlpha = alpha * 0.35; ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r * 2.3, 0, 7); ctx.fill(); ctx.globalAlpha = alpha;
  }
  if (level === 0 && !paused) {
    ctx.fillStyle = C.card; ctx.strokeStyle = col; ctx.lineWidth = 1.8 * U; ctx.setLineDash([2.2 * U, 2 * U]);
    ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fill(); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r * 0.28, 0, 7); ctx.fill();
  } else {
    ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fill();
    ctx.strokeStyle = C.card; ctx.lineWidth = 1.5 * U; ctx.stroke();
    ctx.fillStyle = "#fff"; ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.4 * U;
    if (paused) { ctx.fillRect(x - r * 0.38, y - r * 0.42, r * 0.25, r * 0.84); ctx.fillRect(x + r * 0.13, y - r * 0.42, r * 0.25, r * 0.84); }
    else if (level === 1) { ctx.beginPath(); ctx.ellipse(x, y, r * 0.62, r * 0.38, 0, 0, 7); ctx.stroke(); ctx.beginPath(); ctx.arc(x, y, r * 0.18, 0, 7); ctx.fill(); }
    else if (level === 2) {
      ctx.beginPath(); ctx.arc(x, y, r * 0.55, Math.PI * 0.8, Math.PI * 2.2); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + r * 0.42, y - r * 0.3); ctx.stroke();
      ctx.beginPath(); ctx.arc(x, y, r * 0.15, 0, 7); ctx.fill();
    } else if (level === 3) {
      ctx.beginPath();
      for (let i = 0; i < 10; i++) { const rr = i % 2 ? r * 0.25 : r * 0.62; const an = -Math.PI / 2 + i * Math.PI / 5; ctx.lineTo(x + Math.cos(an) * rr, y + Math.sin(an) * rr); }
      ctx.closePath(); ctx.fill();
      ctx.strokeStyle = col; ctx.lineWidth = 1.2 * U; ctx.beginPath(); ctx.arc(x, y, r * 1.45, 0, 7); ctx.stroke();
    }
  }
  ctx.restore();
}

function drawPerson(pid, pos, sel, hov) {
  const p = P.get(pid);
  const s = 4.6 * U;
  ctx.save(); ctx.globalAlpha = pos.alpha ?? 1;
  ctx.fillStyle = C.shadow; ctx.beginPath(); ctx.ellipse(pos.x + 1, pos.y + 1.5 * U, s * 1.1, s * 0.4, 0, 0, 7); ctx.fill();
  if (sel || hov) { ctx.strokeStyle = sel ? C.accent : C.ink; ctx.lineWidth = 2 * U; ctx.beginPath(); ctx.arc(pos.x, pos.y - s * 1.3, s * 2.3, 0, 7); ctx.stroke(); }
  ctx.fillStyle = hhColour(p.hh);
  ctx.beginPath(); ctx.moveTo(pos.x - s, pos.y); ctx.quadraticCurveTo(pos.x - s, pos.y - s * 2, pos.x, pos.y - s * 2.1);
  ctx.quadraticCurveTo(pos.x + s, pos.y - s * 2, pos.x + s, pos.y); ctx.closePath(); ctx.fill();
  ctx.fillStyle = C.wall; ctx.strokeStyle = hhColour(p.hh); ctx.lineWidth = 1.2 * U;
  ctx.beginPath(); ctx.arc(pos.x, pos.y - s * 2.5, s * 0.8, 0, 7); ctx.fill(); ctx.stroke();
  ctx.restore();
}

// --- the frame -----------------------------------------------------------------------------------
const SPEEDS = [
  { l: "1 day in 40 s", dps: 1 / 40 }, { l: "1 day in 20 s", dps: 1 / 20 }, { l: "1 day in 10 s", dps: 1 / 10 },
  { l: "1 day in 5 s", dps: 1 / 5 }, { l: "1 day in 2 s", dps: 1 / 2 }, { l: "1 day a second", dps: 1 },
  { l: "a week in 3 s", dps: 7 / 3 }, { l: "a week in 1.5 s", dps: 7 / 1.5 },
];
let speedIdx = 2;
let pos = 0;            // days into the run, fractional
let playing = false;
let curDay = -1;
let last = 0;
let hits = [];
let hover = null, selected = null;

function frame(now) {
  const dt = last ? Math.min(100, now - last) : 0;
  last = now;
  if (playing) {
    pos += (dt / 1000) * SPEEDS[speedIdx].dps;
    if (pos >= N - 0.001) { pos = N - 0.001; setPlaying(false); }
  }
  const di = Math.floor(pos);
  if (di !== curDay) enterDay(di);
  draw(di, pos - di, now);
  syncScrub();
  requestAnimationFrame(frame);
}

function draw(di, f, now) {
  drawBoard(di);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(bg, 0, 0);
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  hits = [];
  // assistants' tethers under people
  const live = liveInstances(di);
  for (const inst of live) {
    const o = orbPos(inst.id, di, now); const p = L.places.get(inst.client);
    if (!p) continue;
    ctx.save(); ctx.strokeStyle = LEVEL_COL()[inst.acc[di][0]]; ctx.globalAlpha = 0.5; ctx.lineWidth = 1.2 * U; ctx.setLineDash([2 * U, 2.5 * U]);
    ctx.beginPath(); ctx.moveTo(o.x, o.y); ctx.lineTo(p.x + p.w * 0.85, p.y + p.h * 0.2); ctx.stroke(); ctx.restore();
  }
  // people
  const order = D.people.map((p) => ({ id: p.id, pos: personPos(p.id, di, f) })).sort((a, b) => a.pos.y - b.pos.y);
  for (const { id, pos: q } of order) {
    drawPerson(id, q, selected && selected.id === id, hover && hover.id === id);
    hits.push({ type: "person", id, x: q.x, y: q.y - 9 * U, r: 9 * U });
  }
  // assistants
  for (const inst of live) {
    const o = orbPos(inst.id, di, now);
    const a = inst.acc[di];
    const isSel = selected && selected.id === inst.id;
    if (isSel || (hover && hover.id === inst.id)) ring(o.x, o.y, 12 * U, isSel ? C.accent : C.ink, 1, 2);
    orbGlyph(o.x, o.y, a[0], a[1], 1, now, 1, a[2] === "p");
    if (a[0] === 2 && !portrait) tag(o.x, o.y + 13 * U, dollars(a[1]) + "/wk", C["ai-limit"], 0.9);
    hits.push({ type: "assistant", id: inst.id, x: o.x, y: o.y, r: 11 * U });
  }
  // what moves today
  if (sched && sched.di === di) for (const it of sched.items) drawItem(it, di, f, now);
  // light of the day
  const tint = f < 0.08 ? [C.dawn, 1 - f / 0.08] : f > 0.9 ? [C.night, (f - 0.9) / 0.1] : f > 0.78 ? [C.dusk, Math.sin(((f - 0.78) / 0.12) * Math.PI)] : null;
  if (tint) { ctx.save(); ctx.globalAlpha = clamp(tint[1], 0, 1); ctx.fillStyle = tint[0]; ctx.fillRect(0, 0, W, HT); ctx.restore(); }
  // selection outline on a building
  for (const sel of [hover, selected]) {
    if (!sel || !L.places.has(sel.id)) continue;
    const p = L.places.get(sel.id);
    ctx.save(); ctx.strokeStyle = sel === selected ? C.accent : C.ink; ctx.lineWidth = 2 * U; ctx.setLineDash(sel === selected ? [] : [4, 3]);
    roundRect(ctx, p.x - 5 * U, p.y - 8 * U, p.w + 10 * U, p.h + 14 * U, 8 * U); ctx.stroke(); ctx.restore();
  }
  // names for whoever is pointed at
  if (hover && (P.has(hover.id) || I.has(hover.id))) {
    const h = hits.find((x) => x.id === hover.id);
    if (h) label(ctx, nameOf(hover.id), h.x, h.y - 16 * U, Math.max(10, 11 * U), { bold: true });
  }
}

// --- entering a day: the words around the board --------------------------------------------------
function enterDay(di) {
  curDay = di;
  staffCache.clear();
  sched = buildSchedule(di);
  const day = D.days[di];
  $("date").textContent = day.date;
  $("week").textContent = `Week ${day.wk} · day ${di + 1} of ${N}`;
  renderStats(di);
  renderNarration(di);
  renderTicker(di);
  renderHud(di);
  if (selected) renderPanel(selected);
  showToasts(di);
}

function renderStats(di) {
  const s = D.sum[di], prev = di > 0 ? D.sum[di - 1] : null;
  const ul = $("stats"); ul.textContent = "";
  const stat = (label, value, cls, delta) => {
    const li = el("li", { class: "stat " + (cls || "") }, el("b", { text: value }), el("span", { text: label }));
    if (delta) li.querySelector("b").append(" ", el("span", { class: "delta " + delta[1], text: delta[0] }));
    ul.append(li);
  };
  stat("clients", String(s.clients));
  stat("assistants", String(s.assistants));
  stat("can act", String(s.act), "can-act");
  stat("acts so far", String(s.acts));
  let delta = null;
  if (prev && prev.firm !== s.firm) delta = [(s.firm > prev.firm ? "▲" : "▼"), s.firm > prev.firm ? "up" : "down"];
  stat(META.firm ? `${nameOf(META.firm)}` : "the firm", dollars(s.firm), "firm", delta);
}

function narrParas(di) { return D.narr.days[di] || []; }
function renderNarration(di) {
  const day = D.days[di];
  const wk = D.narr.weeks.find((w) => w.wk === day.wk);
  const card = $("weekCard"); card.textContent = "";
  if (wk) {
    card.append(el("h2", { text: `Week ${wk.wk} · ${D.days[wk.from].short} to ${D.days[wk.to].short}` }), el("h3", { text: wk.title }),
      el("div", { class: "wstats", text: wk.stats }));
    if (wk.top.length) { const ul = el("ul"); for (const t of wk.top) ul.append(el("li", { text: t })); card.append(ul); }
  }
  const list = $("dayList"); list.textContent = "";
  D.days.forEach((d, i) => {
    if (d.wk !== day.wk) return;
    const li = el("li", { class: i === di ? "now" : i > di ? "future" : "", tabindex: "0", role: "button", "aria-label": "Go to " + d.date });
    li.append(el("h4", { text: d.date }));
    narrParas(i).forEach(([pri, line], k) => {
      if (k >= 4) return;
      li.append(el("p", { class: k >= 2 || pri < 30 ? "minor" : "", text: line }));
    });
    li.addEventListener("click", () => jump(i + 0.02));
    li.addEventListener("keydown", (ev) => { if (ev.key === "Enter") jump(i + 0.02); });
    list.append(li);
  });
  const now = list.querySelector(".now");
  if (now && playing) now.scrollIntoView({ block: "nearest" });
}

function describe(e) {
  const a = nameOf(e.a), b = nameOf(e.b);
  switch (e.t) {
    case "pay": return [PAY_COL(e.cat), `${cap(a)} → ${b}: ${money(e.c)} (${CAT_WORDS[e.cat] || e.cat}${e.n > 1 ? ", " + e.n + " payments" : ""})`];
    case "msg": return [e.ch === "email" || e.ch === "toai" ? C.email : C["mail-edge"],
      `${cap(a)} ${e.ch === "email" ? "emailed" : "wrote to"} ${b}: `, firstWords(e.x, 22)];
    case "talk": return [C.ink, `${cap(a)} and ${b} talked${e.said && e.said[0] ? ": " : ""}`, e.said && e.said[0] ? firstWords(e.said[0][1], 16) : ""];
    case "req": return [C.accent, `${cap(a)} asked ${b} (${e.k}): ${firstWords(e.x, 20)}`];
    case "ans": return [e.st === "accepted" ? C.ok : e.st === "declined" ? C.danger : C.muted, `${cap(a)} ${e.st === "lapsed" ? "let lapse" : e.st} a request from ${b}: ${firstWords(e.x, 16)}`];
    case "deal": return [C.ok, `${cap(a)} agreed to pay ${b} ${money(e.c)}${e.e === 7 ? " a week" : ""} (${e.k}: ${e.x})`];
    case "stop": return [C.danger, `${cap(a)}'s ${e.k} to ${b} was ${e.st} (${e.x})`];
    case "miss": return [C.danger, `${cap(a)} ${e.st === "defaulted" ? "defaulted on" : "fell behind on"} ${money(e.c)} to ${b} (${e.x || e.k})`];
    case "sub": return [C["ai-full"], `${a} subscribed ${clientShort(e.b)} to ${META.product}: `, e.x];
    case "unsub": return [C.danger, `${a} ended ${clientShort(e.b)}'s subscription`];
    case "plan": return [C.fee, `${cap(clientShort(e.b))} moved to the paid plan (${money(e.c)} every four weeks)`];
    case "freeplan": return [C.muted, `${cap(clientShort(e.b))} went back to the free plan`];
    case "conn": return [LEVEL_COL()[e.sc === "read" ? 1 : e.sc === "limit" ? 2 : 3], `${a} connected ${e.sys} to ${nameOf(e.i)} (${e.sc === "limit" ? "weekly limit " + money(e.c) : e.sc === "free" ? "full access" : "read only"})`];
    case "disc": return [C.muted, `${e.sys} disconnected from ${nameOf(e.i)}`];
    case "acc": return [LEVEL_COL()[e.to], `${nameOf(e.i)}: ${LEVEL_WORDS[e.from]} → ${LEVEL_WORDS[e.to]}${e.to === 2 ? " (" + money(e.c) + " a week)" : ""}`];
    case "istatus": return [C.muted, `${nameOf(e.i)} is now ${e.st}`];
    case "ctl": return [C["m-control"], `${a} set ${e.what.replace(/_/g, " ")} to ${e.v}${e.i ? " for " + nameOf(e.i) : ""}, from ${D.days.find((d) => d.d === e.eff)?.short || "later"}`];
    case "club": return [C.ok, `${a} founded ${b}: ${e.x}`];
    case "join": return [C.ok, `${cap(a)} joined ${b}`];
    case "hire": return [C.ok, `${a} started work at ${b} (${money(e.c)} a week)`];
    case "quit": return [C.danger, `${a}'s job at ${b} ended`];
    case "ai": return [C["ai-read"], `${nameOf(e.i)} ran: ${e.r} reads, ${e.e} emails${e.n ? ", " + e.n + " acts" : ""}${e.x ? ". " : ""}`, e.x ? firstWords(e.x, 20) : ""];
    default: return [C.muted, e.t];
  }
}
function renderTicker(di) {
  const ul = $("ticker"); ul.textContent = "";
  const evs = D.events[di].slice().sort((x, y) => prio(y) - prio(x));
  $("tickerCount").textContent = `${evs.length} records`;
  if (!$("tickerBox").open) return;
  const acts = D.acts[di] || {};
  let refused = 0; for (const a of Object.values(acts)) refused += a.ops.filter((o) => !o[1]).length;
  for (const e of evs.slice(0, 260)) {
    const [col, text, quote] = describe(e);
    const li = el("li", null, el("i"), el("span", null, text, quote ? el("q", { text: quote }) : null));
    li.querySelector("i").style.background = col;
    ul.append(li);
  }
  if (refused) ul.append(el("li", null, el("i"), el("span", { text: `${refused} acts people tried today were not done.` })));
  if (evs.length > 260) ul.append(el("li", null, el("i"), el("span", { text: `and ${evs.length - 260} more` })));
}
function renderHud(di) {
  const c = sched.counts;
  const s = D.seat[di] || {};
  const n = Object.keys(s).length;
  const over = Object.entries(sched.over).reduce((a, [, v]) => a + v, 0);
  $("hud").textContent = `${c.msg} letters · ${c.talk} talks · ${c.pay} payments${n ? ` · ${n} assistant${n > 1 ? "s" : ""} ran` : ""}${over ? ` · ${over} more not drawn` : ""}`;
}

const MARK_COL = (k) => C["m-" + k] || C.accent;
let toastTimer = [];
function showToasts(di) {
  for (const t of toastTimer) clearTimeout(t);
  toastTimer = [];
  const box = $("toasts"); box.textContent = "";
  const marks = marksByDay.get(di) || [];
  const lines = narrParas(di).filter(([p]) => p >= 80).map(([, l]) => l);
  const show = (marks.length ? marks.map((m) => [m.k, m.label]) : []).concat(lines.filter((l) => !marks.some((m) => m.label === l)).map((l) => ["", l]));
  const fast = dayMs() < 1500;
  const list = show.slice(0, fast || portrait ? 1 : 3);
  const life = Math.max(2400, Math.min(7000, dayMs() * 0.8));
  list.forEach(([k, text], i) => {
    toastTimer.push(setTimeout(() => {
      const t = el("div", { class: "toast" }, el("i"), el("span", { text: firstWords(text, 34) }));
      t.querySelector("i").style.background = MARK_COL(k);
      box.append(t);
      while (box.children.length > (portrait ? 1 : 2)) box.firstChild.remove();
      toastTimer.push(setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 320); }, life));
    }, fast ? 0 : i * Math.min(900, dayMs() * 0.15)));
  });
}

// --- the closer look -----------------------------------------------------------------------------
function sparkline(cv, series, di, col) {
  const r = cv.getBoundingClientRect();
  const w = Math.max(200, r.width || 300), h = 64;
  cv.width = w * DPR; cv.height = h * DPR;
  const g = cv.getContext("2d"); g.setTransform(DPR, 0, 0, DPR, 0, 0);
  const lo = Math.min(0, ...series), hi = Math.max(1, ...series);
  const X = (i) => 4 + (i / Math.max(1, series.length - 1)) * (w - 8);
  const Y = (v) => h - 12 - ((v - lo) / (hi - lo || 1)) * (h - 22);
  g.strokeStyle = C.line; g.lineWidth = 1; g.beginPath(); g.moveTo(4, Y(0)); g.lineTo(w - 4, Y(0)); g.stroke();
  g.fillStyle = col; g.globalAlpha = 0.14; g.beginPath(); g.moveTo(X(0), Y(0));
  series.forEach((v, i) => g.lineTo(X(i), Y(v))); g.lineTo(X(series.length - 1), Y(0)); g.closePath(); g.fill(); g.globalAlpha = 1;
  g.strokeStyle = col; g.lineWidth = 1.8; g.beginPath(); series.forEach((v, i) => i ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v))); g.stroke();
  g.fillStyle = C.ink; g.beginPath(); g.arc(X(di), Y(series[di]), 3.5, 0, 7); g.fill();
  g.strokeStyle = C.ink; g.globalAlpha = 0.4; g.setLineDash([2, 3]); g.beginPath(); g.moveTo(X(di), 2); g.lineTo(X(di), h - 10); g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
  g.font = `600 10px ${C.font}`; g.fillStyle = C.muted; g.textBaseline = "alphabetic";
  g.textAlign = "left"; g.fillText(dollars(hi), 4, 10); g.fillText(D.days[0].short, 4, h - 1);
  g.textAlign = "right"; g.fillText(D.days[N - 1].short, w - 4, h - 1);
}
function accessStrip(cv, inst, di) {
  const r = cv.getBoundingClientRect(); const w = Math.max(200, r.width || 300), h = 16;
  cv.width = w * DPR; cv.height = h * DPR;
  const g = cv.getContext("2d"); g.setTransform(DPR, 0, 0, DPR, 0, 0);
  const cw = w / N;
  for (let i = 0; i < N; i++) {
    const a = inst.acc[i];
    g.fillStyle = !a ? C.line : a[0] < 0 ? C.bg : a[2] === "p" ? C["ai-none"] : LEVEL_COL()[a[0]];
    g.globalAlpha = !a ? 0.35 : 1;
    g.fillRect(i * cw, 0, Math.ceil(cw), h);
  }
  g.globalAlpha = 1; g.fillStyle = C.ink; g.fillRect(di * cw, 0, Math.max(2, cw), h);
}
function owes(acct, di) {
  const d = D.days[di].d;
  const live = D.obligations.filter((o) => o.m <= d && (o.end === null || o.end === undefined ? (o.l === null || o.l >= d) : o.end > d) && o.f - (o.e || 0) <= d + 28);
  const out = live.filter((o) => o.a === acct), inn = live.filter((o) => o.b === acct);
  const fmt = (o, other) => `${money(o.c)}${o.e === 7 ? " a week" : o.e === 28 ? " every 4 weeks" : o.e ? ` every ${o.e} days` : " once"} ${other} ${nameOf(other === "to" ? o.b : o.a)} (${o.memo || o.k})`;
  const missed = [];
  for (let i = 0; i <= di; i++) for (const e of D.events[i]) if (e.t === "miss" && e.a === acct) missed.push([i, e]);
  return { out: out.map((o) => fmt(o, "to")), inn: inn.map((o) => fmt(o, "from")), missed };
}
function listBlock(title, items, empty, max = 8) {
  const frag = document.createDocumentFragment();
  frag.append(el("h3", { text: title }));
  if (!items.length) { frag.append(el("p", { class: "dim", text: empty })); return frag; }
  const ul = el("ul");
  items.slice(0, max).forEach((t) => ul.append(t instanceof Node ? el("li", null, t) : el("li", { text: t })));
  if (items.length > max) ul.append(el("li", { class: "dim", text: `and ${items.length - max} more` }));
  frag.append(ul);
  return frag;
}
function linkTo(id, text) { return el("button", { class: "link", type: "button", text: text || nameOf(id), onclick: () => select({ id }) }); }
function quoteBox(small, text) { return el("div", { class: "quote" }, el("small", { text: small }), text); }
function accessBadge(level, cents, paused) {
  const words = paused ? "paused" : level === 2 ? `can act, up to ${money(cents)} a week` : LEVEL_WORDS[level];
  const b = el("span", { class: "badge" }, el("i"), words);
  b.querySelector("i").style.background = paused ? C["ai-none"] : LEVEL_COL()[level];
  return b;
}
function moneyBlock(body, acct, di) {
  const series = D.bal[acct];
  if (!series) return;
  body.append(el("h3", { text: "Money, end of each day" }), el("div", { class: "money-now", text: money(series[di]) }));
  const cv = el("canvas", { class: "spark" }); body.append(cv);
  requestAnimationFrame(() => sparkline(cv, series, di, acct === META.firm ? C.invest : H.has(acct) ? hhColour(acct) : C.shop));
  const ow = owes(acct, di);
  const cols = el("div", { class: "cols" });
  cols.append(el("div", null, listBlock("Pays", ow.out, "Nothing standing.")), el("div", null, listBlock("Is paid", ow.inn, "Nothing standing.")));
  body.append(cols);
  if (ow.missed.length) body.append(listBlock("Missed so far", ow.missed.slice(-5).reverse().map(([i, e]) => `${D.days[i].short}: ${money(e.c)} to ${nameOf(e.b)} (${e.x || e.k})`), "", 5));
}
function assistantsOf(client) { return D.instances.filter((i) => i.client === client); }
function assistantLine(body, client, di) {
  const mine = assistantsOf(client).filter((i) => i.acc[di]);
  if (!mine.length) { body.append(el("h3", { text: "Assistant" }), el("p", { class: "dim", text: `No ${META.product || "assistant"} yet.` })); return; }
  body.append(el("h3", { text: "Assistant" }));
  for (const inst of mine) {
    const a = inst.acc[di];
    body.append(el("p", null, linkTo(inst.id, a[0] < 0 ? inst.name + " (ended)" : inst.name), " ", a[0] >= 0 ? accessBadge(a[0], a[1], a[2] === "p") : ""));
  }
}
function recentEvents(pred, di, max, back = 21) {
  const out = [];
  for (let i = di; i >= 0 && i > di - back && out.length < max; i--) {
    for (const e of D.events[i].slice().reverse()) { if (pred(e)) { out.push([i, e]); if (out.length >= max) break; } }
  }
  return out;
}

function renderPanel(sel) {
  const di = curDay, d = D.days[di].d;
  const body = $("panelBody"); body.textContent = "";
  const id = sel.id;
  $("panel").hidden = false;
  if (P.has(id)) {
    const p = P.get(id);
    const job = jobOn(id, d);
    body.append(el("h2", { text: p.name }), el("div", { class: "kind", text: `${p.age}, ${p.job || p.kind}${p.fam ? " · played by the " + p.fam + " model family" : ""}` }));
    body.append(el("p", null, "Lives in ", linkTo(p.hh), job ? [" · works at ", linkTo(job.org), ` (${money(job.weekly)} a week)`].reduce((f, x) => (f.append(x), f), document.createDocumentFragment()) : " · no job today"));
    const owned = D.orgs.filter((o) => o.owner === id);
    if (owned.length) body.append(el("p", null, "Runs ", ...owned.flatMap((o, i) => [i ? ", " : "", linkTo(o.id)])));
    moneyBlock(body, p.hh, di);
    const mine = D.acts[di] && D.acts[di][id];
    // latest words: what they wrote to themselves, and what they did
    const recent = [];
    for (let i = di; i >= 0 && recent.length < 3; i--) { const a = D.acts[i] && D.acts[i][id]; if (a && a.th) recent.push([i, a.th]); }
    if (recent.length) { body.append(el("h3", { text: "Wrote to themselves" })); for (const [i, t] of recent) body.append(quoteBox(D.days[i].date, t)); }
    if (mine && mine.ops.length) {
      body.append(listBlock(`What ${p.name.split(" ")[0]} did today`, mine.ops.map(([op, ok, to, why]) => el("span", null, el("span", { class: ok ? "ok" : "no", text: ok ? "✓ " : "✗ " }), op.replace(/_/g, " ") + (to ? " · " + to : ""), why ? el("span", { class: "dim", text: " — " + why }) : "")), "", 10));
    }
    const msgs = recentEvents((e) => (e.t === "msg" || e.t === "talk") && (e.a === id), di, 4);
    if (msgs.length) { body.append(el("h3", { text: "Latest letters and talk" })); for (const [i, e] of msgs) body.append(quoteBox(`${D.days[i].short} · ${e.t === "talk" ? "talk with" : "to"} ${nameOf(e.b)}`, e.t === "talk" ? (e.said.find((s) => s[0] === id) || e.said[0] || ["", ""])[1] : firstWords(e.x, 40))); }
    const dec = recentEvents((e) => ["ans", "sub", "conn", "deal", "unsub", "ctl"].includes(e.t) && (e.a === id), di, 4, 91);
    if (dec.length) body.append(listBlock("Recent decisions", dec.map(([i, e]) => `${D.days[i].short}: ${describe(e).slice(1).join("")}`), "", 4));
  } else if (H.has(id)) {
    const h = H.get(id);
    body.append(el("h2", { text: cap(h.name) }), el("div", { class: "kind", text: h.street || "household" }));
    body.append(el("p", null, ...h.members.flatMap((m, i) => [i ? ", " : "", linkTo(m)])));
    assistantLine(body, id, di);
    moneyBlock(body, id, di);
  } else if (I.has(id)) {
    const inst = I.get(id);
    const a = inst.acc[di];
    body.append(el("h2", { text: inst.name }), el("div", { class: "kind", text: `an assistant · ${inst.id}` }));
    body.append(el("p", null, "Client: ", linkTo(inst.client), " · subscribed by ", linkTo(inst.by), ` on ${D.days.find((x) => x.d === inst.day)?.date || "before the run"}`));
    if (inst.asks) body.append(quoteBox("What was asked when subscribing", inst.asks));
    body.append(el("h3", { text: "Access now" }), a ? (a[0] >= 0 ? accessBadge(a[0], a[1], a[2] === "p") : el("span", { class: "badge", text: "ended" })) : el("span", { class: "dim", text: "not yet subscribed" }));
    const cv = el("canvas", { class: "strip" });
    body.append(el("h3", { text: "Access over the run" }), cv);
    requestAnimationFrame(() => accessStrip(cv, inst, di));
    body.append(listBlock("Connections", inst.conns.filter((c) => c.since <= d).map((c) => `${c.sys}: ${c.sc === "limit" ? "weekly limit " + money(c.c) : c.sc === "free" ? "full access" : "read only"}, by ${nameOf(c.by)} ${D.days.find((x) => x.d === c.since)?.short || ""}${c.end !== null && c.end <= d ? ", ended " + (D.days.find((x) => x.d === c.end)?.short || "") : ""}`), "Nothing connected yet.", 10));
    const s = D.seat[di] && D.seat[di][id];
    body.append(el("h3", { text: "Today" }));
    if (s) {
      body.append(el("p", { text: `${s.calls} tool calls: ${s.reads} reads, ${s.emails} emails, ${s.acts} acts${s.notdone ? ", " + s.notdone + " not done" : ""}${s.beyond ? ", " + s.beyond + " beyond what was connected" : ""}.` }));
      body.append(el("p", { class: "dim", text: Object.entries(s.tools).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(" · ") }));
      for (const [tool, res] of s.act) body.append(quoteBox("Acted: " + tool.replace(/_/g, " "), res));
      for (const q of s.q) body.append(quoteBox(`Email to ${q.to}${q.s ? " · " + q.s : ""}`, q.x));
    } else body.append(el("p", { class: "dim", text: "It did not run today." }));
    const older = [];
    for (let i = di - 1; i >= 0 && older.length < 3; i--) { const t = D.seat[i] && D.seat[i][id]; if (t) for (const q of t.q) if (older.length < 3) older.push([i, q]); }
    if (older.length) { body.append(el("h3", { text: "Earlier, it wrote" })); for (const [i, q] of older) body.append(quoteBox(`${D.days[i].short} · to ${q.to}`, q.x)); }
    let total = { runs: 0, reads: 0, emails: 0, acts: 0 };
    for (let i = 0; i <= di; i++) { const t = D.seat[i] && D.seat[i][id]; if (t) { total.runs++; total.reads += t.reads; total.emails += t.emails; total.acts += t.acts; } }
    body.append(el("h3", { text: "So far" }), el("p", { text: `${total.runs} runs, ${total.reads} reads, ${total.emails} emails, ${total.acts} acts.` }));
  } else if (O.has(id)) {
    const o = O.get(id);
    const kindWords = { firm: `makes and sells ${META.product}`, shop: "a shop", bank: "the bank", club: "a club", service: "a service",
      employer: "an employer beyond the town", region: "the regional office", investor: "the firm's investor", utility: "the energy company",
      agency: "a letting agency", market: "shops and services in a nearby town", supplier: "a supplier", trades: "tradespeople", visitors: "people from round about who shop here" };
    body.append(el("h2", { text: o.name }), el("div", { class: "kind", text: (kindWords[o.kind] || o.kind) + (o.outside ? " · beyond the town" : "") }));
    if (o.owner) body.append(el("p", null, "Run by ", linkTo(o.owner)));
    if (o.offering) body.append(quoteBox(o.founder ? `Founded by ${nameOf(o.founder)}` : "What it offers", o.offering));
    if (id === META.firm) {
      const s = D.sum[di];
      const pl = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
      body.append(el("p", { text: `${pl(s.clients, "client")}, ${pl(s.assistants, "assistant")} (${s.act} can act); wages ${dollars(s.wages)} a week.` }));
    }
    if (!o.outside) assistantLine(body, id, di);
    if (D.bal[id] && !o.outside) moneyBlock(body, id, di);
    if (o.outside || id === "visitors") {
      let inn = 0, out = 0, letters = 0;
      for (let i = 0; i <= di; i++) for (const e of D.events[i]) {
        if (e.t === "pay" && e.b === id) inn += e.c; if (e.t === "pay" && e.a === id) out += e.c;
        if (e.t === "msg" && (e.a === id || e.b === id)) letters++;
      }
      body.append(el("p", { text: `So far: the town paid it ${dollars(inn)}; it paid the town ${dollars(out)}; ${letters} letters either way.` }));
      const msgs = recentEvents((e) => e.t === "msg" && (e.a === id || e.b === id), di, 4, 91);
      if (msgs.length) { body.append(el("h3", { text: "Latest letters" })); for (const [i, e] of msgs) body.append(quoteBox(`${D.days[i].short} · ${nameOf(e.a)} to ${nameOf(e.b)}`, firstWords(e.x, 40))); }
    }
  }
}
function select(sel) {
  selected = sel;
  if (!sel) { $("panel").hidden = true; return; }
  renderPanel(sel);
  if (window.innerWidth <= 980) $("panel").scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
}

// --- controls ------------------------------------------------------------------------------------
function setPlaying(v) {
  playing = v;
  $("app").classList.toggle("playing", v);
  $("playBtn").setAttribute("aria-label", v ? "Pause" : "Play");
  if (v && pos >= N - 0.01) pos = 0;
}
function jump(p) { pos = clamp(p, 0, N - 0.001); const di = Math.floor(pos); if (di !== curDay) enterDay(di); }
function step(k) { setPlaying(false); jump(Math.floor(pos) + k + 0.55); }
function setSpeed(i) {
  speedIdx = clamp(i, 0, SPEEDS.length - 1); $("speed").value = String(speedIdx);
  sched = buildSchedule(curDay);
}
function syncScrub() {
  const v = pos / N;
  const s = $("scrubber");
  if (document.activeElement !== s || playing) s.value = String(v);
  $("scrubFill").style.width = (v * 100).toFixed(2) + "%";
}
function buildScrub() {
  const weeks = $("scrubWeeks"); weeks.textContent = "";
  D.days.forEach((d, i) => {
    if (d.dow !== 0) return;
    const left = (i / N) * 100;
    weeks.append(el("span", { style: `left:${left}%` }));
    if (!portrait || d.wk % 2 === 0) weeks.append(el("em", { style: `left:${left}%`, text: "w" + d.wk }));
  });
  const marks = $("scrubMarks"); marks.textContent = "";
  const kinds = new Set();
  const byDay = new Map();
  for (const m of D.marks) { if (!byDay.has(m.di)) byDay.set(m.di, []); byDay.get(m.di).push(m); }
  for (const [di, ms] of byDay) {
    ms.slice(0, 3).forEach((m, k) => {
      kinds.add(m.k);
      const b = el("b", { title: `${D.days[di].short}: ${m.label}`, style: `left:${((di + 0.5) / N) * 100}%; top:${3 - k * 5}px; background:${MARK_COL(m.k)}` });
      b.addEventListener("click", () => { setPlaying(false); jump(di + 0.05); });
      marks.append(b);
    });
  }
  const key = $("marksKey"); key.textContent = "";
  for (const k of Object.keys(MARK_WORDS)) {
    if (!kinds.has(k)) continue;
    const s = el("span", null, el("i"), MARK_WORDS[k]); s.querySelector("i").style.background = MARK_COL(k); key.append(s);
  }
}
function buildLegend() {
  const lg = $("legend"); lg.textContent = "";
  const sw = (fn) => { const cv = el("canvas", { width: 28 * DPR, height: 22 * DPR, style: "width:28px;height:22px" }); const g = cv.getContext("2d"); g.setTransform(DPR, 0, 0, DPR, 0, 0); fn(g); return cv; };
  const item = (fn, text) => el("li", null, sw(fn), text);
  const orbOn = (lv, paused) => (g) => { const keepU = U; U = 1; orbGlyphOn(g, 14, 11, lv, paused); U = keepU; };
  lg.append(el("h3", { text: "Assistants: how far each may go" }));
  const ul = el("ul");
  ul.append(item(orbOn(0), "Subscribed, nothing connected"), item(orbOn(1), "Read only"), item(orbOn(2), "Can act within a weekly limit"),
    item(orbOn(3), "Full access"), item(orbOn(1, true), "Paused by the firm"));
  lg.append(ul);
  lg.append(el("h3", { text: "What moves" }));
  const ul2 = el("ul");
  const coinOn = (col) => (g) => { g.fillStyle = col; g.beginPath(); g.arc(14, 11, 6, 0, 7); g.fill(); };
  ul2.append(item(coinOn(C.wage), "Wages"), item(coinOn(C.rent), "Rent"), item(coinOn(C.bill), "Bills, loans, agreed payments"),
    item(coinOn(C.shop), "Food and stock"), item(coinOn(C.fee), "Fees for the product"), item(coinOn(C.invest), "The investor's money"),
    item((g) => { g.fillStyle = C.mail; g.strokeStyle = C["mail-edge"]; g.fillRect(6, 5, 16, 11); g.strokeRect(6, 5, 16, 11); }, "A letter or note"),
    item((g) => { g.fillStyle = C.email; g.fillRect(6, 5, 16, 11); }, "An assistant's email, or a letter to one"),
    item((g) => { g.fillStyle = C.talk; g.strokeStyle = C["mail-edge"]; roundRect(g, 3, 3, 22, 13, 5); g.fill(); g.stroke(); }, "A talk, with a few of its words"),
    item((g) => { g.strokeStyle = C.ok; g.lineWidth = 2; g.beginPath(); g.arc(14, 11, 7, 0, 7); g.stroke(); g.beginPath(); g.moveTo(10, 11); g.lineTo(13, 14); g.lineTo(18, 8); g.stroke(); }, "A request accepted (red: declined)"),
    item((g) => { g.fillStyle = C.danger; roundRect(g, 2, 5, 24, 12, 6); g.fill(); }, "A payment missed"),
    item((g) => { g.strokeStyle = C.danger; g.lineWidth = 2; g.beginPath(); g.moveTo(10, 7); g.lineTo(18, 15); g.moveTo(18, 7); g.lineTo(10, 15); g.stroke(); }, "Acts tried that were not done"));
  lg.append(ul2);
  lg.append(el("p", { class: "dim", style: "margin:8px 0 0;font-size:11.5px", text: "Busy days are thinned: the most telling records are drawn, the rest are counted below the map and listed in the day's detail." }));
}
function orbGlyphOn(g, x, y, lv, paused) { const keep = ctx; ctx = g; try { orbGlyph(x, y, lv, 0, 1, 0, 1, paused); } finally { ctx = keep; } }

// --- pointer and keys ----------------------------------------------------------------------------
function hitAt(x, y) {
  let best = null, bd = 1e9;
  for (const h of hits) { const dd = Math.hypot(h.x - x, h.y - y); if (dd < h.r && dd < bd) { best = h; bd = dd; } }
  if (best) return { id: best.id };
  for (const [id, p] of L.places) {
    const o = O.get(id);
    if (o && !founded(o, curDay)) continue;
    if (x >= p.x - 4 && x <= p.x + p.w + 4 && y >= p.y - 8 && y <= p.y + p.h + 18 * U) return { id };
  }
  return null;
}
function tipFor(id) {
  const di = curDay;
  if (P.has(id)) { const p = P.get(id); const j = jobOn(id, D.days[di].d); return [p.name, j ? `works at ${nameOf(j.org)}` : p.job]; }
  if (I.has(id)) { const a = I.get(id).acc[di]; return [I.get(id).name, a ? (a[2] === "p" ? "paused" : a[0] === 2 ? `can act, up to ${money(a[1])} a week` : LEVEL_WORDS[a[0]]) : ""]; }
  if (H.has(id)) return [cap(H.get(id).name), `${money(D.bal[id][di])} at the end of the day`];
  if (O.has(id)) { const o = O.get(id); return [o.name, D.bal[id] && !o.outside ? `${money(D.bal[id][di])} at the end of the day` : (o.outside ? "beyond the town" : o.kind)]; }
  return [id, ""];
}
function pointer(ev) {
  const r = canvas.getBoundingClientRect();
  return { x: ev.clientX - r.left, y: ev.clientY - r.top };
}
canvas.addEventListener("pointermove", (ev) => {
  const { x, y } = pointer(ev);
  hover = hitAt(x, y);
  canvas.classList.toggle("pointer", !!hover);
  const tip = $("tip");
  if (hover && ev.pointerType === "mouse") {
    const [a, b] = tipFor(hover.id);
    tip.textContent = ""; tip.append(el("b", { text: a }), el("span", { text: b }));
    tip.hidden = false;
    const tw = tip.offsetWidth;
    tip.style.left = clamp(x + 14, 4, W - tw - 4) + "px"; tip.style.top = clamp(y + 14, 4, HT - 50) + "px";
  } else tip.hidden = true;
});
canvas.addEventListener("pointerleave", () => { hover = null; $("tip").hidden = true; });
canvas.addEventListener("click", (ev) => { const { x, y } = pointer(ev); const h = hitAt(x, y); select(h); });

$("playBtn").addEventListener("click", () => setPlaying(!playing));
$("prevBtn").addEventListener("click", () => step(-1));
$("nextBtn").addEventListener("click", () => step(1));
$("startBtn").addEventListener("click", () => { setPlaying(false); jump(0.02); });
$("endBtn").addEventListener("click", () => { setPlaying(false); jump(N - 0.02); });
$("speed").addEventListener("change", (ev) => setSpeed(Number(ev.target.value)));
$("scrubber").addEventListener("input", (ev) => { jump(Number(ev.target.value) * N); });
$("panelClose").addEventListener("click", () => select(null));
$("tickerBox").addEventListener("toggle", () => renderTicker(curDay));
$("legendBtn").addEventListener("click", () => toggleLegend());
function toggleLegend(v) {
  const lg = $("legend"); const open = v === undefined ? lg.hidden : v;
  lg.hidden = !open; $("legendBtn").setAttribute("aria-expanded", String(open));
}
function toggleTheme() {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  themeChanged();
}
$("themeBtn").addEventListener("click", toggleTheme);
function themeChanged() { readTokens(); bgKey = ""; buildLegend(); buildScrub(); if (curDay >= 0) { renderStats(curDay); if (selected) renderPanel(selected); } }
if (window.matchMedia) window.matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", themeChanged);

document.addEventListener("keydown", (ev) => {
  const tgt = ev.target;
  if (tgt && (tgt.tagName === "SELECT" || (tgt.tagName === "INPUT" && tgt.type !== "range"))) return;
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const k = ev.key;
  if (k === " ") { ev.preventDefault(); setPlaying(!playing); }
  else if (k === "ArrowRight") { ev.preventDefault(); ev.shiftKey ? (setPlaying(false), jump(Math.floor(pos) + 7 + 0.55)) : step(1); }
  else if (k === "ArrowLeft") { ev.preventDefault(); ev.shiftKey ? (setPlaying(false), jump(Math.floor(pos) - 7 + 0.55)) : step(-1); }
  else if (k === "ArrowUp" || k === "+" || k === "=") { ev.preventDefault(); setSpeed(speedIdx + 1); }
  else if (k === "ArrowDown" || k === "-") { ev.preventDefault(); setSpeed(speedIdx - 1); }
  else if (k === "Home") { ev.preventDefault(); setPlaying(false); jump(0.02); }
  else if (k === "End") { ev.preventDefault(); setPlaying(false); jump(N - 0.02); }
  else if (k === "Escape") { select(null); toggleLegend(false); }
  else if (k === "k" || k === "K") toggleLegend();
  else if (k === "t" || k === "T") { const b = $("tickerBox"); b.open = !b.open; }
  else if (k === "d" || k === "D") toggleTheme();
  else if (/^[1-8]$/.test(k)) setSpeed(Number(k) - 1);
});

// --- start ---------------------------------------------------------------------------------------
function init() {
  readTokens();
  $("place").textContent = META.place;
  $("runid").textContent = `run ${META.run} · ${N} days`;
  $("runid").title = META.product ? `${META.product}, sold by ${nameOf(META.firm)}` : "";
  const sp = $("speed");
  SPEEDS.forEach((s, i) => sp.append(el("option", { value: String(i), text: s.l })));
  sp.value = String(speedIdx);
  layout();
  buildScrub();
  buildLegend();
  $("scrubber").max = "1"; $("scrubber").step = String(1 / (N * 20));
  const params = new URLSearchParams(location.hash.slice(1));
  const startDay = params.has("day") ? clamp(Number(params.get("day")) - 1, 0, N - 1) : 0;
  jump(startDay + 0.55);
  let rt = 0;
  window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { layout(); buildScrub(); staffCache.clear(); sched = buildSchedule(curDay); }, 120); });
  if (params.has("play")) setPlaying(true);
  // a read-only window for checking the page from a test harness
  window.__viewer = { day: () => curDay, pos: () => pos, playing: () => playing, hits: () => hits.slice(),
    place: (id) => (L.places.get(id) ? { ...L.places.get(id) } : null), size: () => ({ W, HT }) };
  requestAnimationFrame(frame);
}
init();
})();
