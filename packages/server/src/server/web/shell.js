const $ = (id) => document.getElementById(id);

let currentUser = null;
let currentGame = null;
let currentManifests = [];
let currentLang = localStorage.getItem("lang") === "en" ? "en" : "he";

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, { ...options, headers });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Request failed (${response.status})`);
  }
  return data;
}

function renderAuthBar() {
  const bar = $("auth-bar");
  $("auth-error").textContent = "";
  if (currentUser) {
    const label = document.createElement("span");
    label.textContent = `Signed in as ${currentUser.username}`;
    const logoutBtn = document.createElement("button");
    logoutBtn.type = "button";
    logoutBtn.textContent = "Log out";
    logoutBtn.onclick = async () => {
      await api("/api/auth/logout", { method: "POST" });
      currentUser = null;
      renderAuthBar();
      currentGame?.onAuthChange?.(null);
    };
    bar.replaceChildren(label, logoutBtn);
    return;
  }

  const form = document.createElement("form");
  form.className = "bar";
  form.innerHTML = `
    <input name="username" placeholder="Username" minlength="2" maxlength="32" required autocomplete="username">
    <input name="password" type="password" placeholder="Password (8+ chars)" minlength="8" required autocomplete="current-password">
    <button type="submit" data-action="login">Log in</button>
    <button type="submit" data-action="register">Register</button>
  `;
  let submitAction = "login";
  for (const btn of form.querySelectorAll("button[type=submit]")) {
    btn.onclick = () => {
      submitAction = btn.dataset.action;
    };
  }
  form.onsubmit = async (event) => {
    event.preventDefault();
    $("auth-error").textContent = "";
    const username = form.elements.username.value;
    const password = form.elements.password.value;
    try {
      currentUser = await api(`/api/auth/${submitAction}`, {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      renderAuthBar();
      currentGame?.onAuthChange?.(currentUser);
    } catch (err) {
      $("auth-error").textContent = err.message;
    }
  };
  bar.replaceChildren(form);
}

async function mountGame(gameId) {
  currentGame?.unmount?.();
  currentGame = null;
  const root = $("game-root");
  root.replaceChildren();
  const manifest = currentManifests.find((m) => m.id === gameId);
  if (!manifest) return;
  const mod = await import(`/web/games/${gameId}.js`);
  currentGame =
    mod.mount(root, {
      manifest,
      api,
      getLang: () => currentLang,
      getUser: () => currentUser,
    }) || null;
}

async function init() {
  const savedRadio = document.querySelector(`[name=lang][value="${currentLang}"]`);
  if (savedRadio) savedRadio.checked = true;
  for (const radio of document.querySelectorAll("[name=lang]")) {
    radio.onchange = () => {
      currentLang = radio.value;
      localStorage.setItem("lang", currentLang);
      currentGame?.onLangChange?.(currentLang);
    };
  }

  try {
    currentUser = await api("/api/auth/me");
  } catch {
    currentUser = null;
  }
  renderAuthBar();

  currentManifests = await api("/api/games");
  const select = $("game-select");
  select.replaceChildren(
    ...currentManifests.map((m) => new Option(m.title, m.id)),
  );
  select.onchange = () => mountGame(select.value);
  if (currentManifests.length > 0) {
    await mountGame(currentManifests[0].id);
  }
}

init();
