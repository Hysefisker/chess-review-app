// The first visit, on the start page: where you play and your name, then the same screen shows how your games come in and
// the newest ones are analysed. What was chosen is kept in localStorage ("welcome"), so a reload goes on where it was.
"use strict";
const Welcome = (() => {
  const FIRST = 10;       // so many games are analysed at once, so there is something to see soon
  const MONTHS = 3;
  const plan = (() => { try { return JSON.parse(localStorage.getItem("welcome")) || {}; } catch (e) { return {}; } })();
  const keep = (x) => { Object.assign(plan, x); localStorage.setItem("welcome", JSON.stringify(plan)); };
  let done = null;        // draws the normal start page
  let run = 0;            // goes up when you start over; whatever still runs for the old one stops

  // a real turning point of a game, as the app shows it
  const SAMPLE = { fen: "4kr2/2p2p2/3p3p/1n1Bp3/4P3/2PP2RK/5P1P/8 w - - 2 30", uci: "c3c4", best: "d5c6", at: 58,
    wins: [53,52,54,51,55,51,51,44,57,58,58,56,57,54,61,54,57,53,55,51,52,52,52,49,49,42,47,44,45,37,43,44,53,49,44,42,56,53,61,41,67,64,68,71,70,58,77,76,77,49,50,50,62,53,55,48,51,50,82,44,44,21,45,43,45,14,14,14,14,14,14,10,11,8,9,8,10,9,10,9,11,7,8,7,7,7,7,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,50] };

  // Is there something to do before the normal page? `s` comes from /api/setup.
  const wanted = (s) => (!s.games ? !plan.skipped || location.hash === "#welcome" : !s.reviewed || plan.step === "analyse");

  function start(s, whenDone) {
    done = whenDone;
    if (s.games) return progress(s);
    if (plan.step === "fetch" && Date.now() - plan.since < 600000) return fetchGames(s);
    return form(s);
  }

  // ---------------------------------------------------------------- 1. who are you?
  function form(s, error = "") {
    run += 1;
    const names = (s && s.usernames) || {}, site = plan.site || Setup.site(names);
    $("#title").textContent = "Learn from your own games";
    $("#body").innerHTML = `<div class="welcome"><section>
        <p class="lead">Chess Review looks through the games you have played, shows the moves that decided them, and turns them into practice.</p>
        <form class="op-card" id="who">${Setup.siteChoice(site)}
          <label class="name" for="name"><span id="name-label"></span><input id="name" name="chess-name" autocomplete="off" autocapitalize="none" spellcheck="false" maxlength="60" aria-describedby="name-help name-error"></label>
          <p class="err" id="name-error" role="alert"></p>
          <div class="btns"><button class="btn big" id="go">Get my games</button></div>
          <p class="muted small" id="name-help">Only your name, no password. The games are public and stay on this computer.</p>
        </form>
        <div id="pgn-out" hidden></div>
        <div class="other">${Setup.pgnButton("I have a PGN file")}<button class="linkbtn" id="skip-all">Skip, I only want to learn openings</button></div></section>
      <figure class="op-card sample">${miniBoard(SAMPLE.fen, { arrows: [{ uci: SAMPLE.uci, color: RED }, { uci: SAMPLE.best, color: GREEN }], size: "100%",
    label: "A chess position. White played c4, Bishop c6 check was better." })}
        <figcaption><span class="muted small">This is what you get for each game</span><b>You were winning, but you missed a winning fork</b>
          <span class="small">You played <span class="key played"></span> c4. <span class="key better"></span> Bc6+ attacks the king and the knight at once.</span>
          ${ribbon(SAMPLE.wins, { h: 44, pins: [SAMPLE.at] })}<span class="muted small">Your winning chances through the game</span></figcaption></figure></div>`;
    const input = $("#name"), siteName = () => Setup.SITES[$("#who").elements.site.value].name;
    const label = () => { $("#name-label").textContent = `Your name on ${siteName()}`; };
    label();
    input.value = plan.name || names[site] || "";
    $("#who").addEventListener("change", (e) => { if (e.target.name === "site") { label(); fail(""); if (!input.value) input.value = names[e.target.value] || ""; } });
    input.addEventListener("input", () => fail(""));

    function fail(text) {
      $("#name-error").textContent = text;
      input.setAttribute("aria-invalid", !!text);
    }
    if (error) fail(error);
    input.focus({ preventScroll: true });

    function submit() {
      const name = input.value.trim().replace(/^@/, "");
      if (!name) { fail(`Type your ${siteName()} name first.`); input.focus(); return; }
      const picked = $("#who").elements.site.value;
      Setup.keepSite(picked);
      keep({ step: "fetch", site: picked, name, months: MONTHS, since: Date.now(), skipped: false });
      fetchGames(s);
    }
    $("#who").addEventListener("submit", (e) => { e.preventDefault(); submit(); });
    $("#skip-all").addEventListener("click", () => { keep({ step: null, skipped: true }); location.href = "/openings"; });
    Setup.pgnFiles({ input: $("#body .filebtn input"), zone: document.body, out: $("#pgn-out"), known: () => [input.value, ...Object.values(names)],
      done: async (r, name) => {
        if (!r.found) { form(s, "There are no finished games of normal chess in that file."); return; }
        keep({ step: "analyse", site: null, name: r.you || name, skipped: false, found: r.found });
        progress(await Setup.get());
      } });
  }

  // ---------------------------------------------------------------- 2. the games come in
  const STEP = (id, n) => `<div class="step" id="st-${id}"><span class="num">${n}</span><div class="grow"><b></b><small class="muted"></small><div class="slot"></div>${id === "engine" ? '<div id="engine" hidden></div>' : ""}</div></div>`;

  function step(id, state, title, text = "", percent) {
    const el = $(`#st-${id}`), slot = el.querySelector(".slot"), old = slot.querySelector(".bar");
    el.className = `step ${state}`;
    if (state === "done") el.querySelector(".num").textContent = "✓";
    el.querySelector("b").textContent = title;
    el.querySelector("small").textContent = text;
    if (state !== "next" || percent === undefined) { slot.innerHTML = ""; return; }
    if (old) Setup.fill(old, percent); else slot.innerHTML = Setup.bar(percent, title);
  }

  function screen(title) {
    $("#title").textContent = title;
    if ($("#st-games")) return;
    $("#body").innerHTML = `<div id="ready" aria-live="polite"></div><div class="getting"><section class="op-card" id="steps">${STEP("games", 1)}${STEP("engine", 2)}${STEP("analyse", 3)}
        <div class="btns" id="stuck" hidden></div></section>
      <aside class="op-card wait" id="wait"></aside></div><div class="last" id="first"></div>`;
    opening();
  }

  // something to do meanwhile: the opening the openings page would start with. The first one is known without asking.
  const RUY = { id: "ruy-lopez", title: "Ruy Lopez", color: "white", fen: "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 3 3", last: "f1b5" };
  async function opening(c = RUY) {
    $("#wait").innerHTML = `<a href="/openings/${esc(c.id)}#ch=start" tabindex="-1" aria-hidden="true">${miniBoard(c.fen, { flip: c.color === "black", marks: [c.last.slice(0, 2), c.last.slice(2, 4)], size: "100%" })}</a>
      <div><h2>Learn an opening while you wait</h2><p class="muted">The ${esc(c.title)}: short lessons, move by move, on the board. This goes on by itself.</p>
      <div class="btns"><a class="btn ghost" href="/openings/${esc(c.id)}#ch=start">Start with the basics</a></div></div>`;
    if (c !== RUY) return;
    const next = await api(`/api/courses?${learnQ()}`).then((l) => l.find((x) => x.next), () => null);
    if (next && next.id !== c.id && $("#wait")) opening(next);
  }

  // Stockfish comes in while the games do, if this computer can get it
  async function engine(mine) {
    let s = await Setup.get(), asked = false;
    while (mine === run && s.engine.problem) {
      const i = s.engine.install || {};
      const auto = s.engine.problem === "missing" && i.possible && i.state !== "error";
      if (!auto) {
        step("engine", "", "Get Stockfish, the free chess engine");
        await new Promise((ok) => { Setup.engineCard($("#engine"), s, ok); });
        s = await Setup.get();
        continue;
      }
      if (i.state !== "running" && !asked) {
        asked = true;
        try { await api("/api/engine/install", {}); } catch (e) { s.engine.install = { ...i, state: "error", error: e.message }; continue; }
      }
      step("engine", "next", "Getting Stockfish, the free chess engine", "It finds the moves that decided your games. You only need it once.", i.percent ?? null);
      await Setup.wait(1000);
      s = await Setup.get();
    }
    if (mine === run) step("engine", "done", "Stockfish, the free chess engine, is ready");
    return s;
  }

  async function fetchGames(s) {
    const mine = ++run, site = Setup.SITES[plan.site].name;
    screen("Getting your games");
    step("games", "next", `Looking for ${plan.name} on ${site}`, plan.months === "all" ? `No games in the last ${MONTHS} months, so we look at the older ones too. This can take a few minutes.` : "This takes a few seconds, longer if you play a lot.", null);
    step("engine", "", "Get Stockfish, the free chess engine");
    step("analyse", "", `Analyse your newest ${FIRST} games`);
    $("#stuck").hidden = false;
    $("#stuck").innerHTML = '<button class="linkbtn" id="over">That is not my name</button>';
    $("#over").addEventListener("click", () => { keep({ step: null }); form(s); });
    const ready = engine(mine).catch((e) => console.warn(e));
    let r = null;
    (async () => {
      while (!r) {
        await Setup.wait(1500);
        const f = (await Setup.get()).fetch;
        if (!r && mine === run && f && f.running && f.found) step("games", "next", `${plural(f.found, "game")} from ${site} so far`, plan.name, null);
      }
    })().catch(() => {});
    try {
      r = await api("/api/fetch", { username: plan.name, source: plan.site, months: plan.months });
    } catch (e) { r = {}; if (mine === run) { keep({ step: null }); form(s, e.message); } return; }
    // a very long list goes on after the answer; the newest games come first, so there is something to do already
    while (r.more && !r.found) {
      await Setup.wait(1500);
      const f = (await Setup.get()).fetch;
      r = { found: f.found, more: f.running };
    }
    if (mine !== run) return;
    if (!r.found && plan.months !== "all") {   // not played for a while: look through everything
      keep({ months: "all", since: Date.now() });
      fetchGames(s);
      return;
    }
    if (!r.found) {
      keep({ step: null });
      form(s, `${plan.name} has no finished games of normal chess on ${site} yet.`);
      return;
    }
    keep({ step: "analyse", found: r.found });
    progress(await Setup.get(), ready);
  }

  // ---------------------------------------------------------------- 3. the newest games are analysed
  const busy = (g) => g.status && ["queued", "running"].includes(g.status.state);
  const failed = (g) => !g.reviewed && g.status && g.status.state === "error";

  function gameCard(g) {
    const st = g.story, res = outcome(g), pc = g.status && g.status.total ? 100 * g.status.done / g.status.total : 0;
    const text = st ? esc(st.title) : g.reviewed ? "Ready" : failed(g) ? "This one couldn't be analysed" : busy(g) && g.status.state === "running" ? "Being analysed" : busy(g) ? "Waiting" : "Not analysed yet";
    return `<a class="op-card${g.reviewed ? "" : g.status && g.status.state === "queued" ? " later queued" : " later"}" href="/game/${encodeURIComponent(g.id)}"><div class="row between"><b class="who">${g.user_color ? `vs ${esc(oppName(g))}` : `${esc(g.white)}, ${esc(g.black)}`}</b><b class="${resClass(g)}">${esc(res)}</b></div>
      <p>${text}</p>${st ? ribbon(st.wins, { h: 44, pins: st.point ? [st.point.index] : [] }) : !busy(g) ? "" : Setup.bar(g.reviewed ? 100 : pc, `Analysis of the game against ${oppName(g)}`)}</a>`;
  }

  function drawReady(g) {
    if (!g || $("#ready a")) return;
    const pt = g.story && g.story.point, flip = g.user_color === "black";
    $("#ready").innerHTML = `<section class="op-card first ready">${g.story ? miniBoard(g.story.fen, { flip, arrows: pt ? [{ uci: pt.uci, color: RED }, { uci: pt.best_uci, color: GREEN }] : [] }) : ""}
      <div class="grow"><span class="act-text"><b>Your first game is ready</b></span><h2>${esc(g.story ? g.story.title : `Your game against ${oppName(g)}`)}</h2>
      <p class="muted">${g.story ? esc(g.story.text) : ""} The others go on meanwhile.</p></div><a class="btn" href="/game/${encodeURIComponent(g.id)}">Look at it</a></section>`;
  }

  async function newest() {
    const games = (await api("/api/games?around=newest")).slice(0, FIRST);
    const missing = games.filter((g) => g.reviewed && !g.story).map((g) => g.id);
    const tales = missing.length ? await api(`/api/stories?ids=${encodeURIComponent(missing.join(","))}`) : {};
    for (const g of games) g.story = g.story || tales[g.id];
    return games;
  }

  async function progress(s, ready = null) {
    const mine = ready ? run : ++run, site = plan.site && Setup.SITES[plan.site];
    keep({ step: "analyse" });
    const from = [plan.name, site && `on ${site.name}`].filter(Boolean).join(" ");
    screen("Your games are here");
    $("#stuck").hidden = true;
    const n = Math.min(FIRST, s.games), what = n === 1 ? "your game" : `your newest ${n} games`;
    step("games", "done", `${plural(s.games, "game")} found`, from);
    step("engine", s.engine.problem ? "" : "done", s.engine.problem ? "Get Stockfish, the free chess engine" : "Stockfish, the free chess engine, is ready");
    step("analyse", "", `Analyse ${what}`);
    try {
      const stockfish = ready || engine(mine);
      let games = await newest();
      if (mine !== run) return;
      const draw = () => { const html = games.map(gameCard).join(""); if ($("#first").dataset.html !== html) { $("#first").innerHTML = html; $("#first").dataset.html = html; } };
      draw();
      s = await stockfish || s;
      if (mine !== run) return;
      const todo = games.filter((g) => !g.reviewed);
      if (todo.some((g) => !busy(g))) await api("/api/analyze-unreviewed", { limit: todo.length });
      $("#title").textContent = "Your games are being analysed";
      for (;;) {
        [games, s] = await Promise.all([newest(), Setup.get()]);
        if (mine !== run) return;
        step("games", "done", `${plural(s.games, "game")} found`, from);
        Setup.pace(s.analysis);
        const over = games.filter((g) => g.reviewed || failed(g)).length;
        const part = games.filter((g) => !g.reviewed && busy(g) && g.status.total).reduce((a, g) => a + g.status.done / g.status.total, 0);
        step("analyse", "next", `Analysing ${what}`, [n > 1 ? `${over} of ${n} done` : "", Setup.leftText(s.analysis.left_s)].filter(Boolean).join(", "), 100 * (over + part) / games.length);
        draw();
        drawReady(games.find((g) => g.reviewed));
        if (!games.some(busy)) break;
        await Setup.wait(1500);
      }
      if (games.some((g) => g.reviewed)) { keep({ step: null }); done(); return; }
      if (s.engine.problem) { progress(s); return; } // it stopped working on the way: say what is wrong with it
      throw new Error((games.find(failed) || { status: {} }).status.error || "The analysis stopped before a game was finished.");
    } catch (e) {
      if (mine !== run) return;
      step("analyse", "", "The analysis stopped", e.message);
      $("#stuck").hidden = false;
      $("#stuck").innerHTML = '<button class="btn" id="over">Try again</button>';
      $("#over").addEventListener("click", async () => progress(await Setup.get()));
    }
  }

  return { wanted, start, form };
})();
