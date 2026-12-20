const tokenKey = "pyaprs_admin_token";
let refreshTimer = null;
let configLoaded = false;
let currentUser = "";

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

// "/sysop" behind nginx, "" when the console is opened on its own port.
const BASE = window.location.pathname.startsWith("/sysop") ? "/sysop" : "";

async function api(path, options = {}) {
  const token = localStorage.getItem(tokenKey);
  const headers = Object.assign({}, options.headers || {});
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(BASE + path, Object.assign({}, options, {headers}));
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== "/api/admin/login") {
    showLogin("You were signed out (pyAPRS restarted or the session expired). Log in again.");
    const error = new Error("signed out");
    error.signedOut = true;
    throw error;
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
  lastStatus = null;
  updateStatusLine();
}

let appVersion = "";
let lastStatus = null;
let serviceError = "";

function updateStatusLine() {
  const el = document.getElementById("who");
  const signedIn = !document.getElementById("dashboard").classList.contains("hidden");
  document.getElementById("reload").classList.toggle("hidden", !signedIn);
  document.getElementById("logout").classList.toggle("hidden", !signedIn);
  if (serviceError) {
    el.textContent = `pyAPRS is not responding: ${serviceError}`;
    el.classList.add("warn");
    return;
  }
  if (!signedIn || !lastStatus) {
    el.textContent = "Awaiting System Operator login.";
    el.classList.remove("warn");
    return;
  }
  const radio = lastStatus.aprs.receive === "connected" ? "radio connected" : `radio ${lastStatus.aprs.receive}`;
  const is = lastStatus.aprs.aprs_is === "connected" ? "APRS-IS connected" : `APRS-IS ${lastStatus.aprs.aprs_is}`;
  const who = currentUser ? `Signed in as ${currentUser} · ` : "";
  el.textContent = `${who}${radio} · ${is}${appVersion ? ` · v${appVersion}` : ""}`;
  const problem = lastStatus.aprs.receive === "enabled" || lastStatus.aprs.aprs_is === "enabled";
  el.classList.toggle("warn", problem);
}

// Sidebar cards are narrow: show a one-word state, full detail in the tooltip.
function setLinkMetric(id, state) {
  const el = document.getElementById(id);
  const word = state === "connected" ? "online" : state === "disabled" ? "off" : "offline";
  el.textContent = word;
  el.className = `link-${word}`;
  el.parentElement.title = `${el.parentElement.dataset.tip || ""} Now: ${state}.`.trim();
}

function healthError(error) {
  if (error.signedOut) return;
  serviceError = error.message;
  updateStatusLine();
}

async function loadHealth() {
  const health = await api("/api/health");
  appVersion = health.version || "";
  serviceError = "";
  setText("side-version", appVersion ? `pyAPRS ${appVersion}` : "-");
  updateStatusLine();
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
  setText("diag-aprs-is-filter", status.aprs.aprs_is_filter || "none");
  setText("diag-summary", `${status.aprs.runtime} · receiving: ${status.aprs.receive}`);
  setText("aprs-frames", String(status.aprs.receiver.frames_received));
  setText("aprs-packets", String(status.aprs.receiver.packets_received));
  setText("aprs-stations", String(status.aprs.heard.stations));
  setText("aprs-error", status.aprs.receiver.last_error || "-");
  setText("side-packets", String(status.aprs.heard.packets));
  setText("side-stations", String(status.aprs.heard.stations));
  setLinkMetric("side-aprs-is", status.aprs.aprs_is);
  setLinkMetric("side-radio", status.aprs.receive);
  lastStatus = status;
  serviceError = "";
  updateStatusLine();
  renderDiagnostics(status);
  await loadStations();
  if (!configLoaded) {
    await loadTelemetryCatalog().catch(() => {});
    await loadConfig();
  }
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
  setText("diag-weather-source", weather.provider || "none");
  const obs = weather.observation;
  setText("diag-weather-type", obs ? `${formatTime(obs.observed_at)} · ${obs.temperature_f ?? "-"}°F` : "-");
  setText("diag-wu-state", weather.last_error || "none");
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

async function loadStations() {
  const data = await api("/api/admin/stations");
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
  return Number.parseFloat(value).toFixed(6);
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
  // The Dire Wolf panel loads whenever the RF tab is shown (also after a reload on #rf).
  if (tab === "rf" && currentUser) loadDirewolf().catch((e) => setText("dw-message", e.message));
  if (tab === "sa818" && currentUser) loadSa818().catch((e) => setText("sa818-message", e.message));
  if (tab === "runtime" && currentUser) loadUpgrade().catch((e) => setText("upgrade-message", e.message));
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
  setValue("cfg-web-history-days", cfg.web.history_days ?? 30);
  setValue("cfg-kiss-transport", cfg.kiss.transport);
  setValue("cfg-kiss-host", cfg.kiss.tcp_host);
  setValue("cfg-kiss-port", cfg.kiss.tcp_port);
  setValue("cfg-kiss-default-port", cfg.kiss.default_port);
  setValue("cfg-kiss-txdelay", cfg.kiss.txdelay_ms || "");
  setValue("cfg-kiss-txtail", cfg.kiss.txtail_ms || "");
  setValue("cfg-kiss-persist", cfg.kiss.persist || "");
  setValue("cfg-kiss-slottime", cfg.kiss.slottime_ms || "");
  setValue("cfg-kiss-direwolf-conf", cfg.kiss.direwolf_conf || "");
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
  fillWeatherConfig(cfg.weather);
  fillTelemetryConfig(cfg.telemetry);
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
      latitude: Number((Number.parseFloat(getValue("cfg-node-latitude")) || 0).toFixed(6)),
      longitude: Number((Number.parseFloat(getValue("cfg-node-longitude")) || 0).toFixed(6)),
    },
    kiss: {
      transport: getValue("cfg-kiss-transport"),
      tcp_host: getValue("cfg-kiss-host"),
      tcp_port: getInt("cfg-kiss-port"),
      default_port: getInt("cfg-kiss-default-port"),
      txdelay_ms: getInt("cfg-kiss-txdelay") || 0,
      txtail_ms: getInt("cfg-kiss-txtail") || 0,
      persist: getInt("cfg-kiss-persist") || 0,
      slottime_ms: getInt("cfg-kiss-slottime") || 0,
      direwolf_conf: getValue("cfg-kiss-direwolf-conf").trim(),
    },
    safety: {
      rf_transmit_enabled: getChecked("cfg-safety-rf-transmit"),
    },
    web: {
      history_days: Math.max(0, getInt("cfg-web-history-days") || 0),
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
    weather: collectWeatherConfig(),
    telemetry: collectTelemetryConfig(),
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

// ---------------------------------------------------------------- weather
const WX_SOURCES = {
  ambient: {
    fields: {api_key: "API key", application_key: "Application key", device_mac: "Device MAC (only if you have more than one station)"},
    help: "From ambientweather.net → Account → API Keys: create an API key, and an Application key (same page).",
  },
  wunderground: {
    fields: {station_id: "Station ID (e.g. KPAPITTS123)", api_key: "API key"},
    help: "Weather Underground gives station owners a free API key: wunderground.com → My Profile → API Keys.",
  },
  ecowitt: {
    fields: {api_key: "API key", application_key: "Application key", device_mac: "Device MAC address"},
    help: "From ecowitt.net → User Profile → Private Center: create an Application key and an API key. The MAC is on the device page.",
  },
  tempest: {
    fields: {station_id: "Station ID", api_key: "Personal access token"},
    help: "From tempestwx.com → Settings → Data Authorizations → Create Token. The station ID is in the station's URL.",
  },
  weatherlink: {
    fields: {station_id: "Station ID", api_key: "API key (v2)", api_secret: "API secret"},
    help: "From weatherlink.com → Account → Generate v2 Key (gives a key and a secret). Station ID: leave this blank and click Check service to list your stations, or use the ID from the WeatherLink API.",
  },
};
const WX_SECRET_INPUTS = {api_key: "cfg-weather-api-key", application_key: "cfg-weather-app-key", api_secret: "cfg-weather-api-secret"};
let weatherSecretsSet = {};

function updateWeatherFields() {
  const source = WX_SOURCES[getValue("cfg-weather-source")];
  document.querySelectorAll("[data-wx-field]").forEach((field) => {
    const key = field.dataset.wxField;
    const label = source && source.fields[key];
    field.classList.toggle("hidden", !label);
    if (label) field.querySelector("label").textContent = label;
  });
  setText("weather-source-help", source ? source.help : "Choose the service your weather station uploads to.");
  for (const [key, id] of Object.entries(WX_SECRET_INPUTS)) {
    const input = document.getElementById(id);
    if (input) input.placeholder = weatherSecretsSet[key] ? "saved (leave blank to keep)" : "";
  }
}

function fillWeatherConfig(wx) {
  setChecked("cfg-weather-enabled", wx.enabled);
  setValue("cfg-weather-source", wx.source in WX_SOURCES ? wx.source : "disabled");
  setValue("cfg-weather-interval", wx.interval_seconds);
  setValue("cfg-weather-station-id", wx.station_id);
  setValue("cfg-weather-mac", wx.device_mac);
  setChecked("cfg-weather-send-rf", wx.send_rf);
  setChecked("cfg-weather-send-is", wx.send_aprs_is);
  setValue("cfg-weather-path", wx.path);
  setValue("cfg-weather-comment", wx.comment);
  weatherSecretsSet = {api_key: wx.api_key_set, application_key: wx.application_key_set, api_secret: wx.api_secret_set};
  for (const id of Object.values(WX_SECRET_INPUTS)) setValue(id, "");
  updateWeatherFields();
}

function collectWeatherConfig() {
  return {
    enabled: getChecked("cfg-weather-enabled"),
    source: getValue("cfg-weather-source"),
    interval_seconds: getInt("cfg-weather-interval"),
    api_key: getValue("cfg-weather-api-key"),
    application_key: getValue("cfg-weather-app-key"),
    api_secret: getValue("cfg-weather-api-secret"),
    station_id: getValue("cfg-weather-station-id"),
    device_mac: getValue("cfg-weather-mac"),
    send_rf: getChecked("cfg-weather-send-rf"),
    send_aprs_is: getChecked("cfg-weather-send-is"),
    path: getValue("cfg-weather-path"),
    comment: getValue("cfg-weather-comment"),
  };
}

function describeObservation(obs) {
  if (!obs) return "";
  const parts = [
    ["Observed", formatTime(obs.observed_at)],
    ["Temperature", obs.temperature_f == null ? null : `${obs.temperature_f.toFixed(1)} °F`],
    ["Humidity", obs.humidity == null ? null : `${Math.round(obs.humidity)} %`],
    ["Wind", obs.wind_speed_mph == null ? null : `${Math.round(obs.wind_direction ?? 0)}° at ${obs.wind_speed_mph.toFixed(1)} mph, gust ${obs.wind_gust_mph == null ? "-" : obs.wind_gust_mph.toFixed(1)} mph`],
    ["Pressure", obs.pressure_mb == null ? null : `${obs.pressure_mb.toFixed(1)} mb`],
    ["Rain", `last hour ${obs.rain_1h_in ?? "-"} in · 24 h ${obs.rain_24h_in ?? "-"} in · since midnight ${obs.rain_midnight_in ?? "-"} in`],
    ["Solar", obs.solar_wm2 == null ? null : `${Math.round(obs.solar_wm2)} W/m²`],
  ];
  return parts.filter(([, v]) => v != null).map(([k, v]) => `${k.padEnd(12)} ${v}`).join("\n");
}

async function weatherAction(kind) {
  setText("weather-output", kind === "check" ? "Contacting the weather service..." : "Sending weather report...");
  try {
    const result = await api(`/api/admin/weather/${kind}`, {method: "POST", headers: {"content-type": "application/json"}, body: "{}"});
    const lines = [];
    if (kind === "check") {
      lines.push(`OK - reading is ${Math.round(result.age_seconds / 60)} min old`, "", describeObservation(result.observation), "", "APRS weather report:", result.preview);
    } else {
      lines.push(`Sent via ${result.sent.join(" and ")}`);
      if (result.sent.includes("rf")) lines.push("RF packet:", result.rf_info || result.info || "");
      if (result.sent.includes("aprs-is")) lines.push("APRS-IS packet:", result.aprs_is_info || result.info || "");
    }
    setText("weather-output", lines.join("\n"));
  } catch (error) {
    setText("weather-output", `Not sent: ${error.message}`);
  }
}

async function weatherTestAction(kind) {
  setText("weather-test-output", kind === "preview" ? "Building test packet..." : "Transmitting test packet...");
  try {
    const result = await api(`/api/admin/weather/test/${kind}`, {
      method: "POST", headers: {"content-type": "application/json"},
      body: JSON.stringify({case: getValue("weather-test-case")}),
    });
    const packet = result.packet;
    const path = packet.path.length ? `,${packet.path.join(",")}` : "";
    setText("weather-test-output", `${kind === "send" ? "Sent on RF" : "Preview only"}\n${packet.source}>${packet.destination}${path}:${packet.info}`);
  } catch (error) {
    setText("weather-test-output", `Not sent: ${error.message}`);
  }
}

// ---------------------------------------------------------------- telemetry
let telemetryCatalog = null;

async function loadTelemetryCatalog() {
  if (telemetryCatalog) return;
  telemetryCatalog = await api("/api/admin/telemetry/catalog");
  const fill = (select, items) => {
    select.replaceChildren();
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "Not used";
    select.appendChild(none);
    for (const item of items) {
      const option = document.createElement("option");
      option.value = item.key;
      option.textContent = item.label;
      select.appendChild(option);
    }
    const file = document.createElement("option");
    file.value = "file";
    file.textContent = "File input (sensor, ADC, GPIO, script)";
    select.appendChild(file);
  };
  document.querySelectorAll(".tm-analog-source").forEach((select) => fill(select, telemetryCatalog.analog));
  document.querySelectorAll(".tm-bit-source").forEach((select) => fill(select, telemetryCatalog.bits));
}

function fillTelemetryConfig(tm) {
  setChecked("cfg-telemetry-enabled", tm.enabled);
  setValue("cfg-telemetry-interval", tm.interval_seconds);
  setValue("cfg-telemetry-path", tm.path);
  setChecked("cfg-telemetry-send-rf", tm.send_rf);
  setChecked("cfg-telemetry-send-is", tm.send_aprs_is);
  setValue("cfg-telemetry-title", tm.title);
  setChecked("cfg-telemetry-status", tm.send_status);
  const channels = tm.effective_channels || {analog: [], bits: []};
  channels.analog.forEach((ch, i) => {
    const n = i + 1;
    setValue(`tm-a${n}-source`, ch.source);
    setValue(`tm-a${n}-path`, ch.path);
    setValue(`tm-a${n}-name`, ch.name);
    setValue(`tm-a${n}-unit`, ch.unit);
    setValue(`tm-a${n}-multiply`, ch.multiply);
    setValue(`tm-a${n}-scale`, ch.scale);
    setValue(`tm-a${n}-offset`, ch.offset);
  });
  channels.bits.forEach((bit, i) => {
    const n = i + 1;
    setValue(`tm-b${n}-source`, bit.source);
    setValue(`tm-b${n}-path`, bit.path);
    setValue(`tm-b${n}-name`, bit.name);
    setValue(`tm-b${n}-threshold`, bit.threshold);
  });
  updateTelemetryRows();
}

function updateTelemetryRows() {
  document.querySelectorAll("tr[data-analog], tr[data-bit]").forEach((row) => {
    const source = row.querySelector("select").value;
    const path = row.querySelector('input[id$="-path"]');
    path.disabled = source !== "file";
    row.querySelectorAll("input").forEach((input) => {
      if (input !== path) input.disabled = !source;
    });
  });
}

function collectTelemetryConfig() {
  const num = (id, fallback) => {
    const value = Number.parseFloat(getValue(id));
    return Number.isFinite(value) ? value : fallback;
  };
  const analog = [];
  for (let n = 1; n <= 5; n += 1) {
    analog.push({
      source: getValue(`tm-a${n}-source`),
      path: getValue(`tm-a${n}-path`),
      name: getValue(`tm-a${n}-name`),
      unit: getValue(`tm-a${n}-unit`),
      multiply: num(`tm-a${n}-multiply`, 1),
      scale: num(`tm-a${n}-scale`, 1),
      offset: num(`tm-a${n}-offset`, 0),
    });
  }
  const bits = [];
  for (let n = 1; n <= 8; n += 1) {
    bits.push({
      source: getValue(`tm-b${n}-source`),
      path: getValue(`tm-b${n}-path`),
      name: getValue(`tm-b${n}-name`),
      threshold: num(`tm-b${n}-threshold`, 0),
    });
  }
  return {
    enabled: getChecked("cfg-telemetry-enabled"),
    interval_seconds: getInt("cfg-telemetry-interval"),
    path: getValue("cfg-telemetry-path"),
    send_rf: getChecked("cfg-telemetry-send-rf"),
    send_aprs_is: getChecked("cfg-telemetry-send-is"),
    title: getValue("cfg-telemetry-title"),
    send_status: getChecked("cfg-telemetry-status"),
    channels: JSON.stringify({analog, bits}),
  };
}

function formatChannelValue(value) {
  if (value == null) return "n/a";
  if (typeof value === "boolean") return value ? "on" : "off";
  if (Number.isInteger(value) || Math.abs(value) >= 100) return value.toFixed(0);
  return value.toFixed(2);
}

async function telemetryAction(kind) {
  setText("telemetry-output", kind === "preview" ? "Reading values..." : "Sending telemetry...");
  try {
    const result = await api(`/api/admin/telemetry/${kind}`, {method: "POST", headers: {"content-type": "application/json"}, body: "{}"});
    if (result.analog) {
      result.analog.forEach((ch, i) => setText(`tm-a${i + 1}-now`, ch.source ? `${formatChannelValue(ch.value)} (${ch.count})` : "-"));
      result.bits.forEach((bit, i) => setText(`tm-b${i + 1}-now`, bit.source ? formatChannelValue(bit.state) : "-"));
    }
    const header = kind === "preview" ? "Packets that would be sent (saved settings):" : `Sent via ${result.sent.join(" and ")}${result.error ? ` (${result.error})` : ""}`;
    setText("telemetry-output", [header, ...(result.packets || [])].join("\n"));
  } catch (error) {
    setText("telemetry-output", `Not sent: ${error.message}`);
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
    const you = user.username === currentUser;
    name.textContent = you ? `${user.username} (you)` : user.username;
    const action = document.createElement("td");
    if (!you) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary small";
      button.textContent = "Remove";
      button.addEventListener("click", () => {
        if (window.confirm(`Remove SysOp ${user.username}?`)) deleteUser(user.username);
      });
      action.appendChild(button);
    }
    row.appendChild(name);
    row.appendChild(action);
    body.appendChild(row);
  }
}

async function loadUsers() {
  const data = await api("/api/admin/users");
  const firstSignIn = !currentUser;
  currentUser = data.current_user || "";
  updateStatusLine();
  if (firstSignIn && currentUser && (window.location.hash || "").slice(1) === "rf") {
    loadDirewolf().catch((e) => setText("dw-message", e.message));
  }
  if (firstSignIn && currentUser && (window.location.hash || "").slice(1) === "sa818") {
    loadSa818().catch((e) => setText("sa818-message", e.message));
  }
  if (firstSignIn && currentUser && (window.location.hash || "").slice(1) === "runtime") {
    loadUpgrade().catch((e) => setText("upgrade-message", e.message));
  }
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
    setText("user-message", `SysOp ${username.toUpperCase()} saved`);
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
    setText("user-message", `SysOp ${username} removed`);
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
    loadStatus().catch(healthError);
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
document.getElementById("cfg-weather-source").addEventListener("change", updateWeatherFields);
document.getElementById("weather-check").addEventListener("click", () => weatherAction("check"));
document.getElementById("weather-send").addEventListener("click", () => weatherAction("send"));
document.getElementById("weather-test-preview").addEventListener("click", () => weatherTestAction("preview"));
document.getElementById("weather-test-send").addEventListener("click", () => weatherTestAction("send"));
document.getElementById("telemetry-preview").addEventListener("click", () => telemetryAction("preview"));
document.getElementById("telemetry-send").addEventListener("click", () => telemetryAction("send"));
document.querySelectorAll(".tm-analog-source, .tm-bit-source").forEach((select) => select.addEventListener("change", updateTelemetryRows));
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
document.getElementById("reload").addEventListener("click", () => {
  configLoaded = false;
  loadStatus().catch(healthError);
});
document.getElementById("logout").addEventListener("click", () => {
  api("/api/admin/logout", {method: "POST"}).catch(() => {});
  showLogin("");
});


// Tooltips (same approach as the pyCluster System Operator Console)
const TIPS = {
  "cfg-kiss-txdelay": "How long Dire Wolf keys the radio before sending data, in milliseconds (sent as KISS TXDELAY each time pyAPRS connects). Radios such as the SA818 need several hundred ms before audio passes. Leave blank to use direwolf.conf.",
  "cfg-kiss-txtail": "How long the radio stays keyed after the data, in milliseconds (KISS TXTAIL). Blank uses direwolf.conf.",
  "cfg-kiss-persist": "Chance (1-255, out of 256) of transmitting when the channel is clear, before waiting another slot (KISS PERSIST). Dire Wolf's default is 63. Blank uses direwolf.conf.",
  "cfg-kiss-slottime": "How long to wait between channel checks when PERSIST says wait, in milliseconds (KISS SLOTTIME). Blank uses direwolf.conf.",
  "cfg-kiss-direwolf-conf": "Full path to Dire Wolf's config file. pyAPRS only reads it, to show its settings and warn about conflicts (duplicate beacons, digipeating or iGate, wrong KISS port).",
  "callsign": "Your System Operator callsign (an account from the SysOps tab).",
  "password": "Your console password.",
  "cfg-node-call": "This node's callsign with SSID, e.g. AI3I-10 (-10 is customary for iGates).",
  "cfg-node-name": "A name for this node, shown in the console.",
  "cfg-node-latitude": "Node latitude in decimal degrees (north positive), up to 6 decimals.",
  "cfg-node-longitude": "Node longitude in decimal degrees (west negative), up to 6 decimals.",
  "cfg-node-locator": "Maidenhead grid square, e.g. FN00fs.",
  "grid-from-latlon": "Fill in the grid square from the latitude and longitude.",
  "latlon-from-grid": "Fill in latitude and longitude from the center of the grid square.",
  "cfg-web-history-days": "How many days of heard packets to keep on disk. The live views only use the last day; 0 keeps everything (the file grows without limit).",
  "cfg-safety-rf-transmit": "Master transmit switch. Off blocks beacons, digipeating, weather, telemetry and message gating on RF.",
  "cfg-kiss-transport": "How pyAPRS reaches the radio: Dire Wolf over KISS TCP, or disabled (receive nothing from RF).",
  "cfg-kiss-host": "Dire Wolf's address, usually 127.0.0.1.",
  "cfg-kiss-port": "Dire Wolf's KISS TCP port, usually 8001.",
  "cfg-kiss-default-port": "KISS channel for transmitting (0 unless Dire Wolf runs more than one radio channel).",
  "kiss-test": "Check that Dire Wolf's KISS port answers.",
  "cfg-aprs-is-enabled": "Connect to an APRS-IS server.",
  "cfg-aprs-is-server": "APRS-IS server; rotate.aprs2.net picks a nearby one.",
  "cfg-aprs-is-port": "Server port: 14580 accepts your download filter.",
  "cfg-aprs-is-passcode": "APRS-IS passcode for the node callsign (needed to upload). Use Generate.",
  "cfg-aprs-is-radius": "How far around the node to download packets, in km.",
  "cfg-aprs-is-filter": "APRS-IS server-side filter, e.g. r/lat/lon/km.",
  "cfg-aprs-is-rf-to-is": "Upload packets heard on RF to APRS-IS (receive-only iGate).",
  "cfg-aprs-is-messages": "Transmit APRS-IS messages on RF to stations recently heard locally.",
  "cfg-aprs-is-window": "A station counts as local if heard on RF within this many minutes.",
  "cfg-aprs-is-max-hops": "A station counts as local only if heard within this many digipeater hops.",
  "cfg-aprs-is-non-messages": "Not implemented yet: gating position and other non-message traffic to RF.",
  "aprs-is-passcode": "Generate the APRS-IS passcode for the node callsign.",
  "aprs-is-filter": "Build the radius filter from the node position and radius.",
  "aprs-is-test": "Try logging in to the APRS-IS server with these settings.",
  "aprs-is-receive-only": "One-click setup: connect, download around the node, upload RF to APRS-IS, gate nothing back.",
  "cfg-digi-enabled": "Act as a digipeater (needs transmit on, and WIDE1-1 or WIDEn-N below).",
  "cfg-digi-alias": "Extra alias this node digipeats for, besides its own callsign.",
  "cfg-digi-wide1": "Fill-in digipeater: repeat packets with WIDE1-1 in the path.",
  "cfg-digi-widen": "Wide-area digipeater: repeat WIDEn-N paths. Only for high, well-placed sites.",
  "cfg-digi-max-hops": "Largest WIDEn-N this node will repeat.",
  "cfg-digi-anti-flood": "Don't repeat the same packet again within this many seconds.",
  "cfg-digi-allow": "Only digipeat these callsigns (comma-separated). Blank = everyone.",
  "cfg-digi-deny": "Never digipeat these callsigns (comma-separated).",
  "cfg-beacon-enabled": "Send this node's beacon on a schedule.",
  "cfg-beacon-position": "Include the node position, so it shows on maps.",
  "cfg-beacon-interval": "Seconds between beacons (1800 = 30 minutes is typical for fixed stations).",
  "cfg-beacon-destination": "AX.25 destination (APRS is fine).",
  "cfg-beacon-path": "Digipeater path, e.g. WIDE1-1,WIDE2-1. Blank for direct only.",
  "cfg-beacon-symbol-table": "Symbol table: / primary, \\ alternate, or an overlay character.",
  "cfg-beacon-symbol-code": "Map symbol, e.g. & gateway, # digipeater, - house.",
  "cfg-beacon-text": "Comment text sent with the beacon.",
  "beacon-preview": "Show the exact beacon packet without sending it.",
  "beacon-send": "Send the beacon once now.",
  "inject-sample": "Pick a sample packet type.",
  "inject-line": "A raw APRS-IS line to add, e.g. CALL>APRS,WIDE1-1:>test",
  "inject-sample-button": "Add the sample to the Activity page (marked injected; nothing is sent).",
  "inject-line-button": "Add the raw line to the Activity page (marked injected; nothing is sent).",
  "inspect-sample": "Pick a sample packet type to decode.",
  "inspect-line": "An APRS-IS line to decode.",
  "inspect-ax25": "Raw AX.25 frame bytes in hex to decode.",
  "inspect-sample-button": "Decode the sample packet.",
  "inspect-line-button": "Decode the APRS-IS line.",
  "inspect-ax25-button": "Decode the AX.25 hex frame.",
  "policy-sample": "Pick a sample packet type.",
  "policy-line": "An APRS-IS line to test against the digipeater and iGate rules.",
  "policy-sample-button": "Show what the digipeater and iGate would do with the sample.",
  "policy-line-button": "Show what the digipeater and iGate would do with this line.",
  "cfg-weather-enabled": "Poll the weather service and send weather reports from this node.",
  "cfg-weather-source": "The online service your weather station already uploads to.",
  "cfg-weather-interval": "How often to check the service, in seconds (300 or more). RF reports go out at most every 10 minutes.",
  "cfg-weather-api-key": "API key (or access token) from the weather service. Never shown again after saving.",
  "cfg-weather-app-key": "Application key from the weather service. Never shown again after saving.",
  "cfg-weather-api-secret": "API secret from WeatherLink. Never shown again after saving.",
  "cfg-weather-station-id": "Your station's ID at the weather service.",
  "cfg-weather-mac": "The weather station's MAC address at the service.",
  "cfg-weather-send-rf": "Transmit weather reports on RF (needs transmit on).",
  "cfg-weather-send-is": "Send weather reports to APRS-IS.",
  "cfg-weather-path": "Digipeater path for RF weather reports, e.g. WIDE2-1.",
  "cfg-weather-comment": "Optional text after the weather data.",
  "weather-check": "Fetch the latest reading and show the packet that would be sent. Nothing is transmitted.",
  "weather-send": "Fetch the latest reading and send it now on RF and/or APRS-IS.",
  "cfg-telemetry-enabled": "Send telemetry on a schedule.",
  "cfg-telemetry-interval": "Seconds between telemetry reports (600 or more).",
  "cfg-telemetry-path": "Digipeater path for RF telemetry, e.g. WIDE2-1.",
  "cfg-telemetry-send-rf": "Transmit telemetry on RF (needs transmit on).",
  "cfg-telemetry-send-is": "Send telemetry to APRS-IS.",
  "cfg-telemetry-title": "Title for the telemetry project, shown on aprs.fi (up to 23 characters).",
  "cfg-telemetry-status": "Also send a status packet with the pyAPRS version and uptime.",
  "telemetry-preview": "Read every channel now and show the packets that would be sent. Nothing is transmitted.",
  "telemetry-send": "Send telemetry now on RF and/or APRS-IS.",
  "cfg-remote-kiss": "Not active yet: offer a KISS TCP port for other programs.",
  "cfg-remote-kiss-port": "Port for the KISS TCP output.",
  "cfg-remote-telnet": "Not active yet: a Telnet packet monitor.",
  "cfg-remote-telnet-port": "Port for the Telnet monitor.",
  "new-user": "Callsign of the System Operator to add or reset.",
  "new-user-password": "Their console password (8+ characters).",
  "current-password": "Your current console password.",
  "new-password": "New console password (8+ characters).",
  "confirm-password": "Type the new password again.",
  "micro-node-profile": "Apply settings suited to a small receive-only node.",
  "restart-service": "Restart pyAPRS so receiver settings take effect (signs everyone out)."
};

function applyTooltips() {
  for (const [id, tip] of Object.entries(TIPS)) {
    const el = document.getElementById(id);
    if (!el) continue;
    if (!el.title) el.title = tip;
    const label = document.querySelector(`label[for="${id}"]`) || el.closest("label");
    if (label && !label.title) label.title = tip;
  }
  for (let n = 1; n <= 5; n += 1) {
    const tip = {source: "What this analog channel reports: a built-in metric or a file input.",
      path: "File to read a number from (file inputs only).", name: "Channel name shown on aprs.fi.",
      unit: "Unit shown on aprs.fi.", multiply: "Multiply the file reading by this (e.g. 0.001 for millivolts to volts).",
      scale: "Value of one count: sent number = (reading - offset) / step, 0-255.", offset: "Value at count 0."};
    for (const [k, t] of Object.entries(tip)) {
      const el = document.getElementById(`tm-a${n}-${k}`);
      if (el && !el.title) el.title = t;
    }
  }
  for (let n = 1; n <= 8; n += 1) {
    const tip = {source: "What this on/off bit reports: a built-in state or a file input.",
      path: "File to read (file inputs only).", name: "Bit name shown on aprs.fi.",
      threshold: "A file input is on when its number is above this."};
    for (const [k, t] of Object.entries(tip)) {
      const el = document.getElementById(`tm-b${n}-${k}`);
      if (el && !el.title) el.title = t;
    }
  }
}

applyTooltips();
loadHealth().catch(healthError);
showTab((window.location.hash || "#node").slice(1) || "node");
if (localStorage.getItem(tokenKey)) {
  loadStatus().catch(() => localStorage.removeItem(tokenKey));
}

document.getElementById("theme-toggle").addEventListener("click", () => {
  const light = document.documentElement.classList.toggle("light");
  localStorage.setItem("pyaprs_theme", light ? "light" : "dark");
});

// ---- Dire Wolf panel (RF/KISS tab) -----------------------------------------
async function loadDirewolf() {
  const r = await api("/api/admin/direwolf");
  const warn = document.getElementById("dw-warnings");
  const items = [
    ...r.warnings.map((w) => ["bad", w]),
    ...r.notes.map((n) => ["note", n]),
  ];
  if (r.reachable && !r.warnings.length) items.unshift(["ok", `Dire Wolf answers on ${r.host}:${r.port}.`]);
  warn.replaceChildren(...items.map(([cls, text]) => {
    const li = document.createElement("li");
    li.className = `dw-${cls}`;
    li.textContent = text;
    return li;
  }));
  const fmt = (v, unit) => (v === null || v === undefined ? "–" : `${v}${unit ? " " + unit : ""}`);
  document.getElementById("dw-timing").replaceChildren(...r.timing.map((t) => {
    const tr = document.createElement("tr");
    const conf = fmt(t.conf, t.unit) + (t.conf_is_default ? " (default)" : "");
    [t.name, conf, t.app === null ? "–" : fmt(t.app, t.unit), fmt(t.effective, t.unit)].forEach((text, i) => {
      const td = document.createElement(i === 0 ? "th" : "td");
      td.textContent = text;
      tr.append(td);
    });
    return tr;
  }));
  const conf = document.getElementById("dw-conf");
  const keys = ["MYCALL", "MODEM", "ADEVICE", "PTT", "KISSPORT", "AGWPORT", "IGSERVER"];
  const rows = keys.filter((k) => r.conf[k]).map((k) => [k, r.conf[k]]);
  Object.entries(r.conf_counts || {}).forEach(([k, n]) => rows.push([k, `${n} line${n === 1 ? "" : "s"}`]));
  if (!rows.length) rows.push(["direwolf.conf", r.conf_error || "not read"]);
  else rows.unshift(["File", r.conf_path]);
  conf.replaceChildren(...rows.flatMap(([k, v]) => {
    const dt = document.createElement("dt"); dt.textContent = k;
    const dd = document.createElement("dd"); dd.textContent = v;
    return [dt, dd];
  }));
}

document.getElementById("dw-refresh").addEventListener("click", () => loadDirewolf().catch((e) => setText("dw-message", e.message)));
document.getElementById("dw-apply").addEventListener("click", async () => {
  try {
    const r = await api("/api/admin/direwolf/apply", {method: "POST", body: "{}"});
    setText("dw-message", r.ok ? `Sent to Dire Wolf: ${r.sent}` : r.error);
    loadDirewolf().catch(() => {});
  } catch (e) { setText("dw-message", e.message); }
});

// ---------------------------------------------------------------------------
// Software upgrade (root-only worker; same design as pyCluster)
// ---------------------------------------------------------------------------
let upgradePoll = null;
function fmtUpgradeTime(epoch) {
  return epoch ? new Date(epoch * 1000).toLocaleString() : "-";
}
function renderUpgrade(r) {
  const st = r.status || {};
  const av = r.availability || {};
  let lead;
  if (st.state === "running") lead = `Upgrading now (requested by ${st.requested_by || "a SysOp"})${st.target_tag ? ` to ${st.target_tag}` : ""}.`;
  else if (st.state === "failed") lead = `The last upgrade failed at ${fmtUpgradeTime(st.finished_at_epoch)}${st.error ? `: ${st.error}` : ""}. Services that were running were restarted; the log below has the details, and the pre-upgrade backup is in /root/pyaprs-backups.`;
  else if (av.available) lead = `pyAPRS ${av.available_version} is available.`;
  else if (st.state === "complete") lead = `Upgraded at ${fmtUpgradeTime(st.finished_at_epoch)}. This is the newest release.`;
  else if (av.remote_checked) lead = "This is the newest release.";
  else lead = "Could not check GitHub for releases.";
  setText("upgrade-status", lead);
  setText("upgrade-version", av.available ? `${av.current_version} → ${av.available_version}` : (av.current_version || "-"));
  const tags = [];
  if (av.latest_remote_tag) tags.push(`newest on GitHub ${av.latest_remote_tag}`);
  if (av.latest_local_tag) tags.push(`newest downloaded ${av.latest_local_tag}`);
  setText("upgrade-tags", tags.join(", ") || (av.remote_error ? `Not available: ${av.remote_error}` : "No releases are tagged yet."));
  let source = av.source_repo_root || r.source_repo_root || "-";
  if (!av.source_checkout) source += " (not a git checkout; console upgrades are off)";
  else if (!av.source_secure) source += " (must be owned by root and not writable by others)";
  else if (av.source_dirty) source += " (has local changes; clean it before upgrading)";
  setText("upgrade-source", source);
  setText("upgrade-log", r.log_path || "-");
  const run = document.getElementById("upgrade-run");
  run.disabled = st.state === "running" || !av.source_checkout || !av.source_secure || !!av.source_dirty;
  clearTimeout(upgradePoll);
  if (st.state === "running") upgradePoll = setTimeout(() => loadUpgrade().catch(() => {}), 5000);
}
async function loadUpgrade() {
  renderUpgrade(await api("/api/admin/upgrade/status"));
}
document.getElementById("upgrade-check").addEventListener("click", async () => {
  setText("upgrade-message", "Checking GitHub...");
  try {
    await loadUpgrade();
    setText("upgrade-message", "");
  } catch (e) { setText("upgrade-message", e.message); }
});
document.getElementById("upgrade-run").addEventListener("click", async () => {
  if (!window.confirm("Upgrade pyAPRS now? RF and this console stop for about a minute while it installs and restarts.")) return;
  try {
    await api("/api/admin/upgrade/request", {method: "POST", body: "{}"});
    setText("upgrade-message", "Upgrade queued. This console will reconnect when pyAPRS is back.");
    setTimeout(() => loadUpgrade().catch(() => {}), 3000);
  } catch (e) { setText("upgrade-message", e.message); }
});

// Public Activity page: "/" behind nginx; directly, the public listener's port.
(async () => {
  if (BASE) return;
  try {
    const health = await (await fetch("/api/health")).json();
    const link = document.getElementById("activity-link");
    if (health.public_port) link.href = `${location.protocol}//${location.hostname}:${health.public_port}/`;
    else link.classList.add("hidden");
  } catch (e) { /* keep "/" */ }
})();

// --- SA818 radio module ---------------------------------------------------
const SA818_FIELDS = {RX: "sa818-rx", TX: "sa818-tx", TX_TONE: "sa818-tx-tone", RX_TONE: "sa818-rx-tone",
  SQUELCH: "sa818-squelch", BW: "sa818-bw", VOLUME: "sa818-volume", EMPHASIS: "sa818-emphasis",
  HIGHPASS: "sa818-highpass", LOWPASS: "sa818-lowpass", PORT: "sa818-port"};
let sa818Tones = false;

function sa818Notes(items) {
  document.getElementById("sa818-warnings").replaceChildren(...items.map(([cls, text]) => {
    const li = document.createElement("li");
    li.className = `dw-${cls}`;
    li.textContent = text;
    return li;
  }));
}

function sa818Fill(c) {
  Object.entries(SA818_FIELDS).forEach(([k, id]) => {
    const el = document.getElementById(id);
    let v = c[k] || "";
    if ((k === "RX" || k === "TX") && v) v = String(Number(v));
    if (el.tagName === "SELECT" && v && ![...el.options].some((o) => o.value === v)) el.append(new Option(v, v));
    el.value = v;
  });
}

function sa818Log(rows) {
  const pre = document.getElementById("sa818-log");
  pre.textContent = (rows || []).map((r) => `${r.command} -> ${r.reply || "(no reply)"}${r.ok ? "" : "   <-- refused"}`).join("\n");
  pre.classList.toggle("hidden", !pre.textContent);
}

async function loadSa818() {
  const r = await api("/api/admin/sa818");
  if (!sa818Tones) {
    for (const id of ["sa818-tx-tone", "sa818-rx-tone"]) {
      const sel = document.getElementById(id);
      sel.replaceChildren(new Option("None", "none"));
      const ct = document.createElement("optgroup"); ct.label = "CTCSS (Hz)";
      r.ctcss.forEach((t) => ct.append(new Option(t, t)));
      const dcs = document.createElement("optgroup"); dcs.label = "DCS";
      r.dcs.forEach((d) => { dcs.append(new Option(`${d}N`, `${d}N`)); dcs.append(new Option(`${d}I (inverted)`, `${d}I`)); });
      sel.append(ct, dcs);
    }
    sa818Tones = true;
  }
  document.getElementById("sa818-conf").textContent = r.conf_path;
  sa818Fill(r.config);
  const notes = [];
  if (!r.port_present) notes.push(["bad", `No serial port at ${r.port}. Is the radio board plugged in?`]);
  else if (!r.port_usable) notes.push(["bad", `${r.port} is there, but this service may not open it (needs the dialout group).`]);
  if (!r.conf_exists) notes.push(["note", `${r.conf_path} does not exist yet; programming the radio creates it if this service may write there.`]);
  else if (!r.conf_writable) notes.push(["note", `${r.conf_path} is read-only for this service: the radio can be programmed, but settings will not be saved. Re-run the installer to fix.`]);
  sa818Notes(notes);
}

function sa818Radio(r) {
  const rows = r.ok
    ? [["Radio", r.answers ? "answers" : `no answer (${r.connect || "silent"})`], ["Firmware", r.version || "-"],
       ["Signal now", r.rssi === null ? (r.rssi_raw || "-") : `RSSI ${r.rssi}`]]
    : [["Radio", r.error]];
  document.getElementById("sa818-radio").replaceChildren(...rows.flatMap(([k, v]) => {
    const dt = document.createElement("dt"); dt.textContent = k;
    const dd = document.createElement("dd"); dd.textContent = v;
    return [dt, dd];
  }));
}

document.getElementById("sa818-reload").addEventListener("click", () => {
  setText("sa818-message", "");
  sa818Log([]);
  loadSa818().catch((e) => setText("sa818-message", e.message));
});
document.getElementById("sa818-query").addEventListener("click", async () => {
  setText("sa818-message", "Asking the radio...");
  try {
    sa818Radio(await api("/api/admin/sa818/query", {method: "POST"}));
    setText("sa818-message", "");
  } catch (e) { setText("sa818-message", e.message); }
});
document.getElementById("sa818-program").addEventListener("click", async () => {
  const body = {};
  Object.entries(SA818_FIELDS).forEach(([k, id]) => { body[k] = document.getElementById(id).value.trim(); });
  if (!confirm(`Program the radio: receive ${body.RX} MHz, transmit ${body.TX} MHz, tones ${body.TX_TONE}/${body.RX_TONE}? A wrong frequency takes this node off its channel.`)) return;
  setText("sa818-message", "Programming...");
  try {
    const r = await api("/api/admin/sa818/program", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    sa818Log(r.log);
    if (r.config) sa818Fill(r.config);
    setText("sa818-message", r.ok ? (r.saved ? "The radio took the settings and they are saved." : r.error) : r.error);
  } catch (e) { setText("sa818-message", e.message); }
});
