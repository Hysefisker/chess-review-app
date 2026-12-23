// The game review: turning points, every move, and the engine's lines, around one board.
const GAME_ID = document.body.dataset.gameId;
const GAME_URL = `/api/game/${encodeURIComponent(GAME_ID)}`;

const LABEL = { forced: "Forced", great: "Only move", best: "Best", excellent: "Excellent", good: "Good",
  inaccuracy: "Inaccuracy", mistake: "Mistake", blunder: "Blunder", course: "Course move" };
const GLYPH = { forced: "□", great: "!", inaccuracy: "?!", mistake: "?", blunder: "??" };
const BAD = new Set(["inaccuracy", "mistake", "blunder"]);
const HUMAN_AVAILABLE = document.body.dataset.human === "1";
const HUMAN_TAG = { "easy-miss": "easy miss", hard: "hard to find", natural: "natural mistake",
  unusual: "unusual", "strong-find": "strong find" };
// Maia-2's rating bins: [label, a rating inside the bin].
const BINS = [["<1100", 1050], ...[1100, 1200, 1300, 1400, 1500, 1600, 1700, 1800, 1900].map((r) => [String(r), r + 50]), ["2000+", 2050]];
const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const CLOSE = 5;        // a move that costs less than this many points of winning chances counts as right

let meta = null, review = null;
let points = [];        // the turning points (see story.py)
let course = null;      // where the game left the opening course (see course.check_game), or null
let mode = localStorage.getItem("review-mode");  // null = the game's default (blitz for bullet/blitz)
let humanPick = null;   // rating chosen in the human-view picker (null = the mover's own rating)
const humanCache = new Map();
let tab = null;         // points | moves | lines
let cur = 0;            // index into review.positions (0 = start); a turning point is the position after its move
let variation = null;   // { items, baseFen, baseLast, idx, eval, label }
let attempt = null;     // "Try it yourself": { state: wait | checking | right | wrong, html, fen, uci, arrows }
let flip = false;
let playing = null;     // the timer that plays a line out

// ------------------------------------------------------------------ loading

const MODE_HELP = {
  blitz: "Blitz: mistakes that only hurt much later count one level less, and you see practical moves and clock facts. Blunders stay blunders.",
  standard: "Standard: Stockfish's verdicts as they are.",
};

let loads = 0;
async function load() {
  const n = ++loads;
  const data = await api(GAME_URL + (mode ? `?mode=${encodeURIComponent(mode)}` : ""));
  if (n !== loads) return; // a newer request is on its way
  const first = !review || review.bare;
  if (!meta) flip = data.meta.user_color === "black";
  meta = data.meta;
  course = data.course;
  review = data.review || unreviewed(data.moves);
  points = review.turning_points || [];
  const me = userColor(), res = outcome(meta);
  $("#title").textContent = !me ? `${meta.white} – ${meta.black}` : res === "Lost" ? `Lost to ${oppName(meta)}` : res === "Won" ? `Won against ${oppName(meta)}` : `Draw with ${oppName(meta)}`;
  document.title = `${$("#title").textContent} · Chess Review`;
  const acc = me && !review.bare && review.summary[me].accuracy;
  $("#sub").textContent = [dayText(meta.end_time), meta.time_class, acc ? `accuracy ${Math.round(acc)}%` : ""].filter(Boolean).join(", ");
  const name = (c) => `${meta[c]} (${meta[`${c}_elo`] ?? "?"})`;
  $("#players").textContent = `${name("white")} against ${name("black")}, ${meta.result ?? ""}${meta.termination ? `, ${meta.termination.toLowerCase()}` : ""}`;
  $("#original").hidden = !/^https?:/.test(meta.url || "");
  if (!$("#original").hidden) {
    $("#original").href = meta.url;
    $("#original").textContent = `Open on ${meta.url.includes("lichess.org") ? "Lichess" : meta.url.includes("chess.com") ? "Chess.com" : "the site"}`;
  }
  $("#depth").value = $("#depth").value || document.body.dataset.defaultDepth;
  for (const id of ["#tabs", "#ribbon-box", "#evalbar", "#modes-box", "#arrows-box", "#again", "#summary"]) $(id).hidden = !!review.bare;
  $('[data-nav="mistake"]').hidden = !!review.bare;
  $("#human-missing").hidden = !!review.bare || !HUMAN_AVAILABLE || !!review.human;
  $("#analyze-panel").hidden = !review.bare;
  if (review.bare && first) needEngine();
  const busy = data.status && ["queued", "running"].includes(data.status.state);
  if (review.bare) tab = "moves"; else { renderModes(data); renderSummary(); renderCaptions(); }
  renderCourse();
  renderMoves();
  if (!useHash() && first && !review.bare) {
    tab = points.length ? "points" : "moves";
    if (points.length) cur = points[0].index + 1;
  }
  render();
  if (busy && data.status.mode === "human") pollHuman(); else if (busy) poll();
}

// Without Stockfish a game can only be played through, so offer to get it in place of the button.
async function needEngine() {
  const s = await Setup.get();
  $("#analyze-panel").hidden = !review.bare || !!s.engine.problem;
  Setup.engineCard($("#engine-card"), s, () => { $("#analyze-panel").hidden = !review.bare; });
}

// Links from other pages: #ply=N shows the position after N half-moves, or the turning point that led to it.
let hashSeen = null;
function useHash() {
  const m = location.hash.match(/ply=(\d+)/);
  if (!m || hashSeen === location.hash) return false;
  hashSeen = location.hash;
  leave();
  cur = Math.max(0, Math.min(review.positions.length - 1, Number(m[1])));
  tab = point() ? "points" : "moves";
  return true;
}
window.addEventListener("hashchange", () => { if (review && useHash()) render(); });

// A game without a review yet, in the review's shape, so it can be played through.
function unreviewed(moves) {
  return { bare: true, positions: [{ fen: START_FEN }, ...moves.map((m) => ({ fen: m.fen }))],
    plies: moves.map((m) => ({ san: m.san, uci: m.uci, color: m.color, move_number: m.number })) };
}

function renderModes(data) {
  $("#review-modes").innerHTML = Object.keys(data.modes).map((m) =>
    `<button class="${m === data.mode ? "on" : ""}" data-mode="${m}">${m[0].toUpperCase() + m.slice(1)}</button>`).join("");
  $("#mode-help").textContent = MODE_HELP[data.mode] || "";
}
$("#review-modes").addEventListener("click", (e) => {
  const b = e.target.closest("[data-mode]");
  if (!b) return;
  mode = b.dataset.mode;
  localStorage.setItem("review-mode", mode);
  leave();
  load(); // stays on the current move
});

$("#again").addEventListener("click", () => {
  $("#more").open = false;
  $("#analyze-title").textContent = "Analyse again";
  $("#analyze-text").textContent = "Thorough takes longer and is more exact. The new review replaces this one.";
  $("#analyze-panel").hidden = false;
  $("#analyze-btn").disabled = false;
});
$("#analyze-btn").addEventListener("click", async () => {
  $("#analyze-btn").disabled = true;
  try { await api(`${GAME_URL}/analyze`, { depth: Number($("#depth").value) }); poll(); } catch (e) {
    $("#analyze-msg").textContent = e.message;
    $("#analyze-btn").disabled = false;
  }
});

async function poll() {
  $("#analyze-panel").hidden = $("#progress").hidden = false;
  $("#analyze-btn").disabled = true;
  const st = await api(`${GAME_URL}/status`);
  const share = pct((100 * st.done) / (st.total || 1));
  $("#progress-fill").style.width = share;
  $("#analyze-msg").textContent = st.state === "running"
    ? (st.stage === "human" ? `How players at your level would play: ${share}…` : st.stage === "leela" ? `Leela, a strong player's first impression: ${share}…`
      : `Position ${st.done} of ${st.total}…`)
    : st.state === "queued" ? "Waiting for its turn…" : st.state === "error" ? `Something went wrong: ${st.error}` : "";
  if (st.state === "done") {
    $("#progress").hidden = true;
    $("#analyze-msg").textContent = "";
    return load();
  }
  if (st.state === "error" || st.state === "idle") { $("#analyze-btn").disabled = false; return; }
  setTimeout(poll, 700);
}

$("#human-btn").addEventListener("click", async () => {
  $("#human-btn").disabled = true;
  try { await api(`${GAME_URL}/human`, {}); pollHuman(); } catch (e) { $("#human-msg").textContent = e.message; $("#human-btn").disabled = false; }
});

async function pollHuman() {
  $("#human-btn").disabled = true;
  const st = await api(`${GAME_URL}/status`);
  $("#human-msg").textContent = st.state === "running" && st.total ? `${pct((100 * st.done) / st.total)}…`
    : st.state === "queued" ? "Waiting (the model loads on first use)…" : st.state === "error" ? `Something went wrong: ${st.error}` : "";
  if (st.state === "done") return load();
  if (st.state === "error") { $("#human-btn").disabled = false; return; }
  setTimeout(pollHuman, 700);
}

// ------------------------------------------------------------------ helpers

const userColor = () => meta.user_color;
const isMine = (p) => !userColor() || p.color === userColor();
const no = (i) => `${review.plies[i].move_number}${review.plies[i].color === "white" ? "." : "..."}`;
const moveLabel = (p) => `${p.move_number}${p.color === "white" ? "." : "..."}${p.san}${GLYPH[p.classification] || ""}`;
const fmtClock = (s) => {
  if (s == null) return "";
  const m = Math.floor(s / 60), sec = s - m * 60;
  return m >= 60 ? `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${String(Math.floor(sec)).padStart(2, "0")}`
    : `${m}:${sec < 10 ? "0" : ""}${sec.toFixed(sec < 20 && m === 0 ? 1 : 0)}`;
};
const clockWords = (s) => (s == null ? "" : s < 60 ? `${plural(Math.round(s), "second")} left` : `${fmtClock(s)} left`);
const pct = (w) => `${Math.round(w)}%`;
const point = () => points.find((t) => t.index === cur - 1) || null;
const forMe = (win) => (userColor() === "black" ? 100 - win : win);
const evalText = (e) => (typeof e === "string" ? e : e.mate != null ? `mate in ${Math.abs(e.mate)}`
  : `${e.cp > 0 ? "+" : e.cp < 0 ? "−" : ""}${(Math.abs(e.cp) / 100).toFixed(1)}`);
// The labels the review works with, in plain words, with what they mean.
const key = (text, help = "", cls = "") => `<span class="key ${cls}"${help ? ` title="${esc(help)}"` : ""}>${esc(text)}</span>`;
const plainNote = (n) => n.replace(/^Long-term only: /, "Slow-burning: ").replace(/^Played in ([\d.]+)s: probably a premove\./, "Played instantly ($1 s).")
  .replace("into the refutation", "later")
  .replace("The refutation takes several moves to cash in: step through it to see how.", "Their best answer takes several moves to show. Play it under Engine lines.");

const board = new Board($("#board"), (uci) => tryMove(uci));
function onSettings() { if (review) render(); }

// Stop whatever is on the board besides the game itself.
function leave() {
  clearInterval(playing);
  variation = attempt = null;
}

// ------------------------------------------------------------------ the ribbon

function renderCaptions() {
  const c = course, opp = userColor() ? oppName(meta) : meta.black;
  const who = c && (c.by === "you" ? `You left the ${c.title} course here` : c.by === "opponent" ? `${opp} left the ${c.title} course here` : c.by === "end" ? `The ${c.title} course ends here` : "");
  $("#cap-course").innerHTML = who ? `<button class="linkbtn small" data-goto="${c.at + (c.by === "end" ? 0 : 1)}"><i class="swatch"></i>${esc(who)}${c.san && c.by !== "end" ? ` (${no(c.at)}${esc(c.san)})` : ""}</button>` : "";
  $("#cap-scale").textContent = userColor() ? `High = you're winning. Low = ${opp} is winning.` : `High = White is winning. Low = Black is winning.`;
  if (review.human) $("#cap-scale").textContent += " Dashed blue under Every move: how players at these ratings do from there.";
}
$("#cap-course").addEventListener("click", (e) => {
  const b = e.target.closest("[data-goto]");
  if (b) { leave(); tab = "moves"; go(Number(b.dataset.goto)); }
});

const wins = () => review.positions.map((p) => forMe(p.eval.win));
function renderRibbon() {
  const focused = document.activeElement && document.activeElement.closest && document.activeElement.closest("#ribbon .pin");
  const here = point();
  $("#ribbon").innerHTML = ribbon(wins(), { h: innerWidth <= 760 ? 64 : 92, big: true, buttons: true, pins: points.map((t) => t.index),
    cur: here ? here.index : -1, now: here ? null : cur, flag: course && ["you", "opponent", "end"].includes(course.by) ? course.at : null });
  const n = review.positions.length - 1 || 1;
  const human = tab === "moves" && review.positions.map((p, i) => (p.human_win != null ? `${1.5 + (i / n) * 97},${96 - forMe(p.human_win) * 0.92}` : "")).filter(Boolean);
  if (human && human.length > 1) $("#ribbon svg").insertAdjacentHTML("beforeend", `<polyline class="human-line" points="${human.join(" ")}"/>`);
  if (focused) { const b = $(`#ribbon .pin[data-i="${focused.dataset.i}"]`); if (b) b.focus(); }
}
$("#ribbon").addEventListener("click", (e) => {
  const pin = e.target.closest(".pin");
  leave();
  if (pin) { tab = tab === "lines" ? tab : "points"; return go(Number(pin.dataset.i) + 1); }
  const r = $("#ribbon").getBoundingClientRect(), n = review.positions.length - 1;
  if (tab === "points") tab = "moves";
  go(Math.round((((e.clientX - r.left) / r.width) * 100 - 1.5) / 97 * n));
});

// ------------------------------------------------------------------ parts that change with the game only

// Where this game left the opening course, and the two ways to practise that spot.
function renderCourse() {
  const c = course;
  if (!c) { $("#course").innerHTML = ""; return; }
  const row = (cls, label, text) => `<div class="course-row ${cls}"><b>${label}</b><span>${text}</span></div>`;
  const study = (line, i, label, cls = "ghost") => `<a class="btn ${cls} sm" href="/openings/${c.id}#line=${line}&at=${i}">${label}</a>`;
  const last = c.at - 1, at = c.at < review.plies.length ? no(c.at) : "";
  let rows = row("ok", last < 2 ? "1" : `1–${Math.floor(last / 2) + 1}`, "You followed the course"), text = "", btns = "";
  if (c.by === "you") {
    const m = c.moves[0], more = c.moves.slice(1);
    rows += row("left", at + esc(c.san), `You left it: the course plays ${c.moves.map((x) => esc(x.san)).join(" or ")}`);
    if (c.times > 1) rows += row("", `${c.times}×`, `You played ${esc(c.san)} in ${c.times} of your ${c.of} games from this position`);
    text = `<p>The course plays <b>${at}${esc(m.san)}</b>${m.eval ? ` (${esc(evalText(m.eval))})` : ""}. ${esc(m.text || "")}</p>
      ${more.length ? `<p class="muted small">Also in the course: ${more.map((x) => `${at}${esc(x.san)} (${esc(x.plan)})`).join(", ")}</p>` : ""}`;
    btns = `${m.drill ? `<a class="btn sm" href="/openings/${c.id}#drill=${m.line}&from=${c.index}">Drill this line</a>` : ""}
      ${study(m.line, c.index, "Open in course")}<button class="btn ghost sm" data-goto="${c.at}">Show on the board</button>`;
  } else {
    if (c.by === "opponent") {
      rows += row("", at + esc(c.san), "Your opponent left it: this move isn't in the course");
      btns = `<button class="btn ghost sm" data-goto="${c.at + 1}">Show on the board</button><a class="btn ghost sm" href="/openings/${c.id}#explore=${c.line}&at=${c.index}">Explore from here</a>`;
    } else rows += row("", last < 0 ? "" : no(last), c.by === "end" ? "The course line ends here" : "The game ended in the course");
    btns += study(c.line, c.index, "Open in course");
  }
  $("#course").innerHTML = `<div class="op-card"><h3>${esc(c.title)} course</h3>${rows}${text}<div class="btns">${btns}</div>
    <p class="muted small">Line: ${esc(c.line_title)}</p></div>`;
}
$("#course").addEventListener("click", (e) => {
  const b = e.target.closest("[data-goto]");
  if (b) { leave(); go(Number(b.dataset.goto)); }
});

const COUNTS = ["course", "great", "best", "excellent", "good", "inaccuracy", "mistake", "blunder"];
const COUNT_MARK = { course: "C", great: "!", best: "★", excellent: "E", good: "G", inaccuracy: "?!", mistake: "?", blunder: "??" };
const countsLegend = () => `<p class="small muted">${COUNTS.map((k) => `<b class="cls-${k}">${COUNT_MARK[k]}</b> ${LABEL[k].toLowerCase()}`).join(", ")}</p>`;

function renderSummary() {
  const s = review.summary;
  const theirs = meta.cc_acc_white != null || meta.cc_acc_black != null; // Chess.com's own numbers
  const row = (color) => {
    const c = s[color].counts, name = meta[color];
    const cc = meta[`cc_acc_${color}`];
    const you = userColor() === color ? ' <span class="you">you</span>' : "";
    return `<tr><td><span class="dot ${color}"></span>${esc(name)}${you}</td>
      <td class="acc">${s[color].accuracy ?? "–"}</td>
      ${theirs ? `<td class="muted">${cc != null ? cc.toFixed(1) : ""}</td>` : ""}
      ${COUNTS.map((k) =>
        `<td class="cnt cls-${k}">${c[k] || ""}</td>`).join("")}</tr>`;
  };
  $("#summary-body").innerHTML = `<div class="scroll"><table class="sumtable"><thead><tr><th></th><th>Accuracy</th>${theirs ? '<th class="muted">Chess.com</th>' : ""}
    ${COUNTS.map((k) =>
      `<th class="cls-${k}" title="${LABEL[k]}">${COUNT_MARK[k]}</th>`).join("")}</tr></thead>
    <tbody>${row("white")}${row("black")}</tbody></table></div>
    ${countsLegend()}${humanSummary()}
    ${insightsHtml()}
    <p class="muted small">${esc(review.engine)}, depth ${review.depth}${review.human ? ` · ${esc(review.human.model)}` : ""}${review.leela ? ` · Leela ${esc(review.leela.network)}` : ""}</p>`;
}

const MOTIF = { hanging: "hanging piece", fork: "fork", pin: "pin", skewer: "skewer", discovered: "discovered attack",
  "mate-threat": "mate threat", "free-capture": "free material", sacrifice: "sacrifice", trapped: "trapped piece",
  "back-rank": "back-rank mate" };
const POSITIONAL = { "king-safety": "king safety", "king-attack": "king attack", structure: "pawn structure",
  development: "development", activity: "inactive pieces" };
const MODE_TAG = { "long-term": "slow-burning", "low-clock": "low on time", premove: "played instantly" };
const MODE_TAG_HELP = { "long-term": "No tactic and no material lost soon: it only hurts many moves later", "low-clock": "Under a few seconds left on the clock",
  premove: "Played in almost no time, probably planned before the opponent moved" };
const POSITIONAL_HELP = { "king-safety": "The pawns and squares around the king", "king-attack": "Several pieces aiming at the king", structure: "Doubled, isolated or passed pawns",
  development: "Pieces still at home", activity: "How many moves your pieces have" };
const LEELA_TAG = { lapse: "slip", pattern: "pattern to learn", calculation: "needed calculation", trap: "natural-looking",
  calculated: "calculated", instinct: "instinct" };
const LEELA_HELP = {
  lapse: "Most players at your rating find a good move, and a strong player sees it at a glance: attention or time",
  pattern: "A strong player sees a good move at a glance (Leela's network, no search), most players at your rating don't",
  calculation: "Good moves only appear after Leela searches: it needed calculating",
  trap: "Your move is one Leela's instinct likes too: it looks right, calculation shows the problem",
  calculated: "A move Leela's network doesn't see at first: found by calculation",
};

function insightsHtml() {
  const color = userColor();
  if (!color) return "";
  const ins = review.summary[color].insights || {};
  const list = (o) => Object.entries(o || {}).sort((a, b) => b[1] - a[1]).map(([t, n]) => `${MOTIF[t] || t}${n > 1 ? ` ×${n}` : ""}`).join(", ");
  const parts = [];
  if (Object.keys(ins.allowed || {}).length) parts.push(`<b>Tactics against you:</b> ${list(ins.allowed)}`);
  if (Object.keys(ins.missed || {}).length) parts.push(`<b>Missed:</b> ${list(ins.missed)}`);
  if (Object.keys(ins.found || {}).length) parts.push(`<b>Found:</b> ${list(ins.found)}`);
  const pos = Object.entries(ins.positional || {}).sort((a, b) => b[1] - a[1]).map(([t, n]) => `${POSITIONAL[t] || t}${n > 1 ? ` ×${n}` : ""}`).join(", ");
  if (pos) parts.push(`<b>Position:</b> ${pos}`);
  const clock = ["long-term", "low-clock", "premove"].filter((t) => ins[t]).map((t) => `${MODE_TAG[t]} ×${ins[t]}`).join(", ");
  if (clock) parts.push(`<b>Blitz:</b> ${clock}`);
  const lz = Object.entries(ins.leela || {}).filter(([t]) => t !== "instinct").sort((a, b) => b[1] - a[1])
    .map(([t, n]) => `${LEELA_TAG[t] || t}${n > 1 ? ` ×${n}` : ""}`).join(", ");
  if (lz) parts.push(`<b>Leela:</b> ${lz}`);
  return parts.length ? `<p class="small insights">${parts.join("<br>")}</p>` : "";
}

function humanSummary() {
  if (!review.human) return "";
  const s = review.human.summary;
  const cols = [
    ["easy_miss", "Easy misses", "Mistakes where most players at that rating find a good move"],
    ["hard", "Hard to find", "Mistakes where under 10% of players at that rating find a good move"],
    ["unusual", "Unusual", "Mistakes or blunders that under 2% of players at that rating would make"],
    ["strong_find", "Strong finds", "Only-moves found that under 30% of players at that rating find"],
    ["typical", "Typical", "How often the move played was the most popular move at that rating"],
  ];
  const row = (color) => `<tr><td><span class="dot ${color}"></span>~${s[color].elo}${s[color].assumed ? "?" : ""}</td>
    ${cols.map(([k]) => `<td class="${k === "easy_miss" && s[color][k] ? "hot" : ""}">${k === "typical" ? (s[color][k] ?? "–") + "%" : s[color][k] || ""}</td>`).join("")}</tr>`;
  return `<div class="scroll"><table class="sumtable humantable"><thead><tr><th class="muted">vs. same rating</th>
    ${cols.map(([, label, title]) => `<th title="${esc(title)}">${label}</th>`).join("")}</tr></thead>
    <tbody>${row("white")}${row("black")}</tbody></table></div>`;
}

function renderMoves() {
  const plies = review.plies;
  let html = "";
  plies.forEach((p, i) => {
    if (p.color === "white" || i === 0) html += `<span class="num">${p.move_number}${p.color === "black" ? "..." : "."}</span>${p.color === "black" ? "<span></span>" : ""}`;
    const left = course && course.by === "you" && course.at === i;
    const isPoint = points.some((t) => t.index === i);
    html += `<button class="mv cls-${p.classification}${isMine(p) ? "" : " theirs"}${left ? " course-left" : ""}" data-pos="${i + 1}" title="${esc([LABEL[p.classification], left ? "here you left the opening course" : ""].filter(Boolean).join(", "))}">${esc(p.san)}${
      GLYPH[p.classification] ? `<sup>${GLYPH[p.classification]}</sup>` : ""}${isPoint ? '<i class="pt" title="Turning point"></i>' : ""}${p.course ? '<small>Course</small>' : ""}</button>`;
  });
  $("#moves").innerHTML = html;
}
$("#moves").addEventListener("click", (e) => {
  const el = e.target.closest(".mv");
  if (el) { leave(); go(Number(el.dataset.pos)); }
});

// ------------------------------------------------------------------ the board and what is around it

function render() {
  document.querySelectorAll("#tabs [data-tab]").forEach((b) => { b.classList.toggle("on", b.dataset.tab === tab); b.setAttribute("aria-pressed", b.dataset.tab === tab); });
  const t = tab === "points" ? point() : null;
  let fen, last = null, arrows = [], ev, san = null, legal = null;
  const showArrows = $("#arrows").checked;
  if (variation) {
    const v = variation, it = v.items[v.idx - 1];
    fen = it ? it.fen : v.baseFen;
    last = it ? it.uci : v.baseLast;
    san = it && it.san;
    if (showArrows && v.idx < v.items.length) arrows = [{ uci: v.items[v.idx].uci, color: accent() }];
    ev = v.eval;
  } else if (t) { // the position before the move, with what was played and what was better
    fen = attempt && attempt.fen ? attempt.fen : review.positions[t.index].fen;
    last = attempt && attempt.fen ? attempt.uci : t.index ? review.plies[t.index - 1].uci : null;
    san = attempt && attempt.fen ? attempt.san : t.index ? review.plies[t.index - 1].san : null;
    ev = review.positions[t.index].eval;
    if (attempt) { arrows = attempt.arrows || []; legal = attempt.state === "wait" ? attempt.legal : null; }
    else if (showArrows) arrows = [{ uci: t.uci, color: RED }, { uci: t.best_uci, color: GREEN }];
  } else {
    fen = review.positions[cur].fen;
    ev = review.positions[cur].eval;
    const p = cur > 0 ? review.plies[cur - 1] : null;
    if (p) { last = p.uci; san = p.san; }
    if (showArrows && !review.bare) {
      if (course && course.by === "you" && course.at === cur) // about to leave the course: what it plays here
        arrows = course.moves.map((m, i) => ({ uci: m.uci, color: accent(i ? 0.45 : 0.9) }));
      else if (p && p.played_rank !== 0 && !["forced", "course"].includes(p.classification)) {
        arrows = [{ uci: p.best.uci, color: p.practical ? "#3f7fd0" : GREEN }];
        if (p.practical) arrows.unshift({ uci: p.practical.uci, color: GREEN });
        if (BAD.has(p.classification) && p.reply) arrows.push({ uci: p.reply.uci, color: RED });
      }
    }
  }
  if (board.flipped !== flip) board.setFlip(flip);
  board.setFen(fen, last, /[+#]$/.test(san || ""));
  board.setMovable(legal ? fen.split(" ")[1] : null, legal);
  board.setArrows(arrows);
  if (!review.bare) { renderEvalBar(ev); renderRibbon(); }
  renderUnder(ev, t);
  renderVariationBar();
  $("#nav").hidden = tab === "points" && !variation;
  $('[data-nav="mistake"]').hidden = !!review.bare || !!variation;
  $("#moves").hidden = $("#summary").hidden = tab !== "moves";
  if (review.bare) $("#summary").hidden = true;
  $("#course").hidden = tab !== "moves" || !course;
  renderPanel();
  document.querySelectorAll("#moves .mv").forEach((el) => el.classList.toggle("cur", !variation && Number(el.dataset.pos) === cur));
  const el = $("#moves .mv.cur");
  if (el) { // scroll the list only, not the page
    const box = $("#moves"), top = el.offsetTop - box.offsetTop;
    if (top < box.scrollTop || top > box.scrollTop + box.clientHeight - 40) box.scrollTop = top - box.clientHeight / 2;
  }
}

function whoIsBetter(ev) {
  const me = userColor(), w = forMe(ev.win);
  const side = w >= 50 ? (me ? "You" : "White") : (me ? oppName(meta) : "Black");
  const is = side === "You" ? "You're" : `${side} is`;
  if (ev.mate) return `${side === "You" ? "You have" : `${side} has`} mate in ${Math.abs(ev.mate)}`;
  const d = Math.abs(w - 50);
  return d < 5 ? "Even position" : d < 12 ? `${is} a little better` : d < 30 ? `${is} better` : `${is} winning`;
}

function renderEvalBar(ev) {
  $("#evalfill").style.height = `${ev.win}%`;
  $("#evalbar").style.setProperty("--share", `${ev.win}%`); // lying down on phones
  $("#evalbar").classList.toggle("flip", flip);
  $("#evalbar").title = `${whoIsBetter(ev)}. The number counts in pawns.`;
  $("#evaltext").textContent = ev.mate != null ? (ev.mate === 0 ? "#" : `M${Math.abs(ev.mate)}`) : (Math.abs(ev.cp) / 100).toFixed(Math.abs(ev.cp) >= 1000 ? 0 : 1);
  $("#evaltext").className = `op-evalnum ${ev.win >= 50 ? "w" : "b"}`;
}

function renderUnder(ev, t) {
  const at = t ? t.index : cur;
  const clock = (color) => {
    for (let i = at - 1; i >= 0; i--) if (review.plies[i].color === color) return fmtClock(review.plies[i].clock);
    return "";
  };
  const who = (c) => `<span><i class="dot ${c}"></i>${esc(c === userColor() ? "You" : meta[c])}${clock(c) ? ` <b class="clock">${clock(c)}</b>` : ""}</span>`;
  $("#under").innerHTML = `<b>${review.bare ? "" : esc(whoIsBetter(ev))}</b><span class="clocks">${flip ? who("black") + who("white") : who("white") + who("black")}</span>`;
}

function renderVariationBar() {
  const bar = $("#variation-bar"), v = variation;
  bar.hidden = !v;
  if (!v) return;
  if (innerWidth > 1100) $(".panel").prepend(bar); else $("#nav").after(bar); // where you can see it next to the board
  bar.innerHTML = `<b>${esc(v.label)}</b><div>${v.items.map((m, k) => `<button class="vm${k + 1 === v.idx ? " cur" : ""}" data-k="${k + 1}">${esc(m.san)}</button>`).join("")}</div>
    <button id="exit-var" class="btn ghost sm">${tab === "points" ? "Back to the turning point" : "Back to the game"}</button>`;
}
$("#variation-bar").addEventListener("click", (e) => {
  if (e.target.id === "exit-var") { leave(); return render(); }
  const el = e.target.closest(".vm");
  if (el) { clearInterval(playing); variation.idx = Number(el.dataset.k); render(); }
});

function lineHtml(kind, line, idx) {
  // Clickable SAN tokens; data-k = index of the move inside the line.
  const startNum = line.baseMoveNumber, white = line.baseWhite;
  let num = startNum, w = white, out = "";
  line.line.forEach((m, k) => {
    if (w) out += `<span class="ln">${num}.</span>`;
    else if (k === 0) out += `<span class="ln">${num}...</span>`;
    out += `<button class="lm" data-kind="${kind}" data-idx="${idx}" data-k="${k + 1}">${esc(m.san)}</button> `;
    if (!w) num++;
    w = !w;
  });
  return out;
}

function withBase(line, moveNumber, whiteToMove) {
  return Object.assign({ baseMoveNumber: moveNumber, baseWhite: whiteToMove }, line);
}

function renderPanel() {
  $("#panel").hidden = !!review.bare;
  if (review.bare) return;
  $("#panel").innerHTML = tab === "points" ? pointHtml() : tab === "lines" ? linesHtml() : moveHtml();
  const p = review.plies[cur - 1];
  if (tab === "moves" && p && p.human && humanPick != null) loadPicked(p);
}

// ------------------------------------------------------------------ turning points

function pointHtml() {
  const t = point();
  if (!t) {
    return points.length ? "" : `<div class="op-card"><h2>No turning points</h2><p class="muted">${userColor() ? "No single move of yours changed this game much." : "Turning points are about your own moves, and this game isn't one of yours."}</p>
      <div class="btns"><button class="btn" data-tab="moves">Go through every move</button></div></div>`;
  }
  const k = points.indexOf(t), last = k === points.length - 1;
  const head = `<div class="row point-head"><span class="chip point-chip">Turning point ${k + 1} of ${points.length}</span>
    <span class="small muted">Move ${t.number}${t.clock != null ? `, ${clockWords(t.clock)}` : ""}</span></div>`;
  const foot = `<div class="point-foot"><button class="btn ghost" data-point="-1"${k ? "" : " disabled"}>Back</button><span class="small muted">or use the arrow keys</span>
    <button class="btn ghost" data-point="1">${last ? "Every move" : "Next turning point"}</button></div>`;
  if (attempt) {
    const btn = (act, text, cls = "ghost") => `<button class="btn ${cls}" data-act="${act}">${text}</button>`;
    const btns = attempt.state === "right" ? btn("best", "See how it goes on") + btn("stop", "Back to the turning point")
      : attempt.state === "wrong" ? btn("try", "Try again", "") + btn("stop", "Show me") : btn("stop", "Show me");
    return `<div class="point">${head}<h2 class="big">${attempt.state === "right" ? "That's it" : attempt.state === "wrong" ? "Not that one" : "Find a better move"}</h2>
      <div role="status">${attempt.html || `<p>You played <b>${esc(no(t.index) + t.san)}</b>. ${t.color === "white" ? "White" : "Black"} to move: play something better on the board.</p>`}</div>
      <div class="btns">${btns}</div>${foot}</div>`;
  }
  return `<div class="point">${head}<h2 class="big">${esc(t.title.replace(t.san, no(t.index) + t.san))}</h2>${chanceBar(t.before, t.after)}
    <p><b class="bad-text">What went wrong.</b> ${esc(t.wrong)}</p><p><b class="good-text">Better: ${esc(t.best)}.</b> ${esc(t.better)}</p>
    <div class="btns"><button class="btn" data-act="try">Try it yourself</button>${review.plies[t.index].reply ? `<button class="btn ghost" data-act="show">${esc(t.show)}</button>` : ""}
      <button class="btn ghost" data-act="best">Play the better move</button></div>
    <button class="linkbtn small more-about" data-tab="moves">More about this move</button>${foot}</div>`;
}

const playLine = (v, auto) => {
  leave();
  variation = v;
  render();
  if (auto && !reduceMotion()) playing = setInterval(() => {
    if (!variation || variation.idx >= variation.items.length) return clearInterval(playing);
    variation.idx += 1;
    render();
  }, 1100);
};
const lineBefore = (i, items, ev, label) => ({ items, baseFen: review.positions[i].fen, baseLast: i ? review.plies[i - 1].uci : null, idx: 0, eval: ev, label });

async function act(what) {
  const t = point();
  const p = review.plies[t.index];
  if (what === "show") {
    return playLine(lineBefore(t.index, [{ uci: p.uci, san: p.san, fen: review.positions[t.index + 1].fen }, ...p.reply.line], p.reply.eval, `What happens after ${p.san}`), true);
  }
  if (what === "best") return playLine(lineBefore(t.index, p.best.line, p.best.eval, `Better: ${p.best.san}`), true);
  leave();
  if (what === "try") {
    const mine = attempt = { state: "wait", legal: [] };
    render();
    try {
      const pos = await api("/api/explore/moves", { fen: review.positions[t.index].fen, moves: [] });
      if (attempt === mine) { mine.legal = pos.nodes[0].legal; render(); }
    } catch (e) { if (attempt === mine) { mine.html = `<p>${esc(e.message)}</p>`; render(); } }
    return;
  }
  render();
}

const winOf = (e) => (e.mate != null ? (e.mate > 0 ? 100 : 0) : 100 / (1 + Math.exp(-0.00368208 * e.cp)));

// A move in short, without the letters that tell two pieces apart.
function shortSan(fen, uci) {
  const pos = parseFen(fen), from = uci.slice(0, 2), to = uci.slice(2, 4), piece = pos[from][1];
  if (piece === "K" && Math.abs(from.charCodeAt(0) - to.charCodeAt(0)) === 2) return to[0] === "g" ? "O-O" : "O-O-O";
  const takes = pos[to] || (piece === "P" && from[0] !== to[0]);
  return `${piece === "P" ? (takes ? from[0] : "") : piece}${takes ? "x" : ""}${to}${uci[4] ? `=${uci[4].toUpperCase()}` : ""}`;
}

// Is this as good as the best move? The review's own lines know the good moves; Stockfish is asked about the rest.
async function tryMove(uci) {
  const t = point(), mine = attempt;
  if (!t || !mine) return;
  const p = review.plies[t.index], start = review.positions[t.index].fen;
  Object.assign(mine, { state: "checking", html: '<p class="muted">Checking…</p>', arrows: [] });
  const side = (w) => (p.color === "white" ? w : 100 - w);
  const best = side(p.best.eval.win);
  try {
    const node = (await api("/api/explore/moves", { fen: start, moves: [uci] })).nodes[1];
    if (attempt !== mine) return;
    Object.assign(mine, { fen: node.fen, uci, san: null });
    render();
    const known = [p.best, ...p.alternatives].find((a) => a.uci === uci);
    let win = known ? side(known.eval.win) : uci === p.uci ? p.win_after : null, reply = uci === p.uci ? p.reply : null, name = known ? known.san : uci === p.uci ? p.san : shortSan(start, uci);
    if (win === null && node.over) win = node.over.result === "1/2-1/2" ? 50 : 100;
    if (win === null) {
      const a = (await api("/api/explore/analyse", { fen: node.fen })).lines[0];
      if (attempt !== mine) return;
      win = side(winOf(a.eval));
      reply = a;
    }
    const right = uci === p.best.uci || win >= best - CLOSE;
    mine.state = right ? "right" : "wrong";
    mine.arrows = right ? [{ uci, color: GREEN }] : reply ? [{ uci: reply.uci, color: RED }] : [];
    mine.html = right
      ? `<p>${uci === p.best.uci ? `<b class="good-text">${esc(name)}.</b> ${esc(t.better)}` : `${esc(name)} is about as good as ${esc(p.best.san)}: your winning chances stay around ${pct(win)}.`}</p>`
      : `<p>${uci === p.uci ? `That's what you played. ${esc(t.wrong)}` : `${esc(name)} leaves you with a ${pct(win)} chance to win${reply ? `, because of ${esc(reply.san)}` : ""}. There is a move that keeps ${pct(best)}.`}</p>`;
  } catch (e) {
    if (attempt !== mine) return;
    mine.state = "wrong";
    mine.html = uci === p.best.uci ? "" : `<p>That isn't one of the moves the review knows to be good, and it couldn't be checked (${esc(e.message)}).</p>`;
  }
  render();
}

function jumpPoint(d) {
  const k = points.indexOf(point());
  if (k + d < 0) return;
  leave();
  if (k + d >= points.length) tab = "moves"; else cur = points[k + d].index + 1;
  render();
}

// ------------------------------------------------------------------ every move

const plyHead = (p) => `<div class="ply-head"><span class="badge cls-${p.classification}">${LABEL[p.classification]}</span>
    <h2>${esc(moveLabel(p))}</h2><span class="muted">${userColor() ? (isMine(p) ? "your move" : `${esc(oppName(meta))}'s move`) : ""}</span>
    ${p.engine_classification && !["course", p.classification].includes(p.engine_classification)
      ? `<span class="muted small" title="${esc(MODE_HELP[review.mode] || "")}">Stockfish alone: ${LABEL[p.engine_classification].toLowerCase()}</span>` : ""}</div>`;

function moveHtml() {
  if (cur === 0) {
    const s = review.story;
    return `<div class="op-card">${s && s.title ? `<h2>${esc(s.title)}</h2><p class="muted">${esc(s.text)}</p>` : ""}${mistakeList()}</div>`;
  }
  const p = review.plies[cur - 1];
  const whose = isMine(p) && userColor() ? "Your" : `${userColor() ? "Their" : p.color === "white" ? "White's" : "Black's"}`;
  const facts = [`${whose} winning chances: ${pct(p.win_before)} before, ${pct(p.win_after)} after`,
    p.time_spent != null ? `${p.time_spent} s thinking` : "", clockWords(p.clock)].filter(Boolean).join(". ");
  const list = (items, cls) => (items && items.length ? `<ul class="notes ${cls}">${items.map((x) => `<li>${x}</li>`).join("")}</ul>` : "");
  const t = point();
  let html = `<div class="op-card">${plyHead(p)}<p class="muted small">${esc(facts)}.</p>`;
  html += list(p.notes.map((n) => esc(plainNote(n))), "");
  html += list((p.motifs || []).map((m) => `${key(MOTIF[m.tag] || m.tag, "", m.side === "found" ? "good" : "tactic")} ${esc(m.text.replace(/^Refutation: /, "Their answer: "))}`), "");
  html += list((p.positional || []).map((f) => `${key(POSITIONAL[f.tag] || f.tag, POSITIONAL_HELP[f.tag])} ${esc(plainNote(f.text))}`), "");
  html += list((p.mode_notes || []).map((n) => esc(plainNote(n))), "");
  html += list(((p.human || {}).notes || []).map(esc), "");
  html += list(((p.leela || {}).notes || []).map(esc), "");
  html += `<div class="btns">${t ? '<button class="btn ghost sm" data-tab="points">See this turning point</button>' : ""}<button class="btn ghost sm" data-tab="lines">Engine lines</button></div>`;
  if (p.human) html += humanBlock(p);
  if (p.leela) html += leelaBlock(p);
  return html + "</div>";
}

// ------------------------------------------------------------------ engine lines

const altsOf = (p) => p.alternatives.filter((a) => a.uci !== p.uci && a.uci !== p.best.uci);

function linesHtml() {
  if (cur === 0) return `<div class="op-card"><h2>Engine lines</h2><p class="muted">Step to a move to see what Stockfish would play instead and the best answer to it.</p></div>`;
  const p = review.plies[cur - 1], white = p.color === "white";
  const block = (kind, i, tag, cls, title, line, num, w) => `<div class="line"><div class="row between"><div>${key(tag, "", cls)} <b>${esc(title)}</b> <span class="muted">${esc(line.eval.text)}</span></div>
      <button class="btn ghost sm" data-kind="${kind}" data-idx="${i}">Play it</button></div><div class="ltext">${lineHtml(kind, withBase(line, num, w), i)}</div></div>`;
  let html = `<div class="op-card">${plyHead(p)}<p class="muted small">Stockfish's score went from ${p.eval_before.text} to ${p.eval_after.text}, counted in pawns: plus is good for White, minus for Black.</p>`;
  if (p.reply) html += block("reply", 0, BAD.has(p.classification) ? "What it allows" : "Best answer", BAD.has(p.classification) ? "bad" : "", `after ${p.san}: ${p.reply.san}`, p.reply, white ? p.move_number : p.move_number + 1, !white);
  if (p.practical) html += block("practical", 0, "Easier to find", "good", p.practical.san, p.practical, p.move_number, white);
  html += p.played_rank !== 0 ? block("best", 0, "Best", p.practical ? "" : "good", p.best.san, p.best, p.move_number, white)
    : `<p class="line"><b class="good-text">${esc(p.san)} was Stockfish's first choice.</b></p>`;
  html += altsOf(p).map((a, i) => block("alt", i, "Also possible", "", a.san, a, p.move_number, white)).join("");
  return `${html}</div>`;
}

// ------------------------------------------------------------------ human view (Maia-2)

const opened = {};  // which of the closed boxes you opened

function humanBlock(p) {
  const h = p.human;
  const opts = [`<option value="">${h.elo}${h.assumed ? " (assumed)" : ""}: ${isMine(p) && userColor() ? "your rating" : "their rating"}</option>`]
    .concat(BINS.map(([label, r]) => `<option value="${r}"${humanPick === r ? " selected" : ""}>${label}</option>`));
  let html = `<details class="human" data-keep="human"${opened.human ? " open" : ""}><summary><h3>What players at a rating play here</h3></summary><div class="h-head">Players rated <select id="h-elo">${opts.join("")}</select> play here</div>
    <div id="hbars">${humanPick == null ? barsHtml(p, h.top) : '<p class="muted small">Asking Maia…</p>'}</div>`;
  if (h.ladder) {
    const own = binOf(h.elo);
    const good = (h.good && h.good.length ? h.good : [p.best]).map((g) => `<b>${esc(g.san)}</b>`);
    const what = good.length === 1 ? good[0] : `a good move (${good.join(", ")})`;
    html += `<div class="ladder-wrap"><div class="small">How often ${what} is found, by rating</div>
      <div class="ladder">${h.ladder.map((b) => `<div class="lcol${b.label === own ? " own" : ""}" title="${b.label}: ${pctP(b.p)}">
        <div class="lbar"><i style="height:${Math.max(1, b.p * 100)}%"></i></div><span>${b.label.replace("<", "&lt;")}</span></div>`).join("")}
        <div class="l50" title="50%"></div></div></div>`;
  }
  return `${html}</details>`;
}

const pctP = (p) => (p < 0.01 ? "<1%" : `${Math.round(p * 100)}%`);

// ------------------------------------------------------------------ Leela: intuition vs calculation

function sanOf(p, uci) {
  if (uci === p.uci) return p.san;
  for (const l of [p.best, ...(p.alternatives || [])]) if (l.uci === uci) return l.san;
  const t = (p.leela.top || []).find((r) => r.uci === uci);
  return t ? t.san : uci;
}

function leelaBlock(p) {
  const lz = p.leela;
  const good = new Set(lz.targets || []);
  const rows = (lz.top || []).slice(0, 4).map((r) => ({ ...r }));
  for (const [uci, prob] of [[p.uci, lz.p_played], [p.best.uci, lz.p_best]]) {
    if (!rows.some((r) => r.uci === uci)) rows.push({ uci, san: sanOf(p, uci), p: prob, extra: true });
  }
  const row = (r) => {
    const isBest = r.uci === p.best.uci, isGood = !isBest && good.has(r.uci);
    const marks = [r.uci === p.uci ? '<span class="hm played">played</span>' : "",
      isBest ? '<span class="hm best">engine best</span>' : "", isGood ? '<span class="hm best">also good</span>' : ""].join("");
    return `<div class="hrow lrow${r.uci === p.uci ? " is-played" : ""}${isBest || isGood ? " is-best" : ""}">
      <span class="hsan">${esc(r.san)}</span><span class="hbar"><i style="width:${Math.max(0.5, r.p * 100)}%"></i></span>
      <span class="hp">${pctP(r.p)}</span>${marks}</div>`;
  };
  const top = rows.filter((r) => !r.extra), extra = rows.filter((r) => r.extra);
  let html = `<details class="human leela" data-keep="leela"${opened.leela ? " open" : ""}><summary><h3>A strong player's first impression</h3></summary><p class="small muted">From Leela, a chess network, before it calculates anything.</p>
    ${top.map(row).join("")}${extra.length ? `<div class="hsep">…</div>${extra.map(row).join("")}` : ""}`;
  if (lz.ladder) {
    html += `<div class="small lz-ladder-title">Leela's choice as it calculates more</div><div class="lz-ladder">
      ${lz.ladder.map((s) => `<div class="lz-step ${s.ok ? "ok" : "no"}" title="${s.ok ? "a good move" : "not a good move"} (Stockfish)">
        <span class="muted">${s.nodes === 1 ? "at once" : `after ${s.nodes.toLocaleString()} positions`}</span>
        <b>${esc(sanOf(p, s.best))}</b><span class="lz-mark">${s.ok ? "✓" : "✗"}</span></div>`).join('<span class="lz-arrow">→</span>')}
    </div>`;
  }
  return `${html}</details>`;
}
const binOf = (elo) => (elo < 1100 ? "<1100" : elo >= 2000 ? "2000+" : String(Math.floor(elo / 100) * 100));

function barsHtml(p, top) {
  // Top moves at that rating, plus the move played and the engine's best if they fall outside the top.
  const rows = top.slice();
  const extra = [];
  for (const [uci, san] of [[p.uci, p.san], [p.best.uci, p.best.san]]) {
    if (!rows.some((r) => r.uci === uci) && !extra.some((r) => r.uci === uci)) {
      const known = humanProb(p, uci);
      extra.push({ uci, san, p: known });
    }
  }
  const goodSet = new Set((p.human.good || []).map((g) => g.uci));
  const row = (r) => {
    const isBest = r.uci === p.best.uci, isGood = !isBest && goodSet.has(r.uci);
    const marks = [r.uci === p.uci ? '<span class="hm played">played</span>' : "",
      isBest ? '<span class="hm best">engine best</span>' : "", isGood ? '<span class="hm best">also good</span>' : ""].join("");
    return `<div class="hrow${r.uci === p.uci ? " is-played" : ""}${isBest || isGood ? " is-best" : ""}">
      <span class="hsan">${esc(r.san)}</span><span class="hbar"><i style="width:${Math.max(0.5, (r.p ?? 0) * 100)}%"></i></span>
      <span class="hp">${r.p == null ? "?" : pctP(r.p)}</span>${marks}</div>`;
  };
  return rows.map(row).join("") + (extra.length ? `<div class="hsep">…</div>${extra.map(row).join("")}` : "");
}

function humanProb(p, uci) {
  // Probabilities stored for the mover's own rating; unknown at a picked rating unless in the top list.
  if (humanPick != null) return null;
  if (uci === p.uci) return p.human.p_played;
  if (uci === p.best.uci) return p.human.p_best;
  return null;
}

async function loadPicked(p) {
  const fen = review.positions[cur - 1].fen;
  const oppo = meta[p.color === "white" ? "black_elo" : "white_elo"] || humanPick;
  const kind = review.human ? review.human.kind : "rapid";
  const key = `${fen}|${humanPick}|${oppo}|${kind}`;
  if (!humanCache.has(key)) {
    const q = new URLSearchParams({ fen, elo: humanPick, oppo, kind });
    humanCache.set(key, api(`/api/human?${q}`).catch((e) => ({ error: e.message })));
  }
  const data = await humanCache.get(key);
  if (!$("#hbars") || review.plies[cur - 1] !== p) return; // moved on meanwhile
  $("#hbars").innerHTML = data.error ? `<p class="err small">${esc(data.error)}</p>` : barsHtml(p, data.top);
}

$("#panel").addEventListener("change", (e) => {
  if (e.target.id !== "h-elo") return;
  humanPick = e.target.value === "" ? null : Number(e.target.value);
  renderPanel();
});

function mistakeList() {
  const items = review.plies.map((p, i) => ({ p, i })).filter(({ p }) => isMine(p) && BAD.has(p.classification));
  if (!items.length) return `<p class="muted">No inaccuracies, mistakes or blunders${userColor() ? " by you" : ""}. Nice.</p>`;
  return `<h3>${userColor() ? "Your" : "All"} inaccuracies, mistakes and blunders</h3><ul class="moments">${items.map(({ p, i }) =>
    `<li><a href="#" data-pos="${i + 1}"><span class="badge cls-${p.classification}">${LABEL[p.classification]}</span> ${esc(moveLabel(p))}</a>
      <span class="muted">${pct(p.win_before)} to ${pct(p.win_after)}</span>
      ${(p.motifs || []).filter((m) => m.side === "allowed").slice(0, 1).map((m) => `${key(MOTIF[m.tag] || m.tag, "", "tactic")}`).join("")}
      ${(p.positional || []).filter((f) => f.side === "allowed" && f.tag !== "structure").slice(0, 1).map((f) => `${key(POSITIONAL[f.tag], POSITIONAL_HELP[f.tag])}`).join("")}
      ${(p.human ? p.human.tags : []).map((t) => key(HUMAN_TAG[t])).join("")}
      ${(p.leela && p.leela.tags ? p.leela.tags : []).filter((t) => LEELA_HELP[t]).map((t) => key(LEELA_TAG[t], LEELA_HELP[t])).join("")}
      ${(p.mode_tags || []).map((t) => key(MODE_TAG[t] || t, MODE_TAG_HELP[t])).join("")}</li>`).join("")}</ul>`;
}

$("#panel").addEventListener("toggle", (e) => { if (e.target.dataset.keep) opened[e.target.dataset.keep] = e.target.open; }, true);
$("#panel").addEventListener("click", (e) => {
  const b = e.target.closest("[data-pos], [data-kind], [data-act], [data-point], [data-tab]");
  if (!b) return;
  const d = b.dataset;
  if (d.pos) { e.preventDefault(); leave(); return go(Number(d.pos)); }
  if (d.tab) return setTab(d.tab);
  if (d.point) return jumpPoint(Number(d.point));
  if (d.act) return act(d.act);
  const p = review.plies[cur - 1];
  const line = d.kind === "best" ? p.best : d.kind === "reply" ? p.reply : d.kind === "practical" ? p.practical : altsOf(p)[Number(d.idx)];
  const label = d.kind === "reply" ? `Best answer to ${p.san}` : `${line.san} instead of ${p.san}`;
  const v = d.kind === "reply" ? { items: line.line, baseFen: review.positions[cur].fen, baseLast: p.uci, idx: 0, eval: line.eval, label } : lineBefore(cur - 1, line.line, line.eval, label);
  v.idx = Number(d.k) || 0;
  playLine(v, !d.k);
});

// ------------------------------------------------------------------ navigation

function setTab(to) {
  leave();
  if (to === "points" && points.length && !point()) { // the turning point you are at, or the next one
    cur = (points.find((t) => t.index + 1 >= cur) || points[points.length - 1]).index + 1;
  }
  tab = to;
  render();
}
$("#tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-tab]"); if (b) setTab(b.dataset.tab); });

function go(pos) {
  cur = Math.max(0, Math.min(review.positions.length - 1, pos));
  render();
}

function step(d) {
  clearInterval(playing);
  if (variation) {
    variation.idx = Math.max(0, Math.min(variation.items.length, variation.idx + d));
    return render();
  }
  if (tab === "points" && points.length) return jumpPoint(d);
  go(cur + d);
}

function ends(last) {
  if (variation) { clearInterval(playing); variation.idx = last ? variation.items.length : 0; return render(); }
  if (tab === "points") return setTab(tab);
  go(last ? review.positions.length - 1 : 0);
}

function jumpMistake(dir) {
  if (review.bare) return;
  const plies = review.plies;
  for (let i = cur - 1 + dir; i >= 0 && i < plies.length; i += dir) {
    if (isMine(plies[i]) && BAD.has(plies[i].classification)) { leave(); if (tab === "points") tab = "moves"; return go(i + 1); }
  }
}

document.addEventListener("click", (e) => {
  if (!e.target.closest("#more")) $("#more").open = false;
  const b = e.target.closest("[data-nav]");
  if (!b || !review) return;
  ({ first: () => ends(false), prev: () => step(-1), next: () => step(1), last: () => ends(true),
     flip: () => { flip = !flip; render(); }, mistake: () => jumpMistake(1) })[b.dataset.nav]();
});
$("#arrows").addEventListener("change", () => review && render());

document.addEventListener("keydown", (e) => {
  if (!review || ["INPUT", "SELECT"].includes(e.target.tagName) || e.ctrlKey || e.metaKey || e.altKey) return;
  const f = { ArrowRight: () => step(1), ArrowLeft: () => step(-1), Home: () => ends(false), End: () => ends(true),
    Escape: () => { $("#more").open = false; leave(); render(); }, n: () => jumpMistake(1), p: () => jumpMistake(-1), f: () => { flip = !flip; render(); } }[e.key];
  if (!f) return;
  f();
  e.preventDefault();
});

load().catch((e) => { $("#title").textContent = "This game couldn't be loaded"; $("#sub").textContent = e.message; });
