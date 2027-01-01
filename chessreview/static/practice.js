// Practice: today's plan, free choice, lessons, and the session (exercises and opening lines on one board).
// Hash routes: #today (what is left of the plan) · #fix #repeat #learn #drill (one step of it) · #theme=TAG ·
//   #traps=white|black|PACK,PACK (ten traps mixed) · #kind=safety · #group=OPENING (all three also take &item=ID to begin with) · #item=ID · #lesson=THEME
"use strict";
const FREE = 10;     // a free session comes in rounds of this many
const CLASS_LABEL = { great: "a great move", best: "the best move", excellent: "an excellent move", good: "a good move",
  inaccuracy: "an inaccuracy", mistake: "a mistake", blunder: "a blunder", forced: "forced" };
const STEP_OF = { fix: "moment", repeat: "repeat", learn: "learn", drill: "drill" };
const hashFor = (kind) => Object.keys(STEP_OF).find((h) => STEP_OF[h] === kind);
const NO_SERVER = "That didn't work. Is the app still running?";

let ov = null;       // /api/train/overview
let session = null;  // { title, queue | free, total, results: [], seen: [] }
let task = null;     // the exercise or line on the board
let after = null;    // what Enter does now

const board = new Board($("#board"), (uci) => { if (task && !task.busy && !task.finished) task.move(uci); });
function onSettings() { if (task) task.draw(); }

const pathText = (path) => path.map((s, i) => (i % 2 === 0 ? `${i / 2 + 1}.${s}` : s)).join(" ");
const moveLabel = (m) => `${m.number}${m.color === "white" ? "." : "..."}${m.san}${m.nags || ""}`;
const gameUrl = (id, ply) => `/game/${encodeURIComponent(id)}${ply ? `#ply=${ply}` : ""}`;
const list = (xs) => `<ul>${xs.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`;
const sideName = (c) => (c === "white" || c === "w" ? "White" : "Black");

function show(id) {
  for (const v of ["landing", "lesson", "session"]) $(`#${v}`).hidden = v !== id;
  document.body.classList.toggle("focus", id === "session");
  window.scrollTo(0, 0);
}

// ================================================================= the landing page

async function landing() {
  show("landing");
  const [q, o] = await Promise.all([api(`/api/practice/queue?${learnQ()}`), api("/api/train/overview")]);
  ov = o;
  renderPlan(q);
  renderChoose();
}

function renderPlan({ plan, queue }) {
  const cur = plan.findIndex((s) => !s.done);
  const steps = plan.map((s, i) => {
    const inner = `<span class="n">${s.done ? "✓" : i + 1}</span><span class="grow"><b>${esc(s.title)}</b><small>${esc(s.text)}</small></span><span class="amount">${esc(s.amount)}</span>`;
    return s.done ? `<div class="step done">${inner}</div>` : `<a class="step${i === cur ? " cur" : ""}" href="#${hashFor(s.kind)}">${inner}</a>`;
  }).join("");
  const total = ov.safety.total + ov.themes.reduce((a, t) => a + t.counts.total, 0) + ov.openings.reduce((a, g) => a + g.counts.total, 0);
  const again = ov.recommendations.find((r) => r.kind !== "opening");
  $("#plan").innerHTML = `<section class="op-card${queue.length ? " first" : ""}">
      <h2>${!plan.length ? "Nothing to practise yet" : queue.length ? "Today's plan" : "Done for today"}</h2>
      ${!plan.length ? '<p class="muted">Exercises come from your own games.</p>' : ""}
      ${plan.length && !queue.length ? '<p class="muted">Everything in the plan is done. You can keep going if you like.</p>' : ""}${steps}
      ${queue.length ? `<div class="btns"><a class="btn" href="#today">Start today's practice (${queue.length})</a></div>`
        : plan.length && again ? `<div class="btns"><a class="btn" href="${recHash(again)}">Keep going: ${esc(again.title.split(":")[0].toLowerCase())}</a><a class="btn ghost" href="/openings">Openings</a></div>` : ""}</section>
    ${!ov.games ? `<section class="op-card"><h2>Practice from your own games</h2><p class="muted">Once your games are here, their missed forks and lost pieces come back as exercises.</p>
      <div class="btns"><a class="btn${queue.length ? " ghost" : ""}" href="/#welcome">Get my games</a></div></section>` : `<section class="op-card"><h2>So far</h2><div class="facts">
      <div><b>${ov.done_today}</b><span>done today</span></div><div><b>${ov.learned}</b><span>learned (right 3 times in a row)</span></div>
      <div><b>${ov.mine.total}</b><span>tactics you missed in your games</span></div><div><b>${total}</b><span>exercises from ${plural(ov.games, "game")}</span></div></div>
      <p class="muted small" style="margin-top:18px">Right answers come back after a few days, wrong ones sooner.</p></section>`}`;
}

function recHash(r) {
  if (r.kind === "safety") return "#kind=safety";
  return r.kind === "opening" ? `#group=${encodeURIComponent(r.group)}` : `#theme=${encodeURIComponent(r.theme)}`;
}

function countsLine(c) {
  return [plural(c.total, "exercise"), c.due ? `${c.due} to repeat` : "", c.learned ? `${c.learned} learned` : ""].filter(Boolean).join(", ");
}

const actions = (hash, lesson, quiet = "") => `<div class="acts">${lesson && ov.lessons[lesson] ? `<a class="${quiet ? "linkbtn small" : "btn ghost sm"}" href="#lesson=${esc(lesson)}">Lesson</a>` : ""}
  <a class="btn sm${quiet}" href="${esc(hash)}">Practise</a></div>`;

function renderChoose() {
  const recs = ov.recommendations.map((r) => `<div class="rec"><div class="grow"><h3>${esc(r.title)}</h3><p class="why">${esc(r.why)}</p>
      <p class="muted small">${countsLine(r.count)}</p></div>${actions(recHash(r), r.lesson)}</div>`);
  const themes = [{ tag: "safety", label: "Blunder check", counts: ov.safety }, { tag: "mine", label: "Tactics you missed", counts: ov.mine }, ...ov.themes]
    .filter((t) => t.counts.total).map((t) => `<div class="theme"><h3>${esc(t.label)}</h3><p class="muted small">${countsLine(t.counts)}</p>
      <div class="meter" title="${t.counts.learned} of ${t.counts.total} learned"><i style="width:${100 * t.counts.learned / t.counts.total}%"></i></div>
      ${actions(t.tag === "safety" ? "#kind=safety" : `#theme=${t.tag}`, t.tag, " ghost")}</div>`).join("");
  const spare = Object.entries(ov.lessons).filter(([tag]) => tag !== "safety" && !ov.themes.some((t) => t.tag === tag && t.counts.total));
  if (!ov.games) {
    $("#choose").innerHTML = `<h2>Read a lesson</h2><div class="themes">${spare.map(([k, v]) => `<div class="theme"><h3>${esc(v)}</h3><div class="acts"><a class="btn ghost sm" href="#lesson=${esc(k)}">Lesson</a></div></div>`).join("")}</div>`;
    return;
  }
  $("#choose").innerHTML = `<h2>Choose yourself</h2>
    ${recs.length ? `<section class="op-card">${recs.slice(0, 3).join("")}${recs.length > 3 ? `<details><summary>${plural(recs.length - 3, "more suggestion")}</summary><div class="in">${recs.slice(3).join("")}</div></details>` : ""}</section>` : ""}
    <h2>By theme</h2><div class="themes">${themes || '<p class="muted">Analyse some games first.</p>'}</div>
    ${spare.length ? `<p class="muted small" style="margin-top:14px">Lessons without exercises yet: ${spare.map(([k, v]) => `<a class="linkbtn" href="#lesson=${esc(k)}">${esc(v)}</a>`).join(", ")}</p>` : ""}
    <h2>Your openings</h2><section class="op-card">
      ${ov.advice.length ? `<ul class="advice">${ov.advice.map((a) => `<li>${esc(a.text)}</li>`).join("")}</ul>` : ""}
      ${ov.openings.map(openingCard).join("") || '<p class="muted">Not enough games in one opening yet.</p>'}
      <p class="muted small" style="margin-top:12px">Positions that your opening courses teach are practised in <a class="linkbtn" href="/openings">Openings</a>.</p></section>`;
}

function openingCard(g) {
  const leakAt = new Map(g.leaks.map((l) => [pathText(l.path), l]));
  const sans = g.main_line.map((x) => x.san);
  const line = g.main_line.map((m, i) => {
    const leak = leakAt.get(pathText(sans.slice(0, i)));
    const num = i % 2 === 0 ? `${i / 2 + 1}.` : "";
    return leak && leak.main_san === m.san ? `${num}<span class="leak">${esc(m.san)}</span>` : num + esc(m.san);
  }).join(" ");
  const leaks = g.leaks.length ? `<div class="scroll"><table><thead><tr><th>After</th><th>You usually play</th><th class="num">Times here</th>
      <th class="num">Costs</th><th>Better</th></tr></thead><tbody>${g.leaks.map((l) => `<tr><td>${esc(pathText(l.path)) || "the start"}</td>
      <td>${esc(l.main_san)}</td><td class="num">${l.seen}</td><td class="num">${Math.round(l.mean_loss * 100)}%</td><td>${esc(l.good_san.slice(0, 4).join(", "))}</td></tr>`).join("")}
      </tbody></table></div>` : '<p class="muted">No costly habits found here.</p>';
  const guide = g.guide ? `<details><summary>${esc(g.guide.title)}: ideas and plans</summary><div class="in"><p>${esc(g.guide.idea)}</p><h3>Plans</h3>${list(g.guide.plans)}
      <h3>Watch out</h3>${list(g.guide.watch)}</div></details>` : "";
  return `<details class="opening"><summary>${esc(g.key)}<span>as ${sideName(g.color)}, ${plural(g.games, "game")}, you score ${g.score}%</span>
      ${g.counts.total ? `<span>${plural(g.counts.total, "position")} to improve</span>` : ""}</summary><div class="in">
      <p class="muted small">Won ${g.wins}, drew ${g.draws}, lost ${g.losses}</p>
      <p class="main-line">What usually happens: ${line || "it varies"}</p>${leaks}
      ${g.counts.total ? `<div class="btns"><a class="btn sm" href="#group=${encodeURIComponent(g.key)}">Practise these</a></div>` : ""}${guide}</div></details>`;
}

// ================================================================= lessons

async function lesson(tag) {
  const L = await api(`/api/train/lesson/${encodeURIComponent(tag)}`);
  const base = L.kind === "safety" ? "kind=safety" : `theme=${encodeURIComponent(tag)}`;
  const about = (e) => (L.kind === "safety" ? "Your move allowed this" : !e.mine ? "Your opponent's chance" : e.solved_in_game ? "You found this" : "You missed this");
  $("#lesson").innerHTML = `<p style="margin-bottom:14px"><a class="linkbtn" href="#">Back to Practice</a></p>
    <article class="op-card lesson-card"><h1>${esc(L.title)}</h1><p class="lead" style="margin-top:12px">${esc(L.what)}</p>
      <div class="two"><div><h3>How to spot it</h3>${list(L.spot)}</div><div><h3>How to use it</h3>${list(L.use)}</div></div>
      <h3>Checklist</h3><div class="checklist">${L.checklist.map((c, i) => `<span><b>${i + 1}</b> ${esc(c)}</span>`).join("")}</div>
      ${L.examples.length ? `<h3>From your games</h3><div class="examples">${L.examples.map((e) => `<a class="example" href="#${base}&item=${encodeURIComponent(e.id)}">
        <small>${about(e)}, move ${e.move_number} against ${esc(e.opponent || "?")}</small>${esc(e.text)}</a>`).join("")}</div>` : ""}
      <div class="btns" style="margin-top:26px"><a class="btn" href="#${base}">Practise this</a></div></article>`;
  show("lesson");
}

// ================================================================= the session

function begin(s) {
  session = { results: [], seen: [], pos: 0, ...s };
  task = null;
  after = null;
  show("session");
  $("#end").hidden = true;
  $("#work").hidden = false;
  $("#panel").innerHTML = '<p class="muted">Loading…</p>';
  return nextTask();
}

function renderTop() {
  const { total, pos, results } = session;
  $("#segs").innerHTML = Array.from({ length: total }, (_, i) => `<i class="${results[i] ? results[i].how : i === pos ? "cur" : ""}"></i>`).join("");
  $("#segs").setAttribute("aria-label", `${results.length} of ${total} done`);
  $("#count").textContent = pos < total ? `${pos + 1} of ${total}` : "Done";
}

async function nextTask() {
  const s = session;
  after = null;
  task = null;
  s.pos = s.results.length;
  renderTop();
  if (s.pos >= s.total) return endSession();
  try {
    let entry = s.queue ? s.queue[s.pos] : null;
    let item = null;
    if (!entry && s.first && !s.seen.length) entry = { type: "exercise", id: s.first };
    if (entry && entry.type !== "exercise") {
      const line = await api(`/api/course/${entry.course}/line/${encodeURIComponent(entry.line)}?${learnQ()}`);
      if (session === s) startLine(line, entry.type === "learn");
      return;
    }
    if (entry) item = (await api(`/api/train/item/${encodeURIComponent(entry.id)}`)).item;
    else item = (await api(`/api/train/next?${new URLSearchParams({ ...s.free, exclude: s.seen.join(",") })}`)).item;
    if (session !== s) return;
    if (!item) return endSession(true);
    s.seen.push(item.id);
    startExercise(item, entry && entry.step === "drill" ? entry.step_title : s.label);
  } catch (e) {
    if (session !== s) return;
    $("#panel").innerHTML = `<div class="fb bad">${NO_SERVER}</div><div class="btns"><button class="btn" id="again">Try again</button></div>`;
    $("#again").onclick = nextTask;
  }
}

// how: ok (right first try), helped (with a hint), miss
function finished(how, title, link) {
  session.results.push({ how, title, link });
  renderTop();
  after = nextTask;
}

const nextButton = () => {
  const last = session.results.length >= session.total;
  return `<div class="btns"><button class="btn" data-after>${last ? "Finish" : "Next"}</button></div>`;
};

function endSession(empty = false) {
  const s = session, r = s.results, n = r.length;
  after = null;
  task = null;
  $("#work").hidden = true;
  $("#count").textContent = "";
  const ok = r.filter((x) => x.how === "ok").length;
  const more = s.free && !empty;
  const title = !n ? "Nothing left here for now" : s.today ? "Done for today" : ok === n ? "All right the first time" : "Round finished";
  const text = !n ? "Right answers come back after a few days, wrong ones in a few minutes."
    : `You got ${ok} of ${n} right the first time.${ok < n ? " The others come back soon." : ""}${empty ? " That was everything in this set." : ""}`;
  const mark = { ok: ["✓", "good-text", "right first time"], helped: ["✓", "warn-text", "with a hint"], miss: ["✗", "bad-text", "missed"] };
  $("#end").innerHTML = `<h1>${title}</h1><p>${text}</p>
    ${n ? `<div class="list">${r.map((x) => `<div><b class="${mark[x.how][1]}">${mark[x.how][0]}</b><span>${esc(x.title)}<br><span class="muted small">${mark[x.how][2]}</span></span>${
      x.link ? `<a class="linkbtn" href="${esc(x.link[0])}">${esc(x.link[1])}</a>` : ""}</div>`).join("")}</div>` : ""}
    <div class="btns">${more ? `<button class="btn" data-more>${FREE} more</button>` : s.more && n ? `<a class="btn" href="${esc(s.more)}">${s.again || "More of the same"}</a>` : ""}
      <a class="btn${more || (s.more && n) ? " ghost" : ""}" href="/">Back to Today</a><a class="btn ghost" href="#">Choose something else</a></div>`;
  $("#end").hidden = false;
  window.scrollTo(0, 0);
}

// ----------------------------------------------------------------- an exercise

function startExercise(it, label) {
  const side = sideName(it.turn);
  const t = task = { it, step: 0, fen: it.fen, legal: it.legal, hintSq: it.hint, check: it.check, last: null, marks: {}, arrows: [],
    asked: false, hinted: false, failed: false, recorded: false, finished: false, busy: false, fb: "" };
  const who = it.kind === "opening" ? `You've had this position ${plural(it.seen, "time")}`
    : `${label ? `${label}, from` : "From"} your game against ${it.opponent || "?"}, ${dayText(it.end_time)}`;
  let text;
  if (it.kind === "opening") text = `After ${pathText(it.path) || "the start"}: what is the best move?`;
  else if (!it.mine) text = "This was your opponent's chance. Take their side of the board.";
  else if (it.solved_in_game) text = "You saw it in the game. Can you find it again?";
  else {
    text = `You played ${it.played_san}`;
    text += it.win != null && it.win_after != null && it.win - it.win_after >= 5
      ? ` and your winning chances fell from ${Math.round(it.win)}% to ${Math.round(it.win_after)}%.` : " in the game.";
  }
  const todo = it.mate ? `, mate in ${it.mate}.` : it.steps > 1 ? `, ${it.steps} moves to find.` : ".";

  t.draw = (fen = t.fen, last = t.last, check = t.check) => {
    if (board.flipped !== (it.turn === "black")) board.setFlip(it.turn === "black");
    board.marks = t.marks;
    board.setFen(fen, last, check);
    board.setArrows(t.arrows);
    board.setMovable(!t.finished && !t.busy && fen === t.fen ? it.turn[0] : null, t.legal);
  };
  t.render = () => {
    $("#panel").innerHTML = `<span class="muted small">${esc(who)}</span><h1>${esc(it.headline)}</h1><p class="big">${esc(text)}</p>
      <p class="big"><b>${side} to move</b>${todo}</p>${t.fb}
      <div class="hints"><button data-hint="1" ${t.asked ? "disabled" : ""}>${t.asked ? esc(it.question) : "What should I look for?"}<span>Hint 1</span></button>
        <button data-hint="2" ${t.hinted ? "disabled" : ""}>${t.hinted ? `The ${pieceOn(t)} on ${t.hintSq}` : "Which piece should move?"}<span>${t.hinted ? "Hint 2" : "Comes back sooner"}</span></button>
        <button data-hint="3">Show me the move<span>Counts as missed</span></button></div>
      <p class="muted small">Drag the piece, or click it and then a square.</p>`;
  };
  t.record = (ok) => {
    if (t.recorded) return;
    t.recorded = true;
    api("/api/train/result", { id: it.id, ok }).catch(() => {});
  };
  t.hint = async (n) => {
    if (t.busy) return;
    if (n === 1) t.asked = true;
    if (n === 2) { t.hinted = true; t.marks = { [t.hintSq]: "hint" }; }
    if (n < 3) { t.render(); t.draw(); return; }
    t.busy = true;
    try {
      const rv = await api(`/api/train/reveal/${encodeURIComponent(it.id)}`);
      if (task !== t) return;
      t.failed = true;
      t.marks = {};
      const move = rv.solution[t.step * 2];
      t.arrows = [{ uci: move, color: GREEN }];
      t.end(rv, `<div class="fb"><b>The answer: ${esc(rv.solution_san.slice(t.step * 2).join(" "))}</b></div>`);
      t.draw();
    } catch (e) { t.busy = false; t.fail(); }
  };
  t.fail = () => { t.fb = `<div class="fb bad">${NO_SERVER}</div>`; t.render(); t.draw(); };
  t.move = async (uci) => {
    t.busy = true;
    t.marks = {};
    let res;
    try { res = await api("/api/train/move", { id: it.id, step: t.step, uci }); } catch (e) { if (task === t) { t.busy = false; t.fail(); } return; }
    if (task !== t) return;
    if (res.illegal) { t.busy = false; t.draw(); return; }
    if (res.ok && res.done) {
      t.end(res.reveal || {}, `<div class="fb good"><b>✓ ${esc(res.san)} ${res.alt ? "works too." : "is right."}</b>${t.failed || t.hinted ? " It comes back sooner because you had help." : ""}</div>`);
      t.draw(res.fen_after_move, uci, res.check_after_move);
      return;
    }
    if (res.ok) {
      t.draw(res.fen_after_move, uci, res.check_after_move);
      t.step += 1;
      setTimeout(() => {
        if (task !== t) return;
        Object.assign(t, { fen: res.fen, last: res.reply.uci, legal: res.legal, hintSq: res.hint, check: res.check, busy: false, asked: false,
          fb: `<div class="fb good"><b>✓ ${esc(res.san)}!</b> Your opponent replies ${esc(res.reply.san)}. Now move ${t.step + 1} of ${it.steps}.</div>` });
        t.hintedBefore = t.hintedBefore || t.hinted;
        t.hinted = false;
        t.render();
        t.draw();
      }, 450);
      return;
    }
    t.failed = true;
    t.record(false);
    t.fb = `<div class="fb bad"><b>✗ ${esc(res.san)} isn't it.</b>${res.refutation ? ` ${esc(res.refutation.san)} is a strong answer.` : ""}${
      res.checked ? ` It leaves you at ${Math.round(res.user_win)}%, the best move at ${Math.round(res.expected_win)}%.` : ""} Try again.</div>`;
    t.marks = { [uci.slice(2, 4)]: "wrong" };
    t.render();
    t.draw(res.fen_after_move, uci, res.check_after_move);
    setTimeout(() => { if (task !== t || t.finished) return; t.busy = false; t.marks = {}; t.draw(); }, 1400);
  };
  t.end = (rv, fb) => {
    t.finished = true;
    const helped = t.hinted || t.hintedBefore;
    t.record(!t.failed && !helped);
    const url = it.kind === "opening" ? null : gameUrl(it.game_id, it.ply);
    finished(t.failed ? "miss" : helped ? "helped" : "ok",
      it.kind === "opening" ? `After ${pathText(it.path)}` : `Move ${it.move_number} against ${it.opponent || "?"}`, url && [url, "See the game"]);
    const good = (rv.good_san || []).filter((s) => s !== rv.solution_san[0]);
    const facts = [];
    if (rv.solution_san && (good.length || !t.failed || !fb.includes("The answer"))) facts.push(`<p>Best: <b>${esc(rv.solution_san.join(" "))}</b>${good.length ? ` (also good: ${esc(good.join(", "))})` : ""}</p>`);
    if (it.kind === "safety" && rv.explain) facts.push(`<p class="muted">What happened in the game:</p>${list(rv.explain)}`);
    else if (rv.explain && rv.explain.length) facts.push(list(rv.explain));
    if (it.kind === "opening") {
      facts.push(`<p>You usually play <b>${esc(it.main_san)}</b> here (${plural(it.main_n, "time")}). On average your moves here cost ${Math.round(it.mean_loss * 100)}% winning chances.</p>`);
      if (rv.game_ids) facts.push(`<p class="small">Games: ${rv.game_ids.map((g, i) => `<a class="linkbtn" href="${esc(gameUrl(g))}">${i + 1}</a>`).join(", ")}</p>`);
    } else {
      facts.push(`<p class="muted">In the game, ${it.mine ? "you" : "your opponent"} played ${esc(it.played_san)}, ${CLASS_LABEL[it.played_class] || esc(it.played_class)}.${
        it.maia != null ? ` About ${Math.round(it.maia * 100)}% of players at this rating find a good move here.` : ""}</p>`);
    }
    $("#panel").innerHTML = `<span class="muted small">${esc(who)}</span>${fb}${nextButton()}${facts.join("")}
      ${url ? `<p><a class="linkbtn" href="${esc(url)}">See it in the game</a></p>` : ""}`;
    $("[data-after]").focus({ preventScroll: true });
  };
  t.render();
  t.draw();
}

const PIECES = { K: "king", Q: "queen", R: "rook", B: "bishop", N: "knight", P: "pawn" };
const pieceOn = (t) => PIECES[(parseFen(t.fen)[t.hintSq] || " P")[1]];

// ----------------------------------------------------------------- an opening line
// guided: every move of yours is shown and explained first; afterwards the same line from memory.

function startLine(line, guided) {
  const moves = line.moves;
  const mine = (moves.find((m) => m.mine) || moves[0]).color;
  const them = sideName(mine === "white" ? "black" : "white");
  const start = guided ? (line.chapter.id === "start" ? 0 : line.drill_start) : S.branch ? line.drill_start : 0;
  const t = task = { line, at: start, guided, mistakes: 0, missedAt: -1, hinted: false, showMove: false, wrong: null, lastWrong: null,
    busy: true, finished: false, marks: {}, note: "", arrows: null };
  const toFind = moves.slice(start).filter((m) => m.mine).length;
  const note = (m) => m.comment || m.auto || "";
  // in a drill, leave out the sentences that name the move you have to find next
  const secret = (text, i) => {
    const next = moves[i];
    if (guided || !next || !next.mine) return text;
    const san = next.san.replace(/[+#]$/, "");
    return text.split(/(?<=[.!?:;])\s+/).filter((x) => !x.includes(san)).join(" ");
  };

  t.draw = () => {
    if (t.wrong) return;
    if (board.flipped !== (mine === "black")) board.setFlip(mine === "black");
    const m = moves[t.at], prev = moves[t.at - 1];
    board.marks = t.marks;
    board.setFen(m ? m.fen_before : line.end_fen, prev ? prev.uci : null, !!prev && /[+#]/.test(prev.san));
    const arrow = m && m.mine && !t.busy && (guided || t.showMove);
    board.setArrows(arrow ? [{ uci: m.uci, color: GREEN }] : []);
    board.setMovable(!t.busy && !t.finished && m && m.mine ? mine[0] : null, m ? m.legal : []);
  };
  t.render = () => {
    const m = moves[t.at];
    const n = moves.slice(start, t.at).filter((x) => x.mine).length;
    const where = `${guided ? `New ${what}` : "From memory"}, move ${Math.min(n + 1, toFind)} of ${toFind}`;
    const what = line.trap ? "trap" : "line";
    const plan = line.plan.id !== "main" ? `You are playing ${line.plan.title}. ` : "";
    let html = `<span class="muted small">${where}</span>`;
    if (guided) {
      html += `<h1>${m && m.mine && !t.busy ? `Play ${esc(moveLabel(m))}` : `${them} replies`}</h1>`;
      if (t.at === start && !t.busy) html += `<p class="muted">This ${what} is called ${esc(line.title)}.</p>`;
      html += t.note + (m && m.mine && !t.busy ? `<p class="big">${esc(note(m))}</p><p class="muted small">Play the move with the arrow. You'll try it from memory afterwards.</p>` : "");
    } else {
      html += `<h1>${t.wrong ? line.trap ? "Not the trap's move" : "Not the course move" : m && m.mine && !t.busy ? "Your move" : `${them} replies`}</h1>${
        t.note || `<p class="big">${esc(plan)}${line.trap ? "Set the trap" : "Play the line"} from memory. Its name shows when you finish.</p>`}`;
      if (t.wrong) html += '<div class="btns"><button class="btn" data-retry>Try again</button></div>';
      else if (m && m.mine && !t.busy) {
        html += `<div class="hints"><button data-hint="2" ${t.marks[m.uci.slice(0, 2)] ? "disabled" : ""}>${t.marks[m.uci.slice(0, 2)] ? "Move the marked piece" : "Which piece should move?"}<span>Comes back sooner</span></button>
          <button data-hint="3" ${t.showMove ? "disabled" : ""}>${t.showMove ? `Play ${esc(moveLabel(m))}` : "Show me the move"}<span>Counts as missed</span></button></div>`;
      }
    }
    $("#panel").innerHTML = html;
  };
  t.miss = () => { if (t.missedAt !== t.at) { t.mistakes += 1; t.missedAt = t.at; } };
  t.hint = (n) => {
    if (t.busy) return;
    const m = moves[t.at];
    if (n === 3) { t.miss(); t.showMove = true; } else t.hinted = true;
    t.marks = { [m.uci.slice(0, 2)]: "hint" };
    t.render();
    t.draw();
  };
  t.move = (uci) => {
    const m = moves[t.at];
    if (uci === m.uci) {
      t.at += 1;
      t.showMove = false;
      t.marks = {};
      t.note = guided ? "" : `<div class="fb good"><b>✓ ${esc(moveLabel(m))}</b><p>${esc(secret(note(m), t.at + 1))}</p></div>`;
      t.run();
      return;
    }
    if (guided) {
      t.note = '<div class="fb">Not this time. Follow the arrow.</div>';
      t.render();
      t.draw();
      return;
    }
    const w = t.wrong = t.lastWrong = { at: t.at, counted: t.missedAt !== t.at, uci };
    t.miss();
    t.busy = true;
    t.showMove = false;
    board.marks = { [uci.slice(2, 4)]: "wrong" };
    board.setArrows([]);
    board.setMovable(null, []);
    board.onTap = t.retry;
    t.note = '<p class="muted">Checking why…</p>';
    t.render();
    w.ready = t.explain(w);
  };
  t.explain = async (w) => {
    let r = null;
    try { r = await api(`/api/course/${line.course}/why`, { line: line.id, index: w.at, uci: w.uci }); } catch (e) { /* no Stockfish */ }
    if (r && r.fine && w.counted) { t.mistakes -= 1; if (t.missedAt === w.at) t.missedAt = -1; }
    if (task !== t || t.lastWrong !== w || t.at !== w.at) return; // you have moved on
    const label = r ? `${moves[w.at].number}${mine === "white" ? "." : "..."}${r.san}` : "";
    if (!r) t.note = `<div class="fb bad">The ${line.trap ? "trap" : "course"} plays something else here.</div>`;
    else if (r.other) t.note = `<div class="fb"><b>${esc(label)} sets another trap</b> (${esc(r.other)}), so it doesn't count as a mistake. This one needs a different move.</div>`;
    else if (r.fine) t.note = `<div class="fb"><b>${esc(label)} is fine too</b>, so it doesn't count as a mistake. ${line.trap ? "But this trap needs another move." : "The course plays something else here, so that you only have one move to remember."}</div>`;
    else {
      t.note = `<div class="fb bad"><b>${esc(label)}</b> ${r.loss >= 20 ? "throws the game away." : `is about ${r.loss.toFixed(1)} pawns worse than the ${line.trap ? "trap's" : "course"} move.`}${
        r.reply ? `<p><b>${r.reply.number}${r.reply.color === "white" ? "." : "..."}${esc(r.reply.san)}</b> is the best answer. ${esc(r.reply.text)}</p>` : ""}${
        r.your_games ? `<p>You played it in ${r.your_games.times} of ${r.your_games.of} games here and scored ${r.your_games.score}%.</p>` : ""}</div>`;
    }
    if (t.wrong === w && r && r.reply) board.setArrows([{ uci: r.reply.uci, color: RED }]);
    t.render();
  };
  t.retry = () => {
    if (!t.wrong) return;
    t.wrong = null;
    t.busy = false;
    board.onTap = null;
    t.render();
    t.draw();
  };
  // play the opponent's moves until it is your turn again
  t.run = () => {
    const m = moves[t.at];
    if (!m) return t.end();
    t.busy = !m.mine;
    t.render();
    t.draw();
    if (m.mine) return undefined;
    setTimeout(() => {
      if (task !== t || moves[t.at] !== m) return;
      t.at += 1;
      t.note += `<div class="line-note"><b>${esc(them)} plays ${esc(moveLabel(m))}.</b> ${esc(secret(note(m), t.at))}</div>`;
      t.run();
    }, reduceMotion() ? 50 : 550);
    return undefined;
  };
  t.end = async () => {
    t.finished = true;
    t.busy = false;
    t.draw();
    const about = `${line.summary ? `<p class="big">${esc(line.summary)}</p>` : ""}`;
    if (guided) {
      const go = () => startLine(line, false);
      after = go;
      $("#panel").innerHTML = `<span class="muted small">That's the whole ${line.trap ? "trap" : "line"}</span><h1>${esc(line.title)}</h1>${about}
        <div class="btns"><button class="btn" data-after>Now from memory</button></div>`;
      $("[data-after]").focus({ preventScroll: true });
      return;
    }
    if (t.lastWrong) await t.lastWrong.ready; // it may turn out not to be a mistake
    const ok = !t.mistakes && !t.hinted;
    let saved = true;
    try { await api(`/api/course/${line.course}/result`, { line: line.id, ok }); } catch (e) { saved = false; }
    if (task !== t) return;
    const url = `/openings/${line.course}#line=${encodeURIComponent(line.id)}`;
    finished(t.mistakes ? "miss" : ok ? "ok" : "helped", line.title, [url, "See the line"]);
    $("#panel").innerHTML = `<span class="muted small">${line.trap ? "Trap" : "Line"} finished</span><h1>${esc(line.title)}</h1>
      <div class="fb ${ok ? "good" : "bad"}"><b>${ok ? "✓ No mistakes." : t.mistakes ? `${plural(t.mistakes, "mistake")}.` : "Right, with a hint."}</b> ${
        !saved ? "The result couldn't be saved." : ok ? "It comes back in a few days." : "It comes back in a few minutes."}</div>
      ${nextButton()}${about}<p><a class="linkbtn" href="${esc(url)}">Look at the line again</a></p>`;
    $("[data-after]").focus({ preventScroll: true });
  };
  board.onTap = null;
  t.run();
}

// ================================================================= routes and input

function themeLabel(tag) {
  if (tag === "mine") return "Tactics you missed";
  const t = ov && ov.themes.find((x) => x.tag === tag);
  return t ? t.label : "";
}

async function startPlan(only) {
  const q = await api(`/api/practice/queue?${learnQ()}`);
  const queue = q.queue.filter((x) => !only || x.step === only);
  const drill = [...queue].reverse().find((x) => x.type === "exercise" && x.step === "drill");
  return { queue, total: queue.length, today: !only || queue.length === q.queue.length, drill };
}

// Traps mixed: the due ones first, then new ones, the safest first; shuffled, so that the order gives nothing away
async function trapQueue(which) {
  const ids = which.split(",");
  const rows = (await api("/api/traps")).traps.filter((t) => t.drill && (ids.includes(t.pack) || ids.includes(t.color)));
  const queue = ["due", "new"].flatMap((s) => rows.filter((t) => t.status === s)).slice(0, FREE);
  for (let i = queue.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [queue[i], queue[j]] = [queue[j], queue[i]]; }
  return queue.map((t) => ({ type: "drill", course: t.book, line: t.id }));
}

async function route() {
  const h = new URLSearchParams(location.hash.slice(1));
  const name = location.hash.slice(1);
  session = null;
  task = null;
  after = null;
  board.onTap = null;
  const here = location.hash;
  try {
    if (h.get("lesson")) return await lesson(h.get("lesson"));
    if (name === "today" || STEP_OF[name]) {
      const s = await startPlan(STEP_OF[name]);
      if (location.hash !== here) return undefined;
      if (s.drill) s.more = s.drill.id.startsWith("s:") ? "#kind=safety" : "#theme=mine";
      return await begin(s);
    }
    if (h.get("traps")) {
      const queue = await trapQueue(h.get("traps"));
      if (location.hash !== here) return undefined;
      return await begin({ queue, total: queue.length, more: here, again: "More traps" });
    }
    const group = h.get("group"), theme = h.get("theme"), kind = h.get("kind"), first = h.get("item");
    if (group || theme || kind) {
      if (theme && !ov) ov = await api("/api/train/overview").catch(() => null);
      if (location.hash !== here) return undefined;
      const free = group ? { kind: "opening", group } : theme ? { kind: "tactic", theme } : { kind };
      return await begin({ free, first, total: FREE, label: theme ? themeLabel(theme) : kind === "safety" ? "Blunder check" : "" });
    }
    if (first) return await begin({ queue: [{ type: "exercise", id: first }], total: 1 });
    return await landing();
  } catch (e) {
    show("landing");
    $("#plan").innerHTML = `<p class="err">Couldn't load your exercises: ${esc(e.message)}</p>`;
    return undefined;
  }
}

// go somewhere without leaving a bare # behind; the back button then returns to the session
function go(hash) {
  if (hash === location.hash || (hash === "#" && !location.hash)) { route(); return; }
  history.pushState(null, "", hash === "#" ? location.pathname : hash);
  route();
}

window.addEventListener("popstate", route);
document.addEventListener("click", (e) => {
  const a = e.target.closest('a[href^="#"]');
  if (a && !e.ctrlKey && !e.metaKey && !e.shiftKey) { e.preventDefault(); go(a.getAttribute("href")); return; }
  const h = e.target.closest("[data-hint]");
  if (h && task) { task.hint(Number(h.dataset.hint)); return; }
  if (e.target.closest("[data-retry]") && task) { task.retry(); return; }
  if (e.target.closest("[data-more]")) { begin({ ...session, first: null, results: [], pos: 0 }); return; }
  if (e.target.closest("[data-after]") && after) after();
});
$("#close").addEventListener("click", () => go("#"));
document.addEventListener("keydown", (e) => {
  if ($("#session").hidden) return;
  if (e.key === "Escape") { go("#"); return; }
  if ((e.key === "Enter" || e.key === "ArrowRight") && after && !(e.key === "Enter" && e.target.closest("a, .s-close"))) { e.preventDefault(); after(); }
});

route();
