// All your games: what happened in each, at a glance. The filter is kept in the address (#lost), so Back works.
const DEPTH = Number(document.body.dataset.depth);
const PAGE = 24;
const SOME = 50;    // with a long list, offer to begin with this many
let games = [], pollTimer = null, shown = PAGE;
let setup = null;  // GET /api/setup: your names, Stockfish, and how far the analysis is

const FILTERS = [["all", "All", () => true], ["lost", "Lost", (g) => outcome(g) === "Lost"], ["won", "Won", (g) => outcome(g) === "Won"],
  ["draw", "Draws", (g) => outcome(g) === "Draw"], ["white", "As White", (g) => g.user_color === "white"],
  ["black", "As Black", (g) => g.user_color === "black"], ["course", "In your opening course", (g) => g.course],
  ["left", "You left the course", (g) => g.course && g.course.by === "you"], ["new", "Not analysed yet", (g) => !g.reviewed]];

function dayHead(ts) {
  if (!ts) return "No date";
  const d = new Date(ts * 1000), now = new Date();
  const days = Math.round((new Date(now.toDateString()) - new Date(d.toDateString())) / 864e5);
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return d.toLocaleDateString(undefined, { month: "long", day: "numeric", ...(d.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }) });
}

// Where the game left the opening course, for games that reached it.
function courseText(c) {
  if (!c) return "";
  const at = `${c.number}${c.white ? "." : "..."}${esc(c.san || "")}`;
  if (c.by === "you") return `<b class="act-text">You left the ${esc(c.title)} course</b> with ${at}`;
  return c.by === "opponent" ? `${esc(c.title)}: they left the course with ${at}` : `${esc(c.title)}: followed to the end`;
}

function card(g) {
  const me = g.user_color || "white", st = g.story, busy = g.status && ["queued", "running"].includes(g.status.state);
  const acc = g[`accuracy_${me}`], cc = g[`cc_acc_${me}`], pt = st && st.point;
  const elo = g[`${oppColor(g)}_elo`];
  const pic = miniBoard(st ? st.fen : "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w - - 0 1", { flip: me === "black",
    arrows: pt ? [{ uci: pt.uci, color: RED }, { uci: pt.best_uci, color: GREEN }] : [], label: pt ? `You played ${pt.san}, ${pt.best} was better` : "" });
  let title = st ? esc(st.title) : g.reviewed ? "Reading this game…" : "Not analysed yet", text = st ? esc(st.text) : "";
  let go = `<span class="btn ghost go">Review</span>`;
  if (busy) {
    const p = g.status.total ? Math.round(100 * g.status.done / g.status.total) : 0;
    title = g.status.state === "queued" ? "Waiting for its turn" : `Analysing, ${p}%`;
    text = `<span class="prog" style="display:block"><i style="width:${p}%"></i></span>`;
  } else if (g.status && g.status.state === "error") { title = "The analysis stopped"; text = esc(g.status.error); }
  if (!g.reviewed && !busy && setup.engine.problem) go = `<span class="btn ghost go">Look</span>`;
  else if (!g.reviewed && !busy) go = `<button class="btn ghost go" data-analyse="${esc(g.id)}">Analyse</button>`;
  return `<a class="op-card game" href="/game/${encodeURIComponent(g.id)}">${pic}
    <div class="meta"><span class="res ${resClass(g)}">${esc(outcome(g))}</span><span title="${esc(oppName(g))}">${g.user_color ? `vs ${esc(oppName(g))}` : `${esc(g.white)}, ${esc(g.black)}`}</span>
      <span>${[g.time_class, elo && `rated ${elo}`].filter(Boolean).join(", ")}</span>${acc != null ? `<span${cc != null ? ` title="Chess.com says ${cc.toFixed(1)}%"` : ""}>${Math.round(acc)}% accuracy</span>` : ""}</div>
    <div class="story"><h3>${title}</h3><p>${text}</p>${g.course ? `<p class="small">${courseText(g.course)}</p>` : ""}</div>
    <div class="rib">${st ? ribbon(st.wins, { pins: pt ? [pt.index] : [] }) : ""}</div>${go}</a>`;
}

const isBusy = (g) => g.status && ["queued", "running"].includes(g.status.state);
const busyLeft = () => games.filter(isBusy).length;

function howLong(n) {
  const s = n * Setup.pace(setup.analysis);
  return s ? ` This takes ${Setup.leftText(s).replace(" left", "")} in all.` : n > SOME ? " This can take some hours." : "";
}

function render() {
  if (!setup) return;
  const f = FILTERS.find((x) => `#${x[0]}` === location.hash) || FILTERS[0];
  $("#filters").innerHTML = FILTERS.map(([k, name, fn]) => [k, name, games.filter(fn).length]).filter(([k, , n]) => n || k === f[0])
    .map(([k, name, n]) => `<a class="chip${k === f[0] ? " on" : ""}" href="#${k}">${name} ${n}</a>`).join("");
  const waiting = games.filter((g) => !g.reviewed && !isBusy(g)).length;
  const left = busyLeft();
  const noEngine = setup.engine.problem;
  Setup.pace(setup.analysis);
  $("#todo").hidden = (!waiting && left < 2) || (noEngine && left < 2);
  const rest = setup.analysis.running ? Setup.leftText(setup.analysis.left_s) : "";
  $("#todo-text").innerHTML = left < 2
    ? `<b>${plural(waiting, "game")} not analysed yet.</b> <span class="muted">You can keep using the app meanwhile.${howLong(waiting)}</span>`
    : `<b>Analysing: ${plural(left, "game")} to go${rest ? `, ${rest}` : ""}.</b> <span class="muted">Keep the app running and the computer awake. What is finished is saved, so you can stop and go on later.</span>`;
  $("#todo-btns").hidden = !waiting;
  $("#analyze-some").hidden = left > 1 || waiting < 2 * SOME;
  $("#analyze-all").textContent = waiting === 1 ? "Analyse it" : left > 1 ? "Analyse the rest too" : "Analyse them all";
  if (!games.length) {
    $("#filters").innerHTML = "";
    $("#games").innerHTML = `<section class="op-card empty"><h2>No games yet</h2><p class="muted">Tell Chess Review your name on Chess.com or Lichess, and it brings your games here. It takes less than a minute.</p>
      <div class="btns"><a class="btn" href="/#welcome">Get my games</a></div></section>`;
    return;
  }
  const list = games.filter(f[2]), page = list.slice(0, shown);
  let day = null, html = "";
  for (const g of page) {
    const d = dayHead(g.end_time);
    if (d !== day) html += `<h2 class="day">${(day = d)}</h2>`;
    html += card(g);
  }
  $("#games").innerHTML = (html || `<p class="muted">No games here.</p>`)
    + (list.length > page.length ? `<button class="btn ghost" id="more">Show ${Math.min(PAGE, list.length - page.length)} more</button>` : "");
  const missing = page.filter((g) => g.reviewed && !g.story && !g.asked);
  if (missing.length) fetchStories(missing);
}

async function fetchStories(list) {
  for (const g of list) g.asked = true;
  try {
    const tales = await api(`/api/stories?ids=${encodeURIComponent(list.map((g) => g.id).join(","))}`);
    for (const g of games) if (tales[g.id]) g.story = tales[g.id];
    render();
  } catch (e) { console.warn(e); }
}

async function load() {
  try { [games, setup] = await Promise.all([api("/api/games"), Setup.get()]); } catch (e) { say(e.message, true); return; }
  $("#get-btn").hidden = !games.length;
  render();
  clearTimeout(pollTimer);
  if (busyLeft() || (setup.fetch && setup.fetch.running)) pollTimer = setTimeout(load, busyLeft() > 10 ? 5000 : 1500);
}

function say(text, bad = false) {
  $("#msg").hidden = !text;
  $("#msg").className = bad ? "err" : "";
  $("#msg").textContent = text;
}

function openGet(open) {
  $("#get").hidden = !open;
  $("#get-btn").setAttribute("aria-expanded", open);
  if (open) $("#username").focus();
}

const site = () => $("#fetch-form").elements.site.value;
const siteName = () => Setup.SITES[site()].name;

function fillForm() {
  const names = setup.usernames || {}, on = Setup.site(names);
  $("#sites").innerHTML = Setup.siteChoice(on);
  $("#username").value = names[on] || "";
  $("#sites").addEventListener("change", () => { $("#username").value = names[site()] || ""; });
  $("#from-file").innerHTML = `Or take them ${Setup.pgnButton("from a PGN file")}. You can also drop one anywhere on this page.`;
  Setup.pgnFiles({ input: $("#from-file input"), zone: document.body, out: $("#pgn-out"), known: () => [$("#username").value, ...Object.values(names)], done: got });
  $("#pgn-out").addEventListener("click", (e) => { if (e.target.closest("[data-who]")) openGet(true); });
}

function got(r) {
  const more = r.more ? " There are more on the way, they show up here by themselves." : r.text ? ` ${r.text}` : "";
  say((r.new ? `${plural(r.new, "new game")}.` : r.found ? `No new games (${r.found} found, all here already).` : "No finished games of normal chess found.") + more);
  openGet(false);
  load();
}

$("#get-btn").addEventListener("click", () => openGet($("#get").hidden));
$("#fetch-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = $("#username").value.trim(), months = $("#months").value, button = $("#fetch-form button");
  if (!name) { say(`Type your ${siteName()} name first.`, true); $("#username").focus(); return; }
  say(`Getting your games from ${siteName()}…`);
  Setup.keepSite(site());
  button.disabled = true;
  try {
    const r = await api("/api/fetch", { username: name, source: site(), months });
    if (r.found || r.more || months === "all") got(r); else say(`${name} played no games on ${siteName()} in that time. Choose a longer time and try again.`);
  } catch (err) { say(err.message, true); }
  button.disabled = false;
});
$("#todo").addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  try { await api("/api/analyze-unreviewed", { limit: b.id === "analyze-some" ? SOME : null }); } catch (err) { say(err.message, true); }
  load();
});
$("#games").addEventListener("click", async (e) => {
  if (e.target.id === "more") { shown += PAGE; render(); return; }
  const b = e.target.closest("[data-analyse]");
  if (!b) return;
  e.preventDefault();
  try { await api(`/api/game/${encodeURIComponent(b.dataset.analyse)}/analyze`, { depth: DEPTH }); } catch (err) { say(err.message, true); }
  load();
});
window.addEventListener("hashchange", () => { if (location.hash === "#get") openGet(true); shown = PAGE; render(); });

load().then(() => {
  if (!setup) return;
  fillForm();
  Setup.engineCard($("#engine-card"), setup, load);
  if (location.hash === "#get" && games.length) openGet(true);
});
