// The start page: one position from your last games to solve on the board, today's plan, and your last games.
let cur = null;      // the position being solved
let board = null;
const skipped = [];

function gameCard(g) {
  const st = g.story, res = outcome(g);
  return `<a class="op-card" href="/game/${encodeURIComponent(g.id)}"><div class="row between"><b class="who">vs ${esc(oppName(g))}</b><b class="${resClass(g)}">${esc(res)}</b></div>
    <p>${st ? esc(st.title) : "Not analysed yet"}</p>${st ? ribbon(st.wins, { h: 44, pins: st.point ? [st.point.index] : [] }) : ""}</a>`;
}

function planHtml(d) {
  const next = d.plan.findIndex((s) => !s.done);
  const rows = d.plan.map((s, i) => `<a class="step${s.done ? " done" : i === next ? " next" : ""}" href="${esc(s.href)}">
    <span class="num">${s.done ? "✓" : i + 1}</span><span><b>${esc(s.title)}</b><small>${esc(s.text)}</small></span><span class="muted small">${esc(s.amount)}</span></a>`).join("");
  if (!d.plan.length) return `<h2>Today's plan</h2><p class="muted">It fills up once a few of your games are analysed.</p>
    <p class="note"><a class="act-text" href="/openings">Start with the opening course</a></p>`;
  return `<h2>Today's plan</h2>${rows}<p class="note muted small">${next < 0 ? "All done for today. More practice is always there."
    : "Openings and exercises share this one list."}</p>
    <a class="btn${next < 0 ? " ghost" : ""}" href="/practice${next < 0 ? "" : "#today"}">${next < 0 ? "Practise more" : `Start: ${plural(d.left, "exercise")}`}</a>`;
}

async function load() {
  let d;
  try {
    d = await api(`/api/today?${learnQ()}&skip=${encodeURIComponent(skipped.join(","))}`);
  } catch (e) {
    $("#body").innerHTML = `<p class="err">${esc(e.message)}</p>`;
    return;
  }
  if (!d.total) return noGames(d);
  $("#title").textContent = d.position ? "One thing first" : "Today";
  $("#body").innerHTML = `<div class="today-top"><section class="op-card moment" id="moment"></section><aside class="op-card plan" id="plan">${planHtml(d)}</aside></div>
    <div class="row between last-head"><h2>Your last games</h2><span class="links">${d.unreviewed ? `<a class="linkbtn" href="/games#new">${plural(d.unreviewed, "game")} not analysed yet</a>` : ""}<a class="linkbtn" href="/games#get">Get new games</a><a class="linkbtn" href="/games">All games</a></span></div>
    <div class="last">${d.games.map(gameCard).join("")}</div>`;
  if (d.position) pose(d.position);
  else $("#moment").innerHTML = `<div class="text"><h2>${d.unreviewed === d.total ? "Analyse your games first" : "Nothing left to fix in your last games"}</h2>
    <p class="muted">${d.unreviewed ? `${plural(d.unreviewed, "game")} not analysed yet. Analysing them finds new moments to practise.` : "New games bring new moments. Your plan has more."}</p>
    <div class="btns"><a class="btn" href="/games${d.unreviewed ? "#new" : "#get"}">${d.unreviewed ? "Analyse games" : "Get new games"}</a></div></div>`;
}

// You only wanted the openings: the plan works without games, and they can still come later.
function noGames(d) {
  $("#title").textContent = "Today";
  $("#body").innerHTML = `<div class="today-top"><section class="op-card empty"><h2>Bring in your games any time</h2>
      <p>Chess Review finds the moves that decided your games on Chess.com or Lichess, and turns them into practice.</p>
      <div class="btns"><button class="btn" id="bring">Get my games</button></div></section><aside class="op-card plan" id="plan">${planHtml(d)}</aside></div>`;
  $("#bring").addEventListener("click", async () => Welcome.form(await Setup.get()));
}

const RESULT = { Won: "win", Lost: "loss", Draw: "draw" };
function pose(p) {
  const it = p.item, side = it.turn === "white" ? "White" : "Black";
  cur = { it, step: 0, fen: it.fen, legal: it.legal, last: null, check: it.check, hints: 0, failed: false, recorded: false, done: false };
  $("#moment").innerHTML = `<div class="op-board" id="board"></div><div class="text">
    <span class="muted small">From your ${RESULT[outcome(p.game)] || "game"} against ${esc(oppName(p.game))}${p.game.end_time ? `, ${dayText(p.game.end_time)}` : ""}</span>
    <h2>${esc(it.headline)}</h2>
    <p class="muted">You played ${esc(it.played_san)}, and your winning chances went from ${Math.round(it.win)}% to ${Math.round(it.win_after)}%.</p>
    <p><b>${side} to move.</b> Play it on the board.</p><div id="feedback" role="status"></div><span class="fill"></span>
    <div class="btns" id="acts"><button class="btn" id="hint">Give me a hint</button></div>
    <button class="linkbtn small" id="skip" style="align-self:flex-start">Skip, show another one</button></div>`;
  boards.length = 0;
  board = new Board($("#board"), play);
  board.setFlip(it.turn === "black");
  draw();
  $("#hint").addEventListener("click", hint);
  $("#skip").addEventListener("click", () => { skipped.push(it.id); load(); });
}

function draw(fen = cur.fen, last = cur.last, check = cur.check) {
  board.setFen(fen, last, check);
  board.setMovable(!cur.done && !cur.busy && fen === cur.fen ? cur.it.turn[0] : null, cur.legal);
}

function say(html, cls = "") {
  $("#feedback").className = cls;
  $("#feedback").innerHTML = html;
}

function record(ok) {
  if (cur.recorded) return;
  cur.recorded = true;
  return api("/api/train/result", { id: cur.it.id, ok }).then(async () => {
    const d = await api(`/api/today?${learnQ()}`);
    $("#plan").innerHTML = planHtml(d); // the first step is done now
  }).catch((e) => console.warn(e));
}

async function play(uci) {
  const c = cur;
  c.busy = true;
  board.marks = {};
  board.setArrows([]);
  let res;
  try {
    res = await api("/api/train/move", { id: c.it.id, step: c.step, uci });
  } catch (e) {
    c.busy = false;
    say(esc(e.message), "no");
    return draw();
  }
  if (cur !== c) return;
  c.busy = false;
  if (res.illegal) return draw();
  if (!res.ok) {
    c.failed = true;
    c.busy = true;
    board.marks = { [uci.slice(2, 4)]: "wrong" };
    draw(res.fen_after_move, uci, res.check_after_move);
    say(`<b>${esc(res.san)} isn't it.</b>${res.refutation ? ` ${esc(res.refutation.san)} is the answer to it.` : ""} Try again.`, "no");
    setTimeout(() => { if (cur !== c) return; c.busy = false; board.marks = {}; draw(); }, 1300);
    return;
  }
  if (!res.done) {
    c.busy = true;
    draw(res.fen_after_move, uci, res.check_after_move);
    say(`<b>${esc(res.san)} is right.</b> ${esc(res.reply.san)} is the reply. Keep going.`, "ok");
    setTimeout(() => {
      if (cur !== c) return;
      Object.assign(c, { step: c.step + 1, fen: res.fen, last: res.reply.uci, legal: res.legal, check: res.check, busy: false });
      c.it.hint = res.hint;
      draw();
    }, 600);
    return;
  }
  c.done = true;
  draw(res.fen_after_move, uci, res.check_after_move);
  finish(`<b>${esc(res.san)} ${res.alt ? "works too" : "is it"}.</b> ${why(res.reveal)}`, !c.failed && !c.hints);
}

// For a blunder check the explanation is about the move you played, for the rest about the right one.
function why(rv) {
  const text = ((rv && rv.explain) || [])[0];
  if (!text) return "";
  return esc(cur.it.kind === "safety" && !text.startsWith(cur.it.played_san) ? `After ${cur.it.played_san} in the game: ${text}` : text) + (/[.!?]$/.test(text) ? "" : ".");
}

function finish(html, ok) {
  say(html, "ok");
  record(ok);
  $("#skip").hidden = true;
  $("#acts").innerHTML = `<a class="btn" href="/practice#today">Go on with the plan</a><a class="btn ghost" href="/game/${encodeURIComponent(cur.it.game_id)}#ply=${cur.it.ply}">See the game</a>`;
}

async function hint() {
  const c = cur;
  c.hints += 1;
  if (c.hints === 1) { say(esc(c.it.question)); $("#hint").textContent = "Which piece?"; return; }
  if (c.hints === 2) {
    board.marks = { [c.it.hint]: "hint" };
    draw();
    say(`The piece on <b>${esc(c.it.hint)}</b> moves.`);
    $("#hint").textContent = "Show me the move";
    return;
  }
  const rv = await api(`/api/train/reveal/${encodeURIComponent(c.it.id)}`);
  c.done = true;
  board.marks = {};
  board.setArrows([{ uci: rv.solution[c.step * 2], color: GREEN }]);
  draw();
  finish(`<b>${esc(rv.solution_san[c.step * 2])} was the move.</b> ${why(rv)} It will come back soon.`, false);
}

async function start() {
  let s;
  try { s = await Setup.get(); } catch (e) { $("#body").innerHTML = `<p class="err">${esc(e.message)}</p>`; return; }
  if (Welcome.wanted(s)) { Welcome.start(s, load); return; }
  Setup.engineCard($("#engine-card"), s);
  $("#body").innerHTML = '<p class="muted">Looking through your last games… (the first time takes a few seconds)</p>';
  load();
}
start();
