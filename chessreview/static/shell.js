// Shared by every page: helpers, the "Look" settings, pictures of games and positions, and the draggable board.
// Loaded before the page's own script, which can use everything here.
"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const FILES = "abcdefgh";

function outcome(g) {
  if (!g.user_color) return g.result || "";
  if (g.result === "1/2-1/2") return "Draw";
  const won = (g.result === "1-0") === (g.user_color === "white");
  return won ? "Won" : "Lost";
}

const oppColor = (g) => (g.user_color === "black" ? "white" : "black");
const oppName = (g) => g[oppColor(g)] || "?";
const resClass = (g) => ({ Won: "good-text", Lost: "bad-text", Draw: "warn-text" }[outcome(g)] || "");
const dayText = (ts) => (ts ? new Date(ts * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" }) : "");
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const reduceMotion = () => !S.anim || matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---- the app itself can be closed while its page is still open: say so once, and go on when it is back
let watching = true;   // off while the app restarts for an update
let waiting = null;    // a promise while the app is gone

const alive = () => fetch("/static/icon.png", { method: "HEAD", cache: "no-store" }).then(() => true, () => false);

function gone(title = "Chess Review isn't running.", text = "Open it again on your computer. This page goes on by itself then.") {
  if (waiting) return waiting;
  const el = document.createElement("div");
  el.className = "gone";
  el.setAttribute("role", "alert");
  el.innerHTML = `<b>${title}</b> ${text}`;
  if (watching) document.body.append(el);
  waiting = (async () => {
    do await new Promise((ok) => { setTimeout(ok, 2000); }); while (!await alive());
    el.remove();
    waiting = null;
  })();
  return waiting;
}
const check = async () => { if (watching && !waiting && !document.hidden && !await alive() && watching) gone(); };
setInterval(check, 15000);
document.addEventListener("visibilitychange", check);

// GET, or POST when there is a body. Throws an Error with the server's message. When the app is gone it waits and asks again.
async function api(url, body) {
  const opts = body === undefined ? undefined
    : { method: "POST", headers: { "Content-Type": "application/json", "X-Chess-Review": "1" }, body: JSON.stringify(body) };
  let r = null;
  for (let tries = 0; !r; tries++) {
    try { r = await fetch(url, opts); } catch (e) {
      if (tries > 2) throw new Error("That didn't work. Please try it again.");
      if (waiting || !await alive()) await gone();
    }
  }
  const data = await r.json().catch(() => null);
  if (!r.ok) throw new Error((data && data.error) || `Something went wrong in the app (${r.status}). Please try it again.`);
  return data;
}

// ================================================================= pictures of a game

const RED = "#d43c34";    // the move that was played
const GREEN = "#2f9e5b";  // the better move

// The game as one ribbon: your winning chances (0-100) after every half-move; wins[0] is the start position.
// pins: turning points as move indexes (0-based half-move); the pin sits where the move has been played.
// opts: h (height), big (numbered pins), cur (index of the active pin's move), now (position to mark), flag (position
// where you left the course), buttons (pins are buttons with data-i). Returns HTML.
function ribbon(wins, { pins = [], h = 58, big = false, cur = -1, now = null, flag = null, buttons = false } = {}) {
  const n = Math.max(1, wins.length - 1);
  const x = (i) => 1.5 + (i / n) * 97;
  const y = (v) => 96 - v * 0.92;
  const line = wins.map((v, i) => `${x(i).toFixed(2)},${y(v).toFixed(1)}`).join(" ");
  const pad = (big ? 18 : 8) / h * 100;
  return `<div class="ribbon${big ? " big" : ""}" style="--h:${h}px"><svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
    <polygon class="area" points="0,100 0,${y(wins[0]).toFixed(1)} ${line} 100,${y(wins[n] ?? 50).toFixed(1)} 100,100"/>
    <line class="mid" x1="0" x2="100" y1="50" y2="50"/></svg>${flag !== null ? `<i class="flag" style="left:${x(flag)}%"></i>` : ""}${
    now !== null ? `<i class="now" style="left:${x(now)}%"></i>` : ""}${pins.map((p, k) => {
    const at = `left:${x(p + 1).toFixed(2)}%;top:${Math.max(pad, Math.min(100 - pad, y(wins[p + 1]))).toFixed(1)}%`;
    const cls = `pin${p === cur ? " on" : ""}`;
    return buttons ? `<button class="${cls}" data-i="${p}" style="${at}" aria-label="Turning point ${k + 1}">${big ? k + 1 : ""}</button>`
      : `<i class="${cls}" style="${at}">${big ? k + 1 : ""}</i>`;
  }).join("")}</div>`;
}

// One arrow on an 8x8 board, with a white outline so it shows on every board colour.
function arrowSvg([a, b], [c, d], color) {
  const x1 = a + 0.5, y1 = b + 0.5, x2 = c + 0.5, y2 = d + 0.5;
  const len = Math.hypot(x2 - x1, y2 - y1), ux = (x2 - x1) / len, uy = (y2 - y1) / len;
  const p = (t, w) => `${(x1 + ux * t - uy * w).toFixed(3)},${(y1 + uy * t + ux * w).toFixed(3)}`;
  return `<polygon points="${p(0.25, 0.1)} ${p(len - 0.38, 0.1)} ${p(len - 0.38, 0.27)} ${p(len - 0.02, 0)} ${p(len - 0.38, -0.27)} ${
    p(len - 0.38, -0.1)} ${p(0.25, -0.1)}" fill="${color}" stroke="#fff" stroke-width=".045" stroke-linejoin="round" opacity=".94"/>`;
}

// A picture of a position. arrows: [{uci, color}]; marks: squares to colour; size: CSS width (or set --size in CSS).
function miniBoard(fen, { flip = false, arrows = [], marks = [], size = null, coords = false, label = "" } = {}) {
  const xy = (q) => { const f = q.charCodeAt(0) - 97, r = 8 - Number(q[1]); return flip ? [7 - f, 7 - r] : [f, r]; };
  let o = "";
  for (let r = 0; r < 8; r++) for (let f = 0; f < 8; f++) o += `<rect x="${f}" y="${r}" width="1.01" height="1.01" fill="var(--${(f + r) % 2 ? "dark" : "light"})"/>`;
  for (const q of marks) { const [a, b] = xy(q); o += `<rect x="${a}" y="${b}" width="1" height="1" fill="#ffdf5a" opacity=".55"/>`; }
  if (coords) for (let i = 0; i < 8; i++) {
    o += `<text x="${i + 0.93}" y="7.94" text-anchor="end" font-size=".19" font-weight="700" fill="var(--${i % 2 ? "dark" : "light"})">${FILES[flip ? 7 - i : i]}</text>
      <text x=".05" y="${i + 0.21}" font-size=".19" font-weight="700" fill="var(--${i % 2 ? "light" : "dark"})">${flip ? i + 1 : 8 - i}</text>`;
  }
  for (const [sq, code] of Object.entries(parseFen(fen))) { const [a, b] = xy(sq); o += `<image href="/piece/${code}.svg" x="${a}" y="${b}" width="1" height="1"/>`; }
  for (const a of arrows) if (a.uci) o += arrowSvg(xy(a.uci.slice(0, 2)), xy(a.uci.slice(2, 4)), a.color);
  return `<div class="mini"${size ? ` style="--size:${typeof size === "number" ? `${size}px` : size}"` : ""}${label ? ` role="img" aria-label="${esc(label)}"` : ""}><svg viewBox="0 0 8 8">${o}</svg></div>`;
}

// Your winning chances before and after a move.
function chanceBar(before, after) {
  return `<div class="chance"><b>${before}% <span>before</span></b><div class="bar"><i class="lost" style="width:${before}%"></i><i class="left" style="width:${after}%"></i></div>
    <b class="${after < before ? "bad-text" : "good-text"}">${after}% <span>after</span></b></div>`;
}

// ================================================================= settings

const THEMES = {
  wood: { name: "Wood", light: "#ecdab9", dark: "#b58c63", accent: "#6a55f0" },
  purple: { name: "Purple", light: "#e8e6f0", dark: "#8b7fc9", accent: "#6a55f0" },
  green: { name: "Green", light: "#ebecd0", dark: "#739552", accent: "#4a7a24" },
  blue: { name: "Blue", light: "#dee3e6", dark: "#8ca2ad", accent: "#2b6cb0" },
  gray: { name: "Gray", light: "#e0e0e0", dark: "#9b9b9b", accent: "#5b6476" },
  coral: { name: "Coral", light: "#f6e4d8", dark: "#d48a6f", accent: "#b84a2c" },
  teal: { name: "Teal", light: "#e1eee9", dark: "#5f9e8f", accent: "#1b7a65" },
  night: { name: "Night", light: "#9ba4b6", dark: "#4c5569", accent: "#3f66c4" },
};
const DEFAULTS = { v: 2, theme: "wood", appear: "dark", coords: true, legal: true, anim: true, sound: true, arrow: true, branch: true, elo: 1500, order: "popular", level: 1 };
const OPTS = ["coords", "legal", "anim", "sound", "arrow", "branch"];
let S = { ...DEFAULTS };
try {
  const saved = JSON.parse(localStorage.getItem("op-settings") || "{}");
  // purple was the old default and brown is now called wood: both move to the new default once
  if (saved.v !== 2 && ["purple", "brown", undefined].includes(saved.theme)) saved.theme = "wood";
  S = { ...DEFAULTS, ...saved, v: 2 };
} catch (e) { /* defaults */ }

const boards = []; // every Board on the page follows the settings

function applySettings() {
  const t = THEMES[S.theme] || THEMES.wood;
  const st = document.body.style;
  st.setProperty("--light", t.light);
  st.setProperty("--dark", t.dark);
  st.setProperty("--accent", t.accent);
  document.body.classList.toggle("light", S.appear === "light");
  for (const b of boards) b.useSettings();
  $("#themes").innerHTML = Object.entries(THEMES).map(([k, th]) => {
    const mini = Array.from({ length: 16 }, (_, i) => `<i style="background:${(i + (i >> 2)) % 2 ? th.dark : th.light}"></i>`).join("");
    return `<button class="op-theme${k === S.theme ? " on" : ""}" data-theme="${k}" aria-pressed="${k === S.theme}"><span class="mini">${mini}</span>${th.name}</button>`;
  }).join("");
  document.querySelectorAll("#modes [data-appear]").forEach((b) => {
    b.classList.toggle("on", b.dataset.appear === S.appear);
    b.setAttribute("aria-pressed", b.dataset.appear === S.appear);
  });
  for (const k of OPTS) if ($(`#opt-${k}`)) $(`#opt-${k}`).checked = !!S[k];
}

function saveSettings() {
  localStorage.setItem("op-settings", JSON.stringify(S));
  applySettings();
  if (typeof onSettings === "function") onSettings(); // the page may draw arrows in the theme colour
}

function openSettings() { $("#settings").showModal(); }
$("#settings-btn").addEventListener("click", openSettings);
$("#settings-close").addEventListener("click", () => $("#settings").close());
$("#settings").addEventListener("keydown", (e) => e.stopPropagation()); // the page's own keys rest meanwhile
$("#settings").addEventListener("click", (e) => {
  if (e.target.id === "settings") { $("#settings").close(); return; }
  const t = e.target.closest("[data-theme]");
  if (t) { S.theme = t.dataset.theme; saveSettings(); return; }
  const a = e.target.closest("[data-appear]");
  if (a) { S.appear = a.dataset.appear; saveSettings(); }
});
for (const k of OPTS) {
  if ($(`#opt-${k}`)) $(`#opt-${k}`).addEventListener("change", (e) => { S[k] = e.target.checked; saveSettings(); });
}

let actx = null;
function playSound(capture) {
  if (!S.sound) return;
  try {
    actx = actx || new (window.AudioContext || window.webkitAudioContext)();
    const t = actx.currentTime;
    const o = actx.createOscillator();
    const g = actx.createGain();
    o.type = "triangle";
    o.frequency.setValueAtTime(capture ? 300 : 520, t);
    o.frequency.exponentialRampToValueAtTime(capture ? 110 : 190, t + 0.07);
    g.gain.setValueAtTime(capture ? 0.32 : 0.22, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + (capture ? 0.16 : 0.1));
    o.connect(g).connect(actx.destination);
    o.start(t);
    o.stop(t + 0.18);
  } catch (e) { /* no audio */ }
}

// ================================================================= the board

const SVGNS = "http://www.w3.org/2000/svg";
const sqName = (f, r) => FILES[f] + (r + 1);
const ARROW_COLORS = { o: "rgba(255,170,0,.8)", g: "rgba(159,207,63,.85)", r: "rgba(235,97,80,.85)", b: "rgba(82,176,220,.85)" };

function parseFen(fen) {
  const map = {};
  fen.split(" ")[0].split("/").forEach((row, i) => {
    let f = 0;
    for (const ch of row) {
      if (/\d/.test(ch)) f += Number(ch);
      else { map[sqName(f, 7 - i)] = (ch === ch.toUpperCase() ? "w" : "b") + ch.toUpperCase(); f += 1; }
    }
  });
  return map;
}

// A board you can drag pieces on (or click a piece, then a square). Right-click marks squares, right-drag draws
// arrows (Shift green, Ctrl red, Alt blue); a left click clears them. The page decides what a move means: onMove
// gets the UCI after the piece has been put down, and the page then sets the position it wants.
class Board {
  constructor(el, onMove) {
    this.el = el;
    this.onMove = onMove;
    this.flipped = false;
    this.pos = {};
    this.pcs = new Map();
    this.last = null;
    this.sel = null;
    this.marks = {};
    this.circles = {};
    this.userArrows = [];
    this.arrows = [];
    this.checkSq = null;
    this.movable = { color: null, legal: [] };
    this.onTap = null; // set to run something on the next click instead of moving a piece
    this.showLegal = true;
    this.coords = true;
    this.sqs = {};
    this.base = {};
    for (let f = 0; f < 8; f++) for (let r = 0; r < 8; r++) {
      const sq = sqName(f, r);
      const d = document.createElement("div");
      this.base[sq] = (f + r) % 2 ? "l" : "d";
      d.className = `bd-sq ${this.base[sq]}`;
      this.sqs[sq] = d;
      el.appendChild(d);
    }
    this.layer = document.createElement("div");
    this.layer.className = "bd-layer";
    this.svg = document.createElementNS(SVGNS, "svg");
    this.svg.setAttribute("viewBox", "0 0 8 8");
    this.svg.setAttribute("class", "bd-svg");
    el.append(this.layer, this.svg);
    el.addEventListener("pointerdown", (e) => this.down(e));
    el.addEventListener("pointermove", (e) => this.drag && this.moveDrag(e));
    el.addEventListener("pointerup", (e) => this.up(e));
    el.addEventListener("pointercancel", () => this.cancel());
    el.addEventListener("contextmenu", (e) => e.preventDefault());
    boards.push(this);
    this.useSettings();
  }

  useSettings() {
    this.el.classList.toggle("anim", S.anim);
    this.showLegal = S.legal;
    this.coords = S.coords;
    this.layout();
    this.render();
  }

  xy(sq) {
    const f = sq.charCodeAt(0) - 97;
    const r = Number(sq[1]) - 1;
    return this.flipped ? [7 - f, r] : [f, 7 - r];
  }

  sqAt(e) {
    const rc = this.el.getBoundingClientRect();
    const x = Math.floor(((e.clientX - rc.left) / rc.width) * 8);
    const y = Math.floor(((e.clientY - rc.top) / rc.height) * 8);
    if (x < 0 || x > 7 || y < 0 || y > 7) return null;
    return this.flipped ? sqName(7 - x, y) : sqName(x, 7 - y);
  }

  layout() {
    for (const [sq, d] of Object.entries(this.sqs)) {
      const [x, y] = this.xy(sq);
      d.style.left = `${x * 12.5}%`;
      d.style.top = `${y * 12.5}%`;
      const on = this.base[sq] === "l" ? "on-l" : "on-d";
      d.innerHTML = !this.coords ? "" : (x === 0 ? `<span class="bd-co r ${on}">${sq[1]}</span>` : "")
        + (y === 7 ? `<span class="bd-co f ${on}">${sq[0]}</span>` : "");
    }
    for (const [sq, el] of this.pcs) this.place(el, sq, true);
    this.drawSvg();
  }

  setFlip(f) {
    this.flipped = f;
    this.layout();
    this.render();
  }

  place(el, sq, instant) {
    const [x, y] = this.xy(sq);
    if (instant) el.style.transition = "none";
    el.style.transform = `translate(${x * 100}%, ${y * 100}%)`;
    if (instant) { void el.offsetWidth; el.style.transition = ""; }
  }

  makePiece(code) {
    const el = document.createElement("div");
    el.className = "bd-pc";
    el.dataset.code = code;
    el.style.backgroundImage = `url(/piece/${code}.svg)`;
    return el;
  }

  // Show a position, moving the pieces that moved (animated) rather than redrawing everything.
  setPos(map, instantSq = null) {
    const before = Object.keys(this.pos).length;
    const old = [...this.pcs.entries()];
    const next = new Map();
    const used = new Set();
    const todo = [];
    for (const [sq, code] of Object.entries(map)) {
      const el = this.pcs.get(sq);
      if (el && el.dataset.code === code && !el.classList.contains("drag")) { next.set(sq, el); used.add(el); } else todo.push([sq, code]);
    }
    let moved = false;
    for (const [sq, code] of todo) {
      let best = null;
      let bd = 99;
      const [tx, ty] = this.xy(sq);
      for (const [osq, el] of old) {
        if (used.has(el) || el.dataset.code !== code) continue;
        const [ox, oy] = this.xy(osq);
        const d = Math.hypot(ox - tx, oy - ty);
        if (d < bd) { bd = d; best = el; }
      }
      let el = best;
      if (el) {
        used.add(el);
        const dragged = el.classList.contains("drag");
        el.classList.remove("drag");
        this.place(el, sq, dragged || sq === instantSq || !S.anim);
      } else {
        el = this.makePiece(code);
        this.place(el, sq, true);
        this.el.appendChild(el);
      }
      next.set(sq, el);
      moved = true;
    }
    for (const [, el] of old) if (!used.has(el)) { el.remove(); moved = true; }
    const capture = Object.keys(map).length < before;
    this.pos = map;
    this.pcs = next;
    if (moved && before) playSound(capture);
    this.render();
  }

  setFen(fen, last = null, check = false) {
    if (this.fen && fen !== this.fen && (this.userArrows.length || Object.keys(this.circles).length)) {
      this.userArrows = [];  // drawings belong to a position, as on chess.com
      this.circles = {};
      this.drawSvg();
    }
    this.fen = fen;
    this.last = last;
    const map = parseFen(fen);
    const turn = fen.split(" ")[1] === "b" ? "b" : "w";
    this.checkSq = check ? Object.keys(map).find((sq) => map[sq] === `${turn}K`) || null : null;
    this.setPos(map);
  }

  // Put a move on the board the way it would look, for snapping back or keeping it.
  applyLocal(uci, dragged) {
    const m = { ...this.pos };
    const from = uci.slice(0, 2);
    const to = uci.slice(2, 4);
    const p = m[from];
    if (!p) return;
    delete m[from];
    if (p[1] === "K" && Math.abs(to.charCodeAt(0) - from.charCodeAt(0)) === 2) {
      const ks = to[0] === "g";
      const rf = (ks ? "h" : "a") + from[1];
      if (m[rf]) { m[(ks ? "f" : "d") + from[1]] = m[rf]; delete m[rf]; }
    }
    if (p[1] === "P" && from[0] !== to[0] && !m[to]) delete m[to[0] + from[1]];
    m[to] = uci.length > 4 ? p[0] + uci[4].toUpperCase() : p;
    this.last = uci;
    this.checkSq = null;
    this.setPos(m, dragged ? to : null);
  }

  canMove(sq) {
    const p = this.pos[sq];
    return !!p && p[0] === this.movable.color && this.movable.legal.some((u) => u.startsWith(sq));
  }

  targets(sq) {
    return this.movable.legal.filter((u) => u.startsWith(sq)).map((u) => u.slice(2, 4));
  }

  setMovable(color, legal) {
    this.movable = { color, legal: color ? legal || [] : [] };
    if (this.sel && !this.canMove(this.sel)) this.sel = null;
    this.el.classList.toggle("can-move", !!color);
    this.render();
  }

  down(e) {
    const sq = this.sqAt(e);
    if (!sq) return;
    if (e.button === 2) { this.rFrom = sq; return; }
    if (e.button !== 0) return;
    if (this.userArrows.length || Object.keys(this.circles).length) {
      this.userArrows = [];
      this.circles = {};
      this.drawSvg();
    }
    if (this.onTap) {
      const f = this.onTap;
      this.onTap = null;
      f();
      return;
    }
    if (this.sel && this.sel !== sq && this.targets(this.sel).includes(sq)) {
      this.play(this.sel, sq, false);
      return;
    }
    if (this.canMove(sq)) {
      const wasSel = this.sel === sq;
      this.sel = sq;
      this.render();
      this.drag = { from: sq, pc: this.pcs.get(sq), x: e.clientX, y: e.clientY, moved: false, wasSel };
      this.el.setPointerCapture(e.pointerId);
      e.preventDefault();
    } else {
      this.sel = null;
      this.render();
    }
  }

  moveDrag(e) {
    const d = this.drag;
    if (!d.moved && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 4) return;
    if (!d.moved) {
      d.moved = true;
      d.pc.classList.add("drag");
      this.el.classList.add("dragging");
    }
    const rc = this.el.getBoundingClientRect();
    const s = rc.width / 8;
    d.pc.style.transform = `translate(${e.clientX - rc.left - s / 2}px, ${e.clientY - rc.top - s / 2}px)`;
    const over = this.sqAt(e);
    if (over !== this.hover) {
      if (this.hover) this.sqs[this.hover].classList.remove("hover");
      this.hover = over && this.targets(d.from).includes(over) ? over : null;
      if (this.hover) this.sqs[this.hover].classList.add("hover");
    }
  }

  clearHover() {
    if (this.hover) this.sqs[this.hover].classList.remove("hover");
    this.hover = null;
  }

  cancel() {
    const d = this.drag;
    this.drag = null;
    this.clearHover();
    this.el.classList.remove("dragging");
    if (d && d.moved) { d.pc.classList.remove("drag"); this.place(d.pc, d.from, true); }
  }

  up(e) {
    if (e.button === 2) {
      const from = this.rFrom;
      const to = this.sqAt(e);
      this.rFrom = null;
      if (!from || !to) return;
      const c = e.shiftKey ? "g" : e.ctrlKey ? "r" : e.altKey ? "b" : "o";
      if (to === from) {
        if (this.circles[to] === c) delete this.circles[to]; else this.circles[to] = c;
        this.render();
      } else {
        const i = this.userArrows.findIndex((a) => a.from === from && a.to === to);
        const same = i >= 0 && this.userArrows[i].c === c;
        if (i >= 0) this.userArrows.splice(i, 1);
        if (!same) this.userArrows.push({ from, to, c });
        this.drawSvg();
      }
      return;
    }
    const d = this.drag;
    if (!d) return;
    this.drag = null;
    this.clearHover();
    this.el.classList.remove("dragging");
    const to = this.sqAt(e);
    if (d.moved) {
      if (to && to !== d.from && this.targets(d.from).includes(to)) { this.play(d.from, to, true); return; }
      d.pc.classList.remove("drag");
      this.place(d.pc, d.from, false);
      if (to !== d.from) this.sel = null;
      this.render();
      return;
    }
    if (d.wasSel) { this.sel = null; this.render(); }
  }

  play(from, to, dragged) {
    const c = this.movable.legal.filter((u) => u.startsWith(from + to));
    const uci = c.find((u) => u.length === 4) || c.find((u) => u.endsWith("q")) || c[0];
    this.sel = null;
    this.applyLocal(uci, dragged);
    this.onMove(uci);
  }

  render() {
    const lastSq = this.last ? [this.last.slice(0, 2), this.last.slice(2, 4)] : [];
    for (const [sq, d] of Object.entries(this.sqs)) {
      let cls = `bd-sq ${this.base[sq]}`;
      if (lastSq.includes(sq)) cls += " last";
      if (sq === this.sel) cls += " sel";
      if (sq === this.checkSq) cls += " check";
      if (this.marks[sq]) cls += ` ${this.marks[sq]}`;
      if (this.circles[sq]) cls += ` mk mk-${this.circles[sq]}`;
      if (sq === this.hover) cls += " hover";
      d.className = cls;
    }
    const tg = this.sel && this.showLegal ? this.targets(this.sel) : [];
    this.layer.innerHTML = tg.map((t) => {
      const [x, y] = this.xy(t);
      return `<div class="bd-dot${this.pos[t] ? " cap" : ""}" style="left:${x * 12.5}%;top:${y * 12.5}%"></div>`;
    }).join("");
  }

  setArrows(list) {
    this.arrows = list;
    this.drawSvg();
  }

  clearDrawings() {
    this.userArrows = [];
    this.circles = {};
    this.marks = {};
    this.drawSvg();
  }

  arrow(from, to, color) { return arrowSvg(this.xy(from), this.xy(to), color); }

  drawSvg() {
    const all = [...this.arrows.map((a) => this.arrow(a.uci.slice(0, 2), a.uci.slice(2, 4), a.color)),
      ...this.userArrows.map((a) => this.arrow(a.from, a.to, ARROW_COLORS[a.c]))];
    this.svg.innerHTML = all.join("");
  }
}

function hexA(hex, a) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex);
  if (!m) return hex;
  const v = parseInt(m[1], 16);
  return `rgba(${v >> 16},${(v >> 8) & 255},${v & 255},${a})`;
}
const accent = (a = 0.8) => hexA((THEMES[S.theme] || THEMES.wood).accent, a);

applySettings();

// ---- shared by the openings pages: how much you know, and the curves from a board to the reply cards

function countsBar(c) {
  const parts = [["learned", c.learned], ["due", c.due], ["learning", c.learning], ["new", c.new]].filter((x) => x[1]);
  const words = [`${c.learned} learned`, c.due ? `${c.due} due` : "", c.learning ? `${c.learning} learning` : "", `${c.total} in all`].filter(Boolean);
  return `<div class="cbar">${parts.map(([k, n]) => `<i class="${k}" style="flex:${n}"></i>`).join("")}</div><span class="muted small">${words.join(", ")}</span>`;
}

// How much of the openings to learn: one button per level (levels.py) with its number of lines and how well it
// prepares you. A click saves the choice and calls onLevel() of the page.
function levelPicker(levels) {
  return `<div class="levels" role="group" aria-label="How much to learn">${levels.map((l) => `<button class="level${l.id === S.level ? " on" : ""}" data-level="${l.id}" aria-pressed="${l.id === S.level}">
      <span class="lv-top"><span class="lv-bars" aria-hidden="true">${[1, 2, 3].map((i) => `<i${i <= l.id ? ' class="f"' : ""}></i>`).join("")}</span><b>${esc(l.name)}</b><span class="lv-n">${plural(l.lines, "line")}</span></span>
      <span class="muted small lv-t">${esc(l.text)}</span>
      <span class="lv-bar"><i style="width:${l.ready}%"></i></span>
      <span class="small lv-r">After them you know your ${l.move}th move in <b>${l.ready}%</b> of games</span></button>`).join("")}</div>`;
}
const learnQ = () => `order=${S.order === "popular" ? "popular" : "theme"}&level=${S.level}`;
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-level]");
  if (!b || Number(b.dataset.level) === S.level) return;
  S.level = Number(b.dataset.level);
  localStorage.setItem("op-settings", JSON.stringify(S));
  onLevel();
});

// From the board to every reply, as thick as its share of real games
function drawCurves() {
  const svg = $("#curves");
  if (!svg) return;
  const map = $("#map").getBoundingClientRect();
  const bd = $("#map .from .mini").getBoundingClientRect();
  const cards = [...document.querySelectorAll("#map .reply-card")];
  if (!cards.length || cards[0].getBoundingClientRect().left <= bd.right + 20) { svg.innerHTML = ""; return; }
  const w = cards.map((c) => Math.max(4, Math.min(c.offsetHeight - 16, Number(c.dataset.share) * 1.1)));
  let y0 = bd.top - map.top + bd.height / 2 - w.reduce((a, b) => a + b, 0) / 2;
  const x0 = bd.right - map.left;
  svg.setAttribute("viewBox", `0 0 ${map.width} ${map.height}`);
  svg.innerHTML = cards.map((c, i) => {
    const r = c.getBoundingClientRect();
    const x1 = r.left - map.left;
    const y1 = r.top - map.top + r.height / 2;
    const ys = y0 + w[i] / 2;
    y0 += w[i];
    const mid = (x0 + x1) / 2;
    return `<path class="${i ? "" : "main"}" d="M${x0} ${ys}C${mid} ${ys} ${mid} ${y1} ${x1} ${y1}" stroke-width="${w[i]}"/>`;
  }).join("");
}
