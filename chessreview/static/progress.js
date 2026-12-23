// Progress page: renders /api/patterns. You next to your opponents everywhere.
const fmt = (v, d = 1) => (v === null || v === undefined ? "–" : Number(v).toFixed(d));
const clock = (s) => (s === null || s === undefined ? "–" : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`);
const day = (t) => (t ? new Date(t * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" }) : "");
const PHASES = { opening: "Opening (moves 1–12)", middlegame: "Middlegame", endgame: "Endgame" };

const NAMES = {
  hanging: "Pieces left hanging", fork: "Forks", pin: "Pins", skewer: "Skewers", discovered: "Discovered attacks",
  "mate-threat": "Mate threats", "back-rank": "Back-rank threats", "free-capture": "Free material",
  sacrifice: "Sacrifices", trapped: "Trapped pieces",
  "king-safety": "King safety", "king-attack": "King attack", structure: "Pawn structure",
  development: "Development", activity: "Piece activity",
  "easy-miss": "Easy misses", hard: "Hard to find", natural: "Natural mistakes", unusual: "Unusual mistakes",
  "strong-find": "Strong finds",
};

// ---------------------------------------------------------------- filters

const LS = "patterns-filters";
const CLASSES = { bullet: "Bullet", blitz: "Blitz", rapid: "Rapid", daily: "Daily" };
const LAST = [20, 50, 100, 300];
let F = {};
try { F = JSON.parse(localStorage.getItem(LS) || "{}"); } catch (e) { /* defaults */ }
let classes = {}; // how many analysed games there are per time control
let loading = 0;

const query = (tc, last) => `/api/patterns?${new URLSearchParams({ time_class: tc, ...(last ? { last } : {}) })}`;

function drawFilters() {
  const kinds = Object.keys(CLASSES).filter((k) => classes[k]);
  const all = Object.values(classes).reduce((a, b) => a + b, 0);
  const total = F.tc === "all" ? all : classes[F.tc];
  const chip = (key, value, text) => `<button class="chip${String(F[key]) === String(value) ? " on" : ""}" aria-pressed="${String(F[key]) === String(value)}" data-key="${key}" data-value="${value}">${text}</button>`;
  $("#filters").innerHTML = `<div class="chips" role="group" aria-label="Time control">${kinds.map((k) => chip("tc", k, CLASSES[k])).join("")}${
    kinds.length > 1 ? chip("tc", "all", "Every speed") : ""}</div>
    <div class="chips" role="group" aria-label="How many games">${LAST.filter((n) => n < total).map((n) => chip("last", n, `Last ${n}`)).join("")}${
    chip("last", "", total === 1 ? "1 game" : `All ${total} games`)}</div>`;
}

async function load() {
  const mine = ++loading;
  $("#msg").textContent = "Loading… (the first time after an update takes up to a minute)";
  try {
    classes = (await api(query("all"))).classes || {};
    if (mine !== loading) return;
    const used = Object.keys(CLASSES).filter((k) => classes[k]);
    if (F.tc !== "all" && !classes[F.tc]) F.tc = used.sort((a, b) => classes[b] - classes[a])[0] || "all";
    if (F.last && F.last >= (F.tc === "all" ? Infinity : classes[F.tc])) F.last = "";
    F.last = F.last || "";
    localStorage.setItem(LS, JSON.stringify(F));
    if (used.length) drawFilters();
    const a = await api(query(F.tc, F.last));
    if (mine !== loading) return;
    render(a);
    $("#msg").textContent = "";
  } catch (e) {
    if (mine === loading) $("#msg").innerHTML = `<span class="err">Could not load your progress: ${esc(e.message)}</span>`;
  }
}

$("#filters").addEventListener("click", (e) => {
  const b = e.target.closest("[data-key]");
  if (!b) return;
  F[b.dataset.key] = b.dataset.value;
  load();
});

function render(a) {
  $("#footnote").hidden = !a.games;
  if (!a.games) { nothingYet(); return; }
  const open = new Set([...document.querySelectorAll("#content details[open]")].map((d) => d.dataset.k));
  $("#content").innerHTML = `${cards(a)}<div class="split">${allowHtml(a)}${glance(a)}</div>
    <h2 class="more">More detail</h2>
    <div class="folds">${[whereHtml(a), motifsHtml(a), openingsHtml(a.openings), conversionHtml(a), clockHtml(a), trendHtml(a.trend), leelaHtml(a)].join("")}</div>`;
  for (const d of document.querySelectorAll("#content details")) d.open = open.has(d.dataset.k);
  offerPractice();
}

// Without analysed games: say what comes here, and the next step to it.
async function nothingYet() {
  const s = await Setup.get();
  if (s.reviewed && F.tc === "all") { // from a file, without your name
    $("#content").innerHTML = `<section class="op-card first empty"><h2>Which player are you?</h2><p class="muted">Your games came in without your name, so there is nothing to compare. Bring them in again and choose your name.</p>
      <div class="btns"><a class="btn" href="/games#get">Get games</a></div></section>`;
    return;
  }
  $("#content").innerHTML = `<section class="op-card first empty"><h2>${s.games ? "Your games aren't analysed yet" : "Nothing to compare yet"}</h2>
    <p class="muted">Here you see what you do worse and better than your opponents: hanging pieces, missed forks, time trouble. It starts with your first analysed game and gets surer with each one.</p>
    <div class="btns"><a class="btn" href="/#welcome">${s.games ? "Analyse my newest games" : "Get my games"}</a></div></section>`;
}

// A closed section that says what is inside.
const fold = (title, line, body) => `<details class="op-card fold" data-k="${title}"><summary><span><b>${title}</b><span class="muted">${line}</span></span></summary>
  <div class="inside">${body}</div></details>`;

// ---------------------------------------------------------------- the three cards

const practiceHref = (p) => `/practice#${p.theme ? `theme=${p.theme}` : `kind=${p.kind}`}`;
const say = (f) => esc(f.short || f.text);

function practiceBtn(f) {
  if (!f.practice) return f.area === "openings" || f.area === "opening" ? `<div class="btns"><a class="btn" href="/practice">Go to practice</a></div>` : "";
  const direct = f.area === "tactics" || f.area === "human view" || f.area === "intuition";
  return `<div class="btns" data-practice="${f.practice.theme || f.practice.kind}" hidden><a class="btn" href="${practiceHref(f.practice)}">${direct ? "Practise these positions" : "Do a blunder check"}</a></div>`;
}

// Only offer practice when there are positions for it.
let bank = null;
async function offerPractice() {
  const slots = document.querySelectorAll("[data-practice]");
  if (!slots.length) return;
  try {
    bank = bank || await api("/api/train/overview");
    for (const s of slots) {
      const k = s.dataset.practice;
      const c = k === "safety" ? bank.safety : k === "mine" ? bank.mine : (bank.themes.find((t) => t.tag === k) || {}).counts;
      s.hidden = !c || !c.total;
    }
  } catch (e) { /* the page works without the buttons */ }
}

function cards(a) {
  const weak = a.findings.filter((f) => f.kind === "weakness");
  const strong = a.findings.filter((f) => f.kind === "strength");
  const info = a.findings.filter((f) => f.kind === "info");
  const card = (cls, kicker, title, text, extra = "") => `<section class="op-card${cls === "act" ? " first" : ""}"><b class="${cls}-text">${kicker}</b>
    <h2>${title}</h2><p>${text}</p>${extra}</section>`;

  let first;
  if (weak.length) first = card("act", "Work on this first", esc(weak[0].title), say(weak[0]), practiceBtn(weak[0]));
  else {
    // nothing certain: name the biggest gap, and say that it isn't certain
    const gap = a.tactics.allowed.filter((r) => r.me_n >= 5 && r.me > r.opp).sort((x, y) => (y.me - y.opp) - (x.me - x.opp))[0];
    first = gap ? card("act", "Work on this first", NAMES[gap.tag] || esc(gap.tag),
      `${fmt(gap.me, 0)} times per 100 games. Your opponents: ${fmt(gap.opp, 0)}. This is your biggest gap so far, but it could still be luck: more games will tell.`,
      practiceBtn({ area: "tactics", practice: gap.tag === "hanging" ? { kind: "safety" } : { theme: gap.tag } }))
      : card("act", "Work on this first", "Nothing stands out", "You don't lose clearly more than your opponents anywhere yet. More games will sharpen this.");
  }
  const well = strong.length ? card("good", "You do this well", esc(strong[0].title), say(strong[0]))
    : card("good", "You do this well", "No clear lead yet", `Nothing is clearly better than your opponents over ${a.games === 1 ? "this game" : `these ${a.games} games`}.`);
  const eye = weak[1] || info[0];
  const watch = eye ? card("warn", "Keep an eye on", esc(eye.title), say(eye), weak[1] ? practiceBtn(eye) : "")
    : card("warn", "Keep an eye on", "Not enough games yet", "After about 10 games this shows how you do in won positions and on the clock.");
  return `<div class="cards">${first}${well}${watch}</div>`;
}

function findingsHtml(fs) {
  const group = (kind, title, cls) => {
    const items = fs.filter((f) => f.kind === kind);
    return items.length ? `<h3 class="${cls}">${title}</h3><ul>${items.map((f) => `<li><b>${esc(f.title)}.</b> ${esc(f.text)}</li>`).join("")}</ul>` : "";
  };
  return group("weakness", "Where you lose more than your opponents", "bad-text") + group("strength", "Where you do better than your opponents", "good-text")
    + group("info", "Worth knowing", "");
}

function glance(a) {
  const o = a.overview;
  const row = (label, value, sub) => `<div class="stat"><span>${label}</span><b>${value}</b><span class="muted small">${sub}</span></div>`;
  return `<section class="op-card glance"><h2>At a glance</h2>
    ${row("Games", a.games, a.period[0] ? `${day(a.period[0])} to ${day(a.period[1])}` : "")}
    ${row("Score", `${fmt(o.score, 0)}%`, `${o.wins} won, ${o.draws} drawn, ${o.losses} lost`)}
    ${row("Rating", `${o.elo_first ?? "–"} → ${o.elo_last ?? "–"}`, `between ${o.elo_min ?? "–"} and ${o.elo_max ?? "–"}`)}
    ${row("Accuracy", `${fmt(o.accuracy)}%`, `opponents ${fmt(o.opp_accuracy)}%`)}
    ${row("Mistakes", fmt(o.all.me.errors_100), `per 100 moves, opponents ${fmt(o.all.opp.errors_100)}`)}
    ${a.findings.length ? `<details data-k="findings"><summary>All findings (${a.findings.length})</summary><div class="findings">${findingsHtml(a.findings)}</div></details>` : ""}</section>`;
}

const LEGEND = `<div class="legend"><span><i class="sw me"></i>You</span><span><i class="sw opp"></i>Opponents</span></div>`;

// ---------------------------------------------------------------- what your mistakes allow

function allowHtml(a) {
  const rows = a.tactics.allowed.filter((r) => r.me_n + r.opp_n > 0).sort((x, y) => Math.max(y.me, y.opp) - Math.max(x.me, x.opp));
  const shown = rows.filter((r) => r.me_n + r.opp_n >= 5).slice(0, 8);
  if (!shown.length) {
    return `<section class="op-card"><h2>What your mistakes allow</h2><p class="muted">Too few games to compare yet.</p></section>`;
  }
  const top = Math.max(...shown.map((r) => Math.max(r.me, r.opp)));
  const step = [5, 10, 20, 25, 50, 100, 200].find((s) => top / s <= 4) || 500;
  const max = Math.ceil(top / step) * step;
  const ticks = Array.from({ length: max / step + 1 }, (_, i) => i * step);
  const at = (v) => (100 * v) / max;
  return `<section class="op-card allow"><div class="row between wrap"><h2>What your mistakes allow</h2>${LEGEND}</div>
    <p class="muted small">Times per 100 games. Left is better.</p>
    <div class="dots">${shown.map((r) => {
    const lo = Math.min(r.me, r.opp), hi = Math.max(r.me, r.opp);
    const near = at(hi - lo) < 3.5; // almost the same: one dot above the other, so both can be seen
    const tip = `${NAMES[r.tag] || r.tag}. You: ${fmt(r.me)} per 100 games (${r.me_n} in all). Opponents: ${fmt(r.opp)} (${r.opp_n} in all).`;
    const num = (v, who, side) => `<span class="n ${side} ${who}" style="left:${at(v)}%">${fmt(v, 0)}</span>`;
    const sides = r.me > r.opp ? ["r", "l"] : ["l", "r"];
    return `<div class="dot-row" tabindex="0" data-tip="${esc(tip)}"><b>${esc(NAMES[r.tag] || r.tag)}</b><div class="track">${ticks.map((t) => `<i class="tick" style="left:${at(t)}%"></i>`).join("")}
      <i class="join" style="left:${at(lo)}%;width:${at(hi - lo)}%"></i><i class="dot opp${near ? " near" : ""}" style="left:${at(r.opp)}%"></i><i class="dot me${near ? " near" : ""}" style="left:${at(r.me)}%"></i>
      ${num(r.me, "me", sides[0])}${num(r.opp, "opp", sides[1])}</div></div>`;
  }).join("")}
    <div class="dot-row axis" aria-hidden="true"><b></b><div class="track">${ticks.map((t) => `<span style="left:${at(t)}%">${t}</span>`).join("")}</div></div></div>
    <details data-k="allow"><summary>Show as a table</summary><div class="scroll"><table class="data"><thead><tr><th>Per 100 games</th><th class="num">You</th><th class="num">Opponents</th></tr></thead><tbody>
      ${rows.map((r) => `<tr><td>${esc(NAMES[r.tag] || r.tag)}</td><td class="num">${fmt(r.me)}</td><td class="num">${fmt(r.opp)}</td></tr>`).join("")}</tbody></table></div></details></section>`;
}

// ---------------------------------------------------------------- more detail

function pairChart(title, rows, note = "") {
  const max = Math.max(1, ...rows.flatMap((r) => [r.me.errors_100 || 0, r.opp.errors_100 || 0]));
  const bar = (who, v, r) => {
    const s = r[who];
    const tip = `${who === "me" ? "You" : "Opponents"} · ${esc(r.label)}: ${fmt(s.errors_100)} mistakes + blunders per 100 moves` +
      ` (${s.blunders} blunders, ${s.mistakes} mistakes in ${s.moves.toLocaleString()} moves)`;
    return `<div class="pbar-row" tabindex="0" data-tip="${tip}"><div class="pbar ${who}" style="width:${(100 * (v || 0)) / max}%"></div>
      <span class="pval">${fmt(v)}</span></div>`;
  };
  const clear = (r) => Math.abs(r.z) >= 2.5 && Math.min(r.me.moves, r.opp.moves) >= 150;
  return `<div class="pchart"><h3>${title}</h3>
    ${rows.map((r) => `<div class="pgroup"><div class="plabel">${esc(r.label)}${clear(r) ? `<span class="flag ${r.z > 0 ? "worse" : "better"}">${r.z > 0 ? "worse" : "better"}</span>` : ""}
      <span class="muted small">${r.me.moves.toLocaleString()} moves</span></div>
      ${bar("me", r.me.errors_100, r)}${bar("opp", r.opp.errors_100, r)}</div>`).join("")}
    ${note ? `<p class="muted small">${note}</p>` : ""}</div>`;
}

function whereHtml(a) {
  const phases = Object.keys(PHASES).filter((k) => a.phases[k]).map((k) => ({ label: PHASES[k], ...a.phases[k] }));
  const worst = phases.filter((p) => p.me.moves && p.opp.moves).sort((x, y) => y.z - x.z)[0];
  const line = worst ? `${worst.label.split(" (")[0]}: ${fmt(worst.me.errors_100)} mistakes per 100 moves, theirs ${fmt(worst.opp.errors_100)}` : "Phase, clock and thinking time";
  return fold("Where mistakes happen", line, `${LEGEND}<p class="muted small">Mistakes and blunders per 100 moves.</p>
    <div class="pcharts">
      ${pairChart("By phase of the game", phases)}
      ${pairChart("By time left on the clock", a.clock, "Rates drop at low clock partly because many of those positions are already decided: compare with your opponents, not across rows.")}
      ${pairChart("By time spent on the move", a.spent, "Long thinks have more errors for everyone: they happen in hard positions.")}
    </div>`);
}

function pairBars(title, rows, unit, note = "") {
  // rows: {label, me, opp, tipMe, tipOpp, flag}; values are percentages
  const max = Math.max(1, ...rows.flatMap((r) => [r.me || 0, r.opp || 0]));
  const bar = (who, v, tip) => `<div class="pbar-row" tabindex="0" data-tip="${esc(tip)}"><div class="pbar ${who}" style="width:${(100 * (v || 0)) / max}%"></div>
    <span class="pval">${fmt(v, 0)}${unit}</span></div>`;
  return `<div class="pchart"><h3>${title}</h3>${rows.map((r) => `<div class="pgroup"><div class="plabel">${esc(r.label)}
      ${r.flag ? `<span class="flag ${r.flag}">${r.flag}</span>` : ""}</div>
      ${bar("me", r.me, r.tipMe)}${bar("opp", r.opp, r.tipOpp)}</div>`).join("")}
    ${note ? `<p class="muted small">${note}</p>` : ""}</div>`;
}

function leelaHtml(a) {
  const lz = a.leela;
  if (!lz) return ""; // an extra engine that few people have
  const m = lz.me, o = lz.opp;
  const flag = (z, higherIsWorse = true) => (Math.abs(z) < 2.5 ? "" : (z > 0) === higherIsWorse ? "worse" : "better");
  const kinds = [
    ["Lapse: most players at your rating find it", "lapse"],
    ["Pattern to learn: a strong player sees it at a glance", "pattern"],
    ["Needed calculation", "calculation"],
    ["Natural-looking, refuted by calculation", "trap"],
  ].map(([label, k]) => ({
    label, me: m[`${k}_pct`], opp: o[`${k}_pct`], flag: flag(lz[`z_${k}`]),
    tipMe: `You: ${m[k]} of your ${m.errors} mistakes and blunders`,
    tipOpp: `Opponents: ${o[k]} of their ${o.errors} mistakes and blunders`,
  }));
  const PH = { opening: "Opening (moves 1–12)", middlegame: "Middlegame", endgame: "Endgame" };
  const inst = Object.keys(PH).map((ph) => ({
    label: PH[ph], me: m.by_phase[ph], opp: o.by_phase[ph],
    tipMe: `You: your move was Leela's first instinct ${fmt(m.by_phase[ph], 0)}% of the time`,
    tipOpp: `Opponents: ${fmt(o.by_phase[ph], 0)}%`,
  }));
  return fold("Seen at a glance, or calculated", `${fmt(m.pattern_pct, 0)}% of your mistakes are patterns a strong player sees at once (opponents ${fmt(o.pattern_pct, 0)}%)`,
    `<p class="muted">Leela's network stands for a strong player's first impression, before calculating anything.</p>${LEGEND}
    <div class="pcharts">
      ${pairBars("What kind of mistake (share of mistakes + blunders)", kinds, "%",
        "Lapse, pattern and calculation add up to 100%. Natural-looking comes on top: your move was also Leela's first instinct, or the position after it still looked fine to the network.")}
      ${pairBars("Your move = a strong player's first instinct", inst, "%",
        `Overall: you ${fmt(m.instinct_pct, 0)}%, opponents ${fmt(o.instinct_pct, 0)}%. Great moves you found by calculation (Leela's instinct missed them): ${m.calculated} (opponents ${o.calculated}).`)}
    </div>
    <p class="muted small">Leela's view covers ${lz.games} of ${a.games} games.</p>`);
}

function openingTable(rows, firstCol) {
  rows = rows.filter((r) => r.games >= 5);
  if (!rows.length) return `<p class="muted">No opening with 5 games or more yet.</p>`;
  return `<div class="scroll"><table class="data"><thead><tr><th>${firstCol}</th><th class="num">Games</th><th class="num">+ / = / −</th>
    <th class="num">Score</th><th class="num" title="Your average winning chances after move 12 (50% = equal)">After move 12</th>
    <th class="num" title="Your mistakes + blunders in moves 1–12, per game">Opening errors / game</th><th>Recent games</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${esc(r.key)}</td><td class="num">${r.games}</td><td class="num">${r.wins} / ${r.draws} / ${r.losses}</td>
      <td class="num">${fmt(r.score, 0)}%</td><td class="num">${fmt(r.win_after_opening, 0)}%</td>
      <td class="num">${fmt(r.opening_errors_game, 2)}</td>
      <td>${r.ids.slice().reverse().map((id, i) => `<a href="/game/${id}">${i + 1}</a>`).join(" ")}</td></tr>`).join("")}
    </tbody></table></div>`;
}

function openingsHtml(o) {
  const top = [...o.white_reply, ...o.black].sort((x, y) => y.games - x.games)[0];
  return fold("Your openings", top ? `${esc(top.key)}: ${fmt(top.score, 0)}% in ${plural(top.games, "game")}` : "No games yet", `
    <p class="muted">Moves your opening course teaches are not counted as mistakes, even when they give up a pawn.</p>
    <h3>As White, by your opponent's reply</h3>${openingTable(o.white_reply, "Moves")}
    <h3>As Black, by the first moves</h3>${openingTable(o.black, "Moves")}
    <details class="sub" data-k="opening-names"><summary>By opening name</summary>
      <h3>As White</h3>${openingTable(o.white_family, "Opening")}
      <h3>As Black</h3>${openingTable(o.black_family, "Opening")}
    </details>`);
}

function motifTable(rows, title, hint) {
  rows = rows.filter((r) => r.me_n + r.opp_n >= 10);
  if (!rows.length) return "";
  return `<div><h3>${title}</h3><p class="muted small">${hint}</p><div class="scroll"><table class="data"><thead><tr><th></th>
    <th class="num">You</th><th class="num">Opponents</th><th></th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${esc(NAMES[r.tag] || r.tag)}</td><td class="num">${fmt(r.me)}</td><td class="num">${fmt(r.opp)}</td>
      <td>${Math.abs(r.z) >= 2.5 && r.me_n + r.opp_n >= 30 ? `<span class="flag ${r.z > 0 ? "worse" : "better"}">${r.z > 0 ? "more" : "less"}</span>` : ""}</td></tr>`).join("")}
    </tbody></table></div></div>`;
}

function motifsHtml(a) {
  const missed = a.tactics.missed.slice().sort((x, y) => y.me - x.me)[0];
  const tables = motifTable(a.tactics.missed, "Tactics you missed", "In the best move you didn't play.")
    + motifTable(a.positional, "Damage without losing material", "What gets worse after such mistakes.")
    + motifTable(a.human, "How hard the right move was", "Compared with what players at your rating find.");
  return fold("What you miss", missed && missed.me_n ? `Most often: ${(NAMES[missed.tag] || missed.tag).toLowerCase()}, ${fmt(missed.me, 0)} times per 100 games (theirs ${fmt(missed.opp, 0)})` : "Nothing yet",
    tables ? `<p class="muted small">Times per 100 games. "More" and "less" only appear when the difference is clear.</p><div class="three">${tables}</div>` : `<p class="muted">Too few games to compare yet.</p>`);
}

const gameLinks = (ids) => ids.slice().reverse().map((id, i) => `<a href="/game/${encodeURIComponent(id)}">${i + 1}</a>`).join(" ");

function conversionHtml(a) {
  const c = a.conversion;
  const phases = Object.entries(c.thrown_by_phase).sort((x, y) => y[1] - x[1]).map(([k, v]) => `${v} in the ${k}`).join(", ");
  const tr = (label, v) => `<tr><td>${label}</td><td class="num">${v}</td></tr>`;
  return fold("Winning and losing positions", c.winning_games ? `You won ${c.converted} of ${plural(c.winning_games, "game")} where you were clearly ahead` : "You weren't clearly ahead in any game yet",
    `<div class="scroll"><table class="data"><tbody>
      ${tr("Games where you were clearly winning (85% or more)", c.winning_games)}
      ${tr("…that you won", `${fmt(c.converted_pct, 0)}% <span class="muted">(opponents ${fmt(c.opp_converted_pct, 0)}%)</span>`)}
      ${tr(`…that you let go${phases ? ` (${phases})` : ""}`, c.thrown)}
      ${tr("Games where you were clearly losing (15% or less)", c.losing_games)}
      ${tr("…that you saved (won or drew)", `${fmt(c.saved_pct, 0)}%`)}
    </tbody></table></div>${c.thrown_ids.length ? `<p class="games">Recent wins let go: ${gameLinks(c.thrown_ids)}</p>` : ""}`);
}

function clockHtml(a) {
  const t = a.time;
  const rows = t.clock_at.filter((r) => r.games);
  return fold("Your clock", `${plural(t.lost_on_time, "game")} lost on time, ${t.won_on_time} won on time`,
    `${rows.length ? `<div class="scroll"><table class="data"><thead><tr><th>Average clock at</th><th class="num">You</th><th class="num">Opponents</th><th class="num">Games</th></tr></thead><tbody>
      ${rows.map((r) => `<tr><td>Move ${r.move}</td><td class="num">${clock(r.me)}</td><td class="num">${clock(r.opp)}</td><td class="num">${r.games}</td></tr>`).join("")}
    </tbody></table></div>` : ""}
    <p>Lost on time: <b>${t.lost_on_time}</b> (${t.lost_on_time_not_losing} of them not in a lost position). Won on time: <b>${t.won_on_time}</b>.</p>
    <p>Games where you got into deep time trouble: <b>${t.low_clock_games}</b> (opponents ${t.low_clock_games_opp}).</p>`);
}

function trendHtml(tr) {
  if (!tr.length) return "";
  const W = 640, H = 180, P = { l: 44, r: 32, t: 14, b: 26 };
  const elos = tr.map((b) => b.elo).filter((v) => v !== null);
  const lo = Math.floor((Math.min(...elos) - 20) / 50) * 50, hi = Math.ceil((Math.max(...elos) + 20) / 50) * 50;
  const x = (i) => P.l + (tr.length === 1 ? 0 : (i * (W - P.l - P.r)) / (tr.length - 1));
  const y = (v) => P.t + ((hi - v) * (H - P.t - P.b)) / (hi - lo || 1);
  const ticks = [];
  for (let v = lo; v <= hi; v += 50) ticks.push(v);
  const pts = tr.map((b, i) => [x(i), y(b.elo)]);
  const svg = `<svg viewBox="0 0 ${W} ${H}" class="trend" role="img" aria-label="Average rating per block of games">
    ${ticks.map((v) => `<line x1="${P.l}" x2="${W - P.r}" y1="${y(v)}" y2="${y(v)}" class="grid"/><text x="${P.l - 6}" y="${y(v) + 4}" class="axis" text-anchor="end">${v}</text>`).join("")}
    <polyline points="${pts.map((p) => p.join(",")).join(" ")}" class="line"/>
    ${tr.map((b, i) => `<circle cx="${pts[i][0]}" cy="${pts[i][1]}" r="4" class="dot"/>
      <rect x="${pts[i][0] - 20}" y="${P.t}" width="40" height="${H - P.t - P.b}" class="hit"
        data-tip="${day(b.from)} – ${day(b.to)} · ${b.games} games · rating ${b.elo} · score ${fmt(b.score, 0)}% · accuracy ${fmt(b.accuracy)} · ${fmt(b.blunders_game, 2)} blunders a game"/>
      <text x="${pts[i][0]}" y="${H - 8}" class="axis" text-anchor="middle">${day(b.from)}</text>`).join("")}
  </svg>`;
  const first = tr[0], end = tr[tr.length - 1];
  return fold("Over time", `${plural(tr.length, "block")} of about ${first.games} games, rating ${first.elo ?? "–"} to ${end.elo ?? "–"}`,
    `<p class="muted">Average rating per block of games.</p>${svg}
    <div class="scroll"><table class="data"><thead><tr><th>Games</th><th class="num">Rating</th><th class="num">Score</th><th class="num">Accuracy</th><th class="num">Blunders / game</th></tr></thead><tbody>
    ${tr.map((b) => `<tr><td>${day(b.from)} – ${day(b.to)} (${b.games})</td><td class="num">${b.elo ?? "–"}</td><td class="num">${fmt(b.score, 0)}%</td>
      <td class="num">${fmt(b.accuracy)}</td><td class="num">${fmt(b.blunders_game, 2)}</td></tr>`).join("")}
    </tbody></table></div>`);
}

// ---------------------------------------------------------------- tooltip

const tip = $("#tip");
function placeTip(x, y) {
  tip.style.left = `${Math.max(8, Math.min(x + 14, innerWidth - tip.offsetWidth - 8))}px`;
  tip.style.top = `${Math.min(y + 16, innerHeight - tip.offsetHeight - 8)}px`;
}
function showTip(e) {
  const el = e.target.closest("[data-tip]");
  tip.hidden = !el;
  if (!el) return;
  tip.textContent = el.dataset.tip;
  if (e.type === "focusin") { const r = el.getBoundingClientRect(); placeTip(r.left + r.width / 3, r.bottom - 12); }
}
document.addEventListener("mouseover", showTip);
document.addEventListener("focusin", showTip);
document.addEventListener("focusout", () => { tip.hidden = true; });
document.addEventListener("mousemove", (e) => { if (!tip.hidden) placeTip(e.clientX, e.clientY); });

load();
