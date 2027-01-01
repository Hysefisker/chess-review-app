// One opening course (/openings/<course>): course home, chapter pages and a line view with a draggable board (Study, Drill, Your games).
// Data comes from /api/course/*. Routes live in the URL hash:
//   (empty) home · #plan=main|icbm|ne5 the map of one plan · #plan=P&reply=SAN|other its lines · #ch=ID chapter · #line=ID&at=N study · #games=ID&at=N your games ·
//   #explore=ID&at=N&moves=UCI,UCI (off the course) · #drill=ID&from=N · #drill-chapter=CH · #drill-all=1 · #drill-due=1 ·
//   #drill-plan=P&reply=SAN|other (mixed)
//   #more=lines|games|today|about|traps opens a section under the map
// A trap collection (traps.py) is read here too: its lines and drills are the same, its home is the list on /traps.
"use strict";
const COURSE = document.body.dataset.course;
const PACK = document.body.dataset.pack; // the opening of a trap collection, else ""
const WHAT = PACK ? "trap" : "course";
const ITS_MOVE = PACK ? "the trap's move" : "the course move";
const trapHome = () => sessionStorage.getItem("trap-from") || `/traps#pack=${COURSE}`;
const STATUS = { new: "New", due: "Due", learning: "Learning", learned: "Learned", lesson: "Lesson only" };
const LEVELS = [[1350, "1350"], [1500, "1500"], [1800, "1800"], [2100, "2100"], [0, "Full"]];
const BATCH = 10; // due lines in one sitting

// ================================================================= state and helpers

let board = null;
let ov = null;        // course overview
let line = null;      // the line on the board
let idx = 0;          // moves shown (study) or played (drill)
let mode = "study";   // study | drill | games | explore
let drill = null;     // { mistakes, hinted, done, busy, missedHere, note, showMove, start, wrong }
let exp = null;       // explore: { at, nodes, i, play, think, err }; nodes[0] is the course position it left from
const evals = new Map(); // Stockfish's live lines, by FEN
let tab = "moves";
let flash = "";       // one-off message on the note card
let session = null;
// one sitting of drills: a single line, a chapter, everything, or a batch of due lines
const newSession = (o = {}) => { session = { seen: [], ok: 0, missed: 0, chapter: null, single: false, due: false, plan: null, pool: null, limit: 0, ...o }; };
newSession();

function go(hash) {
  if (hash.startsWith("drill") && !location.hash.startsWith("#drill")) drillBack = location.hash.slice(1);
  if (`#${hash}` === location.hash || (hash === "" && location.hash === "")) route();
  else location.hash = hash;
}

// how lines are ordered: "popular" (most played in real games first) or "theme" (grouped by the opponent's reply)
const byPopular = () => S.order === "popular" && !!(ov && ov.popular);

// your colour in this course, and the opponent's
const black = () => !!ov && ov.color === "black";
const US = () => (black() ? "Black" : "White");
const THEM = () => (black() ? "White" : "Black");
const dots = () => (black() ? "." : "..."); // after the number of a move of the opponent
const forUs = (v) => (black() ? -v : v);
const moveLabel = (m) => `${m.number}${m.color === "white" ? "." : "..."}${m.san}${m.nags || ""}`;
const pill = (st) => `<span class="pill st-${st}">${STATUS[st] || st}</span>`;

function evalInfo(ev, fen) {
  if (!ev) return null;
  if (ev.mate != null) {
    const white = ev.mate > 0 || (ev.mate === 0 && fen && fen.split(" ")[1] === "b");
    const num = ev.mate === 0 ? (white ? "1-0" : "0-1") : `M${Math.abs(ev.mate)}`;
    return { pct: white ? 100 : 0, num, white, full: ev.mate === 0 ? "Checkmate" : `${white ? "White" : "Black"} mates in ${Math.abs(ev.mate)}`, v: white ? 99 : -99 };
  }
  const cp = ev.cp;
  const pct = Math.max(4, Math.min(96, 50 + 50 * (2 / (1 + Math.exp(-0.00368208 * cp)) - 1)));
  const v = cp / 100;
  return { pct, num: Math.abs(v).toFixed(1), white: cp >= 0, full: `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(2)}`, v };
}

function evalTag(ev, fen) {
  const e = evalInfo(ev, fen);
  if (!e) return "";
  const a = Math.abs(e.v);
  const word = a >= 3 ? "winning" : a >= 1 ? "better" : a >= 0.4 ? "slight edge" : "equal";
  const who = a < 0.4 || forUs(e.v) > 0 ? "" : `${THEM()} `;
  const cls = forUs(e.v) >= 1 ? "good" : forUs(e.v) <= -1 ? "bad" : "";
  return `<span class="tag ${cls}" title="Stockfish, from White's side">${esc(e.full)}${ev.mate != null ? "" : ` ${esc(who + word)}`}</span>`;
}

function histGrid(days) {
  const cells = (days || []).slice(-30).map((d) => {
    const lvl = d.n === 0 ? "" : d.n <= 2 ? "l1" : d.n <= 5 ? "l2" : "l3";
    const miss = d.n && d.ok < d.n ? " miss" : "";
    return `<i class="${lvl}${miss}" title="${d.day}: ${d.n} drill${d.n === 1 ? "" : "s"}${d.n ? `, ${d.ok} right` : ""}"></i>`;
  });
  return `<div class="hist">${cells.join("")}</div>`;
}

function ovRow(id) {
  if (!ov) return null;
  for (const ch of ov.chapters) for (const l of ch.lines) if (l.id === id) return l;
  return null;
}

function dueText(p) {
  if (!p) return "not drilled yet";
  const s = p.due - Date.now() / 1000;
  if (s <= 0) return "due now";
  if (s < 3600) return `due again in ${Math.max(1, Math.round(s / 60))} min`;
  if (s < 86400) return `due again in ${Math.round(s / 3600)} h`;
  const d = Math.round(s / 86400);
  return `due again in ${d} day${d === 1 ? "" : "s"}`;
}

function view(name) {
  $("#home").hidden = name !== "home";
  $("#study").hidden = name !== "line";
  const drilling = name === "line" && mode === "drill";
  $("#seg").hidden = name !== "line" || drilling;
  $("#plans").hidden = name !== "home" || /^#(ch|drill)|reply=/.test(location.hash);
  $("#focusbar").hidden = !drilling;
  document.body.classList.toggle("focus", drilling);
}

async function loadOv() {
  const first = !ov;
  try {
    ov = await api(`/api/course/${COURSE}?${learnQ()}`);
  } catch (e) {
    view("home");
    $("#title").textContent = "Openings";
    $("#home").innerHTML = `<div class="op-card err">Couldn't load the course: ${esc(e.message)}</div>`;
    return false;
  }
  if (first) board.setFlip(black()); // your side at the bottom; the flip button changes it
  return true;
}

// ================================================================= home: the map of the opening

let plan = "main";    // the way of playing shown on the map
let more = "lines";   // the section open under the map
let allLines = false; // "Show all" was clicked
let drillBack = "";   // where ✕ goes: the hash you started the drill from

const planIds = () => [...new Set(["main", ...ov.chapters.flatMap((ch) => ch.lines.map((l) => l.plan))])];
const allRows = () => ov.chapters.flatMap((ch) => ch.lines);
// lines in the order they are taught: the basics first, then most played or by theme
const inOrder = (rows) => (byPopular() ? ov.popular.map(ovRow).filter((l) => rows.includes(l)) : allRows().filter((l) => rows.includes(l)));
// the first tab covers every topic; a way of playing with its own choice of move (choice) stands alone
const inPlan = (l, id) => l.plan === id || (id === "main" && ov.plans[l.plan].choice == null);
const planRows = (id) => inOrder(allRows().filter((l) => inPlan(l, id) && l.drill && l.on));
const branchOf = (id, reply) => ov.maps[id].branches.find((b) => (b.san || "other") === reply);
const replyNo = (m) => Number(m.fen.split(" ")[5]);
const ordinal = (n) => `${n}${["", "st", "nd", "rd"][n] || "th"}`;
const pct = (v) => (v == null ? "" : v >= 1 ? `${Math.round(v)}%` : "under 1%");
const shareText = (l) => (l.share == null ? "" : l.share >= 10 ? `${Math.round(l.share)}%` : l.share >= 0.1 ? `${l.share.toFixed(1)}%` : l.games ? "under 0.1%" : "very rare");
const planBadge = (id) => (id === "main" ? "" : `<span class="plan-tag">${esc(ov.plans[id].title)}</span>`);

// Where you are, and a way to any other chapter
function crumbs(items, chapter = "") {
  const el = $("#crumbs");
  el.hidden = !items;
  if (!items) return;
  if (PACK) {
    const rows = allRows(), here = line ? line.id : "";
    el.innerHTML = `<span class="path"><a href="/openings#${ov.color}">Openings</a><i>/</i><a href="/traps#${ov.color}">Traps</a><i>/</i><a href="/traps#pack=${esc(COURSE)}">${esc(PACK)}</a>${items.map((x) => `<i>/</i>${x[1] ? `<a href="#${x[1]}">${esc(x[0])}</a>` : `<span>${esc(x[0])}</span>`}`).join("")}</span>
      <label><span>Trap</span> <select id="pick" aria-label="Trap">${ov.risks.map((r) => [r, rows.filter((l) => l.trap && l.trap.risk === r.id)]).filter((g) => g[1].length).map(([r, ls]) => `<optgroup label="${esc(r.name)}">${ls.map((l) => `<option value="${esc(l.id)}"${l.id === here ? " selected" : ""}>${esc(l.title)}</option>`).join("")}</optgroup>`).join("")}</select></label>`;
    $("#pick").onchange = (e) => go(`line=${e.target.value}`);
    return;
  }
  el.innerHTML = `<span class="path"><a href="/openings#${ov.color}">Openings</a><i>/</i><a href="#plan=${plan}">${esc(ov.title)}</a>${items.map((x) => `<i>/</i>${x[1] ? `<a href="#${x[1]}">${esc(x[0])}</a>` : `<span>${esc(x[0])}</span>`}`).join("")}</span>
    <label><span>Chapter</span> <select id="pick">${chapter ? "" : "<option value=''>Choose…</option>"}${chapterGroups().map(([title, chs]) => {
    const o = chs.map((ch) => `<option value="${esc(ch.id)}"${ch.id === chapter ? " selected" : ""}>${esc(ch.title)} (${ch.drillable ? `${ch.learned}/${ch.drillable}` : ch.lines.some((l) => l.drill) ? "left out" : "lessons"})</option>`).join("");
    return title ? `<optgroup label="${esc(title)}">${o}</optgroup>` : o;
  }).join("")}</select></label>`;
  $("#pick").onchange = (e) => { if (e.target.value) go(`ch=${e.target.value}`); };
}

// Chapters under what you play: the basics first, then the solid way, then each trick
function chapterGroups() {
  const [first, ...rest] = ov.chapters;
  const ids = [...new Set(rest.map((ch) => ch.lines[0].plan))]; // in course order: JSON objects arrive sorted by name
  return [["", [first]], ...ids.map((id) => [ov.plans[id].title, rest.filter((ch) => ch.lines[0].plan === id)])];
}

const lineMini = (l, size) => (l.fen ? miniBoard(l.fen, { flip: black(), marks: l.last ? [l.last.slice(0, 2), l.last.slice(2, 4)] : [], size }) : "");

// One card per line: a picture, its name and moves, how common it is, how you stand, and what you can do
function lineRows(lines, { rank = false } = {}) {
  const top = Math.max(...lines.map((l) => l.games || 0), 1);
  return `<div class="lines">${lines.map((l, i) => `<div class="ln${l.on ? "" : " off"}">
      <a class="pic" href="#line=${esc(l.id)}" tabindex="-1" aria-hidden="true">${lineMini(l, 104)}</a>
      <div class="nm"><div class="ti"><a href="#line=${esc(l.id)}">${rank ? `${i + 1}. ` : ""}${esc(l.title)}</a>${l.on ? pill(l.status) : ""}</div>${rank ? planBadge(l.plan) : ""}
        <div class="muted small">${esc(l.text || l.branch_text)}</div>
        ${l.instead && (l.instead.times || l.instead.close) ? `<div class="small why-not">${insteadText(l)}</div>` : ""}
        ${l.met ? `<div class="muted small">${plural(l.met, "game")} of yours${l.met_score != null ? `, ${l.met_score}% score` : ""}</div>` : ""}</div>
      <div class="ft">${ov.freq ? `<span class="freq small muted" title="${(l.games || 0).toLocaleString("en")} of ${ov.freq.games.toLocaleString("en")} games with this opening (${esc(ov.freq.source)})"><span class="fbar"><i style="width:${Math.max(1, Math.round((100 * (l.games || 0)) / top))}%"></i></span>${shareText(l)}${l.games ? " of games" : ""}</span>` : ""}
        <span class="acts"><a class="btn ghost sm" href="#line=${esc(l.id)}">Learn</a>${l.drill ? `<button class="btn ghost sm" data-drill="${esc(l.id)}">Drill</button>` : ""}</span></div>
    </div>`).join("")}</div>`;
}

// Why a line is left out at your level: the line you learn in its place
const insteadText = ({ instead: x }) => `<a class="linkbtn" href="#line=${esc(x.id)}">${esc(x.title)}</a> ${x.times ? `is the better trick to know: it comes up ${x.times >= 10 ? "over 10" : x.times} times as often.` : "is the closest line you learn."}`;

// The lines of your level, and the others behind one click (drawn when opened: that can be a hundred boards)
let offLists = [];
function leveled(rows, opts) {
  const on = rows.filter((l) => l.on), off = rows.filter((l) => !l.on);
  let html = on.length ? lineRows(on, opts) : '<p class="muted">No line here is needed at your level. Have a look if you like:</p>';
  if (off.length) {
    offLists.push(off);
    html += `<details class="offs" data-off="${offLists.length - 1}"${on.length ? "" : " open"}><summary>${plural(off.length, "line")} left out at the level “${esc(levelName())}”</summary></details>`;
  }
  return html;
}
const levelName = () => ov.levels.find((l) => l.id === S.level).name;
document.addEventListener("toggle", (e) => {
  const d = e.target;
  if (d.dataset && d.dataset.off && d.open && !d.querySelector(".lines")) d.insertAdjacentHTML("beforeend", lineRows(offLists[d.dataset.off]));
}, true);

const learnBtn = (rows, label = "Learn the next line") => {
  const next = rows.find((l) => l.status === "new");
  return next ? `<a class="btn" href="#line=${esc(next.id)}" title="${esc(next.title)}">${label}</a>` : "";
};
const drillBtn = (rows, hash, label) => `<button class="btn ${rows.some((l) => l.status === "new") ? "ghost" : ""}" data-go="${esc(hash)}">${label}</button>`;

function renderHome() {
  view("home");
  offLists = [];
  $("#crumbs").hidden = false;
  $("#crumbs").innerHTML = `<span class="path"><a href="/openings#${ov.color}">← All openings</a></span>`;
  const m = ov.maps[plan];
  const p = ov.plans[plan];
  const n = replyNo(m);
  $("#title").textContent = ov.title;
  $("#sub").textContent = "";
  $("#plans").innerHTML = planIds().map((id) => `<a class="chip${id === plan ? " on" : ""}" href="#plan=${id}">${esc(ov.plans[id].title)}</a>`).join("");
  const [first] = ov.chapters;
  const lessons = first.lines.filter((l) => l.on);
  const start = first.learned < first.drillable ? `<section class="op-card start"><div class="start-t"><h2>Start here</h2>
      <p class="muted small">${plural(lessons.length, "short lesson")}. ${first.learned} of ${first.drillable} learned.</p><a class="linkbtn small" href="#ch=${esc(first.id)}">See them all</a></div>
    <div class="start-l">${lessons.map((l, i) => `<a href="#line=${esc(l.id)}">${lineMini(l, 84)}<span><b>${i + 1}. ${esc(l.title)}</b><span class="muted small">${l.status === "learned" ? '<span class="good-text">✓ Learned</span>' : STATUS[l.status]}</span></span></a>`).join("")}</div></section>` : "";
  const rows = planRows(plan);
  const met = m.met ? `You've had this position ${plural(m.met, "time")}${m.met_score != null ? ` and scored ${m.met_score}%` : ""}.` : "You haven't had this position in a game yet.";
  const flag = (id, t) => `<a class="linkbtn" href="#ch=${id}">${t}</a>`;
  $("#home").innerHTML = `${levelPicker(ov.levels)}${start}
    <section class="map" id="map"><svg class="curves" id="curves" aria-hidden="true"></svg>
      <div class="from">${miniBoard(m.fen, { flip: black(), marks: [m.last.slice(0, 2), m.last.slice(2, 4)], size: "100%", coords: S.coords, label: `The position after ${m.text}` })}
        <h2>${esc(m.text)}</h2><p class="muted">${met} What does ${THEM()} play now?</p>
        <div class="btns">${learnBtn(rows)}${rows.length ? drillBtn(rows, `drill-plan=${plan}`, "Drill mixed") : ""}</div>
        ${ov.avoid.length ? `<p class="small muted avoid">${THEM()} can also avoid it on move 2:<br>${ov.avoid.map((a) => `${flag(a.chapter, esc(a.moves))} ${esc(a.text)}`).join(", ")}.</p>` : ""}</div>
      <div class="replies">${m.branches.map((b, i) => `<a class="op-card reply-card${i ? "" : " first"}" data-share="${b.share || 0}" href="#plan=${plan}&reply=${encodeURIComponent(b.san || "other")}">
          <div class="mv"><h2>${b.san ? `${black() ? `${n}.` : "..."}${esc(b.san)}` : "Other"}</h2><b class="small muted">${pct(b.share)} of games</b></div>
          ${b.san ? miniBoard(b.fen, { flip: black(), marks: [b.uci.slice(0, 2), b.uci.slice(2, 4)], size: 84 }) : ""}
          <div class="grow"><h3>${esc(b.title)}</h3>${b.tip ? `<p class="muted">${esc(b.tip)}</p>` : ""}</div>
          <div class="cnt">${b.counts.total ? countsBar(b.counts) : `<span class="muted small">Left out at your level</span>`}</div></a>`).join("")}
        <p class="small muted legend"><span><i class="learned"></i>Learned</span><span><i class="due"></i>Due</span><span><i class="learning"></i>Learning</span><span><i class="new"></i>New</span>
          <span class="src">${THEM()}'s ${ordinal(n)}-move choices in ${m.games.toLocaleString("en")} games${ov.freq ? ` (${esc(ov.freq.source)})` : ""}</span></p></div>
    </section>
    <div class="chips sections" id="more">${[["lines", "All lines"], ["traps", "Traps"], ["games", "From your games"], ["today", "Today and history"], ["about", "About the opening"]].map(([k, l]) => `<button class="chip${k === more ? " on" : ""}" data-more="${k}">${l}</button>`).join("")}</div>
    <section id="more-body">${moreHtml()}</section>`;
  if (p.choice != null) $("#sub").textContent = `${p.title}: ${p.move}`;
  drawCurves();
  return more === "traps" ? showTraps() : null;
}

// The traps of this opening: those you can set, and those your opponent can set for you
async function showTraps() {
  let d;
  try { d = await api("/api/traps"); } catch (e) {
    if (more === "traps") $("#more-body").innerHTML = `<div class="op-card err">Couldn't load the traps: ${esc(e.message)}</div>`;
    return;
  }
  if (more !== "traps" || !$("#more-body")) return;
  const packs = d.packs.filter((p) => p.courses.some((c) => c.id === COURSE));
  const of = (own) => { const ids = packs.filter((p) => (p.color === ov.color) === own).map((p) => p.id); return [ids, d.traps.filter((t) => ids.includes(t.pack))]; };
  const [mine, set] = of(true), [, avoid] = of(false);
  grids = [];
  $("#more-body").innerHTML = `<div class="op-card">${set.length ? `<div class="row between wrap"><div class="grow"><h2>${plural(set.length, "trap")} to set as ${US()}</h2>
        <p class="muted small">Safest first. “If they see it” is the score in pawns when ${THEM()} finds the best moves; plus is good for you.</p></div><a class="btn" href="/practice#traps=${mine.join(",")}">Drill mixed</a></div>
      ${trapGrid(set, { tag: true, shown: 12 })}` : '<h2>Traps to set</h2><p class="muted">There are none here yet.</p>'}
      <p class="small trap-all"><a class="linkbtn" href="/traps#${ov.color}">All traps of all openings</a></p></div>
    ${avoid.length ? `<div class="op-card"><h2>Traps to watch out for</h2><p class="muted small">What ${THEM()} can set for you here. The scores are from their side: plus is good for ${THEM()}.</p>${trapGrid(avoid, { tag: true, shown: 12 })}</div>` : ""}`;
}

new ResizeObserver(drawCurves).observe($("#home"));

function moreHtml() {
  if (more === "traps") return '<div class="op-card muted">Loading the traps…</div>';
  if (more === "about") return `<div class="op-card prose">${ov.intro.map((p) => `<p>${esc(p)}</p>`).join("")}</div>`;
  if (more === "games") return gamesHtml();
  if (more === "today") return todayHtml();
  const pop = byPopular();
  const [first] = ov.chapters;
  let body;
  if (pop) {
    const list = ov.popular.map(ovRow).filter((l) => !first.lines.includes(l));
    const on = list.filter((l) => l.on), cut = !allLines && on.length > 14;
    body = cut ? lineRows(on.slice(0, 12), { rank: true }) + `<div class="btns"><button class="btn ghost" id="all-lines">Show all ${on.length} lines</button></div>`
      : leveled([...first.lines.filter((l) => !l.on), ...list], { rank: true });
  } else {
    body = chapterGroups().map(([title, chs]) => `${title ? `<h3 class="planh">${esc(title)}</h3>` : ""}<div class="chcards">${chs.map((ch) => {
      const c = { total: ch.drillable, learned: 0, due: 0, learning: 0, new: 0 };
      for (const l of ch.lines) if (l.drill && l.on) c[l.status] += 1;
      return `<a href="#ch=${esc(ch.id)}"${ch.drillable || !ch.lines.some((l) => l.drill) ? "" : ' class="off"'}><b>${esc(ch.title)}</b><span class="muted small">${esc(ch.moves)}</span><span class="muted small intro">${esc(ch.intro)}</span>${c.total ? countsBar(c) : `<span class="muted small">${ch.lines.some((l) => l.drill) ? "Left out at your level" : "Lessons only"}</span>`}</a>`;
    }).join("")}</div>`).join("");
  }
  const order = ov.popular ? `<div class="chips" id="order"><button class="chip${pop ? " on" : ""}" data-order="popular">Most played</button><button class="chip${pop ? "" : " on"}" data-order="theme">By theme</button></div>` : "";
  return `<div class="op-card"><div class="row between wrap"><div class="grow"><h2>${pop ? `What ${THEM()} plays most` : "Chapters"}</h2>
      <p class="muted small">${pop ? `Ordered by how often each line came up in ${ov.freq.games.toLocaleString("en")} games with this opening (${esc(ov.freq.source)}). New lines are taught in this order.`
    : "Similar lines together. New lines are taught in this order."}</p></div>${order}</div>${body}</div>`;
}

function gamesHtml() {
  if (!ov.your_games) return '<div class="op-card"><h2>From your games</h2><p class="muted">No games with this opening found yet. Get your games on the <a class="linkbtn" href="/games">Games page</a>; then this shows where your moves differ from the course.</p></div>' + missedHtml();
  return `<div class="op-card"><h2>Where your games leave the course</h2>
      <p class="muted small">From ${plural(ov.your_games, "game")} of yours as ${US()}.</p>${ov.habits.length ? `<div class="lines">${ov.habits.map((x) => `<div class="ln habit">
        <div class="nm">After <b>${esc(x.path)}</b><div>You played <b class="bad-text">${esc(x.you_played)}</b> in ${x.times} of ${plural(x.games, "game")} (${x.score}% score). The course plays <b class="good-text">${esc(x.course_move)}</b>.</div></div>
        <div class="acts"><a class="btn ghost sm" href="#line=${esc(x.line)}&at=${x.index}">Learn</a><button class="btn ghost sm" data-drill="${esc(x.line)}" data-from="${x.index}">Drill</button></div></div>`).join("")}</div>`
    : '<p>No repeated slips: you play the course moves you know.</p>'}</div>${missedHtml()}`;
}

function missedHtml() {
  return ov.missed.length ? `<div class="op-card"><h2>Lines you miss most</h2><div class="lines">${ov.missed.map((m) => `<div class="ln habit">
      <div class="nm"><a href="#line=${esc(m.id)}">${esc(m.title)}</a><div class="muted small">${esc(m.text)}</div></div>
      <div class="st"><span class="tag bad">Missed ${m.missed} of ${m.seen}</span></div>
      <div class="acts"><a class="btn ghost sm" href="#line=${esc(m.id)}">Learn</a><button class="btn ghost sm" data-drill="${esc(m.id)}">Drill</button></div></div>`).join("")}</div></div>` : "";
}

function todayHtml() {
  const t = ov.totals;
  const drillable = t.new + t.due + t.learning + t.learned;
  const td = ov.today;
  const steps = [];
  if (td.due) {
    steps.push([false, td.due > BATCH ? `Repeat ${BATCH} of your ${td.due} due lines` : `Repeat ${plural(td.due, "due line")}`,
      td.due > BATCH ? "The ones that have waited longest come first" : "Lines you know, before you forget them", '<button class="btn" data-go="drill-due=1">Start</button>']);
  } else if (t.learning + t.learned) steps.push([true, "Nothing due right now", "Lines come back when it's time to repeat them", ""]);
  const h = ov.habits[0];
  if (h) steps.push([td.drilled.includes(h.line), `Your most common slip: ${esc(h.you_played)} instead of ${esc(h.course_move)}`,
    `After ${esc(h.path)}: ${h.times} of ${plural(h.games, "game")}, ${h.score}% score`, `<button class="btn ghost" data-drill="${esc(h.line)}" data-from="${h.index}">Practise</button>`]);
  if (td.new.length) {
    const done = td.new_done >= 2;
    const nl = td.new[0];
    steps.push([done, done ? "2 new lines learned today" : td.new_done ? "Learn 1 more new line" : "Learn 2 new lines",
      `Next: ${esc(nl.title)} (${esc(nl.chapter)}). Study it, then drill it.`, `<a class="btn ghost" href="#line=${esc(nl.id)}">${done ? "One more" : "Learn"}</a>`]);
  }
  return `<div class="two"><div class="op-card"><h2>Today</h2>${steps.map(([done, title, sub, btn], i) => `<div class="step${done ? " done" : ""}"><span class="num">${done ? "✓" : i + 1}</span>
      <div class="grow"><b>${title}</b><div class="muted small">${sub}</div></div>${btn}</div>`).join("")}
      <div class="btns"><button class="btn ghost" data-go="drill-all=1">Drill the whole course</button></div></div>
    <div class="op-card"><h2>So far</h2><div class="stats3"><div><b>${t.learned}</b><span>learned of ${drillable}</span></div><div><b>${t.due}</b><span>due now</span></div><div><b>${ov.drills_done}</b><span>drills done</span></div></div>
      <h3>Drills, last 30 days</h3>${histGrid(ov.history)}</div></div>`;
}

async function onLevel() {
  line = null; // its previous and next line depend on the level
  allLines = false;
  if (await loadOv()) renderHome();
}

$("#home").addEventListener("click", async (e) => {
  const mo = e.target.closest("[data-more]");
  if (mo) {
    more = mo.dataset.more;
    history.replaceState(null, "", `#plan=${plan}&more=${more}`);
  }
  else if (e.target.closest("#all-lines")) allLines = true;
  else {
    const b = e.target.closest("[data-order]");
    if (!b || b.dataset.order === S.order) return;
    S.order = b.dataset.order;
    localStorage.setItem("op-settings", JSON.stringify(S));
    line = null; // its previous and next line depend on the order
    if (!(await loadOv())) return;
  }
  document.querySelectorAll("[data-more]").forEach((x) => x.classList.toggle("on", x.dataset.more === more));
  $("#more-body").innerHTML = moreHtml();
  if (more === "traps") showTraps();
});

// The lines after one of the opponent's replies on the map
function renderReply(reply) {
  const m = ov.maps[plan];
  const b = branchOf(plan, reply);
  if (!b) return renderHome();
  view("home");
  const n = replyNo(m);
  const rows = inOrder(b.lines.map(ovRow));
  crumbs([[b.san ? `${n}${dots()}${b.san}` : "Other replies"]]);
  $("#title").textContent = b.title;
  $("#sub").textContent = `${ov.plans[plan].title}. ${pct(b.share)} of ${m.games.toLocaleString("en")} games${ov.freq ? ` (${ov.freq.source})` : ""}.`;
  const pic = b.san ? miniBoard(b.fen, { flip: black(), marks: [b.uci.slice(0, 2), b.uci.slice(2, 4)], size: "100%", coords: S.coords }) : miniBoard(m.fen, { flip: black(), size: "100%", coords: S.coords });
  const has = (r) => r.lines.some((x) => ovRow(x).on);
  const rest = b.san ? [] : b.replies.filter((r) => !has(r)).flatMap((r) => r.lines.map(ovRow));
  const list = b.san ? leveled(rows) : b.replies.filter(has).map((r) => `<h3 class="planh">${n}${dots()}${esc(r.san)} <span class="muted small">${m.games ? pct((100 * r.games) / m.games) : ""} of games</span></h3>${leveled(inOrder(r.lines.map(ovRow)))}`).join("") + (rest.length ? leveled(inOrder(rest)) : "");
  $("#home").innerHTML = `<section class="reply-page"><div class="from">${pic}<h2>${esc(m.text)}${b.san ? ` ${black() ? `${n}.` : ""}${esc(b.san)}` : ""}</h2>
      ${b.san && b.tip ? `<p class="muted">${esc(b.tip)}</p>` : ""}${b.counts.total ? `<div class="cnt">${countsBar(b.counts)}</div>
      <div class="btns">${learnBtn(rows.filter((l) => l.drill && l.on))}${drillBtn(rows.filter((l) => l.on), `drill-plan=${plan}&reply=${encodeURIComponent(reply)}`, "Drill these")}</div>` : ""}</div>
    <div class="op-card">${list}</div></section>`;
}

function renderChapter(id) {
  const ch = ov.chapters.find((c) => c.id === id);
  if (!ch) return renderHome();
  view("home");
  crumbs([[ch.title]], id);
  const due = ch.lines.filter((l) => l.on && (l.status === "due" || l.status === "new")).length;
  $("#title").textContent = ch.title;
  $("#sub").textContent = `${ch.moves}. ${ch.drillable ? `${ch.learned} of ${plural(ch.drillable, "line")} learned, ${due} to drill.` : ch.lines.some((l) => l.drill) ? "Left out at your level." : "Lessons only."}`;
  const basics = ch === ov.chapters[0];
  const rows = basics ? ch.lines : inOrder(ch.lines);
  $("#home").innerHTML = `
    <div class="op-card prose"><p>${esc(ch.intro)}</p><div class="btns">
      ${learnBtn(rows.filter((l) => l.on)) || (rows[0] ? `<a class="btn ghost" href="#line=${esc(rows[0].id)}">Study the first line</a>` : "")}
      ${ch.drillable ? `<button class="btn ghost" data-drill-chapter="${esc(ch.id)}">Drill chapter${due ? ` (${due})` : ""}</button>` : ""}</div></div>
    ${basics ? `<div class="basics">${ch.lines.map((l, i) => `<a class="op-card${l.on ? "" : " off"}" href="#line=${esc(l.id)}">${lineMini(l, "100%")}<h3>${i + 1}. ${esc(l.title)}</h3><p class="muted">${esc(l.text)}</p>${l.on ? pill(l.status) : `<span class="muted small">Left out at your level.${l.instead.times ? ` “${esc(l.instead.title)}” comes up more often.` : ""}</span>`}</a>`).join("")}</div>`
    : `<div class="op-card">${leveled(rows)}</div>`}`;
}

// ================================================================= routing and clicks

async function route() {
  const h = new URLSearchParams(location.hash.slice(1));
  if (PACK && !["line", "games", "explore", "drill", "drill-due", "drill-all"].some((k) => h.has(k))) { location.replace(`/traps#pack=${COURSE}`); return; }
  if (!ov && !(await loadOv())) return;
  if (h.has("line")) return openLine(h.get("line"), "study", Number(h.get("at") || 0));
  if (h.has("games")) return openLine(h.get("games"), "games", Number(h.get("at") || 0));
  if (h.has("explore")) return openExplore(h.get("explore"), Number(h.get("at") || 0), (h.get("moves") || "").split(",").filter(Boolean));
  if (h.has("drill")) return openLine(h.get("drill"), "drill", h.has("from") ? Number(h.get("from")) : null);
  if (h.has("drill-due")) {
    if (!session.due) newSession({ due: true });
    if (!session.limit) session.limit = Math.min(BATCH, ov.today.due);
    return nextDrill(null, true);
  }
  if (h.has("drill-plan")) {
    const id = ov.plans[h.get("drill-plan")] ? h.get("drill-plan") : "main";
    const b = h.has("reply") && branchOf(id, h.get("reply"));
    if (!session.pool) newSession({ plan: id, pool: b ? inOrder(b.lines.map(ovRow)).filter((l) => l.drill && l.on).map((l) => l.id) : planRows(id).map((l) => l.id) });
    return nextDrill(null, true);
  }
  if (h.has("drill-chapter") || h.has("drill-all")) return nextDrill(h.get("drill-chapter"), true);
  if (!(await loadOv())) return;
  mode = "study";
  drill = null;
  if (ov.maps[h.get("plan")]) plan = h.get("plan");
  if (h.has("reply")) return renderReply(h.get("reply"));
  if (h.has("ch")) return renderChapter(h.get("ch"));
  if (h.has("more")) more = h.get("more");
  await renderHome();
  if (h.has("more") && $("#more")) $("#more").scrollIntoView();
}
window.addEventListener("hashchange", route);

document.addEventListener("click", (e) => {
  const d = e.target.closest("[data-drill]");
  if (d) { newSession({ single: true }); go(`drill=${encodeURIComponent(d.dataset.drill)}${d.dataset.from ? `&from=${d.dataset.from}` : ""}`); return; }
  const dc = e.target.closest("[data-drill-chapter]");
  if (dc) { newSession({ chapter: dc.dataset.drillChapter }); go(`drill-chapter=${encodeURIComponent(dc.dataset.drillChapter)}`); return; }
  const g = e.target.closest("[data-go]");
  if (g) { newSession({ due: g.dataset.go === "drill-due=1" }); go(g.dataset.go); return; }
  const nl = e.target.closest("[data-next-drill]");
  if (nl) { session.single = false; nextDrill(session.chapter); }
});

const homeBtn = () => (PACK ? `<a class="btn ghost" href="${esc(trapHome())}">Back to the traps</a>` : `<a class="btn ghost" href="#plan=${plan}">Back to the opening</a>`);

async function nextDrill(chapter, fromRoute) {
  const q = new URLSearchParams({ chapter: chapter || "", exclude: session.seen.join(","), new: session.due ? "0" : "1" });
  let r = { line: null };
  if (session.pool) {
    const left = session.pool.map(ovRow).filter((l) => !session.seen.includes(l.id));
    r.line = (left.find((l) => l.status === "due") || left.find((l) => l.status === "new") || {}).id || null;
  } else if (!session.limit || session.seen.length < session.limit) {
    try { r = await api(`/api/course/${COURSE}/next?${q}&${learnQ()}`); } catch (e) { /* treated as nothing left */ }
  }
  if (!r.line) {
    if (!(await loadOv())) return;
    mode = "study";
    view("home");
    crumbs([["Drill"]], chapter);
    $("#title").textContent = "All caught up";
    $("#sub").textContent = session.ok + session.missed ? `This session: ${session.ok} right, ${session.missed} missed` : "";
    if (session.due) {
      const left = ov.today.due;
      $("#title").textContent = session.seen.length ? "Repetition done" : "All caught up";
      $("#home").innerHTML = `<div class="op-card prose"><p>${!session.seen.length ? "" : session.missed ? "Lines you missed come back in a few minutes." : "No mistakes. These lines come back in a few days."}
        ${left ? `${left} more ${left === 1 ? "line is" : "lines are"} due.` : session.seen.length ? "Nothing else is due." : "Nothing is due right now."}</p><div class="btns">
        ${left ? `<button class="btn" data-go="drill-due=1">Repeat ${Math.min(BATCH, left)} more</button>` : ""}<a class="btn ghost" href="/">Today's plan</a>${homeBtn()}</div></div>`;
      return;
    }
    $("#home").innerHTML = `<div class="op-card prose"><p>Every ${PACK ? "trap" : "line"}${chapter ? " in this chapter" : session.pool ? " here" : ""} is drilled for now. The ones you got right
      come back in a few days, missed ones in a few minutes.</p><div class="btns">${homeBtn()}</div></div>`;
    return;
  }
  if (fromRoute) history.replaceState(null, "", `#drill=${encodeURIComponent(r.line)}`);
  else history.pushState(null, "", `#drill=${encodeURIComponent(r.line)}`);
  return openLine(r.line, "drill", null);
}

// ================================================================= the line view

async function openLine(id, m, at = 0) {
  exp = null;
  board.onTap = null;
  if (!line || line.id !== id || m === "drill") {
    try {
      line = await api(`/api/course/${COURSE}/line/${encodeURIComponent(id)}?${learnQ()}`);
    } catch (e) {
      view("home");
      $("#title").textContent = "Line not found";
      $("#home").innerHTML = `<div class="op-card err">Couldn't load this line: ${esc(e.message)}</div>`;
      return;
    }
    for (const mv of line.moves) if (mv.san.endsWith("#")) mv.eval = { cp: null, mate: 0 }; // it is mate, not mate in 1
    board.clearDrawings();
  }
  mode = m;
  flash = "";
  view("line");
  if (m === "drill") window.scrollTo(0, 0);
  if (mode === "drill") {
    if (!session.seen.includes(id)) session.seen.push(id);
    // start at `at` if asked to, else where the line leaves the others
    let start = at === null || at === undefined ? (S.branch ? line.drill_start : 0) : at;
    if (!line.moves[start] || !line.moves[start].mine) start = 0;
    drill = { mistakes: 0, hinted: false, done: false, busy: false, missedHere: -1, note: "", showMove: false, start, wrong: null, bad: new Set() };
    idx = start;
    if (tab === "tree") tab = "moves";
    autoPlay();
  } else {
    drill = null;
    idx = Math.max(0, Math.min(at, line.moves.length));
    renderLine();
  }
}

const fenAt = (i) => (i === 0 ? line.moves[0].fen_before : line.moves[i - 1].fen);
const evalAt = (i) => (i === 0 ? line.moves[0].eval_before : line.moves[i - 1].eval);
const branchesAt = (i) => (i < line.moves.length ? line.moves[i].branches : line.end_branches) || [];
const isCheck = (i) => i > 0 && /[+#]$/.test(line.moves[i - 1].san);

function setUrl() {
  if (mode === "drill") return;
  history.replaceState(null, "", `#${mode === "games" ? "games" : "line"}=${encodeURIComponent(line.id)}${idx ? `&at=${idx}` : ""}`);
}

function renderLine() {
  if (mode === "explore") return renderExplore();
  const n = line.moves.length;
  const fen = fenAt(idx);
  board.marks = drill && drill.marks ? drill.marks : {};
  board.setFen(fen, idx ? line.moves[idx - 1].uci : null, isCheck(idx));

  // who can move
  const turn = fen.split(" ")[1];
  if (mode === "drill") {
    const m = line.moves[idx];
    const can = !drill.done && !drill.busy && m && m.mine;
    board.setMovable(can ? turn : null, can ? m.legal : []);
  } else {
    board.setMovable(turn, idx < n ? line.moves[idx].legal : branchesAt(idx).map((b) => b.uci));
  }

  // arrows
  const arrows = [];
  const next = line.moves[idx];
  const accent = getComputedStyle(document.body).getPropertyValue("--accent").trim() || "#6a55f0";
  if (mode === "study" && S.arrow && next) arrows.push({ uci: next.uci, color: next.mine ? hexA(accent, 0.8) : "rgba(230,140,40,.8)" });
  if (mode === "games" && next) {
    arrows.push({ uci: next.uci, color: hexA(accent, 0.8) });
    const yg = next.your_games;
    const top = yg && yg.played && yg.played[0];
    const b = top && top.san !== next.san && (next.branches || []).find((x) => x.san === top.san);
    if (top && top.san !== next.san && top.uci) arrows.push({ uci: top.uci, color: RED });
    else if (b) arrows.push({ uci: b.uci, color: RED });
  }
  if (mode === "drill" && drill.showMove && next) arrows.push({ uci: next.uci, color: hexA(accent, 0.85) });
  board.setArrows(arrows);

  renderEval(evalAt(idx), fen);
  renderHead();
  renderControls();
  renderTabs();
  renderNote();
  renderTrap();
  renderStats();
}

// What the trap is worth: hidden while you drill it
function renderTrap() {
  const t = line.trap;
  $("#trap").hidden = !t || (mode === "drill" && !drill.done) || mode === "explore";
  if (!t) return;
  const slip = line.moves[t.slip], num = (m, san) => `${m.number}${m.color === "white" ? "." : "..."}${san}`;
  const out = t.escape && t.escape.san && t.escape.ply !== t.slip ? `, after ${num(line.moves[t.escape.ply], t.escape.san)}` : "";
  const risk = ov.risks.find((r) => r.id === t.risk);
  $("#trap").innerHTML = `<div class="row between wrap"><h2>This trap</h2>${riskTag(t.risk)}</div><p class="muted small">${esc(risk.text)}</p>
    <dl><dt>The mistake</dt><dd><a class="linkbtn" href="#line=${esc(line.id)}&at=${t.slip + 1}">${esc(num(slip, slip.san))}</a>, <span title="${esc(fallsTitle(t))}">${t.falls === null ? (t.games < 20 ? "too rare to count who plays it" : "not counted") : `${fallsText(t)} (of ${t.games.toLocaleString("en")} games)`}</span></dd>
      <dt>You get</dt><dd><b class="good-text">${ownScore(t.win)}</b>, and the line shows how: <b>${esc(t.gain)}</b></dd>
      ${t.best ? `<dt>Best instead</dt><dd><b>${esc(num(slip, t.best))}</b>, and it is <b class="${ownClass(t.best_score)}">${ownScore(t.best_score)}</b> for you</dd>` : ""}
      <dt>If they never slip</dt><dd><b class="${ownClass(t.worst)}">${ownScore(t.worst)}</b>${esc(out)}: ${ownWords(t.worst)}</dd></dl>
    <p class="note-sub">Scores in pawns, from your side: plus is good for you.</p>`;
}

function renderEval(ev, fen) {
  const bar = $("#evalbar");
  const e = evalInfo(ev, fen);
  bar.classList.toggle("flip", board.flipped);
  bar.classList.toggle("none", !e);
  $("#evalfill").style.setProperty("--pct", `${e ? e.pct : 50}%`);
  const num = $("#evalnum");
  num.textContent = e ? e.num : "–";
  num.className = `op-evalnum ${!e || e.white ? "w" : "b"}`;
  bar.title = e ? `Stockfish: ${e.full} (from White's side)` : "No evaluation for this position";
}

function renderHead() {
  const secret = mode === "drill" && !drill.done; // the line's name often says what to play
  $("#title").textContent = secret ? `What does ${US()} play?` : line.title;
  if (mode === "drill") {
    crumbs(null);
    const mine = line.moves.map((m, i) => [m, i]).slice(drill.start).filter(([m]) => m.mine);
    const done = mine.filter(([, i]) => i < idx).length;
    $("#segs").innerHTML = mine.map(([, i]) => `<i class="${drill.bad.has(i) ? "bad" : i < idx ? "ok" : i === idx ? "cur" : ""}"></i>`).join("");
    $("#segs-text").textContent = `${Math.min(done + (drill.done ? 0 : 1), mine.length)} of ${mine.length}`;
    const bits = [PACK ? `Trap in the opening: ${PACK}` : line.chapter.title, line.plan.id !== "main" ? `${line.plan.title} (${line.plan.move})` : "", secret ? "" : line.text,
      session.limit ? `line ${session.seen.length} of ${session.limit}` : "", session.ok + session.missed ? `${session.ok} right, ${session.missed} missed so far` : ""];
    $("#sub").textContent = bits.filter(Boolean).join(" · ");
    return;
  }
  crumbs(PACK ? [[line.title]] : [[line.chapter.title, `ch=${line.chapter.id}`], [line.title]], line.chapter.id);
  $("#sub").textContent = `${line.text} · ${line.drill ? dueText(line.progress) : "lesson only"}`;
  renderSeg();
}

function renderSeg() {
  document.querySelectorAll("#seg [data-mode]").forEach((b) => {
    b.classList.toggle("on", b.dataset.mode === mode);
    b.disabled = b.dataset.mode === "drill" && !line.drill;
    b.title = b.disabled ? "This line is a lesson only" : "";
  });
}

function renderControls() {
  const n = line.moves.length;
  const lock = mode === "drill";
  document.querySelectorAll("#controls [data-step]").forEach((b) => {
    const s = b.dataset.step;
    b.disabled = lock || ((s === "first" || s === "prev") && idx === 0) || ((s === "next" || s === "last") && idx >= n);
  });
}

function renderTabs() {
  document.querySelectorAll("#tabs [data-tab]").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
  const body = $("#tab-body");
  if (mode === "explore" && tab === "engine") body.innerHTML = exploreEngineHtml();
  else if (tab === "moves") body.innerHTML = movesHtml();
  else if (tab === "tree") body.innerHTML = treeHtml();
  else body.innerHTML = engineHtml();
  const cur = body.querySelector(".cur");
  // keep the current move in view without scrolling the page itself
  if (cur && (cur.offsetTop < body.scrollTop || cur.offsetTop + cur.offsetHeight > body.scrollTop + body.clientHeight)) {
    body.scrollTop = cur.offsetTop - body.clientHeight / 2;
  }
}

function movesHtml() {
  const upto = mode === "drill" ? idx : mode === "explore" ? exp.at : line.moves.length;
  const rows = [];
  line.moves.slice(0, upto).forEach((m, i) => {
    const cls = ["m", i + 1 === idx && (mode !== "explore" || exp.i === 0) ? "cur" : "", i === line.branch ? "br" : "", !m.mine && /^\?/.test(m.nags || "") ? "err" : ""].join(" ");
    const cell = `<span class="${cls}" data-i="${i + 1}" title="${i === line.branch ? "Where this line leaves the others" : ""}">${esc(m.san)}${esc(m.nags || "")}</span>`;
    if (m.color === "white") rows.push([m.number, cell, ""]);
    else if (!rows.length || rows[rows.length - 1][2]) rows.push([m.number, '<span class="m empty">…</span>', cell]);
    else rows[rows.length - 1][2] = cell;
  });
  if (mode === "explore") {
    exp.nodes.slice(1).forEach((n, i) => {
      const cell = `<span class="m off${i + 1 === exp.i ? " cur" : ""}" data-x="${i + 1}">${esc(n.san)}</span>`;
      if (n.color === "white") rows.push([n.number, cell, ""]);
      else if (!rows.length || rows[rows.length - 1][2]) rows.push([n.number, '<span class="m empty">…</span>', cell]);
      else rows[rows.length - 1][2] = cell;
    });
  }
  if (mode === "drill" && !drill.done) {
    const pend = '<span class="m pend">?</span>';
    if (rows.length && !rows[rows.length - 1][2] && line.moves[idx] && line.moves[idx].color === "black") rows[rows.length - 1][2] = pend;
    else if (line.moves[idx]) rows.push([line.moves[idx].number, pend, ""]);
  }
  if (!rows.length) return '<span class="muted small">Start position. Play a move on the board or press →.</span>';
  return `<div class="mv-list">${rows.map((r) => `<span class="n">${r[0]}.</span>${r[1]}${r[2] || "<span></span>"}`).join("")}</div>`;
}

function treeHtml() {
  if (mode === "drill" && !drill.done) return '<p class="muted small">The tree is hidden during a drill.</p>';
  if (mode === "explore" && exp.i) return '<p class="muted small">You are no longer in the line here.</p>';
  const bs = branchesAt(idx);
  const fen = fenAt(idx);
  const num = Number(fen.split(" ")[5]);
  const dots = fen.split(" ")[1] === "w" ? "." : "...";
  if (!bs.length) return `<p class="muted small">The ${WHAT} goes no further from this position.</p>`;
  return `<h3 class="sm">${PACK ? "The traps go on with" : "Course moves from here"}</h3>${bs.map((b) => `<div class="tree-row${b.current ? " cur" : ""}" data-branch="${esc(b.line)}" data-uci="${esc(b.uci)}">
      <span><b>${num}${dots}${esc(b.san)}</b> <span class="tt">${esc(b.title)}</span></span>
      <span class="muted small">${b.lines} line${b.lines === 1 ? "" : "s"}</span></div>`).join("")}`;
}

function engineHtml() {
  const fen = fenAt(idx);
  const e = evalInfo(evalAt(idx), fen);
  const next = line.moves[idx];
  const hide = mode === "drill" && !drill.done;
  const rows = [`<div class="eng-row"><span>Evaluation</span><b>${e ? esc(e.full) : "–"}</b></div>`];
  if (next && next.best_before && !hide) rows.push(`<div class="eng-row"><span>Stockfish's move</span><b>${esc(next.best_before)}</b></div>`);
  if (next && !hide) {
    rows.push(`<div class="eng-row"><span>${PACK ? "The trap's move" : "Course move"}</span><b>${esc(next.san)}${esc(next.nags || "")}</b></div>`);
    if (next.loss != null) rows.push(`<div class="eng-row"><span>Cost against the best move</span><b>${next.loss < 0.05 ? "none" : next.loss >= 20 ? "decisive" : `${next.loss.toFixed(2)} pawns`}</b></div>`);
  }
  if (idx > 0) {
    const pe = evalInfo(evalAt(idx - 1), fenAt(idx - 1));
    if (pe && e) rows.push(`<div class="eng-row"><span>Before ${esc(line.moves[idx - 1].san)}</span><b>${esc(pe.full)}</b></div>`);
  }
  return `${rows.join("")}<p class="muted small" style="margin:8px 0 0">Counted in pawns: plus is good for White, minus for Black. By Stockfish 16, a chess engine.</p>`;
}

// In a drill, leave out the sentences that name the move you have to find next.
function withoutAnswer(text, i) {
  const next = line.moves[i];
  if (!next || !next.mine) return text;
  const san = next.san.replace(/[+#]$/, "");
  return text.split(/(?<=[.!?:;])\s+/).filter((t) => !t.includes(san)).join(" ");
}

function moveNote(m, prefix = "", text = null) {
  let html = `<div class="note-head">${prefix}<span class="mv">${esc(moveLabel(m))}</span>${evalTag(m.eval, m.fen)}
    ${m.mine ? '<span class="mark">your move</span>' : ""}</div><p class="note-text">${esc(text ?? (m.comment || m.auto || ""))}</p>`;
  if (!m.mine && m.best && m.best !== m.san && m.loss != null && m.loss >= 1) {
    html += `<p class="note-sub">Stockfish: ${esc(m.best)} was better for ${THEM()} (this move loses ${m.loss >= 20 ? "everything" : `about ${m.loss.toFixed(1)} pawns`}).</p>`;
  } else if (m.mine && m.best && m.best !== m.san && m.loss != null && m.loss >= 0.3) {
    html += `<p class="note-sub">Stockfish's first choice is ${esc(m.best)} (${m.loss.toFixed(1)} pawns better by its count).</p>`;
  }
  return html;
}

function renderNote() {
  const n = line.moves.length;
  let html = flash;
  if (mode === "study") {
    if (idx === 0) {
      html += `<p class="note-text">${esc(line.summary || "")}</p>
        <p class="note-sub">Play the moves on the board (drag or click), or step with → and ←. The arrow shows the next move.</p>`;
    } else html += moveNote(line.moves[idx - 1]);
    if (idx === n && line.summary) html += `<div class="line-end"><b>Where this leaves you:</b> ${esc(line.summary)}</div>`;
    html += `<div class="btns">${idx === n ? '<button class="btn ghost" data-play-on>Play on from here</button>' : ""}${line.drill ? `<button class="btn" data-drill="${esc(line.id)}">Drill this ${PACK ? "trap" : "line"}</button>` : '<span class="muted small">Lesson only: not drilled.</span>'}
      ${line.prev ? `<a class="btn ghost" href="#line=${esc(line.prev)}">← Previous</a>` : ""}
      ${line.next ? `<a class="btn ghost" href="#line=${esc(line.next)}">Next ${PACK ? "trap" : "line"} →</a>` : ""}</div>`;
  } else if (mode === "games") {
    html += gamesNote();
  } else {
    html += drill.note || `<div class="prompt-title">Your move</div><p class="note-text">Play ${US()}'s moves from memory.${drill.start ? " The drill starts where this line begins." : ""}${line.plan.id !== "main" ? ` You are playing <b>${esc(line.plan.title)}</b> (${esc(line.plan.move)}).` : ""}
      ${PACK ? "The trap's" : "The line's"} name shows when you finish.</p>`;
    if (drill.done) {
      if (line.summary) html += `<div class="line-end"><b>Where this leaves you:</b> ${esc(line.summary)}</div>`;
      html += `<div class="btns">${PACK || session.single ? `<button class="btn${PACK ? " ghost" : ""}" data-drill="${esc(line.id)}">Drill again</button>` : ""}${PACK || !session.single ? `<button class="btn" data-next-drill>Next ${PACK ? "trap" : "line"} →</button>` : ""}
        <a class="btn ghost" href="#line=${esc(line.id)}">Study this ${PACK ? "trap" : "line"}</a>${PACK ? homeBtn() : `<a class="btn ghost" href="#ch=${esc(line.chapter.id)}">Chapter</a>`}
        <button class="btn ghost" data-play-on>Play on from here</button></div>`;
    } else if (drill.wrong) {
      html += '<div class="btns"><button class="btn" id="retry-btn">Try again</button></div>';
    } else {
      html += `<div class="btns"><button class="btn ghost" id="hint-btn">Hint</button><button class="btn ghost" id="show-btn">Show move</button></div>`;
    }
  }
  $("#note").innerHTML = html;
  const hb = $("#hint-btn");
  if (hb) hb.onclick = hint;
  const rb = $("#retry-btn");
  if (rb) rb.onclick = retry;
  const sb = $("#show-btn");
  if (sb) sb.onclick = showMove;
}

function gamesNote() {
  const m = line.moves[idx];
  if (!m) return `<p class="note-text">End of the line.</p>${line.summary ? `<div class="line-end">${esc(line.summary)}</div>` : ""}`;
  const yg = m.your_games;
  const who = m.mine ? "you" : THEM();
  let html = `<div class="note-head"><span class="mv">${esc(moveLabel(m))}</span><span class="mark">${WHAT}</span></div>`;
  if (!yg || !yg.games) {
    return `${html}<p class="note-text">None of your games reached this position.</p><p class="note-sub">The arrow shows the ${WHAT}'s move; red would show yours where it differs.</p>`;
  }
  html += `<p class="note-text">${yg.games} of your games reached this position (${yg.score}% score).</p>`;
  if (yg.played && yg.played.length) {
    html += `<table class="yg-table"><tbody>${yg.played.map((p) => `<tr class="${p.san === m.san ? "is-course" : ""}">
      <td><b >${esc(p.san)}</b>${p.san === m.san ? ` <span class="mark">${WHAT}</span>` : ""}</td><td>${p.games}×</td><td class="muted">${p.score}%</td></tr>`).join("")}</tbody></table>`;
    if (!yg.played.some((p) => p.san === m.san)) html += `<p class="note-sub">You never played ${ITS_MOVE} ${esc(m.san)} here.</p>`;
  } else if (!m.mine) {
    html += `<p class="note-sub">Here ${who} is to move.</p>`;
  }
  return html;
}

function renderStats() {
  $("#stats").hidden = mode === "drill" && !drill.done;
  const row = ovRow(line.id);
  const p = line.progress;
  $("#stats").innerHTML = `<div class="stats3">
      <div><b>${row && row.met ? row.met : 0}</b><span>of your games reached it</span></div>
      <div><b>${row && row.met_score != null ? `${row.met_score}%` : "–"}</b><span>your score there</span></div>
      <div><b>${p ? p.seen : 0}</b><span>drills done${p ? `, ${p.correct} right` : ""}</span></div></div>
    <div class="note-head">${pill(line.status)}<span class="muted small">${line.drill ? esc(dueText(p)) : "not drilled"}</span></div>
    <h3>This line, last 30 days</h3>${histGrid(line.history)}`;
}

// ---------------------------------------------------------------- moves on the board

function onBoardMove(uci) {
  if (mode === "drill") return drillMove(uci);
  if (mode === "explore") return exploreMove(uci);
  const next = line.moves[idx];
  if (next && uci === next.uci) {
    idx += 1;
    flash = "";
    setUrl();
    return renderLine();
  }
  const b = branchesAt(idx).find((x) => x.uci === uci);
  if (b) {
    const at = idx + 1;
    openLine(b.line, mode, at).then(() => {
      flash = `<div class="msg info">Switched to <b>${esc(b.title)}</b>.</div>`;
      setUrl();
      renderNote();
    });
    return;
  }
  // not in the course: keep the move on the board and look at it in Explore
  openExplore(line.id, idx, [uci], true);
}

function drillMove(uci) {
  const counted = drill.missedHere !== idx;
  const m = line.moves[idx];
  if (!m || drill.done) return;
  const ok = uci === m.uci;
  if (ok) {
    idx += 1;
    drill.showMove = false;
    board.onTap = null;
    drill.marks = {};
    drill.note = `<div class="msg good">✓ ${esc(moveLabel(m))} is right</div><p class="note-text">${esc(withoutAnswer(m.comment || m.auto || "", idx + 1))}</p>`;
    return autoPlay();
  }
  if (drill.missedHere !== idx) { drill.mistakes += 1; drill.missedHere = idx; drill.bad.add(idx); }
  // leave the move on the board while Stockfish says what is wrong with it; any click puts it back
  const w = { idx, counted, uci };
  drill.busy = true;
  drill.wrong = w;
  drill.last = w;
  drill.showMove = false;
  board.marks = { [uci.slice(2, 4)]: "wrong" };
  board.setMovable(null, []);
  board.setArrows([]);
  board.onTap = retry;
  drill.note = `<div class="msg bad">✗ Not ${ITS_MOVE}</div><p class="note-sub">Checking why…</p>`;
  renderNote();
  w.ready = explainWrong(drill, w);
}

async function explainWrong(d, w) {
  let r = null;
  try { r = await api(`/api/course/${COURSE}/why`, { line: line.id, index: w.idx, uci: w.uci }); } catch (e) { /* no Stockfish */ }
  if (r && r.fine && w.counted) { d.mistakes -= 1; d.bad.delete(w.idx); if (d.missedHere === w.idx) d.missedHere = -1; }
  if (drill !== d || d.last !== w || idx !== w.idx) return; // you have moved on
  d.note = r ? wrongNote(r, w.idx) : `<div class="msg bad">✗ Not ${ITS_MOVE}. Try again, or use Hint or Show move.</div>`;
  if (d.wrong === w && r) {
    if (r.reply) board.setArrows([{ uci: r.reply.uci, color: RED }]);
    renderEval(r.eval);
  }
  renderNote();
}

function wrongNote(r, i) {
  const m = line.moves[i];
  const label = `${m.number}${m.color === "white" ? "." : "..."}${esc(r.san)}`;
  if (r.other) {
    return `<div class="msg info"><b>${label}</b> sets another trap: ${esc(r.other)}. It doesn't count as a mistake.</div>
      <p class="note-text">This trap needs a different move here. Which one?</p>`;
  }
  if (r.fine) {
    return `<div class="msg info"><b>${label}</b> is fine too${PACK ? ", but it doesn't set this trap" : ": Stockfish rates it about the same as the course move"}. It doesn't count as a mistake.</div>
      <p class="note-text">${PACK ? "The trap needs another move here." : "The course plays something else here, so that you only have one move to remember."} Which one?</p>`;
  }
  const cost = r.loss >= 20 ? "It throws the game away." : `It is about ${r.loss.toFixed(1)} pawns worse than ${ITS_MOVE}.`;
  let html = `<div class="msg bad">✗ ${label} is not ${ITS_MOVE}</div><p class="note-text">${cost}</p>`;
  if (r.reply) {
    html += `<div class="note-head"><span class="muted small">${THEM()}'s best answer</span><span class="mv">${r.reply.number}${dots()}${esc(r.reply.san)}</span>${evalTag(r.eval)}</div>
      <p class="note-text">${esc(r.reply.text)}</p><p class="note-sub">${esc(r.reply.line)}</p>`;
  }
  if (r.your_games) {
    html += `<div class="line-end"><b>From your games:</b> you played ${label} in ${r.your_games.times} of ${r.your_games.of} games here and scored ${r.your_games.score}%.</div>`;
  }
  return html;
}

function retry() {
  if (!drill || !drill.wrong) return;
  drill.wrong = null;
  drill.busy = false;
  board.onTap = null;
  renderLine();
}

function autoPlay() {
  if (idx >= line.moves.length) return finishDrill();
  const m = line.moves[idx];
  if (m.mine) { drill.busy = false; return renderLine(); }
  drill.busy = true;
  renderLine();
  setTimeout(() => {
    if (!drill || line.moves[idx] !== m) return;
    idx += 1;
    drill.note += `<div class="reply">${moveNote(m, `<span class="muted small">${THEM()} replies</span>`, withoutAnswer(m.comment || m.auto || "", idx))}</div>`;
    autoPlay();
  }, idx === drill.start ? 300 : 550);
}

function hint() {
  const m = line.moves[idx];
  drill.hinted = true;
  drill.marks = { [m.uci.slice(0, 2)]: "hint" };
  drill.note = `<div class="msg info">Move the highlighted piece.</div>`;
  renderLine();
}

function showMove() {
  const m = line.moves[idx];
  if (drill.missedHere !== idx) { drill.mistakes += 1; drill.missedHere = idx; drill.bad.add(idx); }
  drill.showMove = true;
  drill.note = `<div class="msg bad">The ${WHAT} plays <b>${esc(moveLabel(m))}</b>. Play it on the board to go on.</div>`;
  renderLine();
}

async function finishDrill() {
  if (drill.done) return;
  const d = drill;
  drill.done = true;
  drill.busy = false;
  if (drill.last) await drill.last.ready; // it may turn out not to be a mistake
  const ok = d.mistakes === 0 && !d.hinted;
  if (ok) session.ok += 1; else session.missed += 1;
  const l = line;
  let res = null;
  try { res = await api(`/api/course/${COURSE}/result`, { line: l.id, ok }); } catch (e) { /* shown below */ }
  if (drill !== d || line !== l) return; // left the drill meanwhile; the result is saved
  if (res) {
    line.progress = { ...(line.progress || {}), ...res };
    line.status = res.box >= 3 ? "learned" : "learning";
    if (!ok) line.status = "learning";
    const today = line.history[line.history.length - 1];
    if (today) { today.n += 1; today.ok += ok ? 1 : 0; }
  }
  const when = !res ? "(Couldn't save the result.)" : ok ? `It comes back ${dueText(res).replace("due again ", "")}.` : "It comes back in a few minutes.";
  drill.note = (ok ? `<div class="msg good">✓ ${PACK ? "Trap" : "Line"} complete, no mistakes. ${when}</div>`
    : `<div class="msg bad">${PACK ? "Trap" : "Line"} complete with ${drill.mistakes} mistake${drill.mistakes === 1 ? "" : "s"}${drill.hinted ? " (hints used)" : ""}. ${when}</div>`) + drill.note;
  renderLine();
  await loadOv();
  if (drill !== d) return;
  renderStats();
  const nb = document.querySelector("[data-next-drill]");
  if (nb) nb.focus();
}

// ================================================================= explore: off the course

const MOVE_ERR = '<div class="msg bad">That didn\'t work. Is the app still running?</div>';

async function openExplore(id, at, moves, fromBoard = false) {
  if (!line || line.id !== id || mode === "drill") {
    await openLine(id, "study", at);
    if (!line || line.id !== id) return;
  }
  const l = line;
  at = Math.max(0, Math.min(at, l.moves.length));
  let nodes;
  try {
    nodes = (await api("/api/explore/moves", { fen: fenAt(at), moves, course: COURSE })).nodes;
  } catch (e) {
    flash = MOVE_ERR;
    mode = "study";
    return renderLine();
  }
  if (line !== l) return;
  idx = at;
  nodes[0].uci = at ? line.moves[at - 1].uci : null;
  mode = "explore";
  drill = null;
  flash = "";
  tab = "engine";
  $("#stats").hidden = false;
  exp = { at, nodes, i: nodes.length - 1, play: false, busy: false, err: "" };
  view("line");
  if (fromBoard) history.pushState(null, "", expUrl());
  renderExplore();
}

const expUrl = () => {
  const m = exp.nodes.slice(1).map((n) => n.uci).join(",");
  return `#explore=${encodeURIComponent(line.id)}&at=${exp.at}${m ? `&moves=${m}` : ""}`;
};

// Stockfish's view of node i: live if it has been searched, else what the course has stored for the first one
function expEval(i) {
  const n = exp.nodes[i];
  const a = evals.get(n.fen);
  if (a && a.lines.length) return a.lines[0].eval;
  if (n.over) return n.over.result === "1/2-1/2" ? { cp: 0, mate: null } : { cp: null, mate: 0 };
  return i === 0 ? evalAt(exp.at) : null;
}

const expLabel = (n) => `${n.number}${n.color === "white" ? "." : "..."}${n.san}`;

// three times the same position (or a finished game) ends it
function expOver() {
  const n = exp.nodes[exp.i];
  if (n.over) return n.over;
  const k = (f) => f.split(" ").slice(0, 4).join(" ");
  const same = exp.nodes.slice(0, exp.i + 1).filter((x) => k(x.fen) === k(n.fen)).length;
  return same >= 3 ? { result: "1/2-1/2", why: "threefold repetition" } : null;
}

function renderExplore() {
  const n = exp.nodes[exp.i];
  const over = expOver();
  const turn = n.fen.split(" ")[1];
  board.marks = {};
  board.setFen(n.fen, n.uci, n.check);
  const can = !over && !exp.busy && (!exp.play || turn === US()[0].toLowerCase());
  board.setMovable(can ? turn : null, n.legal);
  const accent = getComputedStyle(document.body).getPropertyValue("--accent").trim() || "#6a55f0";
  const a = evals.get(n.fen);
  board.setArrows(!exp.play && S.arrow && a ? a.lines.slice(0, 2).map((l, i) => ({ uci: l.uci, color: hexA(accent, i ? 0.35 : 0.8) })) : []);
  renderEval(expEval(exp.i), n.fen);
  $("#title").textContent = exp.play ? "Playing on against Stockfish" : exp.nodes.length > 1 ? `What if ${expLabel(exp.nodes[1])}?` : "Explore";
  if (line.trap) $("#trap").hidden = true;
  crumbs([...(PACK ? [] : [[line.chapter.title, `ch=${line.chapter.id}`]]), [line.title, `line=${line.id}&at=${exp.at}`], ["Explore"]], line.chapter.id);
  $("#sub").textContent = exp.at ? `From ${moveLabel(line.moves[exp.at - 1])}` : "From the start";
  renderSeg();
  document.querySelectorAll("#controls [data-step]").forEach((b) => {
    const back = b.dataset.step === "first" || b.dataset.step === "prev";
    b.disabled = exp.busy || (back ? exp.i === 0 : exp.i >= exp.nodes.length - 1);
  });
  renderTabs();
  exploreNote(n, over);
  $("#stats").innerHTML = `<h3>${exp.play ? "Opponent strength" : "Play on against Stockfish"}</h3>
    <div class="op-levels">${LEVELS.map(([v, t]) => `<button data-elo="${v}" class="${v === S.elo ? "on" : ""}">${t}</button>`).join("")}</div>
    <p class="note-sub">Ratings are Stockfish's own scale, so a level may feel different from the same number on Chess.com. You play ${US()}.</p>
    <div class="btns">${exp.play ? '<button class="btn ghost" data-play-stop>Stop playing</button>' : '<button class="btn" data-play-start>Play from here</button>'}</div>`;
  if (!evals.has(n.fen) && !over) analyseSoon(n.fen);
  if (exp.play && !exp.busy && !over && turn === THEM()[0].toLowerCase() && exp.i === exp.nodes.length - 1) engineMove();
}

function exploreNote(n, over) {
  let html = exp.err;
  const before = exp.i ? evals.get(exp.nodes[exp.i - 1].fen) : null;
  if (over) {
    const you = over.result === "1-0" ? "White wins" : over.result === "0-1" ? "Black wins" : "Draw";
    html += `<div class="msg ${over.result === "1/2-1/2" ? "info" : (over.result === "0-1") === black() ? "good" : "bad"}">${you}: ${esc(over.why)}.</div>`;
  }
  if (exp.i === 0) {
    html += '<p class="note-text">Try any move for either side, on the board or by clicking one of Stockfish\'s lines. The line stays as it is.</p>';
  } else {
    html += `<div class="note-head"><span class="mv">${esc(expLabel(n))}</span>${exp.play ? "" : evalTag(expEval(exp.i), n.fen)}</div><p class="note-text">${esc(n.auto)}</p>`;
    const now = evalInfo(expEval(exp.i), n.fen);
    if (!exp.play && before && before.lines.length && now && before.lines[0].uci !== n.uci) {
      const was = evalInfo(before.lines[0].eval, null);
      const loss = (n.color === "white" ? 1 : -1) * (was.v - now.v);
      if (loss >= 0.5) html += `<p class="note-sub">Better was ${esc(before.lines[0].san)} (${loss >= 20 ? "this decides the game" : `${loss.toFixed(1)} pawns`}).</p>`;
    }
    const c = line.moves[exp.at];
    if (exp.i === 1 && c && c.uci !== n.uci) html += `<p class="note-sub">The ${WHAT} plays ${esc(moveLabel(c))} here.</p>`;
    if (!exp.play && n.course) html += `<div class="line-end">${PACK ? "This position is in the trap" : "The course knows this position:"} <a href="#line=${esc(n.course.line)}&at=${n.course.at}">${esc(n.course.title)}</a></div>`;
  }
  if (exp.busy) html += '<p class="note-sub">Stockfish is thinking…</p>';
  html += `<div class="btns">${exp.play && exp.nodes.length > 2 ? `<button class="btn ghost" data-takeback${exp.busy ? " disabled" : ""}>Take back</button>` : ""}
    <a class="btn ghost" href="#line=${esc(line.id)}&at=${exp.at}">← Back to the ${WHAT}</a></div>`;
  $("#note").innerHTML = html;
}

function exploreEngineHtml() {
  if (exp.play) return '<p class="muted small">Stockfish\'s lines are hidden while you play against it.</p>';
  if (expOver()) return '<p class="muted small">The game is over here.</p>';
  const a = evals.get(exp.nodes[exp.i].fen);
  if (!a) return `<p class="muted small">${exp.noEngine ? 'Stockfish, the free chess engine, isn\'t running, so nobody judges your moves. <a class="act-text" href="/games">See why on the Games page</a>. You can still move the pieces.' : "Stockfish is looking…"}</p>`;
  return `<h3>Stockfish · depth ${a.depth ?? "?"}</h3>${a.lines.map((l) => {
    const e = evalInfo(l.eval, null);
    return `<button class="eng-line" data-engine="${esc(l.uci)}" title="Play ${esc(l.san)}"><b class="${forUs(e.v) >= 1 ? "good-text" : forUs(e.v) <= -1 ? "bad-text" : ""}">${esc(l.eval.mate != null ? `${e.white ? "" : "−"}${e.num}` : e.full)}</b><span>${esc(l.text)}</span></button>`;
  }).join("")}`;
}

let analyseTimer = null;
function analyseSoon(fen) {
  clearTimeout(analyseTimer);
  analyseTimer = setTimeout(async () => {
    if (!exp || exp.noEngine || exp.nodes[exp.i].fen !== fen) return; // stepped past it
    const x = exp;
    try { evals.set(fen, await api("/api/explore/analyse", { fen })); } catch (e) { x.noEngine = true; }
    if (exp === x && !board.drag && !x.busy) renderExplore();
  }, 120);
}

async function exploreMove(uci) {
  const x = exp;
  if (x.busy) return;
  const nxt = x.nodes[x.i + 1];
  if (nxt && nxt.uci === uci && !x.play) { x.i += 1; return renderExplore(); }
  await exploreAdd(x, uci);
}

// Put a move after the current position; what came after it before is dropped.
async function exploreAdd(x, uci) {
  x.busy = true;
  x.err = "";
  board.setMovable(null, []);
  let nodes = null;
  try { nodes = (await api("/api/explore/moves", { fen: x.nodes[x.i].fen, moves: [uci], course: COURSE })).nodes; } catch (e) { x.err = MOVE_ERR; }
  x.busy = false;
  if (exp !== x) return;
  if (nodes) {
    x.nodes = [...x.nodes.slice(0, x.i + 1), nodes[1]];
    x.i += 1;
    history.replaceState(null, "", expUrl());
  }
  renderExplore();
}

async function engineMove() {
  const x = exp;
  const n = x.nodes[x.i];
  x.busy = true;
  exploreNote(n, null);
  let r = null;
  try { r = await api("/api/explore/reply", { fen: n.fen, elo: S.elo || null }); } catch (e) { /* below */ }
  x.busy = false;
  if (exp !== x) return;
  if (!x.play) return renderExplore();
  if (!r) {
    x.play = false;
    x.err = '<div class="msg bad">Stockfish isn\'t running, so it can\'t play. <a class="act-text" href="/games">See why on the Games page</a>.</div>';
    return renderExplore();
  }
  await exploreAdd(x, r.uci);
}

function exploreStep(where) {
  if (exp.busy) return;
  const n = exp.nodes.length - 1;
  exp.err = "";
  if (where === "prev" && exp.i === 0 && exp.at) { go(`line=${encodeURIComponent(line.id)}&at=${exp.at - 1}`); return; }
  exp.i = where === "first" ? 0 : where === "last" ? n : where === "prev" ? Math.max(0, exp.i - 1) : Math.min(n, exp.i + 1);
  renderExplore();
}

function startPlay() {
  exp.play = true;
  exp.nodes = exp.nodes.slice(0, exp.i + 1);
  renderExplore();
}

$("#study").addEventListener("click", async (e) => {
  if (e.target.closest("[data-play-on]")) {
    await openExplore(line.id, idx, [], true);
    if (exp) startPlay();
  } else if (!exp) {
    return;
  } else if (e.target.closest("[data-elo]")) {
    S.elo = Number(e.target.closest("[data-elo]").dataset.elo);
    saveSettings();
  } else if (e.target.closest("[data-play-start]")) startPlay();
  else if (e.target.closest("[data-play-stop]")) { exp.play = false; renderExplore(); } else if (e.target.closest("[data-takeback]")) {
    // back to your previous turn
    let i = exp.i - 1;
    while (i > 0 && exp.nodes[i].fen.split(" ")[1] !== US()[0].toLowerCase()) i -= 1;
    exp.i = Math.max(0, i);
    exp.nodes = exp.nodes.slice(0, exp.i + 1);
    history.replaceState(null, "", expUrl());
    renderExplore();
  }
});

// ---------------------------------------------------------------- controls

function step(where) {
  if (!line || mode === "drill") return;
  if (mode === "explore") return exploreStep(where);
  const n = line.moves.length;
  idx = where === "first" ? 0 : where === "last" ? n : where === "prev" ? Math.max(0, idx - 1) : Math.min(n, idx + 1);
  flash = "";
  setUrl();
  renderLine();
}

function flip() {
  board.setFlip(!board.flipped);
  if (line) renderEval(mode === "explore" ? expEval(exp.i) : evalAt(idx), board.fen);
}

$("#controls").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.step) step(b.dataset.step);
  if (b.dataset.act === "flip") flip();
});

$("#tabs").addEventListener("click", (e) => {
  const b = e.target.closest("[data-tab]");
  if (b) { tab = b.dataset.tab; renderTabs(); }
});

$("#tab-body").addEventListener("click", (e) => {
  const el = e.target.closest("[data-engine]");
  if (el) { board.applyLocal(el.dataset.engine); exploreMove(el.dataset.engine); return; }
  const ex = e.target.closest("[data-x]");
  if (ex) { exp.i = Number(ex.dataset.x); renderExplore(); return; }
  if (mode === "explore" && e.target.closest("[data-i]")) { go(`line=${encodeURIComponent(line.id)}&at=${e.target.closest("[data-i]").dataset.i}`); return; }
  const mv = e.target.closest("[data-i]");
  if (mv && mode !== "drill") { idx = Number(mv.dataset.i); flash = ""; setUrl(); renderLine(); return; }
  const br = e.target.closest("[data-branch]");
  if (br && mode !== "drill") {
    if (br.dataset.branch === line.id) { if (mode === "explore") go(`line=${encodeURIComponent(line.id)}&at=${idx + 1}`); else step("next"); return; }
    openLine(br.dataset.branch, mode === "explore" ? "study" : mode, idx + 1).then(setUrl);
  }
});

$("#seg").addEventListener("click", (e) => {
  const b = e.target.closest("[data-mode]");
  if (!b || b.disabled || !line) return;
  const m = b.dataset.mode;
  if (m === mode && m !== "drill") return;
  if (m === "drill") { newSession({ single: true }); go(`drill=${encodeURIComponent(line.id)}`); }
  else go(`${m === "study" ? "line" : m}=${encodeURIComponent(line.id)}${(mode !== "drill" || drill.done) && idx ? `&at=${idx}` : ""}`);
});

document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, select, textarea")) return;
  if ($("#study").hidden) return;
  if (drill && drill.wrong && (e.key === "Enter" || e.key === " ") && !e.target.matches("button, a")) { e.preventDefault(); retry(); return; }
  if (e.key === "f" || e.key === "F") { flip(); return; }
  const k = { ArrowLeft: "prev", ArrowRight: "next", Home: "first", End: "last" }[e.key];
  if (k) { e.preventDefault(); step(k); }
});

$("#leave").addEventListener("click", () => { if (PACK && !drillBack) location.href = trapHome(); else go(drillBack || `plan=${plan}`); });

function onSettings() { if (line && !$("#study").hidden) renderLine(); else if (ov && !$("#home").hidden) route(); }

// ================================================================= start

board = new Board($("#board"), onBoardMove);
board.setFen("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1");
route();
