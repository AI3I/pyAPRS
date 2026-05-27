const tokenKey = "pyreporter_admin_token";

function setText(id, value) {
  const element = document.getElementById(id);
  if (element) element.textContent = value || "-";
}

async function api(path, options = {}) {
  const token = localStorage.getItem(tokenKey);
  const headers = Object.assign({}, options.headers || {});
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, Object.assign({}, options, {headers}));
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

async function loadHealth() {
  const health = await api("/api/health");
  setText("health", `Service online, version ${health.version}`);
}

async function loadStatus() {
  const status = await api("/api/admin/status");
  document.getElementById("login").classList.add("hidden");
  document.getElementById("dashboard").classList.remove("hidden");
  setText("node-call", status.node.call);
  setText("node-name", status.node.name);
  setText("node-locator", status.node.locator);
  setText("kiss-transport", status.kiss.transport);
  setText("kiss-tcp", `${status.kiss.tcp_host}:${status.kiss.tcp_port}`);
  setText("kiss-port", String(status.kiss.default_port));
  setText("aprs-runtime", status.aprs.runtime);
  setText("aprs-receive", status.aprs.receive);
  setText("aprs-is", status.aprs.aprs_is);
}

async function login(event) {
  event.preventDefault();
  const token = document.getElementById("token").value.trim();
  try {
    await api("/api/admin/login", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify({token}),
    });
    localStorage.setItem(tokenKey, token);
    setText("login-error", "");
    await loadStatus();
  } catch (error) {
    setText("login-error", error.message);
  }
}

document.getElementById("login-form").addEventListener("submit", login);
document.getElementById("logout").addEventListener("click", () => {
  localStorage.removeItem(tokenKey);
  document.getElementById("dashboard").classList.add("hidden");
  document.getElementById("login").classList.remove("hidden");
});

loadHealth().catch((error) => setText("health", error.message));
if (localStorage.getItem(tokenKey)) {
  loadStatus().catch(() => localStorage.removeItem(tokenKey));
}
