const PROMPTS = {
  book: "Book, optionally chapter: Shmuel / II Kings 4 / תהלים כג",
  parasha: "Parasha: Noach / Ki Tisa / בלק",
};

export function mount(container, ctx) {
  container.innerHTML = `
    <h2>Where is it from?</h2>
    <div class="bar">
      <label><input type="radio" name="wf-mode" value="book" checked> Book (Tanakh)</label>
      <label><input type="radio" name="wf-mode" value="parasha"> Parasha (Torah)</label>
      <label>Seed <input id="wf-seed" placeholder="Optional daily/shared seed" size="18"></label>
      <button type="button" id="wf-start">New verse</button>
    </div>
    <p id="wf-verse"></p>
    <div id="wf-hints"></div>
    <form id="wf-form" hidden>
      <input id="wf-answer" class="full-input" dir="auto" autocomplete="off">
      <button type="submit" id="wf-guess">Guess</button>
      <button type="button" id="wf-hint">Hint (−0.2)</button>
      <button type="button" id="wf-quit">Give up</button>
      <button type="button" id="wf-next" hidden>Next verse</button>
    </form>
    <p id="wf-result" role="status"></p>
    <p id="wf-attribution" class="muted"></p>
    <h3>Record</h3>
    <p id="wf-totals"></p>
    <div id="wf-confusions"></div>
    <p><button type="button" id="wf-clear">Clear my record</button></p>
  `;

  const el = (id) => container.querySelector(`#${id}`);
  let sessionId = null;
  let view = null;

  const mode = () => container.querySelector("[name=wf-mode]:checked").value;

  function fillVerse(target, verse) {
    const code = ctx.getLang() === "en" && verse.en ? "en" : "he";
    target.className = code;
    target.lang = code;
    target.dir = code === "he" ? "rtl" : "ltr";
    target.textContent = verse[code];
  }

  function makeCard(label, verse) {
    const div = document.createElement("div");
    div.className = "card";
    div.append(label);
    if (verse) {
      const p = document.createElement("p");
      fillVerse(p, verse);
      div.append(p);
    }
    return div;
  }

  function setPlaying(active) {
    el("wf-answer").hidden = !active;
    el("wf-guess").hidden = !active;
    el("wf-hint").hidden = !active;
    el("wf-quit").hidden = !active;
    el("wf-next").hidden = active;
  }

  function render() {
    if (!view) return;
    fillVerse(el("wf-verse"), view.verse);
    el("wf-hints").replaceChildren(
      ...view.hints.map((h) =>
        makeCard(h.note ? `${h.label}: ${h.note}` : h.label, h.verse),
      ),
    );
    el("wf-hint").disabled = !view.more_hints;

    const attrs = (view.attributions || [])
      .filter((a) => a.version_title)
      .map((a) => `${a.version_title} (${a.license})`);
    el("wf-attribution").textContent = attrs.length ? `Sources: ${attrs.join(" · ")}` : "";

    if (view.resolution) {
      const r = view.resolution;
      const link = document.createElement("a");
      link.href = r.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = r.parasha ? `${r.parasha}, ${r.ref}` : r.ref;
      el("wf-result").replaceChildren(
        `${r.correct ? "Correct" : "Missed"}${r.chapter_bonus ? ", chapter too" : ""}. +${r.score}. `,
        link,
      );
      setPlaying(false);
    }
  }

  function report(err) {
    el("wf-result").textContent = err.message;
  }

  async function loadStats() {
    if (!ctx.getUser()) {
      el("wf-totals").textContent = "Sign in to play and track your record.";
      el("wf-confusions").replaceChildren();
      return;
    }
    const stats = await ctx.api(`/api/games/where_from/stats?mode=${encodeURIComponent(mode())}`);
    el("wf-totals").textContent =
      `${stats.correct} of ${stats.played} correct, ${stats.score} points`;
    el("wf-confusions").replaceChildren(
      ...stats.confusions.map((c) =>
        makeCard(`${c.book}, mistaken for ${c.guess} (${c.count}×)`),
      ),
    );
  }

  async function startSession() {
    if (!ctx.getUser()) {
      el("wf-form").hidden = true;
      el("wf-verse").textContent = "";
      el("wf-hints").replaceChildren();
      el("wf-result").textContent = "Sign in or register above to start playing.";
      await loadStats();
      return;
    }
    el("wf-result").textContent = "";
    el("wf-answer").value = "";
    el("wf-answer").placeholder = PROMPTS[mode()];
    const seed = el("wf-seed").value.trim() || null;
    const data = await ctx.api("/api/games/where_from/sessions", {
      method: "POST",
      body: JSON.stringify({ mode: mode(), seed }),
    });
    sessionId = data.session_id;
    view = data.view;
    el("wf-form").hidden = false;
    setPlaying(true);
    render();
    el("wf-answer").focus();
  }

  async function sendAction(action, payload = {}) {
    const data = await ctx.api(`/api/games/where_from/sessions/${sessionId}/action`, {
      method: "POST",
      body: JSON.stringify({ action, payload }),
    });
    view = data.view;
    render();
    if (data.finished) {
      el("wf-next").focus();
      await loadStats();
    }
  }

  el("wf-form").onsubmit = (event) => {
    event.preventDefault();
    if (!el("wf-next").hidden) return;
    sendAction("guess", { answer: el("wf-answer").value }).catch(report);
  };
  el("wf-hint").onclick = () => sendAction("hint").catch(report);
  el("wf-quit").onclick = () => sendAction("give_up").catch(report);
  el("wf-next").onclick = () => startSession().catch(report);
  el("wf-start").onclick = () => startSession().catch(report);
  el("wf-clear").onclick = async () => {
    if (!ctx.getUser()) return;
    if (!confirm("Permanently delete your entire game record?")) return;
    await ctx.api("/api/me/record", { method: "DELETE" }).then(loadStats).catch(report);
  };
  for (const radio of container.querySelectorAll("[name=wf-mode]")) {
    radio.onchange = () => {
      startSession().catch(report);
      loadStats().catch(report);
    };
  }

  startSession().catch(report);
  loadStats().catch(report);

  return {
    onLangChange: () => render(),
    onAuthChange: () => {
      sessionId = null;
      view = null;
      startSession().catch(report);
      loadStats().catch(report);
    },
    unmount: () => {
      container.replaceChildren();
    },
  };
}
