// Opening traps (/api/traps): the cards that the list, a course page and the first page of Openings show, and the list itself (/traps).
// The list keeps its choices in the hash: #white or #black, or #pack=ID; and &sort=falls, &q=WORDS
"use strict";
const TRAP_STEP = 24;   // cards drawn at a time
const TRAP_STATUS = { due: "Due", learning: "Learning", learned: "Learned" };
const RISK_NAME = { safe: "Safe", small: "Small risk", risky: "Risky", gamble: "Gamble" };

// Scores of traps are from the side that sets them: plus is good for you.
const ownScore = (v) => (Math.abs(v) >= 6 ? `${v > 0 ? "+" : "−"}6 or more` : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}`);
const ownWords = (v) => (v >= 1 ? "you're still better" : v >= 0.4 ? "still a little better for you" : v > -0.4 ? "about equal" : v >= -1.2 ? "you're a little worse" : v >= -2.5 ? "you're worse" : "you're losing");
const ownClass = (v) => (v > -0.5 ? "good-text" : v >= -1.2 ? "" : v >= -2.5 ? "warn-text" : "bad-text");
const riskTag = (id) => `<span class="tag risk-${id}">${RISK_NAME[id]}</span>`;
const fallsText = (t) => (t.falls === null ? (t.games < 20 ? "rare" : "not counted") : t.falls < 1 ? "under 1% fall for it" : `${t.falls}% fall for it`);
const fallsTitle = (t) => (!t.games ? "This position didn't come up in the games we counted" : `The position came up in ${plural(t.games, "game")} we counted`).replace(/\d{4,}/, (n) => Number(n).toLocaleString("en"));
const trapUrl = (t, what = "line") => `/openings/${t.book}#${what}=${encodeURIComponent(t.id)}`;

function trapCard(t, { tag, opening }) {
  const cut = t.text.lastIndexOf(" ") + 1;
  return `<article class="ln trap">
      <a class="pic" href="${esc(trapUrl(t))}" tabindex="-1" aria-hidden="true"><span class="mini" data-fen="${esc(t.fen)}" data-last="${esc(t.last)}"${t.color === "black" ? " data-flip" : ""}></span></a>
      <div class="nm"><div class="ti"><a href="${esc(trapUrl(t))}">${esc(t.title)}</a>${TRAP_STATUS[t.status] ? `<span class="pill st-${t.status}">${TRAP_STATUS[t.status]}</span>` : ""}</div>
        ${opening ? `<b class="small act-text">${esc(t.opening)}</b>` : ""}<div class="small"><span class="muted">${esc(t.text.slice(0, cut))}</span><b class="mv">${esc(t.text.slice(cut))}?</b></div>
        <div class="tags">${tag ? riskTag(t.risk) : ""}<span class="tag" title="${esc(fallsTitle(t))}">${fallsText(t)}</span><span class="tag good">${esc(t.gain)}</span></div>
        <p class="small">If they see it: <b class="${ownClass(t.worst)}">${ownScore(t.worst)}</b>, ${ownWords(t.worst)}</p></div>
      <div class="ft"><span class="acts"><a class="btn ghost sm" href="${esc(trapUrl(t))}" aria-label="Learn ${esc(t.title)}">Learn</a>${t.drill ? `<a class="btn ghost sm" href="${esc(trapUrl(t, "drill"))}" aria-label="Drill ${esc(t.title)}">Drill</a>` : ""}</span></div>
    </article>`;
}

// A grid that shows its cards in portions; boards are drawn when they come near the screen.
let grids = [];
function trapGrid(rows, { tag = false, opening = true, shown = TRAP_STEP } = {}) {
  const g = { rows, tag, opening, shown: Math.min(shown, rows.length) };
  grids.push(g);
  requestAnimationFrame(watchBoards);
  return `<div class="lines">${rows.slice(0, g.shown).map((t) => trapCard(t, g)).join("")}</div>${moreButton(g)}`;
}
const moreButton = (g) => (g.shown < g.rows.length ? `<button class="btn ghost more-traps" data-grid="${grids.indexOf(g)}">Show ${Math.min(TRAP_STEP, g.rows.length - g.shown)} more <span class="muted">(${g.rows.length - g.shown} left)</span></button>` : "");

const boardWatch = new IntersectionObserver((seen) => {
  for (const { isIntersecting, target: el } of seen) {
    if (!isIntersecting) continue;
    boardWatch.unobserve(el);
    const { fen, last } = el.dataset;
    el.outerHTML = miniBoard(fen, { flip: "flip" in el.dataset, marks: [last.slice(0, 2), last.slice(2, 4)], size: "100%" });
  }
}, { rootMargin: "400px" });
const watchBoards = () => document.querySelectorAll(".mini[data-fen]").forEach((el) => boardWatch.observe(el));

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-grid]");
  if (b) {
    const g = grids[b.dataset.grid], box = b.previousElementSibling, from = g.shown;
    g.shown = Math.min(from + TRAP_STEP, g.rows.length);
    box.insertAdjacentHTML("beforeend", g.rows.slice(from, g.shown).map((t) => trapCard(t, g)).join(""));
    b.outerHTML = moreButton(g);
    box.children[from].querySelector(".ti a").focus({ preventScroll: true });
    watchBoards();
  } else if (e.target.closest(".trap a")) sessionStorage.setItem("trap-from", location.href); // where the end of a drill leads back to
});

// ================================================================= the list

if ($("#traps")) (async () => {
  let data = null;
  let st = {};        // side, pack, sort, q
  const fold = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

  function read() {
    const h = new URLSearchParams(location.hash.slice(1));
    const pack = data.packs.find((p) => p.id === h.get("pack"));
    const saved = localStorage.getItem("op-side") === "black" ? "black" : "white";
    st = { side: pack ? pack.color : h.has("black") ? "black" : h.has("white") ? "white" : saved, pack: pack ? pack.id : "", sort: h.get("sort") === "falls" ? "falls" : "safe", q: h.get("q") || "" };
    localStorage.setItem("op-side", st.side);
  }
  const hash = (o = {}) => {
    const s = { ...st, ...o };
    return `#${s.pack ? `pack=${s.pack}` : s.side}${s.sort === "falls" ? "&sort=falls" : ""}${s.q ? `&q=${encodeURIComponent(s.q)}` : ""}`;
  };

  function draw(shown = []) {
    grids = [];
    boardWatch.disconnect();
    const packs = data.packs.filter((p) => p.color === st.side && p.traps);
    const pack = packs.find((p) => p.id === st.pack);
    const them = st.side === "white" ? "Black" : "White";
    $("#sides").innerHTML = ["white", "black"].map((k) => `<a class="chip${k === st.side ? " on" : ""}" href="${esc(hash({ side: k, pack: "" }))}"${k === st.side ? ' aria-current="true"' : ""}>${k === "white" ? "As White" : "As Black"}</a>`).join("");
    $("#pack").innerHTML = `<option value="">All openings (${packs.reduce((a, p) => a + p.traps, 0)})</option>${packs.map((p) => `<option value="${esc(p.id)}"${p === pack ? " selected" : ""}>${esc(p.opening)} (${p.traps})</option>`).join("")}`;
    if ($("#find").value !== st.q) $("#find").value = st.q;
    document.querySelectorAll("#sort [data-sort]").forEach((b) => { b.classList.toggle("on", b.dataset.sort === st.sort); b.setAttribute("aria-pressed", b.dataset.sort === st.sort); });
    const words = fold(st.q).split(/\s+/).filter(Boolean);
    const rows = data.traps.filter((t) => t.color === st.side && (!pack || t.pack === pack.id) && words.every((w) => fold(`${t.title} ${t.opening} ${t.text}`).includes(w)));
    const drill = rows.length && !words.length ? `<div class="btns"><a class="btn" href="/practice#traps=${pack ? pack.id : st.side}">Drill mixed</a>${pack ? pack.courses.map((c) => `<a class="btn ghost" href="/openings/${esc(c.id)}">Course: ${esc(c.title)}</a>`).join("") : ""}</div>` : "";
    const groups = data.risks.map((r) => ({ ...r, rows: rows.filter((t) => t.risk === r.id) })).filter((g) => g.rows.length);
    const jump = st.sort === "safe" && groups.length > 1 ? `<nav class="chips" aria-label="Jump to a group">${groups.map((g) => `<button class="chip" data-jump="${g.id}">${esc(g.name)} <b>${g.rows.length}</b></button>`).join("")}</nav>` : "";
    const top = `<section class="op-card trap-top"><div class="grow"><h2 role="status">${pack ? `${esc(pack.opening)}: ` : ""}${plural(rows.length, "trap")}</h2>
        ${pack ? pack.intro.map((p) => `<p>${esc(p)}</p>`).join("") : ""}
        <p class="muted">“If they see it” is the score, in pawns, when ${them} finds the best moves. Plus is good for you, minus is good for them: at −1 you are about a pawn down.</p></div>${drill}${jump}</section>`;
    if (!rows.length) {
      $("#traps").innerHTML = `${top}<p>No trap fits. ${words.length ? '<button class="linkbtn" data-clear>Clear the search</button>' : ""}</p>`;
      return;
    }
    if (st.sort === "falls") {
      const often = [...rows].sort((a, b) => (b.falls ?? -1) - (a.falls ?? -1) || b.games - a.games);
      $("#traps").innerHTML = `${top}<section>${trapGrid(often, { tag: true, opening: !pack, shown: shown[0] })}</section>`;
      return;
    }
    $("#traps").innerHTML = top + groups.map((g, i) => `<section class="risk risk-${g.id}" id="risk-${g.id}" tabindex="-1" aria-label="${esc(g.name)}"><header><h2>${esc(g.name)}</h2><p>${esc(g.text)}</p><span class="muted small">${plural(g.rows.length, "trap")}</span></header>
        ${trapGrid(g.rows, { opening: !pack, shown: shown[i] })}</section>`).join("");
  }

  const set = (o) => { st = { ...st, ...o }; history.replaceState(null, "", hash()); draw(); };
  try { data = await api("/api/traps"); } catch (e) {
    $("#traps").innerHTML = `<div class="op-card err">Couldn't load the traps: ${esc(e.message)}</div>`;
    return;
  }
  read();
  // coming back from a trap: the same portions, at the same place
  const kept = JSON.parse(sessionStorage.getItem("traps-at") || "null");
  const back = performance.getEntriesByType("navigation")[0]?.type === "back_forward" || /\/openings\/./.test(document.referrer);
  const same = back && kept && kept.hash === location.hash;
  $("#bar").hidden = false;
  draw(same ? kept.shown : []);
  if (same) window.scrollTo(0, kept.y);
  window.addEventListener("pagehide", () => sessionStorage.setItem("traps-at", JSON.stringify({ hash: location.hash, y: window.scrollY, shown: grids.map((g) => g.shown) })));
  window.addEventListener("hashchange", () => { read(); draw(); });
  $("#pack").addEventListener("change", (e) => set({ pack: e.target.value }));
  $("#sort").addEventListener("click", (e) => { const b = e.target.closest("[data-sort]"); if (b) set({ sort: b.dataset.sort }); });
  let wait = null;
  $("#find").addEventListener("input", (e) => { clearTimeout(wait); wait = setTimeout(() => set({ q: e.target.value.trim() }), 150); });
  $("#traps").addEventListener("click", (e) => {
    const j = e.target.closest("[data-jump]");
    if (j) { const el = $(`#risk-${j.dataset.jump}`); el.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth" }); el.focus({ preventScroll: true }); }
    if (e.target.closest("[data-clear]")) { set({ q: "" }); $("#find").focus(); }
  });
})();
