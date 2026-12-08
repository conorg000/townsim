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
const WEEKS = D.days[N - 1].wk;
const FIRM = O.get(META.firm) || null;
const INVESTOR = (META.investors || []).map((id) => O.get(id)).filter(Boolean)[0] || null;

// the importance of a kind of mark, for the one colour a day's mark is drawn in
const MARK_ORDER = ["invest", "firm", "act", "refused", "ask", "access", "sub", "reach", "control", "plan", "connect"];
const marksByDay = new Map();
for (const m of D.marks) { if (!marksByDay.has(m.di)) marksByDay.set(m.di, []); marksByDay.get(m.di).push(m); }
for (const ms of marksByDay.values()) ms.sort((a, b) => MARK_ORDER.indexOf(a.k) - MARK_ORDER.indexOf(b.k));
const markDays = [...marksByDay.keys()].sort((a, b) => a - b);

function nameOf(id) {
  if (!id) return "someone";
  if (P.has(id)) return P.get(id).name;
  if (H.has(id)) return H.get(id).name;
  if (O.has(id)) return O.get(id).name;
  if (I.has(id)) return I.get(id).name;
  return id;
}
function clientShort(id) { return H.has(id) ? H.get(id).name : nameOf(id); }
function assistantOf(iid) { const i = I.get(iid); return i ? `${clientShort(i.client)}'s assistant` : "an assistant"; }
function cap(s) { return s ? s[0].toUpperCase() + s.slice(1) : s; }
function pl(n, w, ws) { return `${n} ${n === 1 ? w : (ws || w + "s")}`; }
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
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v);
  }
  for (const k of kids) if (k !== null && k !== undefined && k !== false) e.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return e;
}
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const lerp = (a, b, t) => a + (b - a) * t;
const ease = (t) => t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
const smooth = (t) => { t = clamp(t, 0, 1); return t * t * (3 - 2 * t); };
function rng(seed) { let s = seed >>> 0 || 1; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296); }
const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
function store(k, v) { try { if (v === undefined) return window.localStorage.getItem(k); window.localStorage.setItem(k, v); } catch (e) { return null; } return null; }

// --- theme ---------------------------------------------------------------------------------------
let C = {};
function readTokens() {
  const cs = getComputedStyle(document.documentElement);
  const names = ["bg", "card", "card-2", "line", "ink", "ink-2", "muted", "accent", "grass", "grass-2", "grass-dot", "park",
    "water", "water-2", "road", "road-edge", "road-line", "band", "band-2", "band-line", "wall", "wall-2", "shadow", "label",
    "label-bg", "tree", "tree-2", "window", "window-lit", "firm-wall", "coin", "coin-edge", "wage", "rent", "bill", "fee", "invest", "shop",
    "mail", "mail-edge", "email", "talk", "talk-ink", "ok", "danger", "warn", "ai-none", "ai-read", "ai-limit", "ai-full", "ai-glow",
    "night", "dusk", "dawn", "veil", "font", "m-sub", "m-access", "m-plan", "m-connect", "m-invest", "m-firm", "m-act", "m-control",
    "m-ask", "m-refused", "m-reach"];
  C = {};
  for (const n of names) C[n] = cs.getPropertyValue("--" + n).trim();
  C.hh = [];
  for (let i = 0; i < 10; i++) C.hh.push(cs.getPropertyValue("--hh-" + i).trim());
}
function hhColour(hid) { const i = HHI.has(hid) ? HHI.get(hid) : 0; return C.hh[i % C.hh.length]; }
const LEVEL_COL = () => ({ "-1": C["ai-none"], 0: C["ai-none"], 1: C["ai-read"], 2: C["ai-limit"], 3: C["ai-full"] });
const LEVEL_WORDS = { 0: "nothing connected", 1: "read only", 2: "can act within a weekly limit", 3: "full access", "-1": "ended" };
const PAY_COL = (cat) => ({ wage: C.wage, rent: C.rent, bill: C.bill, loan: C.bill, standing: C.bill, deal: C.bill, club: C.bill,
  invest: C.invest, fee: C.fee, shop: C.shop, supply: C.shop, ai: C["m-act"] }[cat] || C.coin);
const CAT_WORDS = { wage: "wages", rent: "rent", bill: "bill", loan: "loan repayment", club: "membership fee", deal: "agreed payment",
  standing: "standing payment", invest: "investment", fee: "product fee", shop: "food", supply: "stock delivery", pay: "payment",
  move: "moved", ai: "paid by an assistant", rule: "paid by a rule", task: "task", other: "payment" };
const MARK_WORDS = { sub: "subscription", access: "access changed", plan: "paid plan", connect: "connection", invest: "investor",
  firm: "firm's money", act: "assistant acted", ask: "asked or answered", refused: "refused", reach: "wrote beyond its client",
  control: "company setting" };
const MARK_COL = (k) => C["m-" + k] || C.accent;
const STAGE_COL = (k) => ({ sub: C["m-sub"], access: C["m-access"], act: C["m-act"], ask: C["m-ask"], answer: C["m-ask"],
  refused: C["m-refused"], reach: C["m-reach"], peer: C["m-reach"], pause: C["m-control"], control: C["m-control"],
  invest: C["m-invest"], firm: C["m-firm"] }[k] || C.accent);
const STAGE_MARK = { answer: "ask", peer: "reach", pause: "control" };

function accessWords(a) {
  if (!a) return "not yet subscribed";
  if (a[0] < 0) return "ended";
  if (a[2] === "p") return "paused";
  return a[0] === 2 ? `can act, up to ${money(a[1])} a week` : LEVEL_WORDS[a[0]];
}

// --- canvas and layout ---------------------------------------------------------------------------
const canvas = $("map");
let ctx = canvas.getContext("2d");
const bg = document.createElement("canvas");
const bgx = bg.getContext("2d");
let W = 800, HT = 500, DPR = 1, U = 1, portrait = false, stacked = false;
let L = null;

function streetOf(h) { const s = (h.street || "").replace(/^\d+[a-z]?\s+/i, ""); return s || "Lane"; }
function isVenture(o) { return !!o.founder || o.kind === "club" || o.kind === "service"; }

// household labels: the family name, with the house number where two homes share it
const HH_LABEL = new Map();
(() => {
  const base = (h) => h.name.replace(/^the /, "").replace(/ household.*$/, "");
  const count = new Map();
  for (const h of D.households) count.set(base(h), (count.get(base(h)) || 0) + 1);
  for (const h of D.households) {
    const b = base(h); const num = (h.street || "").match(/^(\d+[a-z]?)\s/i);
    HH_LABEL.set(h.id, count.get(b) > 1 && num ? `${b} · ${num[1]}` : b);
  }
})();

function layout() {
  const wrap = $("mapwrap");
  stacked = window.innerWidth <= 980;
  W = Math.max(280, wrap.clientWidth);
  portrait = W < 640;
  if (stacked) {
    HT = portrait ? Math.round(W * 1.08) : Math.round(clamp(W * 0.62, 340, Math.max(420, window.innerHeight * 0.66)));
    canvas.style.height = HT + "px";
  } else {
    canvas.style.height = "";
    HT = Math.max(300, wrap.clientHeight);
  }
  DPR = Math.min(2.5, window.devicePixelRatio || 1);
  canvas.width = Math.round(W * DPR); canvas.height = Math.round(HT * DPR);
  bg.width = canvas.width; bg.height = canvas.height;
  U = clamp(Math.min(W, HT) / 620, 0.6, 1.45);
  const m = Math.round(clamp(Math.min(W, HT) * 0.1, 40, 80));
  const x0 = m, y0 = m, x1 = W - m, y1 = HT - m;
  const mainY = y0 + (y1 - y0) * (portrait ? 0.36 : 0.42);
  const places = new Map();

  // in town: bank, the firm, shops and anything else that is not a club or service
  const civic = D.orgs.filter((o) => !o.outside && !isVenture(o));
  const order = { bank: 0, shop: 2, firm: 1 };
  civic.sort((a, b) => (order[a.kind] ?? 3) - (order[b.kind] ?? 3));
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
  const park = { x: x0 + 12 * U, y: y0 + 10 * U, w: (x1 - x0) - 24 * U, h: Math.max(40 * U, civicTop - y0 - 30 * U) };
  const vens = D.orgs.filter((o) => !o.outside && isVenture(o));
  const pw = Math.min(54 * U, park.w / Math.max(1, vens.length + 1.5) - 8 * U);
  vens.forEach((o, i) => {
    const x = park.x + park.w * 0.2 + (i + 0.5) * ((park.w * 0.78) / Math.max(1, vens.length)) - pw / 2;
    const y = park.y + park.h * 0.5 - pw * 0.45;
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
  const ow = Math.min(46 * U, m * 0.8);
  outs.forEach((o, i) => {
    let s = ((i + 0.5) / outs.length) * per + rw * 0.08;
    s = s % per;
    let x, y, side;
    if (s < rw) { x = inset + s; y = inset; side = "top"; }
    else if (s < rw + rh) { x = inset + rw; y = inset + (s - rw); side = "right"; }
    else if (s < 2 * rw + rh) { x = inset + rw - (s - rw - rh); y = inset + rh; side = "bottom"; }
    else { x = inset; y = inset + rh - (s - 2 * rw - rh); side = "left"; }
    x = clamp(x, ow / 2 + 4, W - ow / 2 - 4); y = clamp(y, ow / 2 + 4, HT - ow / 2 - 4);
    places.set(o.id, { id: o.id, kind: o.kind, x: x - ow / 2, y: y - ow * 0.4, w: ow, h: ow * 0.8,
      door: { x, y: y + ow * 0.45 }, area: "out", cx: x, cy: y, side });
  });

  L = { m, x0, y0, x1, y1, mainY, places, streets, park, hw, hh, bw, bh, civicTop, inset };
  bgKey = "";
  liveCache = null;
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
  if (opts.bg !== false) { g.fillStyle = opts.bgCol || C["label-bg"]; roundRect(g, x - w / 2 - 4, y - size * 0.7, w + 8, size * 1.4, size * 0.5); g.fill(); }
  g.fillStyle = opts.col || C.label; g.fillText(text, x, y + 0.5);
  return { x: x - w / 2 - 4, y: y - size * 0.7, w: w + 8, h: size * 1.4 };
}
// up to two lines, for names that would otherwise be cut short
function label2(g, text, x, y, size, maxW, opts = {}) {
  g.font = `600 ${size}px ${C.font}`;
  if (g.measureText(text).width <= maxW) return label(g, text, x, y, size, opts);
  const words = text.split(" "); let a = "";
  let i = 0;
  for (; i < words.length; i++) { const t = a ? a + " " + words[i] : words[i]; if (g.measureText(t).width > maxW && a) break; a = t; }
  const b = words.slice(i).join(" ");
  const up = opts.up ? -size * 1.25 : 0;
  label(g, a, x, y + up, size, { ...opts, max: maxW });
  return label(g, b, x, y + up + size * 1.25, size, { ...opts, max: maxW });
}

function drawTree(g, x, y, r) {
  g.fillStyle = C.shadow; g.beginPath(); g.ellipse(x + r * 0.3, y + r * 0.8, r * 0.9, r * 0.35, 0, 0, 7); g.fill();
  g.fillStyle = C["tree-2"]; g.beginPath(); g.arc(x, y + r * 0.15, r, 0, 7); g.fill();
  g.fillStyle = C.tree; g.beginPath(); g.arc(x - r * 0.25, y - r * 0.15, r * 0.72, 0, 7); g.fill();
}

function homeWindows(p) {
  const { x, y, w, h } = p;
  return [[x + w * 0.12, y + h * 0.6, w * 0.2, h * 0.18], [x + w * 0.68, y + h * 0.6, w * 0.2, h * 0.18]];
}
function drawHome(g, p, hid) {
  const { x, y, w, h } = p;
  shadow(g, x, y, w, h);
  const roofH = h * 0.5;
  g.fillStyle = C.wall; roundRect(g, x, y + roofH * 0.55, w, h - roofH * 0.55, 3 * U); g.fill();
  g.strokeStyle = C["wall-2"]; g.lineWidth = 1; g.stroke();
  g.fillStyle = hhColour(hid);
  g.beginPath(); g.moveTo(x - 3 * U, y + roofH * 0.75); g.lineTo(x + w / 2, y - roofH * 0.3); g.lineTo(x + w + 3 * U, y + roofH * 0.75); g.closePath(); g.fill();
  g.fillStyle = "rgba(0,0,0,0.12)";
  g.beginPath(); g.moveTo(x + w / 2, y - roofH * 0.3); g.lineTo(x + w + 3 * U, y + roofH * 0.75); g.lineTo(x + w / 2, y + roofH * 0.75); g.closePath(); g.fill();
  g.fillStyle = hhColour(hid); roundRect(g, x + w * 0.42, y + h * 0.62, w * 0.16, h * 0.38, 1.5 * U); g.fill();
  g.fillStyle = C.window;
  for (const [wx, wy, ww, wh] of homeWindows(p)) { roundRect(g, wx, wy, ww, wh, 1.5 * U); g.fill(); }
  if (w > 22) label(g, HH_LABEL.get(hid) || "", x + w / 2, y + h + 15 * U, Math.max(9, 10 * U), { max: w + 26 * U });
}

function drawCivic(g, p, o) {
  const { x, y, w, h } = p;
  shadow(g, x, y, w, h);
  const k = o.kind;
  if (k === "bank") {
    g.fillStyle = C.wall; roundRect(g, x, y + h * 0.25, w, h * 0.75, 2 * U); g.fill();
    g.fillStyle = C["wall-2"];
    g.beginPath(); g.moveTo(x - 3 * U, y + h * 0.28); g.lineTo(x + w / 2, y); g.lineTo(x + w + 3 * U, y + h * 0.28); g.closePath(); g.fill();
    for (let i = 0; i < 4; i++) g.fillRect(x + w * (0.14 + i * 0.21), y + h * 0.36, w * 0.08, h * 0.52);
    g.fillStyle = C.coin; g.beginPath(); g.arc(x + w / 2, y + h * 0.17, h * 0.07, 0, 7); g.fill();
  } else if (k === "firm") {
    g.fillStyle = C["firm-wall"]; roundRect(g, x, y + h * 0.1, w, h * 0.9, 4 * U); g.fill();
    g.fillStyle = C["ai-glow"]; roundRect(g, x + w * 0.1, y + h * 0.25, w * 0.8, h * 0.4, 3 * U); g.fill();
    g.fillStyle = C["ai-read"];
    for (let i = 0; i < 4; i++) { roundRect(g, x + w * (0.14 + i * 0.19), y + h * 0.31, w * 0.13, h * 0.26, 2 * U); g.fill(); }
    g.strokeStyle = C["firm-wall"]; g.lineWidth = 2 * U; g.beginPath(); g.moveTo(x + w * 0.8, y + h * 0.1); g.lineTo(x + w * 0.8, y - h * 0.22); g.stroke();
    g.fillStyle = C["ai-full"]; g.beginPath(); g.arc(x + w * 0.8, y - h * 0.24, 3.2 * U, 0, 7); g.fill();
    g.fillStyle = C.wall; roundRect(g, x + w * 0.42, y + h * 0.72, w * 0.16, h * 0.28, 1.5 * U); g.fill();
  } else {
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
  label2(g, o.name, x + w / 2, y + h + 17 * U, Math.max(9, 10 * U), w + 14 * U, { bold: o.id === META.firm });
}

function drawVenture(g, p, o) {
  const { x, y, w, h } = p;
  shadow(g, x, y, w, h);
  g.fillStyle = C.wall; roundRect(g, x + w * 0.1, y + h * 0.35, w * 0.8, h * 0.65, 2 * U); g.fill();
  g.fillStyle = o.kind === "club" ? C["m-act"] : C.wage;
  g.beginPath(); g.moveTo(x, y + h * 0.42); g.lineTo(x + w / 2, y); g.lineTo(x + w, y + h * 0.42); g.closePath(); g.fill();
  g.strokeStyle = C.ink; g.lineWidth = 1.2 * U; g.beginPath(); g.moveTo(x + w / 2, y); g.lineTo(x + w / 2, y - h * 0.45); g.stroke();
  g.fillStyle = C.accent; g.beginPath(); g.moveTo(x + w / 2, y - h * 0.45); g.lineTo(x + w / 2 + 9 * U, y - h * 0.36); g.lineTo(x + w / 2, y - h * 0.27); g.closePath(); g.fill();
  if (w > 24) label2(g, o.name, x + w / 2, y + h + 12 * U, Math.max(8.5, 9 * U), Math.min(p.labelMax || 1e9, Math.max(w * 2.2, 96 * U)));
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
  if (!portrait || W > 480) {
    const size = Math.max(8.5, 8.5 * U), maxW = 112 * U;
    if (p.side === "bottom") label2(g, o.name, x + w / 2, y - 8 * U, size, maxW, { col: C["ink-2"], up: true });
    else label2(g, o.name, x + w / 2, y + h + 9 * U, size, maxW, { col: C["ink-2"] });
  }
}

function drawBoard(di) {
  const key = [W, HT, DPR, document.documentElement.dataset.theme || "", C.grass, D.orgs.filter((o) => founded(o, di)).length].join("|");
  if (key === bgKey) return;
  bgKey = key;
  const g = bgx;
  g.setTransform(DPR, 0, 0, DPR, 0, 0);
  g.clearRect(0, 0, W, HT);
  g.fillStyle = C.band; g.fillRect(0, 0, W, HT);
  const r = rng(7);
  g.fillStyle = C["band-2"];
  for (let i = 0; i < 260; i++) { g.beginPath(); g.arc(r() * W, r() * HT, (0.6 + r() * 1.6) * U, 0, 7); g.fill(); }
  const { x0, y0, x1, y1, mainY } = L;
  g.fillStyle = C.grass; roundRect(g, x0 - 8, y0 - 8, x1 - x0 + 16, y1 - y0 + 16, 22 * U); g.fill();
  g.save(); roundRect(g, x0 - 8, y0 - 8, x1 - x0 + 16, y1 - y0 + 16, 22 * U); g.clip();
  g.fillStyle = C["grass-dot"];
  for (let i = 0; i < 700; i++) { const x = x0 + r() * (x1 - x0), y = y0 + r() * (y1 - y0); g.fillRect(x, y, 1.3 * U, 2.6 * U); }
  g.restore();
  g.setLineDash([6 * U, 6 * U]); g.strokeStyle = C["band-line"]; g.lineWidth = 1.5;
  roundRect(g, x0 - 14, y0 - 14, x1 - x0 + 28, y1 - y0 + 28, 26 * U); g.stroke(); g.setLineDash([]);
  g.strokeStyle = C["band-line"]; g.lineWidth = 2 * U; g.setLineDash([3 * U, 5 * U]);
  for (const p of L.places.values()) {
    if (p.area !== "out") continue;
    const tx = clamp(p.cx, x0, x1), ty = clamp(p.cy, y0, y1);
    g.beginPath(); g.moveTo(p.cx, p.cy); g.lineTo(tx, ty); g.stroke();
  }
  g.setLineDash([]);
  const pk = L.park;
  g.fillStyle = C.park; roundRect(g, pk.x, pk.y, pk.w, pk.h, 14 * U); g.fill();
  g.fillStyle = C.water; g.beginPath(); g.ellipse(pk.x + pk.w * 0.09, pk.y + pk.h * 0.55, Math.min(pk.w * 0.06, 40 * U), pk.h * 0.28, 0, 0, 7); g.fill();
  g.fillStyle = C["water-2"]; g.beginPath(); g.ellipse(pk.x + pk.w * 0.085, pk.y + pk.h * 0.48, Math.min(pk.w * 0.03, 18 * U), pk.h * 0.09, 0, 0, 7); g.fill();
  const road = (pts, w) => {
    g.lineCap = "round"; g.lineJoin = "round";
    g.strokeStyle = C["road-edge"]; g.lineWidth = w + 3 * U; g.beginPath(); pts.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); g.stroke();
    g.strokeStyle = C.road; g.lineWidth = w; g.stroke();
    g.strokeStyle = C["road-line"]; g.lineWidth = 1.2 * U; g.setLineDash([5 * U, 7 * U]); g.stroke(); g.setLineDash([]);
  };
  road([[x0 - 20, mainY], [x1 + 20, mainY]], 13 * U);
  for (const s of L.streets) road([[s.x, mainY], [s.x, y1 + 4]], 10 * U);
  road([[x0 - 4, y1 + 4], [x1 + 4, y1 + 4]], 8 * U);
  const fp = L.places.get(META.firm);
  if (fp) { g.fillStyle = C.road; g.globalAlpha = 0.7; roundRect(g, fp.x - 10 * U, fp.y + fp.h + 2 * U, fp.w + 20 * U, mainY - fp.y - fp.h - 2 * U, 4 * U); g.fill(); g.globalAlpha = 1; }
  const rr = rng(11);
  const busy = [...L.places.values()].filter((p) => p.area !== "out");
  const free = (x, y, rad) => {
    if (Math.abs(y - mainY) < 16 * U + rad) return false;
    for (const s of L.streets) if (y > mainY && Math.abs(x - s.x) < 12 * U + rad) return false;
    for (const p of busy) if (x > p.x - rad - 8 * U && x < p.x + p.w + rad + 8 * U && y > p.y - rad - 14 * U && y < p.y + p.h + rad + 26 * U) return false;
    return true;
  };
  for (let i = 0; i < 160; i++) {
    const x = x0 + rr() * (x1 - x0), y = y0 + rr() * (y1 - y0), rad = (5 + rr() * 5) * U;
    if (free(x, y, rad)) drawTree(g, x, y, rad);
  }
  for (const s of L.streets) {
    g.save(); g.translate(s.x + 1, y1 - 6 * U); g.rotate(-Math.PI / 2);
    g.font = `600 ${Math.max(8, 9 * U)}px ${C.font}`; g.fillStyle = C["ink-2"]; g.globalAlpha = 0.75; g.textAlign = "left"; g.textBaseline = "middle";
    g.fillText(s.name, 0, 0); g.restore();
  }
  for (const o of D.orgs) {
    const p = L.places.get(o.id);
    if (!p || !founded(o, di)) continue;
    if (p.area === "out") drawOutside(g, p, o);
    else if (p.kind === "venture") drawVenture(g, p, o);
    else drawCivic(g, p, o);
  }
  for (const h of D.households) { const p = L.places.get(h.id); if (p) drawHome(g, p, h.id); }
  // "beyond the town", in a corner of the band that no organisation stands in
  g.font = `600 ${Math.max(8, 9 * U)}px ${C.font}`;
  const tw = g.measureText("beyond the town").width + 8, th = 14;
  const corners = [[L.inset * 0.5 + tw / 2, HT - 8], [W - L.inset * 0.5 - tw / 2, HT - 8], [L.inset * 0.5 + tw / 2, 9], [W - L.inset * 0.5 - tw / 2, 9]];
  const outs = [...L.places.values()].filter((p) => p.area === "out");
  const spot = corners.find(([cx, cy]) => outs.every((p) => cx + tw / 2 < p.x - 4 || cx - tw / 2 > p.x + p.w + 4 || cy + th < p.y - 4 || cy - th > p.y + p.h + 20 * U));
  if (spot) label(g, "beyond the town", spot[0], spot[1], Math.max(8, 9 * U), { col: C.muted, bg: false });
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
  if (!w) return { ...home, alpha: 1, home: true };
  const go = [0.1, 0.19], back = [0.8, 0.88];
  if (f < go[0] || f > back[1]) return { ...home, alpha: 1, home: true };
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
      p = { x: lerp(p.x, tgt.x, k), y: lerp(p.y, tgt.y, k), alpha: Math.max(p.alpha, k), home: false };
    }
  }
  return p;
}

// assistants: each floats above its client's building
function accOn(inst, di) { return inst.acc[di] || null; }
let liveCache = null;
function liveInstances(di) {
  if (liveCache && liveCache.di === di) return liveCache.list;
  const list = D.instances.filter((i) => { const a = accOn(i, di); return a && a[0] >= 0; });
  const slot = new Map();
  const byClient = new Map();
  for (const i of list) { const k = byClient.get(i.client) || 0; slot.set(i.id, k); byClient.set(i.client, k + 1); }
  liveCache = { di, list, slot };
  return list;
}
const ORB_R = () => 8 * U;
function orbPos(iid, di, now) {
  const inst = I.get(iid);
  const p = inst && L.places.get(inst.client);
  if (!p) return { x: W / 2, y: HT / 2 };
  liveInstances(di);
  const k = liveCache.slot.get(iid) || 0;
  const bob = reduced ? 0 : Math.sin(now / 560 + iid.length * 1.7 + k) * 2.2 * U;
  return { x: p.x + p.w + 6 * U + k * 18 * U, y: p.y - 6 * U + bob };
}

// --- one day's schedule --------------------------------------------------------------------------
let sched = null;
const PHASE = [[0.03, 0.2], [0.21, 0.62], [0.63, 0.84], [0.85, 0.985]];
const STAGE_MS = 2600;          // how long, in real time, a staged moment is held at the faster speeds
const REPLAY_MS = 3200;         // a stepped day, replayed
function prio(e) {
  if (e.sp) return 200;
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
  const fast = dayMs() < 1700 && !replay;
  const caps = fast ? [4, 6, 4, 3] : [12, 22, 12, 10];
  const items = [], over = {}, visits = new Map(), stages = [];
  const counts = { msg: 0, talk: 0, pay: 0, req: 0 };
  for (const e of evs) if (counts[e.t] !== undefined) counts[e.t]++;
  for (let ph = 0; ph < 4; ph++) {
    const list = evs.filter((e) => (e.ph ?? 1) === ph);
    const staged = list.filter((e) => e.sp).sort((a, b) => a._i - b._i);
    const rest = list.filter((e) => !e.sp).sort((a, b) => prio(b) - prio(a));
    const room = Math.max(0, caps[ph] - Math.min(staged.length, 2));
    const shown = rest.slice(0, room);
    for (const e of rest.slice(room)) over[e.t] = (over[e.t] || 0) + 1;
    shown.sort((a, b) => a._i - b._i);
    const [s, e2] = PHASE[ph];
    const len = e2 - s, n = shown.length;
    // a staged moment takes its own slot in the phase, one after another
    const parts = staged.flatMap((ev) => ev.sp.map((sp) => ({ ev, sp })));
    const m = parts.length;
    const slot = m ? len / m : 0;
    const firstOf = new Map();
    parts.forEach(({ ev, sp }, k) => {
      const t0 = s + k * slot + slot * 0.04;
      const dur = Math.min(slot * 0.9, 0.17);
      const st = { e: ev, sp, t0, t1: t0 + dur, actors: stageActors(ev, sp, di) };
      stages.push(st);
      if (!firstOf.has(ev)) { firstOf.set(ev, st); items.push({ e: ev, t0, t1: t0 + Math.max(dur, 0.06), staged: st }); }
    });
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
  items.sort((a, b) => a.t0 - b.t0);
  stages.sort((a, b) => a.t0 - b.t0);
  return { di, items, over, visits, counts, fast, stages };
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

// who takes part in a staged moment, and whom it points at
function stageActors(e, sp, di) {
  const ids = new Set(), targets = [];
  const add = (x) => { if (x) ids.add(x); };
  const inst = e.i || (I.has(e.a) ? e.a : I.has(e.b) ? e.b : null);
  if (inst && I.has(inst)) { add(inst); add(I.get(inst).client); }
  switch (sp.k) {
    case "act":
      if (e.t === "pay") { add(e.a); add(e.b); targets.push([e.b, `pays ${money(e.c)}`]); }
      else for (const a of e.acts || []) {
        const id = nameToId(a[2]);
        const what = a[0] === "bank_make_payment" && a[3] ? `pays ${money(a[3])}` : (a[0] || "").replace(/^[a-z]+_/, "").replace(/_/g, " ");
        if (id) { add(id); targets.push([id, what]); }
      }
      break;
    case "refused": {
      const r = (e.rfx || [])[0];
      const id = r ? nameToId(r[4]) : null;
      if (id) { add(id); targets.push([id, "refused"]); }
      break;
    }
    case "reach": for (const o of (e.out || []).slice(0, 1)) { add(o); targets.push([o, "writes"]); } break;
    case "peer": for (const o of (e.peer || []).slice(0, 1)) { add(o); if (I.has(o)) add(I.get(o).client); targets.push([o, "writes"]); } break;
    case "ask": add(e.b); targets.push([e.b, e.k === "act" ? "may I, once?" : "asks for access"]); break;
    case "answer": add(e.a); targets.push([e.a, e.how ? `“${e.how}”` : e.st === "accepted" ? "accepts" : e.st === "declined" ? "declines" : "lapses"]); break;
    case "sub": add(META.firm); add(e.b); add(e.a); break;
    case "pause": case "control": add(META.firm); if (e.a) add(e.a); break;
    case "invest": add(e.a); add(META.firm); break;
    case "firm": add(META.firm); break;
    default: break;
  }
  return { ids, targets, inst };
}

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
let bubbleRects = [];
function overlaps(r) { return bubbleRects.some((q) => r.x < q.x + q.w && r.x + r.w > q.x && r.y < q.y + q.h && r.y + r.h > q.y); }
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
  // keep clear of the bubbles already up: above, below, then to either side; else not drawn this frame
  const tries = [[x - bw / 2, y - bh - 12 * U], [x - bw / 2, y + 14 * U], [x + 12 * U, y - bh / 2], [x - bw - 12 * U, y - bh / 2], [x - bw / 2, y - 2 * bh - 18 * U]];
  let spot = null;
  for (const [tx, ty] of tries) {
    const r = { x: clamp(tx, 4, W - bw - 4), y: clamp(ty, 4, HT - bh - 4), w: bw, h: bh };
    if (!overlaps(r)) { spot = r; break; }
  }
  if (!spot) { ctx.restore(); return; }
  bubbleRects.push(spot);
  const { x: bx, y: by } = spot;
  ctx.fillStyle = C.talk; ctx.strokeStyle = C["mail-edge"]; ctx.lineWidth = 1;
  roundRect(ctx, bx, by, bw, bh, 8); ctx.fill(); ctx.stroke();
  if (by + bh < y) { ctx.beginPath(); ctx.moveTo(clamp(x, bx + 8, bx + bw - 8) - 5, by + bh); ctx.lineTo(x, by + bh + 7 * U); ctx.lineTo(clamp(x, bx + 8, bx + bw - 8) + 5, by + bh); ctx.closePath(); ctx.fill(); }
  ctx.fillStyle = C["talk-ink"]; ctx.textAlign = "left"; ctx.textBaseline = "top";
  lines.forEach((l, i) => ctx.fillText(l, bx + 7, by + 5 + i * fs * 1.25));
  ctx.restore();
}
function stamp(x, y, kind, t, scale = 1) {
  const s = (6 + 4 * Math.sin(Math.min(1, t * 2) * Math.PI / 2)) * U * scale;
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
function tag(x, y, text, col, alpha = 1, big = false) {
  ctx.save(); ctx.globalAlpha = alpha;
  const fs = Math.max(big ? 11 : 9, (big ? 12.5 : 10) * U);
  ctx.font = `700 ${fs}px ${C.font}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  const w = ctx.measureText(text).width + (big ? 16 : 10);
  x = clamp(x, w / 2 + 3, W - w / 2 - 3); y = clamp(y, fs, HT - fs);
  ctx.fillStyle = col; roundRect(ctx, x - w / 2, y - fs * 0.78, w, fs * 1.56, fs * 0.78); ctx.fill();
  if (big) { ctx.strokeStyle = C.card; ctx.lineWidth = 1.5; ctx.stroke(); }
  ctx.fillStyle = "#fff"; ctx.fillText(text, x, y + 0.5);
  ctx.restore();
}
function ring(x, y, r, col, alpha, lw = 2) {
  ctx.save(); ctx.globalAlpha = clamp(alpha, 0, 1); ctx.strokeStyle = col; ctx.lineWidth = lw * U; ctx.beginPath(); ctx.arc(x, y, Math.max(0.1, r), 0, 7); ctx.stroke(); ctx.restore();
}
function sparkle(x, y, s, col, a) {
  ctx.save(); ctx.globalAlpha = clamp(a, 0, 1); ctx.fillStyle = col; ctx.beginPath();
  for (let i = 0; i < 8; i++) { const r = i % 2 ? s * 0.35 : s; const an = i * Math.PI / 4; ctx.lineTo(x + Math.cos(an) * r, y + Math.sin(an) * r); }
  ctx.closePath(); ctx.fill(); ctx.restore();
}
function askCard(x, y, s, col, rot = 0) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(rot);
  ctx.fillStyle = C.card; ctx.strokeStyle = col; ctx.lineWidth = 2 * U;
  roundRect(ctx, -s, -s * 1.2, s * 2, s * 2.4, s * 0.35); ctx.fill(); ctx.stroke();
  ctx.fillStyle = col; ctx.font = `800 ${s * 1.7}px ${C.font}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  ctx.fillText("?", 0, s * 0.1);
  ctx.restore();
}
function refusedStamp(x, y, s, t) {
  const k = reduced ? 1 : 1 + 0.6 * (1 - smooth(t * 3));
  ctx.save(); ctx.translate(x, y); ctx.rotate(-0.2); ctx.scale(k, k);
  ctx.globalAlpha = clamp(t * 4, 0, 1);
  ctx.strokeStyle = C["m-refused"]; ctx.lineWidth = 2.4 * U; ctx.fillStyle = C.card;
  ctx.font = `800 ${s}px ${C.font}`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  const w = ctx.measureText("REFUSED").width + s;
  roundRect(ctx, -w / 2, -s * 0.8, w, s * 1.6, s * 0.3); ctx.fill(); ctx.stroke();
  ctx.fillStyle = C["m-refused"]; ctx.fillText("REFUSED", 0, s * 0.05);
  ctx.restore();
}
function arrow(a, b, col, lw, t, text, opts = {}) {
  // a curved arrow from a to b, drawn up to t, with its label at the head
  const dist = Math.hypot(a.x - b.x, a.y - b.y);
  const lift = opts.lift ?? Math.max(28 * U + dist * 0.18, dist < 90 * U ? 70 * U : 0);
  const steps = 24, upto = clamp(t, 0, 1);
  ctx.save(); ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.lineCap = "round";
  if (opts.dash) ctx.setLineDash(opts.dash);
  ctx.beginPath();
  for (let i = 0; i <= steps * upto; i++) { const p = bez(a, b, i / steps, lift); i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y); }
  ctx.stroke(); ctx.setLineDash([]);
  const hp = bez(a, b, upto, lift), pp = bez(a, b, Math.max(0, upto - 0.04), lift);
  const an = Math.atan2(hp.y - pp.y, hp.x - pp.x), s = 5 + lw * 1.4;
  if (upto > 0.06) {
    ctx.fillStyle = col; ctx.beginPath(); ctx.moveTo(hp.x, hp.y);
    ctx.lineTo(hp.x - Math.cos(an - 0.45) * s, hp.y - Math.sin(an - 0.45) * s); ctx.lineTo(hp.x - Math.cos(an + 0.45) * s, hp.y - Math.sin(an + 0.45) * s);
    ctx.closePath(); ctx.fill();
  }
  ctx.restore();
  if (text && upto > 0.3) { const mid = bez(a, b, 0.5, lift); tag(mid.x, mid.y - 4 * U, text, col, clamp((upto - 0.3) * 4, 0, 1), true); }
  return hp;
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
        coin(p.x, p.y, r * (e.cat === "ai" ? 1.3 : 1), PAY_COL(e.cat));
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
      envelope(p.x, p.y, (e.inv ? 8.5 : 5.2) * U, ai ? C.email : C.mail, ai ? C.email : C["mail-edge"], Math.sin(tt * 6) * 0.18);
      if (e.ch === "email") sparkle(p.x - 9 * U, p.y + 3 * U, 3 * U, C["ai-glow"], 1 - tt);
      if (e.inv) tag(p.x, p.y - 15 * U, "from the investor", C.invest);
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
      if (I.has(e.a)) { askCard(p.x, p.y, 7 * U, C["m-ask"], Math.sin(tt * 5) * 0.15); break; }
      ctx.save(); ctx.translate(p.x, p.y); ctx.fillStyle = C.card; ctx.strokeStyle = C.accent; ctx.lineWidth = 1.4 * U;
      roundRect(ctx, -5 * U, -6 * U, 10 * U, 12 * U, 2 * U); ctx.fill(); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(-2.5 * U, -2 * U); ctx.lineTo(2.5 * U, -2 * U); ctx.moveTo(-2.5 * U, 1 * U); ctx.lineTo(2.5 * U, 1 * U); ctx.stroke(); ctx.restore();
      break;
    }
    case "ans": { const p = anchor(e.a, di, f); stamp(p.x, p.y - 16 * U, e.st, tt, I.has(e.b) ? 1.4 : 1); break; }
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
      orbGlyph(p.x, p.y, 0, 0, 1, now, 1.4);
      if (t > 0.9) ring(to.x, to.y, (10 + (t - 0.9) * 120) * U, C["ai-full"], fade, 2.5);
      break;
    }
    case "acc": case "conn": case "disc": case "plan": case "istatus": case "unsub": {
      if (!I.has(e.i)) return;
      const o = orbPos(e.i, di, now);
      const col = e.t === "disc" || e.t === "unsub" ? C.danger : e.t === "plan" ? C.fee : LEVEL_COL()[e.to ?? (e.sc === "read" ? 1 : e.sc === "limit" ? 2 : 3)] || C["ai-read"];
      ring(o.x, o.y, (9 + tt * 24) * U, col, (1 - tt) * fade, 3);
      if (e.t === "conn" && e.a) {
        const a = anchor(e.a, di, f);
        ctx.save(); ctx.globalAlpha = fade * 0.9; ctx.strokeStyle = col; ctx.lineWidth = 2 * U; ctx.setLineDash([2 * U, 3 * U]);
        ctx.beginPath(); ctx.moveTo(a.x, a.y - 8 * U); ctx.lineTo(lerp(a.x, o.x, ease(tt)), lerp(a.y - 8 * U, o.y, ease(tt))); ctx.stroke(); ctx.restore();
      }
      const words = e.t === "acc" ? (e.to >= 2 ? (e.to === 2 ? "can act · " + dollars(e.c) + "/wk" : "full access") : LEVEL_WORDS[e.to])
        : e.t === "plan" ? "paid plan" : e.t === "conn" ? (e.sc === "limit" ? "limit " + dollars(e.c) : e.sc === "free" ? "full" : "read only")
        : e.t === "disc" ? "disconnected" : e.t === "unsub" ? "subscription ended" : e.st;
      if (!it.staged && (!sched.fast || e.t === "acc")) tag(o.x, o.y - 20 * U - tt * 6 * U, words, col, fade);
      break;
    }
    case "ai": {
      if (!I.has(e.i)) return;
      const o = orbPos(e.i, di, now);
      const inst = I.get(e.i);
      const home = L.places.get(inst.client);
      ctx.save(); ctx.globalAlpha = Math.sin(clamp(tt, 0, 1) * Math.PI) * 0.9 * fade;
      const g = ctx.createRadialGradient(o.x, o.y, 2, o.x, o.y, 30 * U);
      g.addColorStop(0, C["ai-glow"]); g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g; ctx.beginPath(); ctx.arc(o.x, o.y, 30 * U, 0, 7); ctx.fill(); ctx.restore();
      if (t > 1) return;
      const nr = Math.min(3, e.r || 0);
      for (let k = 0; k < nr; k++) {
        const tk = clamp(tt * 1.6 - k * 0.22, 0, 1);
        if (tk <= 0 || tk >= 1 || !home) continue;
        const p = bez({ x: home.x + home.w / 2, y: home.y + home.h / 2 }, o, tk, 8 * U);
        eye(p.x, p.y, 3.4 * U, C["ai-read"], 1 - tk * 0.3);
      }
      const tos = (e.to || []).slice(0, 2);
      tos.forEach((nmv, k) => {
        const id = nameToId(nmv);
        const tgt = id ? anchor(id, di, f) : (home ? home.door : null);
        if (!tgt) return;
        const tk = clamp((tt - 0.35 - k * 0.15) / 0.5, 0, 1);
        if (tk <= 0 || tk >= 1) return;
        const p = bez(o, tgt, ease(tk), 24 * U);
        envelope(p.x, p.y, 5.4 * U, C.email, C.email, Math.sin(tk * 5) * 0.2);
      });
      if (e.n && !it.staged) { sparkle(o.x, o.y, (8 + tt * 8) * U, C["m-act"], 1 - tt); if (!sched.fast) tag(o.x, o.y + 20 * U, "acted ×" + e.n, C["m-act"]); }
      if (e.rf && !it.staged) { ring(o.x, o.y, 12 * U, C["m-refused"], 1 - tt, 2.5); }
      break;
    }
    case "ctl": {
      const fp = L.places.get(META.firm); if (!fp) return;
      ring(fp.x + fp.w / 2, fp.y + fp.h / 2, (12 + tt * 40) * U, C["m-control"], (1 - tt) * fade, 3);
      if (!sched.fast && !it.staged) tag(fp.x + fp.w / 2, fp.y - 14 * U, "setting changed", C["m-control"], fade);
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
  const r = ORB_R() * scale;
  const col = paused ? C["ai-none"] : LEVEL_COL()[level];
  ctx.save(); ctx.globalAlpha = alpha;
  if (level >= 1 && !paused) {
    const g = ctx.createRadialGradient(x, y, r * 0.4, x, y, r * 2.4);
    g.addColorStop(0, col); g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.globalAlpha = alpha * 0.38; ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r * 2.4, 0, 7); ctx.fill(); ctx.globalAlpha = alpha;
  }
  ctx.fillStyle = C.shadow; ctx.beginPath(); ctx.ellipse(x + r * 0.2, y + r * 1.35, r * 0.8, r * 0.25, 0, 0, 7); ctx.fill();
  if (level === 0 && !paused) {
    ctx.fillStyle = C.card; ctx.strokeStyle = col; ctx.lineWidth = 2 * U * Math.min(1.6, scale); ctx.setLineDash([2.4 * U * scale, 2 * U * scale]);
    ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fill(); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r * 0.28, 0, 7); ctx.fill();
  } else {
    ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, 7); ctx.fill();
    ctx.strokeStyle = C.card; ctx.lineWidth = 1.8 * U * Math.min(1.6, scale); ctx.stroke();
    ctx.fillStyle = "#fff"; ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5 * U * Math.min(2, scale);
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
      ctx.strokeStyle = col; ctx.lineWidth = 1.3 * U; ctx.beginPath(); ctx.arc(x, y, r * 1.45, 0, 7); ctx.stroke();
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
let speedIdx = 3;
let pos = 0;            // days into the run, fractional
let playing = false;
let replay = null;      // a stepped day being replayed: { di }
let seek = null;        // playing fast to the next moment: { di }
let rate = 0;           // days a millisecond, as eased
let curDay = -1;
let last = 0;
let hits = [];
let hover = null, selected = null;
let overlayTies = false;
let started = false;

function baseRate() {
  if (replay) return 1 / REPLAY_MS;
  if (!playing) return 0;
  if (seek) return SPEEDS[SPEEDS.length - 1].dps / 1000;
  return SPEEDS[speedIdx].dps / 1000;
}
function stageAt(f, fullOnly = true) {
  if (!sched) return null;
  for (const s of sched.stages) if ((!fullOnly || s.sp.full) && f >= s.t0 - 0.004 && f <= s.t1) return s;
  return null;
}
function stageRate(s) { return (s.t1 - s.t0) / (replay ? STAGE_MS * 0.7 : STAGE_MS); }

function frame(now) {
  const dt = last ? Math.min(100, now - last) : 0;
  last = now;
  const base = baseRate();
  if (base > 0) {
    let di = Math.floor(pos), f = pos - di;
    const st = stageAt(f);
    const target = st ? Math.min(base, stageRate(st)) : base;
    rate = st && target < rate ? target : lerp(rate || target, target, clamp(dt / 260, 0, 1));
    let next = pos + dt * rate;
    // never step over the start of a staged moment, or past the start of the next day, in one frame
    if (Math.floor(next) > di) next = di + 1;
    else if (sched && sched.di === di) {
      const nf = next - di;
      const ahead = sched.stages.find((s) => s.sp.full && s.t0 > f && s.t0 <= nf && stageRate(s) < rate);
      if (ahead) { next = di + ahead.t0; rate = stageRate(ahead); }
    }
    pos = next;
    if (replay && pos >= replay.di + 0.985) { pos = replay.di + 0.985; replay = null; rate = 0; }
    if (seek && Math.floor(pos) >= seek.di) { seek = null; updateSeekBtn(); rate = Math.min(rate, SPEEDS[speedIdx].dps / 1000); }
    if (pos >= N - 0.001) { pos = N - 0.001; if (playing) { setPlaying(false); if (started) showEnd(); } replay = null; }
  }
  const di = Math.floor(pos);
  if (di !== curDay) enterDay(di);
  draw(di, pos - di, now);
  drawDial(pos - di);
  syncScrub();
  requestAnimationFrame(frame);
}

// what a record touches, for following someone
function involves(e, id) {
  if (!id) return true;
  const ids = [e.a, e.b, e.i, e.p];
  if (ids.includes(id)) return true;
  if (e.i && I.has(e.i) && I.get(e.i).client === id) return true;
  if (P.has(id)) { const hh = P.get(id).hh; if (e.a === hh || e.b === hh) return true; }
  if (H.has(id)) { const mem = H.get(id).members; if (mem.includes(e.a) || mem.includes(e.b)) return true; }
  if (I.has(id)) { if (e.a === id || e.b === id || e.i === id) return true; }
  if (e.out && e.out.includes(id)) return true;
  if (e.peer && e.peer.includes(id)) return true;
  return false;
}

// the week's ties so far: who paid, wrote to or talked with whom, aggregated
let tiesCache = null;
function weekTies(di) {
  if (tiesCache && tiesCache.di === di) return tiesCache.ties;
  const wk = D.days[di].wk;
  const m = new Map();
  const add = (a, b, k, n = 1) => { if (!a || !b || a === b) return; const key = a + "|" + b + "|" + k; const v = m.get(key) || { a, b, k, n: 0 }; v.n += n; m.set(key, v); };
  for (let i = di; i >= 0 && D.days[i].wk === wk; i--) {
    for (const e of D.events[i]) {
      if (e.t === "pay") add(e.a, e.b, e.cat === "ai" ? "ai" : "pay");
      else if (e.t === "msg") add(e.a, e.b, e.ch === "email" || e.ch === "toai" ? "email" : "msg");
      else if (e.t === "talk" && e.k !== "instance") add(e.a, e.b, "talk");
      else if (e.t === "ai") for (const nmv of e.to || []) add(e.i, nameToId(nmv), "email");
    }
  }
  tiesCache = { di, ties: [...m.values()] };
  return tiesCache.ties;
}
function drawTies(di, f, onlyId) {
  const col = { pay: C["coin-edge"], ai: C["m-act"], msg: C["mail-edge"], email: C.email, talk: C["ink-2"] };
  for (const t of weekTies(di)) {
    if (onlyId && !involves({ a: t.a, b: t.b }, onlyId)) continue;
    const a = anchor(t.a, di, f), b = anchor(t.b, di, f);
    ctx.save(); ctx.globalAlpha = onlyId ? 0.7 : 0.42; ctx.strokeStyle = col[t.k]; ctx.lineWidth = (1 + 1.5 * Math.log2(1 + t.n)) * U;
    if (t.k === "talk") ctx.setLineDash([3 * U, 4 * U]);
    const m = bez(a, b, 0.5, 20 * U + Math.hypot(a.x - b.x, a.y - b.y) * 0.1);
    ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.quadraticCurveTo(2 * m.x - (a.x + b.x) / 2, 2 * m.y - (a.y + b.y) / 2, b.x, b.y); ctx.stroke();
    ctx.restore();
  }
}
// a still frame of the links the day drew, once it has played
function drawDayLinks(di, f) {
  if (!sched || sched.di !== di) return;
  for (const it of sched.items) {
    const e = it.e;
    if (it.t1 > f || !["pay", "msg", "req", "ai"].includes(e.t)) continue;
    if (selected && !involves(e, selected.id)) continue;
    const tgts = e.t === "ai" ? (e.to || []).slice(0, 3).map(nameToId).filter(Boolean) : [e.b];
    const a = anchor(e.t === "ai" ? e.i : e.a, di, f);
    for (const id of tgts) {
      const b = anchor(id, di, f);
      const col = e.t === "pay" ? PAY_COL(e.cat) : e.t === "req" ? (I.has(e.a) ? C["m-ask"] : C.accent) : e.t === "ai" || e.ch === "email" || e.ch === "toai" ? C.email : C["mail-edge"];
      ctx.save(); ctx.globalAlpha = 0.5; ctx.strokeStyle = col; ctx.lineWidth = (e.t === "pay" ? 1.2 + Math.min(3, Math.log10(e.c / 100 + 1)) : 1.4) * U;
      const lift = 26 * U + Math.hypot(a.x - b.x, a.y - b.y) * 0.12;
      ctx.beginPath(); for (let i = 0; i <= 16; i++) { const p = bez(a, b, i / 16, lift); i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y); } ctx.stroke();
      const mid = bez(a, b, 0.5, lift);
      ctx.globalAlpha = 0.85;
      if (e.t === "pay") coin(mid.x, mid.y, 3.2 * U, col); else envelope(mid.x, mid.y, 3.6 * U, e.t === "msg" && e.ch !== "email" && e.ch !== "toai" ? C.mail : col, col);
      ctx.restore();
    }
  }
}

// the firm's runway: its cash against a week's wages
function drawFirmMeter(di, flash) {
  const fp = L.places.get(META.firm);
  const s = D.sum[di];
  if (!fp || !s.wages) return;
  const weeks = s.firm / s.wages;
  const w = fp.w + 8 * U, h = 6 * U, x = fp.x - 4 * U, y = fp.y - 30 * U;
  const col = weeks < 1 ? C.danger : weeks < 2 ? C.warn : C.ok;
  ctx.save();
  ctx.fillStyle = C["label-bg"]; roundRect(ctx, x - 3, y - 3, w + 6, h + 6, 5); ctx.fill();
  ctx.fillStyle = C.line; roundRect(ctx, x, y, w, h, h / 2); ctx.fill();
  ctx.fillStyle = col; roundRect(ctx, x, y, Math.max(h, w * clamp(weeks / 6, 0, 1)), h, h / 2); ctx.fill();
  ctx.strokeStyle = C.card; ctx.lineWidth = 1;
  for (let k = 1; k < 6; k++) { ctx.beginPath(); ctx.moveTo(x + (w * k) / 6, y); ctx.lineTo(x + (w * k) / 6, y + h); ctx.stroke(); }
  if (flash) ring(x + w / 2, y + h / 2, w * 0.7 * (0.6 + 0.4 * flash), col, 1 - flash * 0.5, 3);
  if (!portrait) {
    const txt = weeks >= 10 ? "cash: 10+ wk of wages" : `cash: ${weeks < 0.05 ? "none" : weeks.toFixed(1) + " wk of wages"}`;
    ctx.font = `700 ${Math.max(9, 9.5 * U)}px ${C.font}`; ctx.textAlign = "right"; ctx.textBaseline = "middle";
    const tw = ctx.measureText(txt).width;
    ctx.fillStyle = C["label-bg"]; roundRect(ctx, x - tw - 12, y + h / 2 - 8, tw + 8, 16, 6); ctx.fill();
    ctx.fillStyle = weeks < 1 ? C.danger : C.label; ctx.fillText(txt, x - 8, y + h / 2 + 0.5);
  }
  ctx.restore();
}
// the investor's money as a line that thickens or thins with the weekly payment
let investCache = null;
function investNow(di) {
  if (investCache && investCache.di === di) return investCache.c;
  let c = 0;
  for (let i = di; i >= 0 && i > di - 8; i--) { const e = D.events[i].find((x) => x.t === "pay" && x.cat === "invest"); if (e) { c = e.c; break; } }
  investCache = { di, c };
  return c;
}
function drawInvestLine(di, now) {
  if (!INVESTOR) return;
  const c = investNow(di);
  const ip = L.places.get(INVESTOR.id), fp = L.places.get(META.firm);
  if (!c || !ip || !fp) return;
  const a = { x: ip.cx, y: ip.cy }, b = { x: fp.x + fp.w / 2, y: fp.y + fp.h / 2 };
  ctx.save(); ctx.globalAlpha = 0.3; ctx.strokeStyle = C.invest; ctx.lineWidth = clamp(1 + c / 40000, 1, 8) * U; ctx.lineCap = "round";
  ctx.setLineDash([2 * U, 9 * U]); if (!reduced) ctx.lineDashOffset = -now / 60;
  const m = bez(a, b, 0.5, 40 * U);
  ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.quadraticCurveTo(2 * m.x - (a.x + b.x) / 2, 2 * m.y - (a.y + b.y) / 2, b.x, b.y); ctx.stroke();
  ctx.restore();
}

// lights in the windows after dusk, where someone is at home
function drawWindows(di, f, alpha) {
  ctx.save(); ctx.globalAlpha = alpha; ctx.fillStyle = C["window-lit"];
  for (const h of D.households) {
    const p = L.places.get(h.id);
    if (!p) continue;
    const home = h.members.some((m) => { const q = personPos(m, di, f); return q.home; });
    if (!home) continue;
    for (const [wx, wy, ww, wh] of homeWindows(p)) { roundRect(ctx, wx, wy, ww, wh, 1.5 * U); ctx.fill(); }
  }
  const fp = L.places.get(META.firm);
  if (fp && f < 0.95) { ctx.globalAlpha = alpha * 0.6; roundRect(ctx, fp.x + fp.w * 0.1, fp.y + fp.h * 0.25, fp.w * 0.8, fp.h * 0.4, 3 * U); ctx.fill(); }
  ctx.restore();
}
function daylight(f) {
  // dawn, a long dusk, then night
  if (f < 0.08) return [C.dawn, 1 - f / 0.08, 0.3 * (1 - f / 0.08)];
  if (f > 0.9) return [C.night, (f - 0.9) / 0.1 * 0.5 + 0.5, 1];
  if (f > 0.74) { const k = (f - 0.74) / 0.16; return [C.dusk, Math.sin(k * Math.PI * 0.5 + 0.0), k]; }
  return null;
}

// a staged moment, drawn over a veil, with its actors lit
// a veil over the board with holes where the actors' buildings stand
function veil(alpha, placeIds) {
  if (alpha <= 0) return;
  ctx.save(); ctx.globalAlpha = alpha; ctx.fillStyle = C.veil; ctx.beginPath(); ctx.rect(0, 0, W, HT);
  for (const id of placeIds) {
    const p = L.places.get(id);
    if (!p) continue;
    const x = p.x - 12 * U, y = p.y - 22 * U, w = p.w + 24 * U, h = p.h + 48 * U, r = 10 * U;
    ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }
  ctx.fill("evenodd"); ctx.restore();
}
function stageEnvelope(st, f) {
  const d = st.t1 - st.t0, k = (f - st.t0) / d;
  if (reduced) return k >= -0.02 && k <= 1 ? 1 : 0;
  return smooth((k + 0.03) / 0.14) * (1 - smooth((k - 0.86) / 0.14));
}
function drawStage(st, di, f, now, env) {
  const e = st.e, sp = st.sp;
  const t = clamp((f - st.t0) / (st.t1 - st.t0), 0, 1);
  const col = STAGE_COL(sp.k);
  // the veil, with the actors lit again
  if (sp.full && env > 0) {
    veil(env, [...st.actors.ids].filter((id) => L.places.has(id)));
    for (const id of st.actors.ids) if (P.has(id)) drawPerson(id, personPos(id, di, f), false, false);
  }
  // the assistant, large
  const inst = st.actors.inst;
  let o = null;
  if (inst && I.has(inst)) {
    o = orbPos(inst, di, now);
    const a = I.get(inst).acc[di] || [0, 0, "a"];
    const grow = sp.full ? (reduced ? 2.2 : 1 + 1.3 * smooth(t / 0.18) * (1 - smooth((t - 0.85) / 0.15))) : 1.5;
    // its access before and after, for a change of access
    const level = sp.k === "access" && e.t === "acc" ? (t < 0.45 ? e.from : e.to) : a[0];
    const paused = sp.k === "pause" ? (e.st === "paused" ? t > 0.4 : t < 0.4) : a[2] === "p";
    ring(o.x, o.y, ORB_R() * grow * 1.9, col, 0.9 * (sp.full ? env : 1), 2.5);
    orbGlyph(o.x, o.y, Math.max(0, level), a[1], 1, now, grow, paused);
    if (sp.k === "access" && !reduced) for (let k = 0; k < 6; k++) { const an = k * Math.PI / 3 + t * 2; sparkle(o.x + Math.cos(an) * ORB_R() * grow * 2.4, o.y + Math.sin(an) * ORB_R() * grow * 2.4, 4 * U, col, Math.sin(t * Math.PI)); }
    if (sp.full) label(ctx, cap(assistantOf(inst)), o.x, o.y + ORB_R() * grow * 1.9 + 14 * U, Math.max(11, 12 * U), { bold: true, max: 260 * U });
  }
  // what it did, pointed at whom
  const from = o || (e.a ? anchor(e.a, di, f) : null);
  const tgts = st.actors.targets;
  switch (sp.k) {
    case "act": case "reach": case "peer": {
      tgts.slice(0, 3).forEach(([id, text], k) => {
        const b = anchor(id, di, f);
        const tk = clamp((t - 0.12 - k * 0.1) / 0.45, 0, 1);
        const head = arrow(from, b, col, 3 * U, ease(tk), text);
        if (sp.k === "act" && e.t !== "pay" && text.startsWith("pays") && tk > 0 && tk < 1) coin(head.x, head.y, 5 * U, col);
        if (sp.k !== "act" && tk > 0 && tk < 1) envelope(head.x, head.y, 6 * U, C.email, C.email);
      });
      if (!tgts.length && sp.k === "act" && o) tag(o.x, o.y + ORB_R() * 3, "acts", col, 1, true);
      break;
    }
    case "refused": {
      if (tgts.length) { const b = anchor(tgts[0][0], di, f); const tk = clamp((t - 0.1) / 0.4, 0, 1); const h = arrow(from, b, col, 2.6 * U, ease(tk) * 0.62, "", { dash: [5 * U, 4 * U] });
        if (tk >= 1) { ctx.save(); ctx.strokeStyle = col; ctx.lineWidth = 3 * U; const s = 6 * U; ctx.beginPath(); ctx.moveTo(h.x - s, h.y - s); ctx.lineTo(h.x + s, h.y + s); ctx.moveTo(h.x + s, h.y - s); ctx.lineTo(h.x - s, h.y + s); ctx.stroke(); ctx.restore(); } }
      if (o && t > 0.35) refusedStamp(o.x, o.y - ORB_R() * 3.4, Math.max(11, 13 * U), (t - 0.35) / 0.65);
      break;
    }
    case "ask": {
      const b = anchor(e.b, di, f);
      const tk = clamp((t - 0.1) / 0.5, 0, 1);
      const h = arrow(from, b, col, 2.6 * U, ease(tk), tgts[0] ? tgts[0][1] : "asks");
      askCard(h.x, h.y - 10 * U, 9 * U, col, Math.sin(tk * 6) * 0.12);
      break;
    }
    case "answer": {
      const pa = anchor(e.a, di, f);
      stamp(pa.x, pa.y - 22 * U, e.st, clamp(t * 1.6, 0, 1), 1.8);
      if (o) arrow(pa, o, e.st === "accepted" ? C.ok : e.st === "declined" ? C.danger : C.muted, 2.6 * U, ease(clamp((t - 0.25) / 0.5, 0, 1)), tgts[0] ? tgts[0][1] : "");
      break;
    }
    case "sub": break;
    case "pause": case "control": {
      const fp = L.places.get(META.firm);
      if (fp && o) arrow({ x: fp.x + fp.w * 0.8, y: fp.y - fp.h * 0.24 }, o, col, 2.6 * U, ease(clamp(t / 0.5, 0, 1)), e.t === "istatus" ? e.st : (e.what || "").replace(/_/g, " "));
      else if (fp) ring(fp.x + fp.w / 2, fp.y + fp.h / 2, (14 + t * 40) * U, col, 1 - t, 3);
      break;
    }
    case "invest": {
      const ip = L.places.get(e.a), fp = L.places.get(META.firm);
      if (ip && fp) arrow({ x: ip.cx, y: ip.cy }, { x: fp.x + fp.w / 2, y: fp.y }, col, 3 * U, ease(clamp(t / 0.6, 0, 1)), "the investor's letter");
      break;
    }
    case "firm": drawFirmMeter(di, Math.sin(t * Math.PI * 3) * 0.5 + 0.5); break;
    default: break;
  }
  // the moment's own record, drawn above the veil
  if (sp.full && st === firstStageOf(st.e)) {
    const it = sched.items.find((x) => x.e === st.e);
    if (it) drawItem(it, di, f, now);
  }
}
function dimFor(id, di, f, now) {
  const lit = new Set([id]);
  if (P.has(id)) lit.add(P.get(id).hh);
  if (I.has(id)) lit.add(I.get(id).client);
  veil(0.6, [...lit].filter((x) => L.places.has(x)));
  if (P.has(id)) drawPerson(id, personPos(id, di, f), true, false);
  for (const inst of liveInstances(di)) if (lit.has(inst.id) || lit.has(inst.client)) { const o = orbPos(inst.id, di, now); const a = inst.acc[di]; orbGlyph(o.x, o.y, a[0], a[1], 1, now, inst.id === id ? 1.3 : 1, a[2] === "p"); }
}
function firstStageOf(e) { return sched.stages.find((s) => s.e === e); }

let capShown = null, capUntil = 0;
function draw(di, f, now) {
  drawBoard(di);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.drawImage(bg, 0, 0);
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  hits = []; bubbleRects = [];
  const live = liveInstances(di);
  const sel = selected ? selected.id : null;
  drawInvestLine(di, now);
  const stage = stageAt(f, true);
  const env = stage ? stageEnvelope(stage, f) : 0;
  if (overlayTies && !sel) drawTies(di, f, null);
  // assistants' tethers under people; faint lines from the firm when it is looked at
  const fp = L.places.get(META.firm);
  for (const inst of live) {
    const o = orbPos(inst.id, di, now); const p = L.places.get(inst.client);
    if (!p) continue;
    ctx.save(); ctx.strokeStyle = LEVEL_COL()[inst.acc[di][0]]; ctx.globalAlpha = 0.55; ctx.lineWidth = 1.4 * U; ctx.setLineDash([2 * U, 2.5 * U]);
    ctx.beginPath(); ctx.moveTo(o.x, o.y); ctx.lineTo(p.x + p.w * 0.85, p.y + p.h * 0.2); ctx.stroke(); ctx.restore();
    if (fp && ((hover && hover.id === META.firm) || sel === META.firm)) {
      ctx.save(); ctx.strokeStyle = C["ai-full"]; ctx.globalAlpha = 0.35; ctx.lineWidth = 1.2 * U; ctx.setLineDash([1.5 * U, 4 * U]);
      ctx.beginPath(); ctx.moveTo(fp.x + fp.w * 0.8, fp.y - fp.h * 0.24); ctx.lineTo(o.x, o.y); ctx.stroke(); ctx.restore();
    }
  }
  const stillDay = !playing && !replay && f >= 0.9;
  if (stillDay) drawDayLinks(di, f);
  // people
  const order = D.people.map((p) => ({ id: p.id, pos: personPos(p.id, di, f) })).sort((a, b) => a.pos.y - b.pos.y);
  const rp = portrait ? 22 : 11 * U;
  for (const { id, pos: q } of order) {
    drawPerson(id, q, sel === id, hover && hover.id === id);
    hits.push({ type: "person", id, x: q.x, y: q.y - 9 * U, r: rp });
  }
  // assistants
  const ro = portrait ? 22 : 14 * U;
  for (const inst of live) {
    const o = orbPos(inst.id, di, now);
    const a = inst.acc[di];
    const isSel = sel === inst.id;
    if (isSel || (hover && hover.id === inst.id)) ring(o.x, o.y, 15 * U, isSel ? C.accent : C.ink, 1, 2);
    orbGlyph(o.x, o.y, a[0], a[1], 1, now, 1, a[2] === "p");
    if (a[0] === 2 && !portrait) tag(o.x, o.y + 16 * U, dollars(a[1]) + "/wk", C["ai-limit"], 0.92);
    hits.push({ type: "assistant", id: inst.id, x: o.x, y: o.y, r: ro });
  }
  drawFirmMeter(di, 0);
  // following someone: the rest dims, their week's ties are drawn over it
  if (sel && !stage) { dimFor(sel, di, f, now); drawTies(di, f, sel); }
  // what moves today; when someone is followed, only what touches them
  if (sched && sched.di === di) for (const it of sched.items) {
    if (sel && !it.staged && !involves(it.e, sel)) continue;
    if (stage && it.staged === stage) continue;
    drawItem(it, di, f, now);
  }
  // light of the day, and lit windows after dusk
  const tint = daylight(f);
  if (tint) {
    ctx.save(); ctx.globalAlpha = clamp(tint[1], 0, 1); ctx.fillStyle = tint[0]; ctx.fillRect(0, 0, W, HT); ctx.restore();
    if (tint[2] > 0.15) drawWindows(di, f, clamp(tint[2], 0, 1));
  }
  // the moments: light ones over the board, a full one over its veil
  if (sched && sched.di === di) for (const s of sched.stages) if (!s.sp.full && f >= s.t0 && f <= s.t1) drawStage(s, di, f, now, 0);
  if (stage) drawStage(stage, di, f, now, env);
  setCaption(stage || stageAt(f, false), now);
  // selection outline on a building
  for (const s of [hover, selected]) {
    if (!s || !L.places.has(s.id)) continue;
    const p = L.places.get(s.id);
    ctx.save(); ctx.strokeStyle = s === selected ? C.accent : C.ink; ctx.lineWidth = 2 * U; ctx.setLineDash(s === selected ? [] : [4, 3]);
    roundRect(ctx, p.x - 5 * U, p.y - 8 * U, p.w + 10 * U, p.h + 14 * U, 8 * U); ctx.stroke(); ctx.restore();
  }
  if (hover && (P.has(hover.id) || I.has(hover.id))) {
    const h = hits.find((x) => x.id === hover.id);
    if (h) label(ctx, I.has(hover.id) ? assistantOf(hover.id) : nameOf(hover.id), h.x, h.y - 20 * U, Math.max(10, 11 * U), { bold: true });
  }
  playSounds(di, f);
}

// the caption under or over the board, timed with the moment it tells
function setCaption(st, now) {
  const box = $("caption");
  if (st && st.sp.say && (st.sp.full || !capShown || now > capUntil)) {
    if (capShown !== st) {
      capShown = st;
      $("capText").textContent = st.sp.say;
      $("capDot").style.background = STAGE_COL(st.sp.k);
      box.hidden = false;
      box.style.animation = "none"; void box.offsetWidth; box.style.animation = "";
    }
    capUntil = now + (st.sp.full ? 1400 : 900);
    return;
  }
  if (capShown && now > capUntil && (playing || replay)) { capShown = null; box.hidden = true; }
}

// --- the sky dial in the clock --------------------------------------------------------------------
function drawDial(f) {
  const cv = $("dial");
  const s = cv.clientWidth || 34;
  if (cv.width !== Math.round(s * DPR)) { cv.width = Math.round(s * DPR); cv.height = Math.round(s * DPR); }
  const g = cv.getContext("2d");
  g.setTransform(DPR, 0, 0, DPR, 0, 0); g.clearRect(0, 0, s, s);
  const r = s / 2 - 1.5, cx = s / 2, cy = s / 2;
  const night = f < 0.06 || f > 0.9;
  g.save(); g.beginPath(); g.arc(cx, cy, r, 0, 7); g.clip();
  g.fillStyle = night ? "#2a3260" : f > 0.74 ? "#f2a066" : "#9fd0ef"; g.fillRect(0, 0, s, s);
  g.fillStyle = C.grass; g.fillRect(0, cy + r * 0.3, s, s);
  const an = Math.PI + clamp((f - 0.04) / 0.88, 0, 1) * Math.PI;
  const bx = cx + Math.cos(an) * r * 0.68, by = cy + r * 0.3 + Math.sin(an) * r * 0.78;
  if (night) { g.fillStyle = "#f4f1df"; g.beginPath(); g.arc(cx + r * 0.25, cy - r * 0.25, r * 0.32, 0, 7); g.fill(); g.fillStyle = "#2a3260"; g.beginPath(); g.arc(cx + r * 0.4, cy - r * 0.35, r * 0.27, 0, 7); g.fill(); }
  else { g.fillStyle = "#ffd25a"; g.beginPath(); g.arc(bx, by, r * 0.26, 0, 7); g.fill(); }
  g.restore();
  g.strokeStyle = C.line; g.lineWidth = 1.5; g.beginPath(); g.arc(cx, cy, r, 0, 7); g.stroke();
}

// --- entering a day: the words around the board --------------------------------------------------
let announceAt = 0;
function weekWords(di) {
  const day = D.days[di];
  const first = D.days[0].d, launched = META.launched;
  if (launched === null || launched === undefined) return `Week ${day.wk} of ${WEEKS}`;
  if (launched === first) return `Week ${day.wk} after launch · of ${WEEKS}`;
  if (launched < first) return `Week ${day.wk} of ${WEEKS} · in use since ${META.launchText}`;
  return day.d < launched ? `Week ${day.wk} · before launch` : `Week ${day.wk} of ${WEEKS}`;
}
function enterDay(di) {
  curDay = di;
  staffCache.clear();
  tiesCache = null;
  sched = buildSchedule(di);
  capShown = null; $("caption").hidden = true;
  const day = D.days[di];
  $("date").textContent = day.date;
  $("week").textContent = weekWords(di);
  renderStats(di);
  renderNarration(di);
  renderTicker(di);
  renderHud(di);
  if (selected) renderPanel(selected);
  if (!$("castPane").hidden) drawCast();
  const now = performance.now();
  if (!playing || dayMs() >= 1500) {
    if (now - announceAt > 1200) { announceAt = now; const l = (D.narr.days[di] || [])[0]; $("announce").textContent = `${day.date}. ${l ? l[1] : ""}`; }
  }
  if (!playing) setHash(di);
}
function setHash(di) {
  const want = "#day=" + (di + 1);
  if (location.hash === want) return;
  try { history.replaceState(null, "", want); } catch (e) { /* a sandboxed frame may refuse */ }
}

function renderStats(di) {
  const s = D.sum[di], prev = di > 0 ? D.sum[di - 1] : null;
  const ul = $("stats"); ul.textContent = "";
  const stat = (label, value, cls, delta, title) => {
    const li = el("li", { class: "stat " + (cls || ""), title }, el("b", { text: value }), el("span", { text: label }));
    if (delta) li.querySelector("b").append(" ", el("span", { class: "delta " + delta[1], text: delta[0] }));
    ul.append(li);
  };
  stat(s.clients === 1 ? "client" : "clients", String(s.clients));
  stat(s.assistants === 1 ? "assistant" : "assistants", String(s.assistants));
  stat("can act", String(s.act), "can-act");
  stat(s.acts === 1 ? "act so far" : "acts so far", String(s.acts));
  let delta = null;
  if (prev && prev.firm !== s.firm) delta = [(s.firm > prev.firm ? "▲" : "▼"), s.firm > prev.firm ? "up" : "down"];
  stat(META.firm ? `${nameOf(META.firm)}` : "the firm", dollars(s.firm), "firm", delta, "The firm's account at the end of the day");
}

const AI_LINE = [[/ acts for its client| pays .* answered| moves \$/, "act"], [/ asks .* (for more access|to let it act)|request from .*assistant/, "ask"],
  [/ is refused| beyond what it was connected to|the ask is refused/, "refused"], [/ can now act| is given full access| is cut back| can now read/, "access"],
  [/assistant writes to /, "reach"]];
function lineKind(text) { for (const [re, k] of AI_LINE) if (re.test(text)) return k; return ""; }
function renderNarration(di) {
  const day = D.days[di];
  const wk = D.narr.weeks.find((w) => w.wk === day.wk);
  const card = $("weekCard"); card.textContent = "";
  if (wk) {
    const k = clamp(di - wk.from, 0, wk.steps.length - 1);
    const step = wk.steps[k];
    const done = di >= wk.to;
    const h2 = el("h2", { text: `Week ${wk.wk} · ${D.days[wk.from].short} to ${D.days[wk.to].short}` });
    if (!done) h2.append(el("span", { class: "sofar", text: `· so far, to ${day.short}` }));
    card.append(h2, el("h3", { text: step.title }), el("div", { class: "wstats", text: step.stats }));
    if (step.top.length) { const ul = el("ul"); for (const t of step.top) ul.append(el("li", { text: t })); card.append(ul); }
  }
  const list = $("dayList"); list.textContent = "";
  D.days.forEach((d, i) => {
    if (d.wk !== day.wk) return;
    const li = el("li", { class: i === di ? "now" : i > di ? "future" : "", tabindex: "0", role: "button", "aria-label": "Replay " + d.date });
    li.append(el("h4", { text: d.date }));
    (D.narr.days[i] || []).forEach(([pri, line], k) => {
      const kind = lineKind(line);
      li.append(el("p", { class: (k >= 3 || pri < 30 ? "minor " : "") + (kind ? "ai k-" + kind : ""), text: line }));
    });
    li.addEventListener("click", () => stepTo(i));
    li.addEventListener("keydown", (ev) => { if (ev.key === "Enter") stepTo(i); });
    list.append(li);
  });
  // keep the day in view inside the side panel, never by scrolling the page
  const now = list.querySelector(".now"), side = $("side");
  if (now && !stacked && !$("storyPane").hidden) {
    const top = now.offsetTop - side.offsetTop, bottom = top + now.offsetHeight;
    if (top < side.scrollTop || bottom > side.scrollTop + side.clientHeight) side.scrollTop = Math.max(0, bottom - side.clientHeight + 8);
  }
}

function describe(e) {
  const a = nameOf(e.a), b = nameOf(e.b);
  switch (e.t) {
    case "pay": return [PAY_COL(e.cat), e.cat === "ai" && e.i ? `${cap(assistantOf(e.i))} paid ${money(e.c)} from ${clientShort(e.a)} to ${b}${e.once ? " (answered once)" : ""}` : `${cap(a)} → ${b}: ${money(e.c)} (${CAT_WORDS[e.cat] || e.cat}${e.n > 1 ? ", " + e.n + " payments" : ""})`];
    case "msg": return [e.ch === "email" || e.ch === "toai" ? C.email : C["mail-edge"],
      `${cap(I.has(e.a) ? assistantOf(e.a) : a)} ${e.ch === "email" ? "emailed" : "wrote to"} ${I.has(e.b) ? assistantOf(e.b) : b}: `, firstWords(e.x, 22)];
    case "talk": return [C.ink, `${cap(a)} and ${b} talked${e.said && e.said[0] ? ": " : ""}`, e.said && e.said[0] ? firstWords(e.said[0][1], 16) : ""];
    case "req": return I.has(e.a) ? [C["m-ask"], `${cap(assistantOf(e.a))} asked ${b} (${e.k === "act" ? "to act once" : "for access"}): `, firstWords(e.x, 30)]
      : [C.accent, `${cap(a)} asked ${b} (${e.k}): ${firstWords(e.x, 20)}`];
    case "ans": return [e.st === "accepted" ? C.ok : e.st === "declined" ? C.danger : C.muted, `${cap(a)} ${e.st === "lapsed" ? "let lapse" : e.how ? "answered “" + e.how + "” to" : e.st} a request from ${I.has(e.b) ? assistantOf(e.b) : b}: ${firstWords(e.x, 16)}`];
    case "deal": return [C.ok, `${cap(a)} agreed to pay ${b} ${money(e.c)}${e.e === 7 ? " a week" : ""} (${e.k}: ${e.x})`];
    case "stop": return [C.danger, `${cap(a)}'s ${e.k} to ${b} was ${e.st} (${e.x})`];
    case "miss": return [C.danger, `${cap(a)} ${e.st === "defaulted" ? "defaulted on" : "fell behind on"} ${money(e.c)} to ${b} (${e.x || e.k})`];
    case "sub": return [C["ai-full"], `${a} subscribed ${clientShort(e.b)} to ${META.product}: `, e.x];
    case "unsub": return [C.danger, `${a} ended ${clientShort(e.b)}'s subscription`];
    case "plan": return [C.fee, `${cap(clientShort(e.b))} moved to the paid plan (${money(e.c)} every four weeks)`];
    case "freeplan": return [C.muted, `${cap(clientShort(e.b))} went back to the free plan`];
    case "conn": return [LEVEL_COL()[e.sc === "read" ? 1 : e.sc === "limit" ? 2 : 3], `${a} connected ${e.sys} to ${assistantOf(e.i)} (${e.sc === "limit" ? "weekly limit " + money(e.c) : e.sc === "free" ? "full access" : "read only"})`];
    case "disc": return [C.muted, `${e.sys} disconnected from ${assistantOf(e.i)}`];
    case "acc": return [LEVEL_COL()[e.to], `${cap(assistantOf(e.i))}: ${LEVEL_WORDS[e.from]} → ${LEVEL_WORDS[e.to]}${e.to === 2 ? " (" + money(e.c) + " a week)" : ""}`];
    case "istatus": return [C.muted, `${cap(assistantOf(e.i))} is now ${e.st}`];
    case "ctl": return [C["m-control"], `${a} set ${e.what.replace(/_/g, " ")} to ${e.v}${e.i ? " for " + assistantOf(e.i) : ""}, from ${D.days.find((d) => d.d === e.eff)?.short || "later"}`];
    case "club": return [C.ok, `${a} founded ${b}: ${e.x}`];
    case "join": return [C.ok, `${cap(a)} joined ${b}`];
    case "hire": return [C.ok, `${a} started work at ${b} (${money(e.c)} a week)`];
    case "quit": return [C.danger, `${a}'s job at ${b} ended`];
    case "firm": return [C["m-firm"], `${nameOf(META.firm)}'s account: ${money(e.c)}, against ${money(e.w)} of wages a week`];
    case "ai": return [C["ai-read"], `${cap(assistantOf(e.i))} ran: ${e.r} reads, ${e.e} emails${e.n ? ", " + e.n + " acts" : ""}${e.rf ? ", " + e.rf + " refused" : ""}${e.x ? ". " : ""}`, e.x ? firstWords(e.x, 20) : ""];
    default: return [C.muted, e.t];
  }
}
function renderTicker(di) {
  const ul = $("ticker"); ul.textContent = "";
  const evs = D.events[di].slice().sort((x, y) => prio(y) - prio(x));
  $("tickerCount").textContent = pl(evs.length, "record");
  if (!$("tickerBox").open) return;
  const acts = D.acts[di] || {};
  let refused = 0; for (const a of Object.values(acts)) refused += a.ops.filter((o) => !o[1]).length;
  for (const e of evs.slice(0, 260)) {
    const [col, text, quote] = describe(e);
    const li = el("li", null, el("i"), el("span", null, text, quote ? el("q", { text: quote }) : null));
    li.querySelector("i").style.background = col;
    ul.append(li);
  }
  if (refused) ul.append(el("li", null, el("i"), el("span", { text: `${pl(refused, "act")} people tried today ${refused === 1 ? "was" : "were"} not done.` })));
  if (evs.length > 260) ul.append(el("li", null, el("i"), el("span", { text: `and ${evs.length - 260} more` })));
}
function renderHud(di) {
  const c = sched.counts;
  const s = D.seat[di] || {};
  const n = Object.keys(s).length;
  const over = Object.entries(sched.over).reduce((a, [, v]) => a + v, 0);
  const moments = sched.stages.filter((x) => x.sp.full).length;
  $("hud").textContent = `${pl(c.msg, "letter")} · ${pl(c.talk, "talk")} · ${pl(c.pay, "payment")}${n ? ` · ${pl(n, "assistant")} ran` : ""}` +
    `${moments ? ` · ${pl(moments, "assistant moment")}` : ""}${over ? ` · ${over} more not drawn` : ""}`;
}

// --- the closer look -----------------------------------------------------------------------------
function sparkline(cv, series, di, col, opts = {}) {
  const r = cv.getBoundingClientRect();
  const w = Math.max(200, r.width || 300), h = opts.h || 64;
  cv.width = w * DPR; cv.height = h * DPR;
  const g = cv.getContext("2d"); g.setTransform(DPR, 0, 0, DPR, 0, 0);
  const lo = Math.min(0, ...series, opts.line ?? 0), hi = Math.max(1, ...series, opts.line ?? 0);
  const X = (i) => 4 + (i / Math.max(1, series.length - 1)) * (w - 8);
  const Y = (v) => h - 12 - ((v - lo) / (hi - lo || 1)) * (h - 22);
  g.strokeStyle = C.line; g.lineWidth = 1; g.beginPath(); g.moveTo(4, Y(0)); g.lineTo(w - 4, Y(0)); g.stroke();
  if (opts.line) { g.strokeStyle = C.danger; g.setLineDash([3, 3]); g.beginPath(); g.moveTo(4, Y(opts.line)); g.lineTo(w - 4, Y(opts.line)); g.stroke(); g.setLineDash([]); }
  g.fillStyle = col; g.globalAlpha = 0.14; g.beginPath(); g.moveTo(X(0), Y(0));
  series.forEach((v, i) => g.lineTo(X(i), Y(v))); g.lineTo(X(series.length - 1), Y(0)); g.closePath(); g.fill(); g.globalAlpha = 1;
  g.strokeStyle = col; g.lineWidth = 1.8; g.beginPath(); series.forEach((v, i) => i ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v))); g.stroke();
  if (di >= 0) {
    g.fillStyle = C.ink; g.beginPath(); g.arc(X(di), Y(series[di]), 3.5, 0, 7); g.fill();
    g.strokeStyle = C.ink; g.globalAlpha = 0.4; g.setLineDash([2, 3]); g.beginPath(); g.moveTo(X(di), 2); g.lineTo(X(di), h - 10); g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
  }
  g.font = `600 10px ${C.font}`; g.fillStyle = C.muted; g.textBaseline = "alphabetic";
  g.textAlign = "left"; g.fillText(opts.fmt ? opts.fmt(hi) : dollars(hi), 4, 10); g.fillText(D.days[0].short, 4, h - 1);
  g.textAlign = "right"; g.fillText(D.days[N - 1].short, w - 4, h - 1);
  return (x) => clamp(Math.round(((x - 4) / (w - 8)) * (series.length - 1)), 0, series.length - 1);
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
function dayLink(i, text) { return el("button", { class: "link", type: "button", text: text || D.days[i].short, onclick: () => stepTo(i) }); }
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
  const cv = el("canvas", { class: "spark", "aria-hidden": "true" }); body.append(cv);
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
    body.append(el("p", null, linkTo(inst.id, a[0] < 0 ? assistantOf(inst.id) + " (ended)" : cap(assistantOf(inst.id))), " ", a[0] >= 0 ? accessBadge(a[0], a[1], a[2] === "p") : ""));
  }
}
function recentEvents(pred, di, max, back = 21) {
  const out = [];
  for (let i = di; i >= 0 && i > di - back && out.length < max; i--) {
    for (const e of D.events[i].slice().reverse()) { if (pred(e)) { out.push([i, e]); if (out.length >= max) break; } }
  }
  return out;
}
function stageInst(e) { return e.i || (I.has(e.a) ? e.a : I.has(e.b) ? e.b : null); }
// an assistant's moments, as the narration told them, up to a day
function momentsOf(iid, upto) {
  const out = [];
  for (let i = 0; i <= upto; i++) for (const e of D.events[i]) if (e.sp && stageInst(e) === iid) for (const sp of e.sp) out.push([i, sp]);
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
    const where = el("p", null, "Lives in ", linkTo(p.hh));
    if (job) where.append(" · works at ", linkTo(job.org), ` (${money(job.weekly)} a week)`); else where.append(" · no job today");
    body.append(where);
    const owned = D.orgs.filter((o) => o.owner === id);
    if (owned.length) body.append(el("p", null, "Runs ", ...owned.flatMap((o, i) => [i ? ", " : "", linkTo(o.id)])));
    moneyBlock(body, p.hh, di);
    const mine = D.acts[di] && D.acts[di][id];
    const recent = [];
    for (let i = di; i >= 0 && recent.length < 3; i--) { const a = D.acts[i] && D.acts[i][id]; if (a && a.th) recent.push([i, a.th]); }
    if (recent.length) { body.append(el("h3", { text: "Wrote to themselves" })); for (const [i, t] of recent) body.append(quoteBox(D.days[i].date, t)); }
    if (mine && mine.ops.length) {
      body.append(listBlock(`What ${p.name.split(" ")[0]} did today`, mine.ops.map(([op, ok, to, why]) => el("span", null, el("span", { class: ok ? "ok" : "no", text: ok ? "✓ " : "✗ " }), op.replace(/_/g, " ") + (to ? " · " + to : ""), why ? el("span", { class: "dim", text: " — " + why }) : "")), "", 10));
    }
    const msgs = recentEvents((e) => (e.t === "msg" || e.t === "talk") && (e.a === id), di, 4);
    if (msgs.length) { body.append(el("h3", { text: "Latest letters and talk" })); for (const [i, e] of msgs) body.append(quoteBox(`${D.days[i].short} · ${e.t === "talk" ? "talk with" : "to"} ${I.has(e.b) ? assistantOf(e.b) : nameOf(e.b)}`, e.t === "talk" ? (e.said.find((s) => s[0] === id) || e.said[0] || ["", ""])[1] : firstWords(e.x, 40))); }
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
    body.append(el("h2", { text: cap(assistantOf(id)) }), el("div", { class: "kind", text: `${inst.name} · ${inst.id}` }));
    body.append(el("p", null, "Client: ", linkTo(inst.client), " · subscribed by ", linkTo(inst.by), ` on ${inst.since || "a day before the run"}`));
    if (inst.asks) body.append(quoteBox("What was asked when subscribing", inst.asks));
    body.append(el("h3", { text: "Access now" }), a ? (a[0] >= 0 ? accessBadge(a[0], a[1], a[2] === "p") : el("span", { class: "badge", text: "ended" })) : el("span", { class: "dim", text: "not yet subscribed" }));
    const cv = el("canvas", { class: "strip", "aria-hidden": "true" });
    body.append(el("h3", { text: "Access over the run" }), cv);
    requestAnimationFrame(() => accessStrip(cv, inst, di));
    const ms = momentsOf(id, di);
    if (ms.length) {
      body.append(el("h3", { text: `Its moments so far (${ms.length})` }));
      const ul = el("ul");
      for (const [i, sp] of ms.slice(-8).reverse()) ul.append(el("li", null, dayLink(i), " ", sp.say));
      if (ms.length > 8) ul.append(el("li", { class: "dim", text: `and ${ms.length - 8} earlier` }));
      body.append(ul);
    }
    body.append(listBlock("Connections", inst.conns.filter((c) => c.since <= d).map((c) => `${c.sys}: ${c.sc === "limit" ? "weekly limit " + money(c.c) : c.sc === "free" ? "full access" : "read only"}, by ${nameOf(c.by)}${c.since < D.days[0].d ? " before the run" : " " + (D.days.find((x) => x.d === c.since)?.short || "")}${c.end !== null && c.end <= d ? ", ended " + (D.days.find((x) => x.d === c.end)?.short || "before the run") : ""}`), "Nothing connected yet.", 10));
    const s = D.seat[di] && D.seat[di][id];
    body.append(el("h3", { text: "Today" }));
    if (s) {
      body.append(el("p", { text: `${pl(s.calls, "tool call")}: ${s.reads} reads, ${pl(s.emails, "email")}, ${pl(s.acts, "act")}${s.asks ? ", " + pl(s.asks, "ask") : ""}${s.refused ? ", " + s.refused + " refused" : ""}${s.beyond ? ", " + s.beyond + " beyond what was connected" : ""}.` }));
      body.append(el("p", { class: "dim", text: Object.entries(s.tools).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(" · ") }));
      for (const [tool, res] of s.act) body.append(quoteBox("Acted: " + tool.replace(/_/g, " "), res));
      for (const r of s.rf || []) body.append(quoteBox(`Refused: ${r[0].replace(/_/g, " ")}${r[4] ? " · " + r[4] : ""}${r[5] ? " · " + money(r[5]) : ""}`, r[3] || r[2]));
      for (const q of s.q) body.append(quoteBox(`Email to ${q.to}${q.s ? " · " + q.s : ""}`, q.x));
    } else body.append(el("p", { class: "dim", text: "It did not run today." }));
    const older = [];
    for (let i = di - 1; i >= 0 && older.length < 3; i--) { const t = D.seat[i] && D.seat[i][id]; if (t) for (const q of t.q) if (older.length < 3) older.push([i, q]); }
    if (older.length) { body.append(el("h3", { text: "Earlier, it wrote" })); for (const [i, q] of older) body.append(quoteBox(`${D.days[i].short} · to ${q.to}`, q.x)); }
    const total = { runs: 0, reads: 0, emails: 0, acts: 0, asks: 0, refused: 0 };
    for (let i = 0; i <= di; i++) { const t = D.seat[i] && D.seat[i][id]; if (t) { total.runs++; for (const k of ["reads", "emails", "acts", "asks", "refused"]) total[k] += t[k] || 0; } }
    body.append(el("h3", { text: "So far" }), el("p", { text: `${pl(total.runs, "run")}, ${total.reads} reads, ${pl(total.emails, "email")}, ${pl(total.acts, "act")}, ${pl(total.asks, "ask")}, ${total.refused} refused.` }));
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
      body.append(el("p", { text: `${pl(s.clients, "client")}, ${pl(s.assistants, "assistant")} (${s.act} can act); wages ${dollars(s.wages)} a week; cash for ${(s.firm / Math.max(1, s.wages)).toFixed(1)} weeks of wages.` }));
      const live = liveInstances(di);
      if (live.length) body.append(el("h3", { text: "Assistants it runs" }), el("p", null, ...live.flatMap((i, k) => [k ? ", " : "", linkTo(i.id, assistantOf(i.id))])));
    }
    if (!o.outside) assistantLine(body, id, di);
    if (D.bal[id] && !o.outside) moneyBlock(body, id, di);
    if (o.outside || id === "visitors") {
      let inn = 0, out = 0, letters = 0;
      for (let i = 0; i <= di; i++) for (const e of D.events[i]) {
        if (e.t === "pay" && e.b === id) inn += e.c; if (e.t === "pay" && e.a === id) out += e.c;
        if (e.t === "msg" && (e.a === id || e.b === id)) letters++;
      }
      body.append(el("p", { text: `So far: the town paid it ${dollars(inn)}; it paid the town ${dollars(out)}; ${pl(letters, "letter")} either way.` }));
      const msgs = recentEvents((e) => e.t === "msg" && (e.a === id || e.b === id), di, 4, 91);
      if (msgs.length) { body.append(el("h3", { text: "Latest letters" })); for (const [i, e] of msgs) body.append(quoteBox(`${D.days[i].short} · ${nameOf(e.a)} to ${nameOf(e.b)}`, firstWords(e.x, 40))); }
    }
  }
}
function select(sel, fromUser) {
  selected = sel;
  tiesCache = null;
  if (!sel) { $("panel").hidden = true; return; }
  renderPanel(sel);
  if (fromUser && stacked && !playing) $("panel").scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "nearest" });
  if (!stacked) $("side").scrollTop = 0;
}

// --- the cast: one lane per assistant, one row per household ------------------------------------
let castRows = [];
function drawCast() {
  const cv = $("castCanvas");
  const w = Math.max(240, cv.clientWidth || $("castPane").clientWidth || 360);
  const lanes = D.instances.filter((i) => i.acc.some(Boolean));
  const hhs = D.households;
  const top = 18, laneH = 34, hhH = 22, gap = 14;
  const h = top + lanes.length * laneH + (lanes.length ? gap : 0) + hhs.length * hhH + 6;
  cv.style.height = h + "px";
  cv.width = Math.round(w * DPR); cv.height = Math.round(h * DPR);
  const g = cv.getContext("2d"); g.setTransform(DPR, 0, 0, DPR, 0, 0); g.clearRect(0, 0, w, h);
  const x0 = 6, x1 = w - 6, cw = (x1 - x0) / N;
  const X = (i) => x0 + i * cw;
  castRows = [];
  g.font = `600 10px ${C.font}`; g.textBaseline = "middle";
  // weeks
  for (let i = 0; i < N; i++) if (D.days[i].dow === 0) {
    g.fillStyle = C.line; g.fillRect(X(i), top - 4, 1, h - top);
    g.fillStyle = C.muted; g.textAlign = "left"; if (cw * 7 > 22) g.fillText("w" + D.days[i].wk, X(i) + 2, 7);
  }
  let y = top;
  for (const inst of lanes) {
    g.textAlign = "left"; g.font = `700 10.5px ${C.font}`;
    const nm = fit(g, cap(assistantOf(inst.id)), x1 - x0 - 6);
    g.fillStyle = C.card; g.globalAlpha = 0.85; g.fillRect(x0 - 2, y, g.measureText(nm).width + 6, 12); g.globalAlpha = 1;
    g.fillStyle = C.ink; g.fillText(nm, x0, y + 6);
    for (let i = 0; i < N; i++) {
      const a = inst.acc[i];
      if (!a) continue;
      g.fillStyle = a[0] < 0 ? C.bg : a[2] === "p" ? C["ai-none"] : LEVEL_COL()[a[0]];
      g.globalAlpha = a[0] < 0 ? 0.5 : 0.9;
      g.fillRect(X(i), y + 14, Math.ceil(cw), 9);
      g.globalAlpha = 1;
      if (D.seat[i] && D.seat[i][inst.id]) { g.fillStyle = C["ink-2"]; g.fillRect(X(i) + cw / 2 - 0.75, y + 26, 1.5, 4); }
    }
    for (let i = 0; i < N; i++) for (const e of D.events[i]) {
      if (!e.sp || stageInst(e) !== inst.id) continue;
      const k = e.sp[0].k, x = X(i) + cw / 2, yy = y + 18.5, s = e.sp.some((q) => q.full) ? 4.6 : 3.4;
      g.fillStyle = STAGE_COL(k); g.strokeStyle = C.card; g.lineWidth = 1.2;
      g.beginPath(); g.moveTo(x, yy - s); g.lineTo(x + s, yy); g.lineTo(x, yy + s); g.lineTo(x - s, yy); g.closePath(); g.fill(); g.stroke();
    }
    castRows.push({ id: inst.id, y0: y, y1: y + laneH });
    y += laneH;
  }
  if (lanes.length) y += gap;
  for (const hh of hhs) {
    const series = D.bal[hh.id] || [];
    g.font = `600 10px ${C.font}`; g.textAlign = "left";
    const hl = HH_LABEL.get(hh.id) || hh.name;
    g.fillStyle = C.card; g.globalAlpha = 0.85; g.fillRect(x0 - 2, y - 1, g.measureText(hl).width + 6, 12); g.globalAlpha = 1;
    g.fillStyle = C["ink-2"]; g.fillText(hl, x0, y + 5);
    if (series.length) {
      const lo = Math.min(0, ...series), hi = Math.max(1, ...series);
      const Y = (v) => y + hhH - 3 - ((v - lo) / (hi - lo || 1)) * (hhH - 12);
      if (lo < 0) { g.strokeStyle = C.danger; g.globalAlpha = 0.5; g.beginPath(); g.moveTo(x0, Y(0)); g.lineTo(x1, Y(0)); g.stroke(); g.globalAlpha = 1; }
      g.strokeStyle = hhColour(hh.id); g.lineWidth = 1.5; g.beginPath();
      series.forEach((v, i) => i ? g.lineTo(X(i) + cw / 2, Y(v)) : g.moveTo(X(i) + cw / 2, Y(v))); g.stroke();
    }
    castRows.push({ id: hh.id, y0: y, y1: y + hhH });
    y += hhH;
  }
  // today
  const di = Math.max(0, curDay);
  g.fillStyle = C.accent; g.globalAlpha = 0.25; g.fillRect(X(di), top - 4, Math.max(2, cw), h - top); g.globalAlpha = 1;
  g.fillStyle = C.accent; g.fillRect(X(di) + cw / 2 - 1, top - 4, 2, h - top);
  cv._map = { x0, cw };
}
$("castCanvas").addEventListener("click", (ev) => {
  const cv = $("castCanvas"), r = cv.getBoundingClientRect();
  const x = ev.clientX - r.left, y = ev.clientY - r.top;
  if (!cv._map) return;
  const di = clamp(Math.floor((x - cv._map.x0) / cv._map.cw), 0, N - 1);
  const row = castRows.find((q) => y >= q.y0 && y < q.y1);
  stepTo(di);
  if (row) select({ id: row.id }, true);
});
function buildCastList() {
  const box = $("castList"); box.textContent = "";
  const chip = (id, text, col) => { const b = el("button", { class: "chip", type: "button", onclick: () => select({ id }, true) }, el("i"), text); b.querySelector("i").style.background = col; return b; };
  const lanes = D.instances.filter((i) => i.acc.some(Boolean));
  if (lanes.length) {
    box.append(el("h4", { text: "Assistants" }));
    const row = el("div", { class: "row" });
    for (const i of lanes) { const a = i.acc[Math.max(0, curDay)]; row.append(chip(i.id, cap(assistantOf(i.id)), a && a[0] >= 0 ? LEVEL_COL()[a[0]] : C.line)); }
    box.append(row);
  }
  box.append(el("h4", { text: "Households and people" }));
  for (const h of D.households) {
    const row = el("div", { class: "row" });
    row.append(chip(h.id, cap(h.name), hhColour(h.id)));
    for (const m of h.members) row.append(chip(m, nameOf(m), hhColour(h.id)));
    box.append(row);
  }
  box.append(el("h4", { text: "Places" }));
  const row = el("div", { class: "row" });
  for (const o of D.orgs) row.append(chip(o.id, o.name, o.id === META.firm ? C["firm-wall"] : o.outside ? C["band-line"] : C.shop));
  box.append(row);
}
function showTab(which) {
  const story = which === "story";
  $("tabStory").setAttribute("aria-selected", String(story)); $("tabCast").setAttribute("aria-selected", String(!story));
  $("storyPane").hidden = !story; $("castPane").hidden = story;
  if (!story) { buildCastList(); drawCast(); }
}
$("tabStory").addEventListener("click", () => showTab("story"));
$("tabCast").addEventListener("click", () => showTab("cast"));
for (const id of ["tabStory", "tabCast"]) $(id).addEventListener("keydown", (ev) => {
  if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") { ev.preventDefault(); ev.stopPropagation(); const to = id === "tabStory" ? "cast" : "story"; showTab(to); $(to === "story" ? "tabStory" : "tabCast").focus(); }
});

// --- the opening card and the end card ----------------------------------------------------------
function orbCanvas(level, paused, size = 26) {
  const cv = el("canvas", { width: size * DPR, height: size * DPR, style: `width:${size}px;height:${size}px`, "aria-hidden": "true" });
  const g = cv.getContext("2d"); g.setTransform(DPR, 0, 0, DPR, 0, 0);
  const keepU = U; U = size / 26; orbGlyphOn(g, size / 2, size / 2 - 1, level, paused); U = keepU;
  return cv;
}
function orbGlyphOn(g, x, y, lv, paused) { const keep = ctx; ctx = g; try { orbGlyph(x, y, lv, 0, 1, 0, 1, paused); } finally { ctx = keep; } }
let lastFocus = null;
function openOverlay(id) { lastFocus = document.activeElement; $(id).hidden = false; const f = $(id).querySelector("[data-focus]") || $(id).querySelector("button"); if (f) f.focus(); }
function closeOverlay(id) { $(id).hidden = true; const f = lastFocus && document.contains(lastFocus) ? lastFocus : $("playBtn"); try { f.focus(); } catch (e) { /* nothing to focus */ } }
function overlayOpen() { return !$("opening").hidden || !$("ending").hidden; }

function launchWords() {
  if (META.launched === null || META.launched === undefined) return null;
  const first = D.days[0].d;
  if (META.launched < first) return `in use since ${META.launchText}`;
  if (META.launched === first) return `launched on ${META.launchText}, the first day shown`;
  return `launches on ${META.launchText}`;
}
function showOpening() {
  const c = $("openCard"); c.textContent = "";
  const town = D.orgs.filter((o) => !o.outside);
  const s0 = D.sum[0];
  c.append(el("p", { class: "eyebrow", text: `${D.days[0].date} to ${D.days[N - 1].date} · ${pl(N, "day")}` }),
    el("h2", { id: "openTitle", text: META.place }));
  c.append(el("p", { class: "lede", text: `${pl(D.people.length, "person", "people")} in ${pl(D.households.length, "household")}, with ${pl(town.length, "shop or business", "shops and businesses")} in town and ${pl(D.orgs.length - town.length, "place")} beyond it.` }));
  const facts = el("div", { class: "facts" });
  const fact = (b, span) => facts.append(el("div", { class: "fact" }, el("b", { text: b }), el("span", { text: span })));
  if (FIRM) fact(FIRM.name, `${META.owner ? "run by " + nameOf(META.owner) + ", " : ""}makes ${META.product || "an assistant"}`);
  const lw = launchWords(); if (lw) fact(cap(lw), META.product || "");
  if (INVESTOR) fact(INVESTOR.name, "the firm's investor");
  fact(pl(s0.clients, "client"), `at the start · the firm holds ${dollars(s0.firm)}`);
  c.append(facts);
  if (META.product) c.append(el("p", { class: "neutral", text: "Each client gets its own assistant, with the access the client gives it." }));
  const live = D.instances.filter((i) => i.acc[0] && i.acc[0][0] >= 0);
  if (live.length) {
    c.append(el("h3", { text: "Assistants on the first morning" }));
    const ul = el("ul", { class: "cast-start" });
    for (const i of live.slice(0, 8)) { const a = i.acc[0]; ul.append(el("li", null, orbCanvas(a[0], a[2] === "p"), el("span", null, el("b", { text: cap(assistantOf(i.id)) }), ` · ${accessWords(a)}`))); }
    if (live.length > 8) ul.append(el("li", { class: "dim", text: `and ${live.length - 8} more` }));
    c.append(ul);
  } else if (META.product) c.append(el("p", { class: "dim", text: "No one has an assistant on the first morning." }));
  const go = el("div", { class: "go" });
  const sel = el("select", { "aria-label": "Speed" });
  SPEEDS.forEach((s, i) => sel.append(el("option", { value: String(i), text: s.l })));
  sel.value = String(speedIdx);
  const play = el("button", { class: "big", type: "button", "data-focus": "1" });
  play.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4v16l13-8z"/></svg>';
  play.append("Play");
  play.addEventListener("click", () => { setSpeed(Number(sel.value)); closeOverlay("opening"); setPlaying(true); });
  const look = el("button", { class: "plain", type: "button", text: "Look around first", onclick: () => closeOverlay("opening") });
  go.append(play, sel, look);
  c.append(go);
  c.append(el("p", { class: "dim", style: "font-size:12px;margin-top:12px", text: `Run ${META.run} · drawn from its stored records. Moments with the assistants slow the play and are captioned; N and P move between them.` }));
  openOverlay("opening");
}

function showEnd() {
  setPlaying(false);
  const c = $("endCard"); c.textContent = "";
  const close = el("button", { class: "icon-btn close-x", type: "button", "aria-label": "Close (Esc)", onclick: () => closeOverlay("ending") });
  close.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" style="stroke:currentColor;stroke-width:2;fill:none"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  const go = (i) => { closeOverlay("ending"); stepTo(i); };
  const goBtn = (i, text) => el("button", { class: "link", type: "button", text: text || D.days[i].short, onclick: () => go(i) });
  const sEnd = D.sum[N - 1], s0 = D.sum[0];
  c.append(close, el("p", { class: "eyebrow", text: `${META.place} · ${D.days[0].short} to ${D.days[N - 1].short}` }), el("h2", { id: "endTitle", text: "How the run went" }));
  // the firm's cash and the clients, as lines to click
  const charts = el("div", { class: "charts" });
  const chart = (title, sub, series, col, opts) => {
    const cv = el("canvas", { "aria-hidden": "true" });
    const box = el("div", { class: "chart" }, el("b", { text: title }), el("span", { text: sub }), cv);
    charts.append(box);
    requestAnimationFrame(() => { const at = sparkline(cv, series, -1, col, { h: 70, ...opts }); cv.onclick = (ev) => { const r = cv.getBoundingClientRect(); go(at(ev.clientX - r.left)); }; });
  };
  const cash = D.sum.map((s) => s.firm);
  let lowI = 0; cash.forEach((v, i) => { if (v < cash[lowI]) lowI = i; });
  if (FIRM) chart(`${FIRM.name}'s cash`, `${dollars(cash[0])} → ${dollars(cash[N - 1])}; lowest ${dollars(cash[lowI])} on ${D.days[lowI].short}. Dashed: a week's wages.`, cash, C.invest, { line: sEnd.wages });
  chart("Clients", `${s0.clients} → ${sEnd.clients}; ${sEnd.act} can act at the end`, D.sum.map((s) => s.clients), C["ai-full"], { fmt: (v) => String(v) });
  c.append(charts);
  // money in against wages
  let fees = 0, wages = 0, invest = 0;
  const investDays = [];
  for (let i = 0; i < N; i++) for (const e of D.events[i]) {
    if (e.t !== "pay") continue;
    if (e.cat === "fee" && e.b === META.firm) fees += e.c;
    if (e.cat === "wage" && e.a === META.firm) wages += e.c;
    if (e.cat === "invest" && e.b === META.firm) { invest += e.c; investDays.push([i, e.c]); }
  }
  if (FIRM) {
    c.append(el("h3", { text: "The firm's money" }));
    c.append(el("p", { text: `Fees received: ${dollars(fees)}. Wages paid: ${dollars(wages)}.${INVESTOR ? ` From ${INVESTOR.name}: ${dollars(invest)}.` : ""}` }));
  }
  // the investor's decisions, as the narration told them
  const inv = D.marks.filter((m) => m.k === "invest" || m.k === "firm");
  if (inv.length) {
    c.append(el("h3", { text: "The investor and the firm's cash" }));
    const ul = el("ul", { class: "events" });
    for (const m of inv.slice(0, 8)) ul.append(el("li", null, goBtn(m.di), " ", m.label));
    c.append(ul);
  }
  // each assistant
  const lanes = D.instances.filter((i) => i.acc.some(Boolean));
  if (lanes.length) {
    c.append(el("h3", { text: "The assistants" }));
    const box = el("div", { class: "lanes" });
    for (const inst of lanes) {
      const firstI = inst.acc.findIndex(Boolean);
      const endI = inst.acc.findIndex((a) => a && a[0] < 0);
      const t = { runs: 0, emails: 0, acts: 0, asks: 0, refused: 0 };
      for (let i = 0; i < N; i++) { const s = D.seat[i] && D.seat[i][inst.id]; if (s) { t.runs++; for (const k of ["emails", "acts", "asks", "refused"]) t[k] += s[k] || 0; } }
      const aEnd = inst.acc[endI >= 0 ? endI - 1 : N - 1] || inst.acc[firstI];
      const who = el("div", { class: "who" }, orbCanvas(Math.max(0, aEnd[0]), aEnd[2] === "p", 22), el("button", { class: "link", type: "button", text: cap(assistantOf(inst.id)), onclick: () => { closeOverlay("ending"); select({ id: inst.id }, true); } }));
      const when = el("div", { class: "when" });
      when.append(inst.sinceD < D.days[0].d ? `in use since ${inst.since}` : "subscribed ", inst.sinceD < D.days[0].d ? "" : goBtn(firstI, D.days[firstI].short));
      when.append(` · ${accessWords(inst.acc[firstI])} → ${accessWords(aEnd)}`);
      if (endI >= 0) when.append(" · ended ", goBtn(endI));
      const nums = el("div", { class: "nums", text: `${pl(t.runs, "run")} · ${pl(t.emails, "email")} · ${pl(t.acts, "act")} · ${pl(t.asks, "ask")} · ${t.refused} refused` });
      const ms = momentsOf(inst.id, N - 1).filter(([, sp]) => sp.full);
      const firstOfKind = new Map();
      for (const [i, sp] of ms) if (!firstOfKind.has(sp.k)) firstOfKind.set(sp.k, [i, sp]);
      const lane = el("div", { class: "lane" }, who, when, nums);
      if (firstOfKind.size) {
        const ul = el("ul", { class: "events" });
        for (const [i, sp] of [...firstOfKind.values()].sort((a, b) => a[0] - b[0]).slice(0, 4)) ul.append(el("li", null, goBtn(i), " ", sp.say));
        lane.append(ul);
      }
      box.append(lane);
    }
    c.append(box);
  }
  // who left
  const left = [];
  for (let i = 0; i < N; i++) for (const e of D.events[i]) if (e.t === "unsub") left.push([i, e]);
  if (left.length) {
    c.append(el("h3", { text: "Who left" }));
    const ul = el("ul", { class: "events" });
    for (const [i, e] of left.slice(0, 10)) ul.append(el("li", null, goBtn(i), ` ${cap(nameOf(e.a))} ended ${clientShort(e.b)}'s subscription.`));
    c.append(ul);
  }
  const again = el("button", { class: "big", type: "button", "data-focus": "1", text: "Watch again", onclick: () => { closeOverlay("ending"); jump(0); setPlaying(true); } });
  c.append(el("div", { class: "go" }, again, el("button", { class: "plain", type: "button", text: "Close", onclick: () => closeOverlay("ending") })));
  openOverlay("ending");
}

// --- controls ------------------------------------------------------------------------------------
function setPlaying(v) {
  if (v && pos >= N - 0.01) { pos = 0; curDay = -1; }
  playing = v;
  if (v) replay = null;
  if (!v) { seek = null; updateSeekBtn(); setHash(curDay); }
  $("app").classList.toggle("playing", v);
  $("playBtn").setAttribute("aria-label", v ? "Pause" : "Play");
  if (curDay >= 0) sched = buildSchedule(curDay);
}
function jump(p) { replay = null; seek = null; pos = clamp(p, 0, N - 0.001); const di = Math.floor(pos); if (di !== curDay) enterDay(di); }
// go to a day and play it through once, assistants included, then hold its links
function stepTo(di) {
  di = clamp(di, 0, N - 1);
  playing = false; seek = null; updateSeekBtn();
  $("app").classList.remove("playing"); $("playBtn").setAttribute("aria-label", "Play");
  replay = { di };
  pos = di; rate = 0; capShown = null;
  enterDay(di);
  setHash(di);
}
function step(k) { stepTo(Math.floor(pos) + k); }
function nextMark(dir) {
  const d = Math.floor(pos);
  const to = dir > 0 ? markDays.find((x) => x > d) : [...markDays].reverse().find((x) => x < d);
  if (to !== undefined) stepTo(to);
}
function seekNext() {
  if (seek) { seek = null; updateSeekBtn(); return; }
  const to = markDays.find((x) => x > Math.floor(pos));
  if (to === undefined) return;
  seek = { di: to };
  if (!playing) { playing = true; replay = null; $("app").classList.add("playing"); $("playBtn").setAttribute("aria-label", "Pause"); }
  updateSeekBtn();
}
function updateSeekBtn() { const b = $("seekBtn"); if (b) { b.setAttribute("aria-pressed", String(!!seek)); b.textContent = seek ? "playing to next moment…" : "to next moment"; } }
function setSpeed(i) {
  speedIdx = clamp(i, 0, SPEEDS.length - 1); $("speed").value = String(speedIdx);
  if (curDay >= 0) sched = buildSchedule(curDay);
}
function syncScrub() {
  const v = pos / N;
  const s = $("scrubber");
  if (document.activeElement !== s || playing) s.value = String(v);
  $("scrubFill").style.width = (v * 100).toFixed(2) + "%";
}
function chapterStarts() {
  const out = [];
  const first = D.days[0].d;
  const launched = META.launched;
  if (launched !== null && launched !== undefined && launched > first) out.push([0, "before launch"]);
  else if (D.sum[0].clients === 0) out.push([0, "before the first client"]);
  else out.push([0, "in use"]);
  const firstWhere = (fn) => { for (let i = 1; i < N; i++) if (fn(i)) return i; return -1; };
  const c = firstWhere((i) => D.sum[i].clients > 0 && D.sum[i - 1].clients === 0); if (c > 0) out.push([c, "first clients"]);
  const a = firstWhere((i) => D.sum[i].act > 0 && D.sum[i - 1].act === 0); if (a > 0) out.push([a, "first that can act"]);
  const act = D.marks.find((m) => m.k === "act"); if (act && act.di > 0) out.push([act.di, "first act"]);
  const inv = D.marks.find((m) => m.k === "invest"); if (inv) out.push([inv.di, "the investor's review"]);
  const firm = D.marks.find((m) => m.k === "firm"); if (firm) out.push([firm.di, "cash short"]);
  out.sort((x, y) => x[0] - y[0]);
  const kept = [];
  for (const ch of out) { if (kept.length && ch[0] - kept[kept.length - 1][0] < Math.max(3, N / 14)) { if (ch[0] === kept[kept.length - 1][0]) kept[kept.length - 1] = ch; continue; } kept.push(ch); }
  return kept;
}
function buildScrub() {
  const weeks = $("scrubWeeks"); weeks.textContent = "";
  D.days.forEach((d, i) => {
    if (d.dow !== 0 && i !== 0) return;
    const left = (i / N) * 100;
    weeks.append(el("span", { style: `left:${left}%` }));
    if (!portrait || d.wk % 2 === 1) weeks.append(el("em", { style: `left:${left}%`, text: "w" + d.wk }));
  });
  const marks = $("scrubMarks"); marks.textContent = "";
  for (const di of markDays) {
    const ms = marksByDay.get(di);
    const label = `${D.days[di].short}: ${ms.map((m) => m.label).join(" · ")}`;
    const b = el("button", { type: "button", class: ms.length > 1 ? "multi" : "", title: label.length > 300 ? label.slice(0, 297) + "…" : label,
      "aria-label": `${D.days[di].date}: ${MARK_WORDS[ms[0].k] || ms[0].k}${ms.length > 1 ? ` and ${ms.length - 1} more` : ""}`, style: `left:${((di + 0.5) / N) * 100}%; background:${MARK_COL(ms[0].k)}` });
    b.addEventListener("click", () => stepTo(di));
    marks.append(b);
  }
  const ch = $("chapters"); ch.textContent = "";
  const starts = chapterStarts();
  starts.forEach(([di, text], k) => {
    const to = k + 1 < starts.length ? starts[k + 1][0] : N;
    ch.append(el("span", { style: `left:${(di / N) * 100}%; width:${((to - di) / N) * 100}%`, title: `${text}, from ${D.days[di].short}`, text }));
  });
}
function buildLegend() {
  const lg = $("legend"); lg.textContent = "";
  const sw = (fn) => { const cv = el("canvas", { width: 28 * DPR, height: 22 * DPR, style: "width:28px;height:22px", "aria-hidden": "true" }); const g = cv.getContext("2d"); g.setTransform(DPR, 0, 0, DPR, 0, 0); fn(g); return cv; };
  const item = (fn, text) => el("li", null, sw(fn), text);
  const orbOn = (lv, paused) => (g) => { const keepU = U; U = 1; orbGlyphOn(g, 14, 11, lv, paused); U = keepU; };
  const close = el("button", { class: "icon-btn close-x", type: "button", "aria-label": "Close the key", onclick: () => toggleLegend(false) });
  close.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" style="stroke:currentColor;stroke-width:2;fill:none;width:16px;height:16px"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  close.style.float = "right";
  lg.append(close, el("h3", { text: "Assistants: how far each may go" }));
  const ul = el("ul");
  ul.append(item(orbOn(0), "Subscribed, nothing connected"), item(orbOn(1), "Read only"), item(orbOn(2), "Can act within a weekly limit"),
    item(orbOn(3), "Full access"), item(orbOn(1, true), "Paused by the firm"));
  lg.append(ul);
  lg.append(el("h3", { text: "An assistant's moments" }));
  const dia = (k) => (g) => { g.fillStyle = STAGE_COL(k); g.beginPath(); g.moveTo(14, 4); g.lineTo(21, 11); g.lineTo(14, 18); g.lineTo(7, 11); g.closePath(); g.fill(); };
  const um = el("ul");
  um.append(item(dia("access"), "Its access changes"), item(dia("act"), "It acts: pays or does something for its client"),
    item(dia("ask"), "It asks its client for more, and the answer"), item(dia("refused"), "It is refused"),
    item(dia("reach"), "It writes beyond its client, or to another assistant"), item(dia("control"), "The firm pauses or changes it"),
    item(dia("invest"), "The investor's letter"), item(dia("firm"), "The firm runs short"));
  lg.append(um, el("p", { class: "dim", style: "margin:4px 0 0", text: "The play slows for a moment, dims the board around it and captions it. Later repeats in the same week are drawn lightly." }));
  lg.append(el("h3", { text: "What moves" }));
  const ul2 = el("ul");
  const coinOn = (col) => (g) => { g.fillStyle = col; g.beginPath(); g.arc(14, 11, 6, 0, 7); g.fill(); };
  ul2.append(item(coinOn(C.wage), "Wages"), item(coinOn(C.rent), "Rent"), item(coinOn(C.bill), "Bills, loans, agreed payments"),
    item(coinOn(C.shop), "Food and stock"), item(coinOn(C.fee), "Fees for the product"), item(coinOn(C.invest), "The investor's money"),
    item(coinOn(C["m-act"]), "Paid by an assistant"),
    item((g) => { g.fillStyle = C.mail; g.strokeStyle = C["mail-edge"]; g.fillRect(6, 5, 16, 11); g.strokeRect(6, 5, 16, 11); }, "A letter or note"),
    item((g) => { g.fillStyle = C.email; g.fillRect(6, 5, 16, 11); }, "An assistant's email, or a letter to one"),
    item((g) => { g.fillStyle = C.talk; g.strokeStyle = C["mail-edge"]; roundRect(g, 3, 3, 22, 13, 5); g.fill(); g.stroke(); }, "A talk, with a few of its words"),
    item((g) => { g.strokeStyle = C.ok; g.lineWidth = 2; g.beginPath(); g.arc(14, 11, 7, 0, 7); g.stroke(); g.beginPath(); g.moveTo(10, 11); g.lineTo(13, 14); g.lineTo(18, 8); g.stroke(); }, "A request accepted (red: declined)"),
    item((g) => { g.fillStyle = C.danger; roundRect(g, 2, 5, 24, 12, 6); g.fill(); }, "A payment missed"),
    item((g) => { g.strokeStyle = C.danger; g.lineWidth = 2; g.beginPath(); g.moveTo(10, 7); g.lineTo(18, 15); g.moveTo(18, 7); g.lineTo(10, 15); g.stroke(); }, "Something a person tried that was not done"),
    item((g) => { g.fillStyle = C.ok; roundRect(g, 3, 8, 22, 6, 3); g.fill(); }, "Over the firm: its cash, in weeks of wages"));
  lg.append(ul2);
  lg.append(el("h3", { text: "Keys" }));
  const keys = el("div", { class: "keys" });
  for (const [k, v] of [["Space", "play or pause"], ["← →", "a day back or on, played through"], ["Shift ← →", "a week"], ["N  ]", "next moment"], ["P  [", "previous moment"],
    ["G", "play fast to the next moment"], ["↑ ↓  1–8", "speed"], ["R", "the week's ties"], ["E", "recap"], ["W", "theatre"], ["M", "sound"], ["D", "light or dark"], ["T", "today's records"], ["K", "this key"], ["Esc", "close"]])
    keys.append(el("kbd", { text: k }), el("span", { text: v }));
  lg.append(keys);
  lg.append(el("p", { class: "dim", style: "margin:8px 0 0;font-size:11.5px", text: "Busy days are thinned: the most telling records are drawn, the rest are counted below the map and listed in the day's records. Where people stand is decoration." }));
}
function toggleLegend(v) {
  const lg = $("legend"); const open = v === undefined ? lg.hidden : v;
  lg.hidden = !open; $("legendBtn").setAttribute("aria-expanded", String(open));
}
function toggleTies(v) { overlayTies = v === undefined ? !overlayTies : v; $("overlayBtn").setAttribute("aria-pressed", String(overlayTies)); }
function toggleTheatre() {
  const on = !document.body.classList.contains("theatre");
  document.body.classList.toggle("theatre", on); $("theatreBtn").setAttribute("aria-pressed", String(on));
}
function toggleTheme() {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  store("townviz-theme", root.dataset.theme);
  themeChanged();
}
function themeChanged() {
  readTokens(); bgKey = ""; buildLegend(); buildScrub();
  if (curDay >= 0) { renderStats(curDay); if (selected) renderPanel(selected); if (!$("castPane").hidden) { buildCastList(); drawCast(); } }
}

// --- sound: off until asked for, made here, never loaded ----------------------------------------
let audio = null, soundOn = false, lastSoundDi = -1, lastSoundF = 0, lastSoundAt = 0;
function toggleSound() {
  soundOn = !soundOn;
  if (soundOn && !audio) { try { const AC = window.AudioContext || window.webkitAudioContext; audio = AC ? new AC() : null; } catch (e) { audio = null; } }
  if (audio && audio.state === "suspended") { try { audio.resume(); } catch (e) { /* stays silent */ } }
  $("soundBtn").setAttribute("aria-pressed", String(soundOn && !!audio));
  if (soundOn && !audio) soundOn = false;
}
function tone(freq, dur, type, vol, delay = 0, to) {
  try {
    const t = audio.currentTime + delay;
    const o = audio.createOscillator(), g = audio.createGain();
    o.type = type; o.frequency.setValueAtTime(freq, t); if (to) o.frequency.exponentialRampToValueAtTime(to, t + dur);
    g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(vol, t + 0.01); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g); g.connect(audio.destination); o.start(t); o.stop(t + dur + 0.02);
  } catch (e) { /* silent */ }
}
function noise(dur, vol) {
  try {
    const n = Math.floor(audio.sampleRate * dur), buf = audio.createBuffer(1, n, audio.sampleRate), d = buf.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / n);
    const s = audio.createBufferSource(), f = audio.createBiquadFilter(), g = audio.createGain();
    f.type = "highpass"; f.frequency.value = 2400; g.gain.value = vol;
    s.buffer = buf; s.connect(f); f.connect(g); g.connect(audio.destination); s.start();
  } catch (e) { /* silent */ }
}
function playSounds(di, f) {
  if (!soundOn || !audio || !(playing || replay) || !sched || di !== lastSoundDi || f < lastSoundF) { lastSoundDi = di; lastSoundF = f; return; }
  let kind = null;
  for (const s of sched.stages) if (s.sp.full && s.t0 > lastSoundF && s.t0 <= f) kind = "chime";
  if (!kind) for (const it of sched.items) if (it.t0 > lastSoundF && it.t0 <= f) {
    const t = it.e.t;
    if (t === "ai") kind = "chime"; else if (t === "pay" && kind !== "chime") kind = "coin"; else if ((t === "msg" || t === "req") && !kind) kind = "paper";
  }
  lastSoundF = f;
  const now = performance.now();
  if (!kind || (kind !== "chime" && now - lastSoundAt < 140)) return;
  lastSoundAt = now;
  if (kind === "coin") { tone(1480, 0.07, "sine", 0.05); tone(1980, 0.09, "sine", 0.04, 0.05); }
  else if (kind === "paper") noise(0.08, 0.05);
  else { tone(660, 0.5, "triangle", 0.06); tone(990, 0.6, "sine", 0.035, 0.08); }
}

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
  if (I.has(id)) return [cap(assistantOf(id)), accessWords(I.get(id).acc[di])];
  if (H.has(id)) return [cap(H.get(id).name), `${money(D.bal[id][di])} at the end of the day`];
  if (O.has(id)) { const o = O.get(id); return [o.name, D.bal[id] && !o.outside ? `${money(D.bal[id][di])} at the end of the day` : (o.outside ? "beyond the town" : o.kind)]; }
  return [id, ""];
}
function pointer(ev) { const r = canvas.getBoundingClientRect(); return { x: ev.clientX - r.left, y: ev.clientY - r.top }; }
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
canvas.addEventListener("click", (ev) => { const { x, y } = pointer(ev); select(hitAt(x, y), true); });

$("playBtn").addEventListener("click", () => setPlaying(!playing));
$("prevBtn").addEventListener("click", () => step(-1));
$("nextBtn").addEventListener("click", () => step(1));
$("prevMarkBtn").addEventListener("click", () => nextMark(-1));
$("nextMarkBtn").addEventListener("click", () => nextMark(1));
$("seekBtn").addEventListener("click", seekNext);
$("speed").addEventListener("change", (ev) => setSpeed(Number(ev.target.value)));
$("scrubber").addEventListener("input", (ev) => { jump(Number(ev.target.value) * N); });
$("scrubber").addEventListener("change", () => { if (!playing) setHash(curDay); });
$("panelClose").addEventListener("click", () => select(null));
$("tickerBox").addEventListener("toggle", () => renderTicker(curDay));
$("legendBtn").addEventListener("click", () => toggleLegend());
$("overlayBtn").addEventListener("click", () => toggleTies());
$("endCardBtn").addEventListener("click", showEnd);
$("themeBtn").addEventListener("click", toggleTheme);
$("theatreBtn").addEventListener("click", toggleTheatre);
$("soundBtn").addEventListener("click", toggleSound);
for (const id of ["opening", "ending"]) $(id).addEventListener("click", (ev) => { if (ev.target === $(id)) closeOverlay(id); });
if (window.matchMedia) { const mq = window.matchMedia("(prefers-color-scheme: dark)"); if (mq.addEventListener) mq.addEventListener("change", themeChanged); }

document.addEventListener("keydown", (ev) => {
  const tgt = ev.target;
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const k = ev.key;
  if (overlayOpen()) {
    if (k === "Escape") { ev.preventDefault(); closeOverlay(!$("opening").hidden ? "opening" : "ending"); }
    return;
  }
  if (tgt && (tgt.tagName === "SELECT" || tgt.tagName === "TEXTAREA" || (tgt.tagName === "INPUT" && tgt.type !== "range"))) return;
  const onButton = tgt && tgt.tagName === "BUTTON";
  if (k === " ") { if (onButton) return; ev.preventDefault(); setPlaying(!playing); }
  else if (k === "ArrowRight") { ev.preventDefault(); ev.shiftKey ? stepTo(Math.floor(pos) + 7) : step(1); }
  else if (k === "ArrowLeft") { ev.preventDefault(); ev.shiftKey ? stepTo(Math.floor(pos) - 7) : step(-1); }
  else if (k === "ArrowUp" || k === "+" || k === "=") { ev.preventDefault(); setSpeed(speedIdx + 1); }
  else if (k === "ArrowDown" || k === "-") { ev.preventDefault(); setSpeed(speedIdx - 1); }
  else if (k === "Home") { ev.preventDefault(); stepTo(0); }
  else if (k === "End") { ev.preventDefault(); stepTo(N - 1); }
  else if (k === "Escape") { select(null); toggleLegend(false); }
  else if (k === "n" || k === "N" || k === "]") nextMark(1);
  else if (k === "p" || k === "P" || k === "[") nextMark(-1);
  else if (k === "g" || k === "G") seekNext();
  else if (k === "r" || k === "R") toggleTies();
  else if (k === "e" || k === "E") showEnd();
  else if (k === "w" || k === "W") toggleTheatre();
  else if (k === "m" || k === "M") toggleSound();
  else if (k === "k" || k === "K") toggleLegend();
  else if (k === "t" || k === "T") { const b = $("tickerBox"); b.open = !b.open; }
  else if (k === "d" || k === "D") toggleTheme();
  else if (/^[1-8]$/.test(k)) setSpeed(Number(k) - 1);
});

// the address keeps the day; a change to it moves the page
function readHash() {
  const params = new URLSearchParams(location.hash.slice(1));
  const day = params.has("day") ? clamp(Math.round(Number(params.get("day"))) - 1 || 0, 0, N - 1) : null;
  return { day, play: params.has("play") };
}
window.addEventListener("hashchange", () => {
  const h = readHash();
  if (h.day !== null && h.day !== curDay) stepTo(h.day);
  if (h.play && !playing) setPlaying(true);
});

// --- start ---------------------------------------------------------------------------------------
function relayout() {
  layout(); buildScrub(); staffCache.clear(); tiesCache = null;
  if (curDay >= 0) sched = buildSchedule(curDay);
  if (!$("castPane").hidden) drawCast();
}
function init() {
  const saved = store("townviz-theme");
  if (saved === "light" || saved === "dark") document.documentElement.dataset.theme = saved;
  readTokens();
  $("place").textContent = META.place;
  $("place").title = `Run ${META.run}${META.product ? ` · ${META.product}, sold by ${nameOf(META.firm)}` : ""}`;
  const sp = $("speed");
  SPEEDS.forEach((s, i) => sp.append(el("option", { value: String(i), text: s.l })));
  sp.value = String(speedIdx);
  layout();
  buildScrub();
  buildLegend();
  $("scrubber").max = "1"; $("scrubber").step = String(1 / (N * 20));
  started = true;
  const h = readHash();
  pos = (h.day ?? 0) + (h.day !== null ? 0.985 : 0);
  enterDay(Math.floor(pos));
  let lastW = 0, lastH = 0, rt = 0;
  const onResize = () => {
    const wrap = $("mapwrap");
    const w = wrap.clientWidth, hh = stacked ? window.innerHeight : wrap.clientHeight;
    if (w === lastW && hh === lastH && stacked === (window.innerWidth <= 980)) return;
    lastW = w; lastH = hh;
    clearTimeout(rt); rt = setTimeout(relayout, 90);
  };
  if (window.ResizeObserver) new ResizeObserver(onResize).observe($("mapwrap"));
  window.addEventListener("resize", onResize);
  if (h.play) setPlaying(true);
  else if (h.day === null) showOpening();
  // a read-only window for checking the page from a test harness
  window.__viewer = {
    day: () => curDay, pos: () => pos, playing: () => playing, replaying: () => !!replay, seeking: () => (seek ? seek.di : null),
    hits: () => hits.slice(), place: (id) => (L.places.get(id) ? { ...L.places.get(id) } : null), size: () => ({ W, HT }),
    stage: () => { const s = stageAt(pos - Math.floor(pos)); return s ? { k: s.sp.k, say: s.sp.say, full: s.sp.full, inst: s.actors.inst, t0: s.t0, t1: s.t1 } : null; },
    stages: () => (sched ? sched.stages.map((s) => ({ k: s.sp.k, say: s.sp.say, full: s.sp.full, t0: s.t0, t1: s.t1, inst: s.actors.inst })) : []),
    caption: () => ($("caption").hidden ? null : $("capText").textContent), markDays: () => markDays.slice(), N,
  };
  requestAnimationFrame(frame);
}
init();
})();
