const PROMPTS = {
  book: "Book, optionally chapter: Shmuel / II Kings 4 / תהלים כג",
  parasha: "Parasha: Noach / Ki Tisa / בלק",
};

const HEAT_COLORS = {
  freezing: "#3b82f6",
  cold: "#06b6d4",
  warm: "#ca8a04",
  hot: "#ea580c",
  burning: "#dc2626",
  exact: "#16a34a",
};

const DIR_LABELS = {
  earlier: "← earlier",
  later: "→ later",
  exact: "✓ exact",
};

export function mount(container, ctx) {
  container.innerHTML = `
    <style>
      .hc-scroll { position: relative; margin: 1rem 0 1.4rem; padding-top: 1.5rem; }
      .hc-divs { display: flex; border: 1px solid color-mix(in srgb, currentColor 30%, transparent); border-radius: 6px; overflow: hidden; font-size: .8rem; }
      .hc-div { text-align: center; padding: .35rem .2rem; border-right: 1px solid color-mix(in srgb, currentColor 20%, transparent); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .hc-div:last-child { border-right: none; }
      .hc-pins { position: relative; height: 0; }
      .hc-pin { position: absolute; top: -1.45rem; transform: translateX(-50%); min-width: 1.25rem; height: 1.25rem; line-height: 1.25rem; text-align: center; border-radius: 999px; color: #fff; font-size: .75rem; font-weight: 700; cursor: default; }
      .hc-pin-target { top: .15rem; background: #16a34a; }
      .hc-table { width: 100%; border-collapse: collapse; margin: .75rem 0; font-size: .92rem; }
      .hc-table th, .hc-table td { text-align: left; padding: .35rem .45rem; border-bottom: 1px solid color-mix(in srgb, currentColor 18%, transparent); }
      .hc-heat { font-weight: 600; text-transform: capitalize; }
    </style>
    <h2>Hot-or-Cold Tanakh</h2>
    <div class="bar">
      <label><input type="radio" name="hc-mode" value="book" checked> Book (Tanakh)</label>
      <label><input type="radio" name="hc-mode" value="parasha"> Parasha (Torah)</label>
      <label>Seed <input id="hc-seed" placeholder="Optional daily/shared seed" size="18"></label>
      <button type="button" id="hc-start">New verse</button>
    </div>
    <p id="hc-verse"></p>
    <p id="hc-attempts" class="muted"></p>
    <div id="hc-scroll" class="hc-scroll" hidden></div>
    <form id="hc-form" hidden>
      <input id="hc-answer" class="full-input" dir="auto" autocomplete="off">
      <button type="submit" id="hc-guess">Guess</button>
      <button type="button" id="hc-quit">Give up</button>
      <button type="button" id="hc-next" hidden>Next verse</button>
    </form>
    <p id="hc-result" role="status"></p>
    <table id="hc-table" class="hc-table" hidden>
      <thead>
        <tr><th>#</th><th>Guess</th><th>Direction</th><th>Distance</th><th>Heat</th><th>Feedback</th></tr>
      </thead>
      <tbody id="hc-history"></tbody>
    </table>
    <p id="hc-attribution" class="muted"></p>
    <h3>Record</h3>
    <p id="hc-totals"></p>
    <p id="hc-distribution" class="muted"></p>
    <p><button type="button" id="hc-clear">Clear my record</button></p>
  `;

  const el = (id) => container.querySelector(`#${id}`);
  let mounted = true;
  let sessionId = null;
  let view = null;
  let pendingAction = false;
  let startToken = 0;
  let statsToken = 0;

  const mode = () => container.querySelector("[name=hc-mode]:checked").value;

  function fillVerse(target, verse) {
    const code = ctx.getLang() === "en" && verse.en ? "en" : "he";
    target.className = code;
    target.lang = code;
    target.dir = code === "he" ? "rtl" : "ltr";
    target.textContent = verse[code];
  }

  function setPlaying(active) {
    el("hc-answer").hidden = !active;
    el("hc-guess").hidden = !active;
    el("hc-quit").hidden = !active;
    el("hc-next").hidden = active;
  }

  function clearBoard(message = "") {
    sessionId = null;
    view = null;
    el("hc-form").hidden = true;
    el("hc-scroll").hidden = true;
    el("hc-table").hidden = true;
    el("hc-history").replaceChildren();
    el("hc-verse").textContent = "";
    el("hc-attempts").textContent = "";
    el("hc-attribution").textContent = "";
    el("hc-result").textContent = message;
  }

  function renderScroll() {
    const host = el("hc-scroll");
    if (!view || !view.divisions || !view.divisions.length) {
      host.hidden = true;
      return;
    }
    host.hidden = false;

    const pins = document.createElement("div");
    pins.className = "hc-pins";
    for (let i = 0; i < view.guesses.length; i++) {
      const g = view.guesses[i];
      const pin = document.createElement("span");
      pin.className = "hc-pin";
      pin.style.left = `${(g.position * 100).toFixed(2)}%`;
      pin.style.background = HEAT_COLORS[g.heat] || "#666";
      pin.textContent = String(i + 1);
      pin.title = `#${i + 1} ${g.unit}: ${g.feedback} (${g.heat})`;
      pins.append(pin);
    }

    const divs = document.createElement("div");
    divs.className = "hc-divs";
    for (const d of view.divisions) {
      const seg = document.createElement("div");
      seg.className = "hc-div";
      seg.style.flex = String(d.count);
      seg.textContent = d.name;
      seg.title = `${d.name} (${d.count})`;
      divs.append(seg);
    }

    const children = [pins, divs];
    if (view.resolution && !view.resolution.won) {
      const targetWrap = document.createElement("div");
      targetWrap.className = "hc-pins";
      const targetPin = document.createElement("span");
      targetPin.className = "hc-pin hc-pin-target";
      targetPin.style.left = `${(view.resolution.position * 100).toFixed(2)}%`;
      targetPin.textContent = "★";
      targetPin.title = `Answer: ${view.resolution.unit} (${view.resolution.ref})`;
      targetWrap.append(targetPin);
      children.push(targetWrap);
    }
    host.replaceChildren(...children);
  }

  function renderHistory() {
    const table = el("hc-table");
    const tbody = el("hc-history");
    if (!view || !view.guesses.length) {
      table.hidden = true;
      tbody.replaceChildren();
      return;
    }
    table.hidden = false;
    tbody.replaceChildren(
      ...view.guesses.map((g, idx) => {
        const tr = document.createElement("tr");
        const cells = [
          String(idx + 1),
          g.unit,
          DIR_LABELS[g.direction] || g.direction,
          g.distance === 0 ? "0" : String(g.distance),
          g.heat,
          g.feedback,
        ];
        for (let c = 0; c < cells.length; c++) {
          const td = document.createElement("td");
          td.textContent = cells[c];
          if (c === 4) {
            td.className = "hc-heat";
            td.style.color = HEAT_COLORS[g.heat] || "inherit";
          }
          tr.append(td);
        }
        return tr;
      }),
    );
  }

  function render() {
    if (!mounted || !view) return;
    fillVerse(el("hc-verse"), view.verse);
    el("hc-attempts").textContent = view.finished
      ? `Finished in ${view.attempts_used} of ${view.max_attempts} guesses.`
      : `${view.attempts_used} of ${view.max_attempts} guesses used (${view.attempts_remaining} remaining)`;

    renderScroll();
    renderHistory();

    const attrs = (view.attributions || [])
      .filter((a) => a.version_title)
      .map((a) => `${a.version_title} (${a.license})`);
    el("hc-attribution").textContent = attrs.length ? `Sources: ${attrs.join(" · ")}` : "";

    if (view.resolution) {
      const r = view.resolution;
      const link = document.createElement("a");
      link.href = r.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = r.parasha ? `${r.parasha}, ${r.ref}` : r.ref;
      const prefix = r.won
        ? `Solved in ${r.attempts}/${view.max_attempts}${r.chapter_bonus ? " (+chapter bonus)" : ""}. +${r.score}. `
        : r.gave_up
          ? "Gave up. "
          : "Out of attempts. ";
      el("hc-result").replaceChildren(prefix, link);
      setPlaying(false);
    }
  }

  function report(err) {
    if (!mounted) return;
    el("hc-result").textContent = err.message;
  }

  async function loadStats() {
    if (!mounted) return;
    const token = ++statsToken;
    if (!ctx.getUser()) {
      el("hc-totals").textContent = "Sign in to play and track your record.";
      el("hc-distribution").textContent = "";
      return;
    }
    const selectedMode = mode();
    try {
      const stats = await ctx.api(
        `/api/games/hot_cold/stats?mode=${encodeURIComponent(selectedMode)}`,
      );
      if (!mounted || token !== statsToken) return;
      const avg = stats.average_turns !== null ? `, avg ${stats.average_turns} turns` : "";
      el("hc-totals").textContent =
        `${stats.won} of ${stats.played} won, ${stats.score} points${avg}`;
      const distEntries = Object.entries(stats.distribution || {}).map(
        ([tries, count]) => `${tries}: ${count}`,
      );
      el("hc-distribution").textContent = distEntries.length
        ? `Wins by attempts: ${distEntries.join(" · ")}`
        : "";
    } catch (err) {
      if (!mounted || token !== statsToken) return;
      report(err);
    }
  }

  async function startSession() {
    if (!mounted) return;
    const token = ++startToken;
    if (!ctx.getUser()) {
      clearBoard("Sign in or register above to start playing.");
      await loadStats();
      return;
    }
    const selectedMode = mode();
    clearBoard();
    el("hc-answer").value = "";
    el("hc-answer").placeholder = PROMPTS[selectedMode];
    const seed = el("hc-seed").value.trim() || null;
    try {
      const data = await ctx.api("/api/games/hot_cold/sessions", {
        method: "POST",
        body: JSON.stringify({ mode: selectedMode, seed }),
      });
      if (!mounted || token !== startToken) return;
      sessionId = data.session_id;
      view = data.view;
      el("hc-form").hidden = false;
      setPlaying(true);
      render();
      el("hc-answer").focus();
    } catch (err) {
      if (!mounted || token !== startToken) return;
      clearBoard(err.message);
    }
  }

  async function sendAction(action, payload = {}) {
    if (!mounted || !sessionId || pendingAction) return;
    const activeSessionId = sessionId;
    const activeToken = startToken;
    pendingAction = true;
    el("hc-guess").disabled = true;
    el("hc-quit").disabled = true;
    el("hc-result").textContent = "";
    try {
      const data = await ctx.api(`/api/games/hot_cold/sessions/${activeSessionId}/action`, {
        method: "POST",
        body: JSON.stringify({ action, payload }),
      });
      if (!mounted || activeToken !== startToken) return;
      view = data.view;
      el("hc-answer").value = "";
      if (data.finished) {
        sessionId = null;
      }
      render();
      if (data.finished) {
        el("hc-next").focus();
        await loadStats();
      } else {
        el("hc-answer").focus();
      }
    } catch (err) {
      if (!mounted || activeToken !== startToken) return;
      report(err);
    } finally {
      pendingAction = false;
      if (mounted) {
        el("hc-guess").disabled = false;
        el("hc-quit").disabled = false;
      }
    }
  }

  el("hc-form").onsubmit = (event) => {
    event.preventDefault();
    if (!el("hc-next").hidden) return;
    sendAction("guess", { answer: el("hc-answer").value });
  };
  el("hc-quit").onclick = () => sendAction("give_up");
  el("hc-next").onclick = () => startSession();
  el("hc-start").onclick = () => startSession();
  el("hc-clear").onclick = async () => {
    if (!mounted || !ctx.getUser()) return;
    if (!confirm("Permanently delete your entire game record?")) return;
    try {
      await ctx.api("/api/me/record", { method: "DELETE" });
      if (!mounted) return;
      await loadStats();
    } catch (err) {
      report(err);
    }
  };
  for (const radio of container.querySelectorAll("[name=hc-mode]")) {
    radio.onchange = () => {
      startSession();
      loadStats();
    };
  }

  startSession();
  loadStats();

  return {
    onLangChange: () => render(),
    onAuthChange: () => {
      startSession();
      loadStats();
    },
    unmount: () => {
      mounted = false;
      startToken += 1;
      statsToken += 1;
      container.replaceChildren();
    },
  };
}
