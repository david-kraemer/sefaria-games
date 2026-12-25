const PROMPTS = {
  book: "Book, optionally chapter: Shmuel / II Kings 4 / תהלים כג",
  parasha: "Parasha: Noach / Ki Tisa / בלק",
};

const HEAT_COLORS = {
  freezing: "#1d4ed8",
  cold: "#0284c7",
  warm: "#ca8a04",
  hot: "#ea580c",
  burning: "#dc2626",
  exact: "#7f1d1d",
};

const HISTORY_HEADERS = {
  he: ["#", "ניחוש", "חום", "משוב"],
  en: ["#", "Guess", "Heat", "Feedback"],
};

export function mount(container, ctx) {
  container.innerHTML = `
    <style>
      .hc-scroll { position: relative; margin: 1rem 0 1.4rem; padding-top: 1.5rem; }
      .hc-divs { display: flex; border: 1px solid color-mix(in srgb, currentColor 30%, transparent); border-radius: 6px; overflow: hidden; font-size: .85rem; }
      .hc-div { text-align: center; padding: .35rem .2rem; border-right: 1px solid color-mix(in srgb, currentColor 20%, transparent); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .hc-div:last-child { border-right: none; }
      .hc-divs[dir="rtl"] .hc-div { border-right: none; border-left: 1px solid color-mix(in srgb, currentColor 20%, transparent); }
      .hc-divs[dir="rtl"] .hc-div:last-child { border-left: none; }
      .hc-pins { position: relative; height: 0; }
      .hc-pin { position: absolute; top: -1.45rem; min-width: 1.25rem; height: 1.25rem; line-height: 1.25rem; text-align: center; border-radius: 999px; color: #fff; font-size: .75rem; font-weight: 700; cursor: default; }
      .hc-pin-target { top: .15rem; background: #7f1d1d; }
      .hc-table { width: 100%; border-collapse: collapse; margin: .75rem 0; font-size: .92rem; }
      .hc-table th, .hc-table td { text-align: start; padding: .35rem .45rem; border-bottom: 1px solid color-mix(in srgb, currentColor 18%, transparent); }
      .hc-heat { font-weight: 600; color: #fff; padding: .1rem .45rem; border-radius: 4px; display: inline-block; font-size: .85rem; }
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
        <tr id="hc-history-head"></tr>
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
  const isHe = () => ctx.getLang() === "he";

  function pickLang(bilingual, fallback = "") {
    if (!bilingual) return fallback;
    const lang = isHe() ? "he" : "en";
    return bilingual[lang] || bilingual.en || bilingual.he || fallback;
  }

  function positionPin(pin, position, rtl) {
    const pct = `${(position * 100).toFixed(2)}%`;
    if (rtl) {
      pin.style.right = pct;
      pin.style.transform = "translateX(50%)";
    } else {
      pin.style.left = pct;
      pin.style.transform = "translateX(-50%)";
    }
  }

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
    const rtl = isHe();

    const pins = document.createElement("div");
    pins.className = "hc-pins";
    for (let i = 0; i < view.guesses.length; i++) {
      const g = view.guesses[i];
      const pin = document.createElement("span");
      pin.className = "hc-pin";
      positionPin(pin, g.position, rtl);
      pin.style.background = HEAT_COLORS[g.heat] || "#666";
      pin.textContent = String(i + 1);
      pin.title = `#${i + 1} ${pickLang(g.unit_label, g.unit)} (${pickLang(g.feedback_bilingual, g.feedback)})`;
      pins.append(pin);
    }

    const divs = document.createElement("div");
    divs.className = "hc-divs";
    divs.dir = rtl ? "rtl" : "ltr";
    divs.lang = rtl ? "he" : "en";
    for (const d of view.divisions) {
      const seg = document.createElement("div");
      seg.className = "hc-div";
      seg.style.flex = String(d.count);
      const label = pickLang(d.label, d.name);
      seg.textContent = label;
      seg.title = `${label} (${d.count})`;
      divs.append(seg);
    }

    const children = [pins, divs];
    if (view.resolution && !view.resolution.won) {
      const r = view.resolution;
      const targetWrap = document.createElement("div");
      targetWrap.className = "hc-pins";
      const targetPin = document.createElement("span");
      targetPin.className = "hc-pin hc-pin-target";
      positionPin(targetPin, r.position, rtl);
      targetPin.textContent = "★";
      const unitText = pickLang(r.unit_label, r.unit);
      const refText = rtl && r.ref_he ? r.ref_he : r.ref;
      targetPin.title = `${unitText} (${refText})`;
      targetWrap.append(targetPin);
      children.push(targetWrap);
    }
    host.replaceChildren(...children);
  }

  function renderHistory() {
    const table = el("hc-table");
    const headRow = el("hc-history-head");
    const tbody = el("hc-history");
    if (!view || !view.guesses.length) {
      table.hidden = true;
      tbody.replaceChildren();
      return;
    }
    const rtl = isHe();
    table.hidden = false;
    table.dir = rtl ? "rtl" : "ltr";
    table.lang = rtl ? "he" : "en";
    const headers = HISTORY_HEADERS[rtl ? "he" : "en"];
    headRow.replaceChildren(
      ...headers.map((title) => {
        const th = document.createElement("th");
        th.textContent = title;
        return th;
      }),
    );

    tbody.replaceChildren(
      ...view.guesses.map((g, idx) => {
        const tr = document.createElement("tr");

        const numTd = document.createElement("td");
        numTd.textContent = String(idx + 1);

        const unitTd = document.createElement("td");
        unitTd.textContent = pickLang(g.unit_label, g.unit);

        const heatTd = document.createElement("td");
        const pill = document.createElement("span");
        pill.className = "hc-heat";
        pill.style.background = HEAT_COLORS[g.heat] || "#666";
        pill.textContent = pickLang(g.heat_label, g.heat);
        heatTd.append(pill);

        const feedbackTd = document.createElement("td");
        feedbackTd.textContent = pickLang(g.feedback_bilingual, g.feedback);

        tr.append(numTd, unitTd, heatTd, feedbackTd);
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
      const rtl = isHe();
      const link = document.createElement("a");
      link.href = r.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      const refText = rtl && r.ref_he ? r.ref_he : r.ref;
      const parashaText = r.parasha ? pickLang(r.unit_label, r.parasha) : null;
      link.textContent = parashaText ? `${parashaText}, ${refText}` : refText;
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
