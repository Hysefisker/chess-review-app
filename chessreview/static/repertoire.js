// Openings, first page: a tab for each colour with the courses that answer what the opponent plays (/api/courses).
// #white and #black pick the tab; without one it is the colour you used last.
"use strict";

// links from before there were several courses (/openings#line=...) meant the Tennison Gambit
if (/^#(plan|ch|line|games|explore|drill)/.test(location.hash)) location.replace(`/openings/tennison${location.hash}`);

const SIDES = {
  white: {
    sub: "You play 1.e4.", pick: "What does Black answer?", parts: "Five parts, one for each kind of answer.", them: "Black",
    why: ["Black chooses the opening on move 1 or 2, and then the parts never meet again. So each part can be learned on its own, with its own map and its own basics.",
      "The same ideas come back on purpose: the bishop goes to b5 in Parts 1 and 3, and the pawn goes to e5 against both defences of Part 4.",
      "Start with Part 1, then learn whatever you meet most."],
    source: "723,000 rated Lichess games with 1.e4, players rated 900 to 1900, 2026", extra: "For fun",
  },
  black: {
    sub: "You answer everything with pawns on c6 and d5.", pick: "What does White play?", parts: "Five parts, one for each way White can start.", them: "White",
    why: ["White chooses the first moves, so each part answers one way to start. They share one plan: pawns to c6 and d5, the bishop out to f5 or g4 before you play ...e6, then castle and hit the centre with ...c5 or ...e5.",
      "White opens with 1.e4 in 63% of games, so the Caro-Kann gets two parts. Most opponents skip the main move 2.d4, and that is Part 2.",
      "Start with Part 1, because the other parts use its ideas."],
    source: "749,000 rated Lichess games, players rated 900 to 1900, 2026", extra: "Another way",
  },
};
let side = null;
let list = null;
let traps = null; // /api/traps, loaded after the page is there
const href = (c, id) => `/openings/${c.id}${id ? `#line=${encodeURIComponent(id)}` : ""}`;

const pic = (q, size) => miniBoard(q.fen, { flip: side === "black", marks: [q.last.slice(0, 2), q.last.slice(2, 4)], size });

// What to do now: the next new line with its picture, the ones after it, and the lines to repeat
function continueHtml(list) {
  const n = list.reduce((a, c) => a + c.counts.due, 0);
  const cur = list.find((c) => c.recent && c.next) || list.find((c) => c.next);
  const begun = list.some((c) => c.counts.total !== c.counts.new);
  const fresh = cur && cur.counts.total === cur.counts.new; // start with the lessons that explain the idea
  const repeat = n ? `<a class="btn ghost" href="/practice#repeat">Repeat ${plural(n, "due line")}</a>` : "";
  if (!cur) return `<section class="op-card hero"><div class="grow"><h2>You know every line of this level</h2><p class="muted">Repeat them when they are due, or choose a higher level below.</p><div class="btns">${repeat}</div></div></section>`;
  const then = fresh ? cur.queue.slice(0, 3) : cur.queue.slice(1, 4);
  return `<section class="op-card hero">
    <a class="hero-pic" href="${esc(fresh ? `/openings/${cur.id}#ch=start` : href(cur, cur.next.id))}" tabindex="-1" aria-hidden="true">${pic(fresh ? cur : cur.queue[0], "100%")}</a>
    <div class="grow"><span class="kicker">${begun ? "Your next line" : "Begin here"}</span><h2>${esc(fresh ? cur.title : cur.next.title)}</h2>
      <p class="muted">${esc(fresh ? "Start with the basics: short lessons where everything goes right, with the best tricks." : `${cur.title}. ${cur.queue[0].text}`)}</p>
      <div class="btns"><a class="btn" href="${esc(fresh ? `/openings/${cur.id}#ch=start` : href(cur, cur.next.id))}">${fresh ? "Start here" : "Learn it"}</a>${repeat}</div></div>
    ${then.length ? `<div class="then"><span class="kicker">${fresh ? "Your first lines" : "After that"}</span>${then.map((q) => `<a href="${esc(href(cur, q.id))}">${pic(q, 60)}<b>${esc(q.title)}</b></a>`).join("")}</div>` : ""}</section>`;
}

const card = (c, i) => `<a class="op-card tile" href="${href(c)}">
    <div class="tile-top">${pic(c, 132)}
      <div><span class="kicker">${c.group === "main" ? `Part ${i + 1}` : esc(SIDES[side].extra)}</span><b class="big">${Math.round(c.share)}%</b><span class="muted small">of games: ${SIDES[side].them} plays ${esc(c.against)}</span></div></div>
    <h2>${esc(c.title)}</h2><p class="muted">${esc(c.about)}</p>
    <div class="cnt">${countsBar(c.counts)}${c.met ? `<div class="muted small">${plural(c.met, "game")} of yours</div>` : ""}</div></a>`;

// The levels over all parts of this colour: lines added up, and how often you are ready weighed by how common a part is
function sideLevels(main) {
  const all = main.reduce((a, c) => a + c.share, 0);
  return main[0].levels.map((l, i) => ({ ...l, lines: main.reduce((a, c) => a + c.levels[i].lines, 0),
    ready: Math.round(main.reduce((a, c) => a + c.share * c.levels[i].ready, 0) / all) }));
}

// The way to the traps: how many there are for this colour, and three safe ones that many people fall for
function trapDoor() {
  const mine = traps ? traps.traps.filter((t) => t.color === side) : [];
  const best = mine.filter((t) => t.risk === "safe" && t.games >= 500).sort((a, b) => b.falls - a.falls);
  const pics = [...best, ...mine.filter((t) => !best.includes(t))].slice(0, 3);
  requestAnimationFrame(watchBoards);
  return `<div class="grow"><h2>${mine.length ? plural(mine.length, "trap") : "Traps"} for ${side === "white" ? "White" : "Black"}</h2>
      <p class="muted">Natural moves that lose, in every opening, from the safest trap to the riskiest.</p>
      ${mine.length ? `<div class="tags">${traps.risks.map((r) => [r, mine.filter((t) => t.risk === r.id).length]).filter((x) => x[1]).map(([r, n]) => `<span class="tag risk-${r.id}">${esc(r.name)}: ${n}</span>`).join("")}</div>` : ""}
      <div class="btns"><a class="btn" href="/traps#${side}">See all traps</a></div></div>
    ${pics.length ? `<div class="pics">${pics.map((t) => `<a class="trap-pic" href="${esc(trapUrl(t))}" title="${esc(t.title)}" aria-label="${esc(t.title)}"><span class="mini" data-fen="${esc(t.fen)}" data-last="${esc(t.last)}"${side === "black" ? " data-flip" : ""}></span></a>`).join("")}</div>` : ""}`;
}

async function load() {
  try { list = await api(`/api/courses?${learnQ()}`); } catch (e) {
    $("#home").innerHTML = `<div class="op-card err">Couldn't load the openings: ${esc(e.message)}</div>`;
    return;
  }
  render();
  if (traps) return;
  try { traps = await api("/api/traps"); } catch (e) { return; } // the link is there without the numbers
  if ($("#trap-door")) $("#trap-door").innerHTML = trapDoor();
}

function render() {
  if (!list) return;
  const asked = location.hash.slice(1), recent = list.find((c) => c.recent);
  side = SIDES[asked] ? asked : side || localStorage.getItem("op-side") || (recent ? recent.color : "white");
  if (!SIDES[side]) side = "white";
  localStorage.setItem("op-side", side);
  const T = SIDES[side], mine = list.filter((c) => c.color === side);
  $("#sub").textContent = T.sub;
  $("#sides").innerHTML = Object.keys(SIDES).map((k) => `<a class="chip${k === side ? " on" : ""}" href="#${k}"${k === side ? ' aria-current="true"' : ""}>${k === "white" ? "As White" : "As Black"}</a>`).join("");
  const main = mine.filter((c) => c.group === "main"), extra = mine.filter((c) => c.group !== "main");
  const all = main.reduce((a, c) => a + c.counts.total, 0), known = main.reduce((a, c) => a + c.counts.learned, 0);
  $("#home").innerHTML = `${continueHtml(mine)}
    <section class="op-card trap-door" id="trap-door">${trapDoor()}</section>
    <section><div class="sec-h"><h2>How much do you want to learn?</h2><span class="muted small">${known} of ${all} lines learned at this level</span></div>
      ${levelPicker(sideLevels(main))}</section>
    <section><div class="sec-h"><h2>${esc(T.pick)}</h2><span class="muted small">${T.parts}</span></div>
      <div class="tiles">${[...main, ...extra].map(card).join("")}</div>
      <p class="small muted src">Shares: ${T.source}.</p>
      <details class="why"><summary>Why it is split like this</summary>${T.why.map((p) => `<p>${esc(p)}</p>`).join("")}</details></section>`;
}
window.addEventListener("hashchange", render);
function onSettings() { load(); }
function onLevel() { load(); }
load();
