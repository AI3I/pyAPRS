const tokenKey = "pyaprs_admin_token";
let refreshTimer = null;
let configLoaded = false;

function setText(id, value) {
  const element = document.getElementById(id);
  if (element) element.textContent = value || "-";
}

function formatBool(value) {
  return value ? "yes" : "no";
}

function formatCount(value) {
  return String(value ?? 0);
}

function formatState(stats) {
  if (stats.connected) return "connected";
  if (stats.running) return "running";
  if (stats.enabled) return "enabled";
  return "disabled";
}

function setStatusPill(id, state) {
  const element = document.getElementById(id);
  if (!element) return;
  element.textContent = state || "-";
  element.classList.remove("ok", "warn", "off");
  if (state === "connected" || state === "active") element.classList.add("ok");
  else if (state === "running" || state === "enabled" || state === "idle") element.classList.add("warn");
  else element.classList.add("off");
}

async function api(path, options = {}) {
  const token = localStorage.getItem(tokenKey);
  const headers = Object.assign({}, options.headers || {});
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, Object.assign({}, options, {headers}));
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/api/admin/login") {
    showLogin("Session expired. Log in again.");
  }
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

function showLogin(message = "") {
  localStorage.removeItem(tokenKey);
  if (refreshTimer) {
    window.clearInterval(refreshTimer);
    refreshTimer = null;
  }
  document.getElementById("dashboard").classList.add("hidden");
  document.getElementById("login").classList.remove("hidden");
  setText("login-error", message);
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
  setText("sidebar-node-call", status.node.call);
  setText("node-name", status.node.name);
  setText("node-locator", status.node.locator);
  setText("kiss-transport", status.kiss.transport);
  setText("kiss-tcp", `${status.kiss.tcp_host}:${status.kiss.tcp_port}`);
  setText("kiss-port", String(status.kiss.default_port));
  setText("aprs-runtime", status.aprs.runtime);
  setText("aprs-receive", status.aprs.receive);
  setText("aprs-is", status.aprs.aprs_is);
  setText("aprs-is-filter-status", status.aprs.aprs_is_filter || "none");
  setText("aprs-frames", String(status.aprs.receiver.frames_received));
  setText("aprs-packets", String(status.aprs.receiver.packets_received));
  setText("aprs-stations", String(status.aprs.heard.stations));
  setText("aprs-error", status.aprs.receiver.last_error || "-");
  setText("side-packets", String(status.aprs.heard.packets));
  setText("side-stations", String(status.aprs.heard.stations));
  setText("side-aprs-is", status.aprs.aprs_is);
  renderDiagnostics(status);
  await loadStations();
  if (!configLoaded) await loadConfig();
  await loadUsers();
  scheduleRefresh();
}

function renderRuntimeStats(prefix, stats) {
  const state = formatState(stats);
  setStatusPill(`diag-${prefix}-state`, state);
  setText(`diag-${prefix}-enabled`, formatBool(stats.enabled));
  setText(`diag-${prefix}-running`, formatBool(stats.running));
  setText(`diag-${prefix}-connected`, formatBool(stats.connected));
  setText(`diag-${prefix}-last-connected`, formatTime(stats.last_connected_at));
  setText(`diag-${prefix}-last-frame`, formatTime(stats.last_frame_at));
  setText(`diag-${prefix}-frames`, formatCount(stats.frames_received));
  setText(`diag-${prefix}-packets`, formatCount(stats.packets_received));
  setText(`diag-${prefix}-errors`, formatCount(stats.decode_errors));
  setText(`diag-${prefix}-reconnects`, formatCount(stats.reconnects));
  setText(`diag-${prefix}-last-error`, stats.last_error || "none");
}

function renderDiagnostics(status) {
  renderRuntimeStats("kiss", status.aprs.receiver);
  renderRuntimeStats("aprs-is", status.aprs.aprs_is_receiver);
  setText("diag-activity-stations", formatCount(status.aprs.heard.stations));
  setText("diag-activity-packets", formatCount(status.aprs.heard.packets));
  setText("diag-rf-tx", status.aprs.safety.rf_transmit_enabled ? "enabled" : "disabled");
  const beacon = status.aprs.beacon;
  const beaconState = beacon.running ? "active" : (beacon.enabled ? "enabled" : "disabled");
  setStatusPill("diag-activity-state", status.aprs.heard.packets > 0 ? "active" : "idle");
  setText("diag-beacon-state", beaconState);
  setText("diag-beacon-frames", formatCount(beacon.frames_received));
  setText("diag-beacon-errors", formatCount(beacon.decode_errors));
  setText("diag-beacon-last-error", beacon.last_error || "none");
  renderSubsystems(status.subsystems || {});
}

function renderSubsystems(subsystems) {
  const weather = subsystems.weather || {};
  const digipeater = subsystems.digipeater || {};
  const telemetry = subsystems.telemetry || {};
  const remote = subsystems.remote || {};
  const active = [
    weather.enabled,
    digipeater.enabled,
    telemetry.enabled,
    remote.kiss_tcp_output_enabled,
    remote.telnet_monitor_enabled,
  ].filter(Boolean).length;
  setStatusPill("diag-services-state", active ? "enabled" : "disabled");
  setText(
    "diag-weather-state",
    weather.enabled ? `${weather.runtime || "configured"}` : "disabled"
  );
  setText("diag-weather-source", weather.source || "disabled");
  setText("diag-weather-type", weather.station_type || "generic");
  setText("diag-wu-state", weather.weather_underground_enabled ? "enabled" : "disabled");
  setText(
    "diag-digi-state",
    digipeater.enabled
      ? (digipeater.rf_transmit_blocked ? "blocked by RF safety" : "enabled")
      : "disabled"
  );
  setText(
    "diag-digi-policy",
    [
      digipeater.alias || "",
      digipeater.wide1_1 ? "WIDE1-1" : "",
      digipeater.widen_n ? "WIDEn-N" : "",
    ].filter(Boolean).join(", ") || "none"
  );
  setText(
    "diag-telemetry-state",
    telemetry.enabled ? `${telemetry.runtime || "configured"} / ${telemetry.interval_seconds}s` : "disabled"
  );
  setText(
    "diag-remote-kiss-state",
    remote.kiss_tcp_output_enabled ? `configured / ${remote.kiss_tcp_output_port}` : "disabled"
  );
  setText(
    "diag-remote-telnet-state",
    remote.telnet_monitor_enabled ? `configured / ${remote.telnet_monitor_port}` : "disabled"
  );
}

function formatTime(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
}

function renderStations(stations) {
  const body = document.getElementById("stations-body");
  body.replaceChildren();
  if (!stations.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 6;
    cell.textContent = "No stations heard.";
    row.appendChild(cell);
    body.appendChild(row);
    return;
  }
  for (const station of stations) {
    const row = document.createElement("tr");
    const values = [
      station.call,
      formatTime(station.last_heard),
      String(station.packets),
      station.category,
      station.text || station.info,
      (station.path || []).join(", "),
    ];
    for (const value of values) {
      const cell = document.createElement("td");
      cell.textContent = value || "-";
      row.appendChild(cell);
    }
    body.appendChild(row);
  }
}

async function loadStations() {
  const data = await api("/api/admin/stations");
  renderStations(data.stations || []);
}

function setChecked(id, value) {
  const element = document.getElementById(id);
  if (element) element.checked = Boolean(value);
}

function getChecked(id) {
  return document.getElementById(id).checked;
}

function setValue(id, value) {
  const element = document.getElementById(id);
  if (element) element.value = value ?? "";
}

function getValue(id) {
  return document.getElementById(id).value;
}

function getInt(id) {
  return Number.parseInt(getValue(id), 10) || 0;
}

function formatCoordinate(value) {
  return Number.parseFloat(value).toFixed(5);
}

function radiusFromFilter(filter) {
  const match = String(filter || "").match(/\br\/-?\d+(?:\.\d+)?\/-?\d+(?:\.\d+)?\/(\d+)/);
  return match ? match[1] : "100";
}

function showTab(tab) {
  document.querySelectorAll("[data-tab-target]").forEach((button) => {
    button.classList.toggle("active", button.dataset.tabTarget === tab);
  });
  document.querySelectorAll("[data-tab-panel]").forEach((panel) => {
    const panels = (panel.dataset.tabPanel || "").split(/\s+/);
    panel.classList.toggle("hidden", !panels.includes(tab));
  });
  if (window.location.hash !== `#${tab}`) window.history.replaceState(null, "", `#${tab}`);
}

async function loadConfig() {
  const data = await api("/api/admin/config");
  configLoaded = true;
  const cfg = data.config;
  setValue("cfg-node-call", cfg.node.call);
  setValue("cfg-node-name", cfg.node.name);
  setValue("cfg-node-locator", cfg.node.locator);
  setValue("cfg-node-latitude", cfg.node.latitude);
  setValue("cfg-node-longitude", cfg.node.longitude);
  setChecked("cfg-safety-rf-transmit", cfg.safety.rf_transmit_enabled);
  setValue("cfg-kiss-transport", cfg.kiss.transport);
  setValue("cfg-kiss-host", cfg.kiss.tcp_host);
  setValue("cfg-kiss-port", cfg.kiss.tcp_port);
  setValue("cfg-kiss-default-port", cfg.kiss.default_port);
  setChecked("cfg-aprs-is-enabled", cfg.aprs_is.enabled);
  setValue("cfg-aprs-is-server", cfg.aprs_is.server);
  setValue("cfg-aprs-is-port", cfg.aprs_is.port);
  setValue("cfg-aprs-is-passcode", cfg.aprs_is.passcode);
  setValue("cfg-aprs-is-filter", cfg.aprs_is.filter);
  setValue("cfg-aprs-is-radius", radiusFromFilter(cfg.aprs_is.filter));
  setChecked("cfg-aprs-is-rf-to-is", cfg.aprs_is.rf_to_is);
  setChecked("cfg-aprs-is-messages", cfg.aprs_is.is_to_rf_messages);
  setChecked("cfg-aprs-is-non-messages", cfg.aprs_is.is_to_rf_non_messages);
  setValue("cfg-aprs-is-window", cfg.aprs_is.is_to_rf_window_minutes);
  setValue("cfg-aprs-is-max-hops", cfg.aprs_is.is_to_rf_max_hops);
  setChecked("cfg-digi-enabled", cfg.digipeater.enabled);
  setValue("cfg-digi-alias", cfg.digipeater.alias);
  setChecked("cfg-digi-wide1", cfg.digipeater.wide1_1);
  setChecked("cfg-digi-widen", cfg.digipeater.widen_n);
  setValue("cfg-digi-max-hops", cfg.digipeater.max_hops);
  setValue("cfg-digi-anti-flood", cfg.digipeater.anti_flood_seconds);
  setValue("cfg-digi-allow", cfg.digipeater.callsign_allow);
  setValue("cfg-digi-deny", cfg.digipeater.callsign_deny);
  setChecked("cfg-beacon-enabled", cfg.beacon.enabled);
  setChecked("cfg-beacon-position", cfg.beacon.include_position);
  setValue("cfg-beacon-interval", cfg.beacon.interval_seconds);
  setValue("cfg-beacon-destination", cfg.beacon.destination);
  setValue("cfg-beacon-path", cfg.beacon.path);
  setValue("cfg-beacon-symbol-table", cfg.beacon.symbol_table);
  setValue("cfg-beacon-symbol-code", cfg.beacon.symbol_code);
  setValue("cfg-beacon-text", cfg.beacon.text);
  setChecked("cfg-weather-enabled", cfg.weather.enabled);
  setValue("cfg-weather-source", cfg.weather.source);
  setValue("cfg-weather-type", cfg.weather.station_type);
  setValue("cfg-weather-interval", cfg.weather.interval_seconds);
  setChecked("cfg-wu-enabled", cfg.weather.weather_underground_enabled);
  setValue("cfg-wu-station", cfg.weather.weather_underground_station);
  setChecked("cfg-telemetry-enabled", cfg.telemetry.enabled);
  setValue("cfg-telemetry-interval", cfg.telemetry.interval_seconds);
  setChecked("cfg-remote-kiss", cfg.remote.kiss_tcp_output_enabled);
  setValue("cfg-remote-kiss-port", cfg.remote.kiss_tcp_output_port);
  setChecked("cfg-remote-telnet", cfg.remote.telnet_monitor_enabled);
  setValue("cfg-remote-telnet-port", cfg.remote.telnet_monitor_port);
}

async function saveConfig(event) {
  event.preventDefault();
  const config = {
    node: {
      call: getValue("cfg-node-call"),
      name: getValue("cfg-node-name"),
      locator: getValue("cfg-node-locator"),
      latitude: Number.parseFloat(getValue("cfg-node-latitude")) || 0,
      longitude: Number.parseFloat(getValue("cfg-node-longitude")) || 0,
    },
    kiss: {
      transport: getValue("cfg-kiss-transport"),
      tcp_host: getValue("cfg-kiss-host"),
      tcp_port: getInt("cfg-kiss-port"),
      default_port: getInt("cfg-kiss-default-port"),
    },
    safety: {
      rf_transmit_enabled: getChecked("cfg-safety-rf-transmit"),
    },
    aprs_is: {
      enabled: getChecked("cfg-aprs-is-enabled"),
      server: getValue("cfg-aprs-is-server"),
      port: getInt("cfg-aprs-is-port"),
      passcode: getValue("cfg-aprs-is-passcode"),
      filter: getValue("cfg-aprs-is-filter"),
      rf_to_is: getChecked("cfg-aprs-is-rf-to-is"),
      is_to_rf_messages: getChecked("cfg-aprs-is-messages"),
      is_to_rf_non_messages: getChecked("cfg-aprs-is-non-messages"),
      is_to_rf_window_minutes: Number(getValue("cfg-aprs-is-window")),
      is_to_rf_max_hops: Number(getValue("cfg-aprs-is-max-hops")),
    },
    digipeater: {
      enabled: getChecked("cfg-digi-enabled"),
      alias: getValue("cfg-digi-alias"),
      wide1_1: getChecked("cfg-digi-wide1"),
      widen_n: getChecked("cfg-digi-widen"),
      max_hops: getInt("cfg-digi-max-hops"),
      anti_flood_seconds: getInt("cfg-digi-anti-flood"),
      callsign_allow: getValue("cfg-digi-allow"),
      callsign_deny: getValue("cfg-digi-deny"),
    },
    beacon: {
      enabled: getChecked("cfg-beacon-enabled"),
      include_position: getChecked("cfg-beacon-position"),
      interval_seconds: getInt("cfg-beacon-interval"),
      destination: getValue("cfg-beacon-destination"),
      path: getValue("cfg-beacon-path"),
      symbol_table: getValue("cfg-beacon-symbol-table"),
      symbol_code: getValue("cfg-beacon-symbol-code"),
      text: getValue("cfg-beacon-text"),
    },
    weather: {
      enabled: getChecked("cfg-weather-enabled"),
      source: getValue("cfg-weather-source"),
      station_type: getValue("cfg-weather-type"),
      interval_seconds: getInt("cfg-weather-interval"),
      weather_underground_enabled: getChecked("cfg-wu-enabled"),
      weather_underground_station: getValue("cfg-wu-station"),
    },
    telemetry: {
      enabled: getChecked("cfg-telemetry-enabled"),
      interval_seconds: getInt("cfg-telemetry-interval"),
    },
    remote: {
      kiss_tcp_output_enabled: getChecked("cfg-remote-kiss"),
      kiss_tcp_output_port: getInt("cfg-remote-kiss-port"),
      telnet_monitor_enabled: getChecked("cfg-remote-telnet"),
      telnet_monitor_port: getInt("cfg-remote-telnet-port"),
    },
  };
  try {
    await api("/api/admin/config", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify({config}),
    });
    configLoaded = false;
    await loadConfig();
    setText("config-message", "Configuration saved");
  } catch (error) {
    setText("config-message", error.message);
  }
}

function currentKissConfig() {
  return {
    transport: getValue("cfg-kiss-transport"),
    tcp_host: getValue("cfg-kiss-host"),
    tcp_port: getInt("cfg-kiss-port"),
    default_port: getInt("cfg-kiss-default-port"),
  };
}

async function testKiss() {
  setText("kiss-message", "Testing KISS TCP endpoint...");
  try {
    const result = await api("/api/admin/kiss/test", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify({kiss: currentKissConfig()}),
    });
    setText("kiss-message", `Connected to ${result.host}:${result.port}`);
  } catch (error) {
    setText("kiss-message", error.message);
  }
}

async function calculateGrid() {
  try {
    const lat = Number.parseFloat(getValue("cfg-node-latitude"));
    const lon = Number.parseFloat(getValue("cfg-node-longitude"));
    const data = await api(`/api/admin/grid/from-latlon?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`);
    setValue("cfg-node-locator", data.grid);
    setText("node-message", `Grid square set to ${data.grid}`);
  } catch (error) {
    setText("node-message", error.message);
  }
}

async function useGridCenter() {
  try {
    const grid = getValue("cfg-node-locator");
    const data = await api(`/api/admin/grid/to-latlon?grid=${encodeURIComponent(grid)}`);
    setValue("cfg-node-latitude", formatCoordinate(data.latitude));
    setValue("cfg-node-longitude", formatCoordinate(data.longitude));
    setText("node-message", `Coordinates set from ${data.grid}`);
  } catch (error) {
    setText("node-message", error.message);
  }
}

function currentAprsIsConfig() {
  return {
    enabled: getChecked("cfg-aprs-is-enabled"),
    server: getValue("cfg-aprs-is-server"),
    port: getInt("cfg-aprs-is-port"),
    passcode: getValue("cfg-aprs-is-passcode"),
    filter: getValue("cfg-aprs-is-filter"),
  };
}

async function generateAprsIsPasscode() {
  const call = getValue("cfg-node-call");
  setText("aprs-is-message", `Generating passcode for ${call || "node callsign"}...`);
  try {
    const data = await api(`/api/aprs-is/passcode?call=${encodeURIComponent(call)}`);
    setValue("cfg-aprs-is-passcode", data.passcode);
    setText("aprs-is-message", `Passcode generated for ${data.call}`);
  } catch (error) {
    setText("aprs-is-message", error.message);
  }
}

async function generateAprsIsFilter() {
  try {
    const radius = getInt("cfg-aprs-is-radius") || 100;
    const data = await api(`/api/admin/aprs-is/filter?radius=${encodeURIComponent(radius)}`);
    setValue("cfg-aprs-is-filter", data.filter);
    setText("aprs-is-message", `Radius filter generated for ${radius} km`);
  } catch (error) {
    setText("aprs-is-message", error.message);
  }
}

async function testAprsIs() {
  setText("aprs-is-message", "Testing APRS-IS connection...");
  try {
    const result = await api("/api/admin/aprs-is/test", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify({
        call: getValue("cfg-node-call"),
        aprs_is: currentAprsIsConfig(),
      }),
    });
    const detail = (result.lines || []).join(" | ");
    setText("aprs-is-message", detail || "APRS-IS connection succeeded");
  } catch (error) {
    setText("aprs-is-message", error.message);
  }
}

async function setupAprsIsReceiveOnly() {
  setText("aprs-is-message", "Saving APRS-IS receive-only setup...");
  try {
    const data = await api("/api/admin/aprs-is/receive-only", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify({
        call: getValue("cfg-node-call"),
        server: getValue("cfg-aprs-is-server"),
        port: getInt("cfg-aprs-is-port"),
        radius: getInt("cfg-aprs-is-radius") || 100,
      }),
    });
    configLoaded = false;
    await loadConfig();
    setText("aprs-is-message", data.restart_required ? "Receive-only APRS-IS saved; restart required" : "Receive-only APRS-IS saved");
  } catch (error) {
    setText("aprs-is-message", error.message);
  }
}

async function previewBeacon() {
  try {
    await saveConfig(new Event("submit"));
    const packet = await api("/api/admin/beacon/preview");
    setText("beacon-message", `${packet.source}>${packet.destination},${(packet.path || []).join(",")}:${packet.info}`);
  } catch (error) {
    setText("beacon-message", error.message);
  }
}

async function sendBeacon() {
  setText("beacon-message", "Sending beacon...");
  try {
    const result = await api("/api/admin/beacon/send", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: "{}",
    });
    setText("beacon-message", result.info || "Beacon sent");
  } catch (error) {
    setText("beacon-message", error.message);
  }
}

async function injectPacket(payload) {
  try {
    const result = await api("/api/admin/inject", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify(payload),
    });
    await loadStations();
    setText("inject-message", `Injected ${result.packet.source}: ${result.packet.info}`);
  } catch (error) {
    setText("inject-message", error.message);
  }
}

async function injectSample() {
  await injectPacket({sample: getValue("inject-sample")});
}

async function injectLine() {
  await injectPacket({line: getValue("inject-line")});
}

async function inspectPacket(payload) {
  try {
    const result = await api("/api/admin/inspect", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify(payload),
    });
    document.getElementById("inspect-output").textContent = JSON.stringify(result.packet, null, 2);
  } catch (error) {
    document.getElementById("inspect-output").textContent = error.message;
  }
}

async function inspectSample() {
  await inspectPacket({sample: getValue("inspect-sample")});
}

async function inspectLine() {
  await inspectPacket({line: getValue("inspect-line")});
}

async function inspectAx25() {
  await inspectPacket({ax25_hex: getValue("inspect-ax25")});
}

async function simulatePolicy(payload) {
  try {
    const result = await api("/api/admin/policy/simulate", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify(payload),
    });
    document.getElementById("policy-output").textContent = JSON.stringify({
      digipeater: result.digipeater,
      igate: result.igate,
    }, null, 2);
  } catch (error) {
    document.getElementById("policy-output").textContent = error.message;
  }
}

async function simulatePolicySample() {
  await simulatePolicy({sample: getValue("policy-sample")});
}

async function simulatePolicyLine() {
  await simulatePolicy({line: getValue("policy-line")});
}

async function applyMicroNodeProfile() {
  try {
    const data = await api("/api/admin/profile/micro-node", {method: "POST"});
    configLoaded = false;
    await loadConfig();
    setText("restart-message", `Profile applied: ${data.config.profile.name}`);
  } catch (error) {
    setText("restart-message", error.message);
  }
}

function renderUsers(users) {
  const body = document.getElementById("users-body");
  body.replaceChildren();
  if (!users.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 2;
    cell.textContent = "No users configured.";
    row.appendChild(cell);
    body.appendChild(row);
    return;
  }
  for (const user of users) {
    const row = document.createElement("tr");
    const name = document.createElement("td");
    name.textContent = user.username;
    const action = document.createElement("td");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary small";
    button.textContent = "Delete";
    button.addEventListener("click", () => deleteUser(user.username));
    action.appendChild(button);
    row.appendChild(name);
    row.appendChild(action);
    body.appendChild(row);
  }
}

async function loadUsers() {
  const data = await api("/api/admin/users");
  renderUsers(data.users || []);
}

async function addUser(event) {
  event.preventDefault();
  const username = getValue("new-user");
  const password = getValue("new-user-password");
  try {
    const data = await api("/api/admin/users", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify({username, password}),
    });
    setValue("new-user", "");
    setValue("new-user-password", "");
    renderUsers(data.users || []);
    setText("user-message", "User saved");
  } catch (error) {
    setText("user-message", error.message);
  }
}

async function deleteUser(username) {
  try {
    const data = await api(`/api/admin/users/${encodeURIComponent(username)}`, {
      method: "DELETE",
    });
    renderUsers(data.users || []);
    setText("user-message", "User deleted");
  } catch (error) {
    setText("user-message", error.message);
  }
}

async function restartService() {
  setText("restart-message", "Restart requested...");
  try {
    await api("/api/admin/restart", {method: "POST"});
    setText("restart-message", "Restarting");
  } catch (error) {
    setText("restart-message", error.message);
  }
}

function scheduleRefresh() {
  if (refreshTimer) return;
  refreshTimer = window.setInterval(() => {
    if (!localStorage.getItem(tokenKey)) return;
    loadStatus().catch((error) => setText("health", error.message));
  }, 5000);
}

async function login(event) {
  event.preventDefault();
  const username = document.getElementById("callsign").value.trim();
  const password = document.getElementById("password").value;
  try {
    const session = await api("/api/admin/login", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify({username, password}),
    });
    localStorage.setItem(tokenKey, session.token);
    setText("login-error", "");
    document.getElementById("password").value = "";
    await loadStatus();
  } catch (error) {
    setText("login-error", error.message);
  }
}

async function changePassword(event) {
  event.preventDefault();
  const currentPassword = document.getElementById("current-password").value;
  const newPassword = document.getElementById("new-password").value;
  const confirmPassword = document.getElementById("confirm-password").value;
  if (newPassword !== confirmPassword) {
    setText("password-message", "New passwords do not match");
    return;
  }
  try {
    await api("/api/admin/password", {
      method: "POST",
      headers: {"content-type": "application/json"},
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    });
    document.getElementById("current-password").value = "";
    document.getElementById("new-password").value = "";
    document.getElementById("confirm-password").value = "";
    setText("password-message", "Password changed");
  } catch (error) {
    setText("password-message", error.message);
  }
}

document.getElementById("login-form").addEventListener("submit", login);
document.getElementById("password-form").addEventListener("submit", changePassword);
document.getElementById("config-form").addEventListener("submit", saveConfig);
document.getElementById("user-form").addEventListener("submit", addUser);
document.getElementById("aprs-is-passcode").addEventListener("click", generateAprsIsPasscode);
document.getElementById("aprs-is-filter").addEventListener("click", generateAprsIsFilter);
document.getElementById("aprs-is-test").addEventListener("click", testAprsIs);
document.getElementById("aprs-is-receive-only").addEventListener("click", setupAprsIsReceiveOnly);
document.getElementById("kiss-test").addEventListener("click", testKiss);
document.getElementById("grid-from-latlon").addEventListener("click", calculateGrid);
document.getElementById("latlon-from-grid").addEventListener("click", useGridCenter);
document.getElementById("beacon-preview").addEventListener("click", previewBeacon);
document.getElementById("beacon-send").addEventListener("click", sendBeacon);
document.getElementById("inject-sample-button").addEventListener("click", injectSample);
document.getElementById("inject-line-button").addEventListener("click", injectLine);
document.getElementById("inspect-sample-button").addEventListener("click", inspectSample);
document.getElementById("inspect-line-button").addEventListener("click", inspectLine);
document.getElementById("inspect-ax25-button").addEventListener("click", inspectAx25);
document.getElementById("policy-sample-button").addEventListener("click", simulatePolicySample);
document.getElementById("policy-line-button").addEventListener("click", simulatePolicyLine);
document.getElementById("micro-node-profile").addEventListener("click", applyMicroNodeProfile);
document.getElementById("restart-service").addEventListener("click", restartService);
document.querySelectorAll("[data-tab-target]").forEach((button) => {
  button.addEventListener("click", (event) => {
    event.preventDefault();
    showTab(button.dataset.tabTarget);
  });
});
window.addEventListener("hashchange", () => showTab((window.location.hash || "#node").slice(1) || "node"));
document.getElementById("logout").addEventListener("click", () => {
  api("/api/admin/logout", {method: "POST"}).catch(() => {});
  showLogin("");
});

loadHealth().catch((error) => setText("health", error.message));
showTab((window.location.hash || "#node").slice(1) || "node");
if (localStorage.getItem(tokenKey)) {
  loadStatus().catch(() => localStorage.removeItem(tokenKey));
}
