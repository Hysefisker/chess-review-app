// Getting going, on every page: where your games come from, PGN files, Stockfish, updates and closing the app.
"use strict";
const Setup = (() => {
  const SITES = { "chess.com": { name: "Chess.com", piece: "wP" }, lichess: { name: "Lichess", piece: "wN" } };
  const get = () => api("/api/setup");
  const wait = (ms) => new Promise((ok) => { setTimeout(ok, ms); });

  // A progress bar; percent null while nobody knows how long it takes. fill() moves it without drawing it again.
  function bar(percent, label) {
    const known = percent !== null && percent !== undefined;
    return `<div class="bar${known ? "" : " busy"}" role="progressbar" aria-label="${esc(label)}" aria-valuemin="0" aria-valuemax="100"${
      known ? ` aria-valuenow="${Math.round(percent)}"` : ""}><i${known ? ` style="width:${percent}%"` : ""}></i></div>`;
  }
  function fill(el, percent) {
    const known = percent !== null && percent !== undefined;
    el.classList.toggle("busy", !known);
    el.firstElementChild.style.width = known ? `${percent}%` : "";
    if (known) el.setAttribute("aria-valuenow", Math.round(percent)); else el.removeAttribute("aria-valuenow");
  }

  function leftText(s) {
    if (s === null || s === undefined) return "";
    if (s < 50) return "less than a minute left";
    const m = Math.max(1, Math.round(s / 60));
    return m < 90 ? `about ${m} min left` : `about ${Math.round(m / 60)} hours left`;
  }

  // Seconds per game, from the last time the app was at work: for guessing how long the rest will take
  function pace(a) {
    if (a.running && a.left_s && a.total > a.done) localStorage.setItem("pace", a.left_s / (a.total - a.done));
    return Number(localStorage.getItem("pace")) || 0;
  }

  // ---- the site: the one you used last, else the one with a name
  function site(names = {}) {
    const last = localStorage.getItem("site");
    return SITES[last] ? last : names.lichess && !names["chess.com"] ? "lichess" : "chess.com";
  }
  const keepSite = (s) => localStorage.setItem("site", s);
  const siteChoice = (on) => `<fieldset class="sites"><legend>Where do you play?</legend>${Object.entries(SITES).map(([k, s]) => `<label>
    <input type="radio" name="site" value="${k}"${k === on ? " checked" : ""}><img src="/piece/${s.piece}.svg" alt=""><b>${s.name}</b></label>`).join("")}</fieldset>`;

  // ---- PGN files: a button or a drop on `zone`. `out` shows what happens and asks who you are when that isn't clear.
  function names(text) {
    const n = new Map();
    for (const m of text.matchAll(/^\s*\[(?:White|Black)\s+"((?:[^"\\]|\\.)*)"\s*\]/gm)) {
      const name = m[1].replace(/\\(.)/g, "$1").trim();
      if (name && name !== "?") n.set(name, (n.get(name) || 0) + 1);
    }
    return [...n].sort((a, b) => b[1] - a[1]);
  }

  async function read(file) {
    const b = await file.arrayBuffer();
    try { return new TextDecoder("utf-8", { fatal: true }).decode(b); } catch (e) { return new TextDecoder("windows-1252").decode(b); }
  }

  function pgnFiles({ input, zone, out, known = () => [], done }) {
    const say = (html, bad) => { out.hidden = !html; out.className = `pgn-out${bad ? " err" : ""}`; out.innerHTML = html; };
    async function send(text, username) {
      say(`<p>Reading your games…</p>${bar(null, "Reading your games")}`);
      try {
        const r = await api("/api/import", { pgn: text, username });
        say("");
        done(r, username);
      } catch (e) { say(esc(e.message), true); }
    }
    async function take(files) {
      if (!files.length) return;
      const text = (await Promise.all([...files].map(read))).join("\n\n");
      if (!/^\s*\[\w+\s+"/m.test(text) && !/\b1\.\s*[a-hNKQRBO]/.test(text)) {
        say(`There are no chess games in ${files.length === 1 ? esc(files[0].name) : "these files"}. A PGN file is what a chess site gives you when you download a game.`, true);
        return;
      }
      const found = names(text), mine = known().filter(Boolean).map((x) => x.toLowerCase());
      const me = found.find(([n]) => mine.includes(n.toLowerCase()));
      if (me || !found.length) { send(text, me ? me[0] : null); return; }
      if (found[0][1] > 2 && found[0][1] > 2 * (found[1] ? found[1][1] : 0)) { send(text, found[0][0]); return; }
      say(`<p><b>Which player are you?</b></p><div class="btns">${found.slice(0, 6).map(([n], i) => `<button type="button" class="btn ghost" data-who="${i}">${esc(n)}</button>`).join("")}
        <button type="button" class="linkbtn" data-who="">None of them</button></div>`);
      out.onclick = (e) => {
        const b = e.target.closest("[data-who]");
        if (b) send(text, b.dataset.who === "" ? null : found[b.dataset.who][0]);
      };
      out.querySelector("button").focus();
    }
    input.addEventListener("change", () => { take([...input.files]).finally(() => { input.value = ""; }); });
    const files = (e) => e.dataTransfer && [...e.dataTransfer.types].includes("Files");
    zone.addEventListener("dragover", (e) => { if (files(e)) { e.preventDefault(); zone.classList.add("dropping"); } });
    zone.addEventListener("dragleave", (e) => { if (!zone.contains(e.relatedTarget)) zone.classList.remove("dropping"); });
    zone.addEventListener("drop", (e) => {
      if (!files(e)) return;
      e.preventDefault();
      zone.classList.remove("dropping");
      take([...e.dataTransfer.files]);
    });
  }
  const pgnButton = (text) => `<label class="filebtn linkbtn">${text}<input type="file" accept=".pgn,.txt,application/x-chess-pgn" multiple></label>`;

  // ---- Stockfish: a card in `el` while it is missing or blocked. onReady runs once it works.
  function engineCard(el, s, onReady = () => {}) {
    const { problem, text, install = {} } = s.engine;
    el.hidden = !problem;
    if (!problem) { el.innerHTML = ""; return; }
    const look = async (again) => {
      // asking for an analysis makes the app try a blocked Stockfish once more
      if (again && problem === "blocked") await api("/api/analyze-unreviewed", { limit: 1 }).catch(() => {});
      const now = await get();
      engineCard(el, now, onReady);
      if (!now.engine.problem) onReady(now);
    };
    const busy = install.state === "running";
    const card = (title, body) => { el.innerHTML = `<section class="op-card engine"><h2>${title}</h2>${body}</section>`; };
    if (busy) {
      const old = el.querySelector(".bar"), at = install.percent ?? null;
      if (old) fill(old, at); else card("Getting Stockfish…", `<p class="muted">You can keep using the app meanwhile.</p>${bar(at, "Getting Stockfish")}`);
      setTimeout(look, 1000);
    } else if (problem === "blocked") {
      card("Your games can't be analysed right now", `<p class="muted">${esc(text || "Something on this computer stops Stockfish, the chess engine.")}</p>
        ${install.error ? `<p class="err" role="alert">${esc(install.error)}</p>` : ""}<div class="btns">${install.possible ? '<button class="btn" data-get>Get the official Stockfish</button>' : ""}
        <button class="btn ghost" data-look>Try again</button></div>`);
    } else if (install.possible) {
      card("One more piece: Stockfish, the free chess engine", `<p class="muted">It finds the moves that decided your games. You only need to get it once.</p>
        ${install.error ? `<p class="err" role="alert">${esc(install.error)}</p>` : ""}<div class="btns"><button class="btn" data-get>${install.error ? "Try again" : "Get it"}</button></div>`);
    } else {
      card("One more piece: Stockfish, the free chess engine", `<p class="muted">${esc(install.error || text || "It finds the moves that decided your games.")}</p>
        <div class="btns"><button class="btn ghost" data-look>Look for it again</button></div>`);
    }
    el.onclick = async (e) => {
      if (e.target.closest("[data-look]")) { e.target.disabled = true; look(true); }
      if (!e.target.closest("[data-get]")) return;
      e.target.disabled = true;
      let now;
      try { now = await api("/api/engine/install", {}); } catch (err) { now = { ...install, state: "error", error: err.message }; }
      engineCard(el, { engine: { problem, text, install: now } }, onReady);
      if (now.state !== "running") look();
    };
  }

  // ---- the settings window: a newer version, and what this app is
  const notes = (t) => esc(t).replace(/^#+\s*/gm, "").replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/^\s*[-*]\s+/gm, "• ");

  function drawUpdate(u) {
    const box = $("#update-box");
    box.hidden = $("#update-btn").hidden = !u.available;
    $("#settings-btn").classList.toggle("dot", !!u.available);
    if (!u.available) return;
    box.innerHTML = `<b>Version ${esc(u.latest)} is ready</b>
      ${u.notes ? `<details><summary>What's new</summary><div class="notes">${notes(u.notes)}</div></details>` : ""}
      <div class="btns">${u.can_install ? '<button class="btn" id="update-now">Update now</button>'
    : u.url ? `<a class="btn" href="${esc(u.url)}" target="_blank" rel="noopener">Get it</a>` : ""}</div><p id="update-msg" class="small${u.error ? " err" : ""}" role="status">${esc(u.error || "")}</p>`;
    if ($("#update-now")) $("#update-now").addEventListener("click", () => install(u.version));
  }

  async function install(old) {
    const say = (text, bad) => { $("#update-msg").className = `small${bad ? " err" : ""}`; $("#update-msg").textContent = text; };
    const button = $("#update-now");
    button.disabled = true;
    const text = "Getting the new version. Chess Review starts again by itself, your games stay.";
    say(text);
    let since = Date.now();
    try { await api("/api/update/install", {}); } catch (e) { say(e.message, true); button.disabled = false; return; }
    watching = false; // the app goes away for a moment now, that is no reason to worry anybody
    for (;;) {
      await wait(1500);
      let u = null;
      try { u = await (await fetch("/api/update", { cache: "no-store" })).json(); } catch (e) { /* restarting */ }
      if (u && u.version !== old) { location.reload(); return; }
      if (u && u.error) { say(u.error, true); button.disabled = false; watching = true; return; }
      if (u && u.percent) say(`${text} ${u.percent}%`);
      if (since && Date.now() - since > 180000) {
        since = 0;
        say("This takes longer than usual. If nothing happens, close Chess Review and open it again.");
      }
    }
  }

  async function about() {
    let u;
    try { u = await api("/api/update"); } catch (e) { return; }
    $("#version").textContent = `Chess Review ${u.version}`;
    drawUpdate(u);
    $("#quit").hidden = !u.can_quit;
    const repo = /^https:\/\/github\.com\/[^/]+\/[^/]+/.exec(u.url || "");
    $("#source").hidden = !repo;
    if (repo) $("#source").href = repo[0];
  }
  $("#update-btn").addEventListener("click", () => openSettings());
  $("#quit").addEventListener("click", async () => {
    try { await api("/api/quit", {}); } catch (e) { return; }
    $("#settings").close();
    gone("Chess Review is closed.", "You can close this tab. To start it again, open Chess Review on your computer.");
  });
  about();

  return { SITES, get, bar, fill, leftText, pace, site, keepSite, siteChoice, pgnFiles, pgnButton, engineCard, wait };
})();
