function setText(id, value) {
  const element = document.getElementById(id);
  if (element) element.textContent = value || "-";
}

function formatTime(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const time = date.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit", second: "2-digit"});
  if (date.toDateString() === new Date().toDateString()) return time;
  return `${date.toLocaleDateString([], {month: "short", day: "numeric"})} ${time}`;
}

async function api(path) {
  const response = await fetch(path);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

function renderWeather(weather) {
  if (!weather) return "-";
  const labels = {
    wind_direction: "wind",
    wind_speed: "speed",
    wind_gust: "gust",
    temperature_f: "temp",
    rain_1h: "rain 1h",
    rain_24h: "rain 24h",
    rain_since_midnight: "rain today",
    humidity: "humidity",
    pressure: "pressure",
  };
  return Object.entries(weather)
    .map(([key, value]) => `${labels[key] || key}: ${value}`)
    .join(", ");
}

function packetPath(packet) {
  return (packet.path || []).join(", ");
}

function packetSymbol(packet) {
  if (!packet.symbol_table && !packet.symbol_code) return "-";
  return `${packet.symbol_table || ""}${packet.symbol_code || ""}`;
}


function symbolName(packet) {
  const info = aprsSymbolInfo(packet.symbol_table, packet.symbol_code);
  if (!info) return "";
  const table = packet.symbol_table;
  // APRS 1.2 overlays on the gateway diamond (&) name the kind of iGate.
  const IGATES = {I: "iGate", R: "RX-only iGate", T: "TX iGate", "2": "TX iGate (1 hop)", P: "PSKmail gateway", A: "AX.25 gateway", W: "WIRES-X gateway", D: "D-Star gateway"};
  if (packet.symbol_code === "&" && IGATES[table]) return IGATES[table];
  if (table && !"/\\".includes(table)) {
    return /\(overlay\)/i.test(info[1]) ? info[1].replace(/\(overlay\)/i, `(overlay ${table})`) : `${info[1]} (overlay ${table})`;
  }
  return info[1];
}

function packetEntity(packet) {
  if (packet.object_name) return packet.object_name;
  if (packet.item_name) return packet.item_name;
  if (packet.addressee) return packet.addressee;
  return packet.source || packet.call || "-";
}

function stationLabel(packet) {
  const source = packet.source || packet.call || "-";
  const entity = packetEntity(packet);
  if (!entity || entity === source) return source;
  return entity;
}

function packetPosition(packet) {
  if (packet.latitude == null || packet.longitude == null) return "-";
  return `${Number(packet.latitude).toFixed(5)}, ${Number(packet.longitude).toFixed(5)}`;
}

const TELEMETRY_SETUP = {parm: "Telemetry channel names", unit: "Telemetry units", eqns: "Telemetry scaling", bits: "Telemetry bit labels"};

// PARM./UNIT./EQNS./BITS. definitions, in words.
function telemetrySetupText(packet) {
  const kind = (packet.message_kind || "").slice("telemetry-".length);
  const body = (packet.text || "").replace(/^[A-Z]{4}\./, "");
  const list = body.split(",").map((s) => s.trim()).filter(Boolean);
  if (kind === "eqns") return `Scaling for ${Math.floor(list.length / 3)} channel${list.length >= 6 ? "s" : ""}: ${body}`;
  if (kind === "bits") return `Bit sense ${list[0] || "?"}${body.includes(",") ? ` · project: ${body.slice(body.indexOf(",") + 1).trim()}` : ""}`;
  return list.join(" · ") || "-";
}

function isTelemetrySetup(packet) {
  return (packet.message_kind || "").startsWith("telemetry-");
}

function packetPayload(packet) {
  if (isTelemetrySetup(packet)) return telemetrySetupText(packet);
  if (packet.category === "message") {
    if (packet.message_kind === "ack" || packet.message_kind === "rej") {
      return `${packet.message_kind.toUpperCase()} ${packet.message_id || ""}`.trim();
    }
    return packet.text || "-";
  }
  if (packet.weather) return renderWeather(packet.weather);
  if (packet.display_text) return packet.display_text;
  if (packet.category === "mic-e") return displayMicEComment(packet.comment);
  if (["position", "position-timestamp", "object", "item"].includes(packet.category)) {
    return displayPositionComment(packet.comment);
  }
  if (packet.comment) return packet.comment;
  if (packet.text) return packet.text;
  return packet.info || "-";
}

function packetExtensions(packet) {
  const items = [];
  if (packet.object_name) items.push(packet.object_alive === false ? "object killed" : "object live");
  if (packet.item_name) items.push(packet.item_alive === false ? "item killed" : "item live");
  if (packet.altitude_ft != null) items.push(`alt ${U.feet(packet.altitude_ft)}`);
  if (packet.range_miles != null) items.push(`range ${U.dist(packet.range_miles)}`);
  if (packet.phg) {
    const phg = packet.phg;
    items.push(`${phg.raw || "PHG"} ${phg.power_watts}W ${phg.height_ft}ft ${phg.gain_db}dB ${phg.directivity_degrees}deg`);
  }
  const comment = (packet.comment || "").trim();
  if (packet.category === "mic-e") {
    return "";
  }
  if (["position", "position-timestamp", "object", "item"].includes(packet.category)) {
    if (comment.startsWith("!|") && comment.endsWith("|")) items.push(`base91 ext ${comment}`);
    if (comment.startsWith("|") && comment.endsWith("|")) items.push(`base91 ext ${comment}`);
    if (comment.length >= 5 && comment.startsWith("!") && comment[4] === "!") {
      items.push(`DAO ${comment.slice(0, 5)}`);
    }
  }
  return items.join("; ");
}

function displayPositionComment(comment) {
  let value = (comment || "").trim();
  if (!value) return "-";
  if (value.startsWith("!|") && value.endsWith("|")) return "-";
  if (value.startsWith("|") && value.endsWith("|")) return "-";
  if (value.length >= 5 && value.startsWith("!") && value[4] === "!") {
    value = value.slice(5).trim();
  }
  return value || "-";
}

function displayMicEComment(comment) {
  let value = (comment || "").trim();
  let hadTelemetryPrefix = false;
  const telemetryEnd = value.indexOf("}");
  if (telemetryEnd > 0 && telemetryEnd <= 5) {
    const suffix = value.slice(telemetryEnd + 1).trim();
    if (/[A-Za-z0-9]/.test(suffix)) {
      value = suffix;
      hadTelemetryPrefix = true;
    }
    else return "-";
  }
  if (value.length > 2 && value.startsWith("]") && value.endsWith("=")) {
    const inner = value.slice(1, -1).trim();
    if (inner) value = inner;
  }
  if (hadTelemetryPrefix && /_[0-9]$/.test(value)) value = value.slice(0, -2).trim();
  return value || "-";
}

function aprsSentence(packet) {
  const path = packetPath(packet);
  const via = path ? `,${path}` : "";
  return `${packet.source}>${packet.destination}${via}:${packet.info}`;
}

function packetKey(packet) {
  return `${packet.received_at}|${packet.source}|${packet.info}`;
}


// ---------------------------------------------------------------------------
// APRS symbols (hessu/aprs-symbols sprite sheets: 16 x 6 grid, index = code - 33)
// ---------------------------------------------------------------------------
function spriteCell(el, sheet, code, size) {
  const idx = code.charCodeAt(0) - 33;
  if (idx < 0 || idx > 93) return false;
  el.style.backgroundImage = `image-set(url(/aprs-symbols/aprs-symbols-24-${sheet}.png) 1x, url(/aprs-symbols/aprs-symbols-48-${sheet}.png) 2x)`;
  el.style.backgroundSize = `${16 * size}px ${6 * size}px`;
  el.style.backgroundPosition = `-${(idx % 16) * size}px -${Math.floor(idx / 16) * size}px`;
  return true;
}

function symbolSprite(item, size = 24) {
  const el = document.createElement("span");
  el.className = "aprs-sym";
  el.style.width = el.style.height = `${size}px`;
  const table = item.symbol_table || "";
  const code = item.symbol_code || "";
  if (!code || !spriteCell(el, table === "/" ? 0 : 1, code, size)) {
    el.classList.add("none");
    return el;
  }
  if (table && table !== "/" && table !== "\\") {
    const overlay = document.createElement("span");
    overlay.className = "aprs-sym-overlay";
    if (spriteCell(overlay, 2, table, size)) el.appendChild(overlay);
  }
  el.title = `${symbolName(item) || "Symbol"} (${table}${code})`;
  return el;
}

// ---------------------------------------------------------------------------
// Plain-language helpers
// ---------------------------------------------------------------------------
const COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
const compass = (deg) => COMPASS[Math.round(((deg % 360) + 360) % 360 / 22.5) % 16];
const ktToMph = (kt) => kt * 1.15078;
let NODE = null;

// ---------------------------------------------------------------------------
// Units (Imperial / Metric), remembered per browser
// ---------------------------------------------------------------------------
let METRIC = localStorage.getItem("pyaprs_units") === "metric";
const U = {
  dist(mi) {
    const v = METRIC ? mi * 1.609344 : mi;
    return `${v < 10 ? v.toFixed(1) : Math.round(v)} ${METRIC ? "km" : "mi"}`;
  },
  speedMph(mph) { return METRIC ? `${Math.round(mph * 1.609344)} km/h` : `${Math.round(mph)} mph`; },
  tempF(f) { return METRIC ? `${Math.round((f - 32) * 5 / 9)}°C` : `${Math.round(f)}°F`; },
  feet(ft) { return METRIC ? `${Math.round(ft * 0.3048).toLocaleString()} m` : `${Math.round(ft).toLocaleString()} ft`; },
  mb(mb) { return METRIC ? `${Number(mb).toFixed(1)} hPa` : `${(mb * 0.02953).toFixed(2)} inHg`; },
  rainIn(inches) { return METRIC ? `${Math.round(inches * 25.4)} mm` : `${Number(inches).toFixed(2)}"`; },
};

function distanceFromNode(item) {
  if (!NODE || NODE.latitude == null || item.latitude == null || item.longitude == null) return null;
  const rad = Math.PI / 180;
  const lat1 = NODE.latitude * rad, lat2 = item.latitude * rad;
  const dLat = lat2 - lat1, dLon = (item.longitude - NODE.longitude) * rad;
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) ** 2;
  const miles = 3958.8 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  const y = Math.sin(dLon) * Math.cos(lat2);
  const x = Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(dLon);
  const bearing = (Math.atan2(y, x) / rad + 360) % 360;
  return {miles, bearing};
}

function distanceText(item, long = false) {
  const d = distanceFromNode(item);
  if (!d) return "";
  if (d.miles < 0.3) return long ? "right here" : "here";
  return long ? `${U.dist(d.miles)} ${compass(d.bearing)} of this node` : `${U.dist(d.miles)} ${compass(d.bearing)}`;
}

function timeAgo(value) {
  const then = new Date(value).getTime();
  if (Number.isNaN(then)) return "";
  const s = Math.max(0, Math.round((Date.now() - then) / 1000));
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

const viaLabel = (channel) => (channel === "rf" ? "RF" : channel === "aprs-is" ? "APRS-IS" : channel || "");

function weatherText(wx, long = false) {
  if (!wx) return "";
  const parts = [];
  if (wx.temperature_f != null) parts.push(U.tempF(wx.temperature_f));
  if (wx.humidity != null) parts.push(`${Math.round(wx.humidity)}%${long ? " humidity" : ""}`);
  if (wx.wind_speed != null || wx.wind_direction != null) {
    const speed = wx.wind_speed == null ? "" : ` ${U.speedMph(wx.wind_speed)}`;
    const dir = wx.wind_direction == null ? "" : ` ${compass(wx.wind_direction)}`;
    const gust = wx.wind_gust ? `, gusting ${U.speedMph(wx.wind_gust)}` : "";
    parts.push(`wind${dir}${speed}${gust}`);
  } else if (wx.wind_gust != null) {
    parts.push(`gusts ${U.speedMph(wx.wind_gust)}`);
  }
  if (long && wx.pressure != null) parts.push(U.mb(wx.pressure));
  if (long && wx.rain_since_midnight) parts.push(`${U.rainIn(wx.rain_since_midnight)} rain today`);
  return parts.join(" · ");
}

function motionText(item) {
  if (!item.speed || item.weather) return "";
  const mph = ktToMph(item.speed);
  if (mph < 1) return "";
  return `${U.speedMph(mph)} ${item.course ? compass(item.course) : ""}`.trim();
}

function phgText(phg) {
  if (!phg) return "";
  const dir = phg.directivity_degrees ? `, beamed ${compass(phg.directivity_degrees)}` : "";
  return `${phg.power_watts} W, antenna ${U.feet(phg.height_ft)} up, ${phg.gain_db} dB gain${dir}`;
}

function cleanComment(item) {
  if (item.weather) return "";
  let text = packetPayload(item);
  if (!text || text === "-") return "";
  // Base-91 telemetry (|ss1122|) and DAO (!W..!) blocks are machine data, not comment text.
  text = text.replace(/\|[!-{]{4,}\|/g, "").replace(/![\x21-\x7b]{3}!/g, "").replace(/\|\S?$/, "").replace(/\s{2,}/g, " ").trim();
  return text;
}

function keyFact(item) {
  if (isTelemetrySetup(item)) return TELEMETRY_SETUP[item.message_kind.slice(10)] || "Telemetry setup";
  if (item.weather) return weatherText(item.weather);
  const motion = motionText(item);
  if (motion) return motion;
  if (item.altitude_ft) return U.feet(item.altitude_ft);
  if (item.phg) return `${item.phg.power_watts} W · ${U.feet(item.phg.height_ft)}`;
  return "";
}

// ---------------------------------------------------------------------------
// Header, summary and status
// ---------------------------------------------------------------------------
function setChip(id, state, label, title) {
  const el = document.getElementById(id);
  if (!el) return;
  el.className = `status-chip ${state}`;
  el.textContent = label;
  if (title) el.title = title;
}

function showHealthError(message) {
  const el = document.getElementById("health");
  el.textContent = message;
  el.classList.toggle("hidden", !message);
  document.getElementById("live-pill").classList.toggle("dead", Boolean(message));
  setText("live-label", message ? "OFFLINE" : "LIVE");
}

function ovBlock(label, value, sub, title) {
  const box = el("div", "ov-block");
  box.title = [label, value, sub, title].filter(Boolean).join("\n");
  box.append(el("span", "ov-label", label), el("span", "ov-value", value), el("span", "ov-sub", sub || ""));
  return box;
}

function renderOverview(activity) {
  const stats = activity.stats || {};
  const n = (v) => (v == null ? "–" : String(v));
  const igate = (activity.aprs.aprs_is_receiver || {}).igate;
  const box = document.getElementById("overview");
  box.replaceChildren(el("div", "ov-title", "This node · click any station for its details"));
  const grid = el("div", "ov-grid");
  grid.append(ovBlock("Stations, 1 h", n(stats.stations_1h), `${n(stats.stations_24h)} in 24 h · ${n(stats.positioned_stations)} mapped`, `${n(stats.stations_10m)} in the last 10 minutes`));
  grid.append(ovBlock("Heard on RF, 1 h", n(stats.rf_stations_1h), `${n(stats.rf_packets_1h)} packets · 24 h: ${n(stats.rf_stations_24h)}`));
  grid.append(ovBlock("Last RF", stats.last_rf ? stats.last_rf.call : "None yet", stats.last_rf ? timeAgo(stats.last_rf.at) : "nothing decoded on RF in 24 h"));
  grid.append(ovBlock("Farthest RF, 24 h", stats.farthest_rf ? stats.farthest_rf.call : "–", stats.farthest_rf ? `${U.dist(stats.farthest_rf.km * 0.621371)} from here` : "no positioned RF station yet"));
  grid.append(ovBlock("APRS-IS, 1 h", n(stats.is_stations_1h), `${n(stats.is_packets_1h)} packets`, `${n(stats.messages_24h)} messages in 24 h`));
  grid.append(ovBlock("iGate", igate ? `↑${n(igate.uploaded)} ↓${n(igate.gated_to_rf)}` : "Off", igate ? "up to IS / down to RF" : "not gating"));
  const wx = activity.weather;
  if (wx && wx.enabled) {
    const o = wx.observation;
    grid.append(ovBlock("Local weather", o && o.temperature_f != null ? U.tempF(o.temperature_f) : "Waiting",
      o ? weatherText({humidity: o.humidity, wind_direction: o.wind_direction, wind_speed: o.wind_speed_mph, wind_gust: o.wind_gust_mph}) : (wx.last_error || ""),
      o && o.pressure_mb ? `${U.mb(o.pressure_mb)}, from ${wx.provider || "the weather service"}` : ""));
  }
  const beacon = activity.aprs.beacon || {};
  const every = Math.round((activity.beacon_interval_seconds || 0) / 60);
  let bValue = "Off", bSub = "beaconing disabled";
  if (beacon.enabled && !activity.aprs.safety.rf_transmit_enabled) { bValue = "Held"; bSub = "transmitting is turned off"; }
  else if (beacon.enabled && beacon.last_frame_at) { bValue = timeAgo(beacon.last_frame_at); bSub = `every ${every} min`; }
  else if (beacon.enabled) { bValue = "Pending"; bSub = `every ${every} min`; }
  grid.append(ovBlock("Our beacon", bValue, bSub));
  box.append(grid);
}

function renderStatus(activity) {
  NODE = activity.node;
  setText("hdr-call", activity.node.call || "");
  document.title = `${activity.node.call ? `${activity.node.call} ` : ""}pyAPRS`;
  const rx = activity.aprs.receiver || {};
  const isRx = activity.aprs.aprs_is_receiver || {};
  const recv = activity.aprs.receive;
  setChip("pill-rf", recv === "connected" ? "ok" : recv === "enabled" ? "warn" : "off", `RF: ${recv === "connected" ? "receiving" : recv}`,
    `Since start: ${rx.frames_received ?? 0} frames, ${rx.packets_received ?? 0} packets, ${rx.decode_errors ?? 0} undecodable.`);
  const is = activity.aprs.aprs_is;
  setChip("pill-aprs-is", is === "connected" ? (isRx.verified === false ? "warn" : "ok") : is === "enabled" ? "warn" : "off",
    `APRS-IS: ${is === "connected" ? (isRx.verified === false ? "unverified" : "connected") : is}`,
    `Since start: ${isRx.packets_received ?? 0} packets, ${isRx.reconnects ?? 0} reconnects.`);
  const igate = isRx.igate;
  setChip("pill-igate", igate ? (igate.aprs_is_connected ? "ok" : "warn") : "off", `iGate: ${igate ? (igate.aprs_is_connected ? "active" : "waiting") : "off"}`);
  const name = /^pyAPRS( APRS)? Node$/i.test(activity.node.name || "") ? "" : activity.node.name;
  const up = activity.started_at ? `up ${timeAgo(activity.started_at).replace(" ago", "")}` : "";
  setText("node-line", [activity.node.call, name, activity.node.locator, up].filter(Boolean).join(" · "));
  setText("app-version", `pyAPRS ${activity.version}`);
  const at = (activity.packets || []).map((p) => p.received_at).filter(Boolean).sort().pop();
  if (at) setText("last-packet-time", `Last packet ${new Date(at).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}`);
}

// ---------------------------------------------------------------------------
// Feed
// ---------------------------------------------------------------------------
const feed = {filter: "all", raw: false, search: "", limit: 50};
let latestActivity = null;
let selectedCall = "";

function feedItems() {
  const a = latestActivity;
  if (!a) return [];
  if (feed.filter === "messages") return a.aprs_is_messages || [];
  let items = feed.raw ? (a.packets || []) : [...(a.map_stations || [])].sort((x, y) => String(y.last_heard).localeCompare(String(x.last_heard)));
  const q = feed.search.trim().toUpperCase();
  return items.filter((it) => {
    if (q && !`${it.call || it.source} ${it.object_name || ""} ${it.item_name || ""}`.toUpperCase().includes(q)) return false;
    switch (feed.filter) {
      case "rf": return it.channel === "rf";
      case "weather": return Boolean(it.weather) || it.symbol_code === "_";
      case "moving": return Boolean(motionText(it));
      case "objects": return Boolean(it.object_name || it.item_name);
      default: return true;
    }
  });
}

function feedRow(item) {
  const call = item.call || item.source;
  const row = document.createElement("div");
  row.className = "feed-row";
  if (call === selectedCall) row.classList.add("selected");
  row.tabIndex = 0;
  row.title = item.info ? aprsSentence({...item, source: call}) : "";
  row.append(symbolSprite(item));

  const main = document.createElement("div");
  main.className = "feed-main";
  const line = document.createElement("div");
  line.className = "feed-line";
  const b = document.createElement("strong");
  b.textContent = call;
  line.append(b);
  const entity = item.object_name || item.item_name;
  if (entity) {
    const obj = document.createElement("span");
    obj.className = "entity-tag";
    obj.textContent = entity;
    line.append(obj);
  }
  if (item.category === "message") {
    const to = document.createElement("span");
    to.className = "feed-what";
    to.textContent = `→ ${item.addressee}`;
    line.append(to);
  } else {
    const what = symbolName(item);
    if (what) {
      const w = document.createElement("span");
      w.className = "feed-what";
      w.textContent = what;
      line.append(w);
    }
  }
  const fact = item.category === "message" ? packetPayload(item) : keyFact(item);
  if (fact) {
    const f = document.createElement("span");
    f.className = "feed-fact";
    f.textContent = fact;
    line.append(f);
  }
  main.append(line);
  const comment = item.category === "message" ? "" : cleanComment(item);
  if (comment) {
    const c = document.createElement("div");
    c.className = "feed-comment";
    c.textContent = comment;
    main.append(c);
  }
  row.append(main);

  const meta = document.createElement("div");
  meta.className = "feed-meta";
  const dist = distanceText(item);
  if (dist) meta.append(Object.assign(document.createElement("span"), {textContent: dist}));
  meta.append(Object.assign(document.createElement("span"), {textContent: timeAgo(item.last_heard || item.received_at)}));
  const via = document.createElement("span");
  via.className = `via ${item.channel === "rf" ? "rf" : ""}`;
  via.textContent = item.channel === "rf" ? "RF" : "IS";
  via.title = item.channel === "rf" ? "Heard directly on the radio" : "Received from APRS-IS";
  meta.append(via);
  row.append(meta);

  const open = () => showStation(call, item);
  row.addEventListener("click", open);
  row.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); });
  return row;
}

function renderFeed() {
  const list = document.getElementById("feed-list");
  const items = feedItems();
  list.replaceChildren();
  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "feed-empty";
    empty.textContent = feed.filter === "messages" ? "No APRS messages seen yet." : "Nothing matches.";
    list.append(empty);
  }
  for (const item of items.slice(0, feed.limit)) list.append(feedRow(item));
  const noun = feed.filter === "messages" ? "messages" : feed.raw ? "packets" : "stations";
  setText("feed-count", `${Math.min(items.length, feed.limit)} of ${items.length} ${noun}`);
  document.getElementById("feed-more").hidden = items.length <= feed.limit;
}

function setupFeed() {
  document.getElementById("feed-filters").addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    feed.filter = chip.dataset.filter;
    feed.limit = 50;
    document.querySelectorAll("#feed-filters .chip").forEach((c) => c.classList.toggle("active", c === chip));
    document.getElementById("feed-raw").disabled = feed.filter === "messages";
    renderFeed();
  });
  document.getElementById("feed-raw").addEventListener("change", (e) => { feed.raw = e.target.checked; feed.limit = 50; renderFeed(); });
  document.getElementById("feed-search").addEventListener("input", (e) => { feed.search = e.target.value; renderFeed(); });
  document.getElementById("feed-more").addEventListener("click", () => { feed.limit += 50; renderFeed(); });
}

// ---------------------------------------------------------------------------
// Detail panel: one place for everything about a station and its packets
// ---------------------------------------------------------------------------
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function packetFields(p) {
  const rows = [
    ["From", `${p.source} to ${p.destination}`],
    ["Path", packetPath(p) || "direct"],
    ["Via", viaLabel(p.channel)],
    ["Type", `${p.category || "other"} (${p.type_code || "?"})`],
    ["Symbol", p.symbol_code ? `${symbolName(p) || "?"} (${p.symbol_table}${p.symbol_code})` : ""],
    ["Position", packetPosition(p) === "-" ? "" : `${packetPosition(p)}${distanceText(p) ? ` · ${distanceText(p)}` : ""}`],
    ["Moving", motionText(p)],
    ["Altitude", p.altitude_ft == null ? "" : U.feet(p.altitude_ft)],
    ["Station", phgText(p.phg)],
    ["Range", p.range_miles == null ? "" : U.dist(p.range_miles)],
    ["Weather", weatherText(p.weather, true)],
    ["Message", p.category === "message" ? `to ${p.addressee}: ${packetPayload(p)}${p.message_id ? ` (id ${p.message_id})` : ""}` : ""],
    ["Object", p.object_name ? `${p.object_name}${p.object_alive === false ? " (killed)" : ""}` : ""],
    ["Item", p.item_name ? `${p.item_name}${p.item_alive === false ? " (killed)" : ""}` : ""],
    ["Comment", p.category === "message" ? "" : cleanComment(p)],
  ];
  const dl = el("dl", "fields");
  for (const [label, value] of rows) {
    if (!value) continue;
    dl.append(el("dt", "", label), el("dd", "", value));
  }
  return dl;
}

function summarySentence(st) {
  const name = symbolName(st) || "Station";
  const where = distanceText(st, true);
  const bits = [`${name}${where ? `, ${where}` : ""}.`];
  bits.push(`Last heard ${timeAgo(st.last_heard || st.received_at)} via ${viaLabel(st.channel)}${st.packets ? ` (${st.packets} packets)` : ""}.`);
  const motion = motionText(st);
  if (motion) bits.push(`Moving ${motion}.`);
  if (st.phg) bits.push(`Runs ${phgText(st.phg)}.`);
  if (st.altitude_ft) bits.push(`At ${U.feet(st.altitude_ft)}.`);
  return bits.join(" ");
}

function weatherTiles(wx) {
  const tiles = [
    ["Temperature", wx.temperature_f == null ? null : U.tempF(wx.temperature_f)],
    ["Humidity", wx.humidity == null ? null : `${Math.round(wx.humidity)}%`],
    ["Wind", wx.wind_speed == null ? null : `${wx.wind_direction == null ? "" : compass(wx.wind_direction) + " "}${U.speedMph(wx.wind_speed)}`],
    ["Gusts", wx.wind_gust == null ? null : U.speedMph(wx.wind_gust)],
    ["Pressure", wx.pressure == null ? null : U.mb(wx.pressure)],
    ["Rain today", wx.rain_since_midnight == null ? null : U.rainIn(wx.rain_since_midnight)],
  ].filter(([, v]) => v != null);
  const box = el("div", "wx-tiles");
  for (const [label, value] of tiles) {
    const t = el("div", "wx-tile");
    t.append(el("span", "wx-value", value), el("span", "wx-label", label));
    box.append(t);
  }
  return box;
}

async function showStation(call, hint) {
  selectedCall = call;
  document.getElementById("overview").hidden = true;
  document.getElementById("station-view").hidden = false;
  document.getElementById("detail").scrollTop = 0;
  const body = document.getElementById("detail-body");
  let station = hint ? {...hint, call} : {call};
  let packets = [];
  try {
    const data = await api(`/api/stations/${encodeURIComponent(call)}`);
    station = data.station || station;
    packets = data.packets || [];
  } catch (_) { /* station may have no history yet */ }
  if (selectedCall !== call) return;

  body.replaceChildren();
  const head = el("div", "detail-head");
  head.append(symbolSprite(station, 48));
  const titles = el("div");
  titles.append(el("h2", "", station.call || call));
  const entity = station.object_name || station.item_name;
  titles.append(el("div", "detail-sub", [entity, symbolName(station)].filter(Boolean).join(" · ") || "Station"));
  head.append(titles);
  body.append(head);
  body.append(el("p", "detail-summary", summarySentence(station)));
  if (station.weather) body.append(weatherTiles(station.weather));
  const comment = cleanComment(station);
  if (comment) body.append(el("p", "detail-comment", comment));

  const facts = el("dl", "fields facts");
  const factRows = [
    ["Position", packetPosition(station) === "-" ? "" : packetPosition(station)],
    ["Last heard", station.last_heard ? `${formatTime(station.last_heard)} (${timeAgo(station.last_heard)})` : ""],
    ["Path", packetPath(station) || ""],
  ];
  for (const [label, value] of factRows) if (value) facts.append(el("dt", "", label), el("dd", "", value));
  body.append(facts);

  if (station.latitude != null && leafletMap) {
    const zoom = el("button", "tool-btn", "Show on map");
    zoom.type = "button";
    zoom.addEventListener("click", () => leafletMap.setView([station.latitude, station.longitude], Math.max(leafletMap.getZoom(), 12)));
    body.append(zoom);
  }

  body.append(el("h3", "detail-h3", packets.length ? `Recent packets (${packets.length})` : "No packets stored for this station yet"));
  packets.slice(0, 25).forEach((p, i) => {
    const d = el("details", "pkt");
    if (i === 0) d.open = true;
    const sum = el("summary");
    sum.append(el("span", "pkt-time", formatTime(p.received_at)), el("span", "pkt-kind", `${p.category || "other"} · ${p.channel === "rf" ? "RF" : "IS"}`));
    const text = p.weather ? weatherText(p.weather) : (p.category === "message" ? `→ ${p.addressee}: ${packetPayload(p)}` : cleanComment(p));
    if (text) sum.append(el("span", "pkt-text", text));
    d.append(sum, packetFields(p), el("code", "pkt-raw", aprsSentence(p)));
    body.append(d);
  });
  renderFeed();
}

function closeDetail() {
  selectedCall = "";
  document.getElementById("station-view").hidden = true;
  document.getElementById("overview").hidden = false;
  renderFeed();
}

// ---------------------------------------------------------------------------
// Map
// ---------------------------------------------------------------------------
let leafletMap = null;
const leafletMarkers = new Map();
let leafletFitted = false;

function stationIcon(station, offset = [0, 0]) {
  const html = document.createElement("div");
  html.className = "aprs-marker";
  html.append(symbolSprite(station, 24), el("span", "aprs-marker-label", stationLabel(station)));
  const [dx, dy] = offset;
  return L.divIcon({html, className: "", iconSize: null, iconAnchor: [12 - dx, 12 - dy], popupAnchor: [dx, dy - 12]});
}

// Stations reporting the same spot are stacked a few pixels apart (in screen pixels,
// so the spread is the same at every zoom) so each one can be clicked.
function spreadOffsets(stations) {
  const groups = new Map();
  for (const st of stations) {
    const spot = `${st.latitude.toFixed(4)},${st.longitude.toFixed(4)}`;
    if (!groups.has(spot)) groups.set(spot, []);
    groups.get(spot).push(st);
  }
  const offsets = new Map();
  for (const members of groups.values()) {
    if (members.length < 2) continue;
    members.sort((a, b) => stationLabel(a).localeCompare(stationLabel(b)));
    // A short vertical stack: icons stay 26 px apart and each label gets its own line.
    members.forEach((st, i) => offsets.set(st, [0, Math.round((i - (members.length - 1) / 2) * 26)]));
  }
  return offsets;
}

function fitMapToStations() {
  const bounds = (latestActivity?.map_stations || []).map((s) => [s.latitude, s.longitude]);
  if (!leafletMap || !bounds.length) return;
  if (bounds.length === 1) leafletMap.setView(bounds[0], 11);
  else leafletMap.fitBounds(bounds, {padding: [30, 30], maxZoom: 12});
}

function nodeLatLng() {
  if (!NODE || !NODE.latitude || !NODE.longitude) return null;
  return [NODE.latitude, NODE.longitude];
}

function centerOnNode() {
  const at = nodeLatLng();
  if (leafletMap && at) leafletMap.setView(at, 9);
}

function renderMap(stations) {
  const map = document.getElementById("station-map");
  if (!window.L || (!stations.length && !leafletMap && !nodeLatLng())) return;
  if (!leafletMap) {
    map.replaceChildren();
    leafletMap = L.map("station-map");
    const showLabels = () => map.classList.toggle("show-labels", leafletMap.getZoom() >= 11);
    leafletMap.on("zoomend", showLabels);
    leafletMap.whenReady(showLabels);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {maxZoom: 19, attribution: "&copy; OpenStreetMap contributors"}).addTo(leafletMap);
  }
  const seen = new Set();
  const offsets = spreadOffsets(stations);
  for (const station of stations) {
    const key = `${station.call}|${station.object_name || station.item_name || ""}`;
    seen.add(key);
    const latlng = [station.latitude, station.longitude];
    const offset = offsets.get(station) || [0, 0];
    const symbolKey = `${station.symbol_table}${station.symbol_code}|${offset}`;
    let marker = leafletMarkers.get(key);
    if (marker) {
      marker.setLatLng(latlng);
      if (marker.symbolKey !== symbolKey) marker.setIcon(stationIcon(station, offset));
    } else {
      marker = L.marker(latlng, {icon: stationIcon(station, offset), title: stationLabel(station)}).addTo(leafletMap);
      marker.on("click", () => showStation(marker.station.call, marker.station));
      leafletMarkers.set(key, marker);
    }
    marker.station = station;
    marker.symbolKey = symbolKey;
  }
  for (const [key, marker] of leafletMarkers) {
    if (!seen.has(key)) { marker.remove(); leafletMarkers.delete(key); }
  }
  if (!leafletFitted && (stations.length || nodeLatLng())) {
    if (nodeLatLng()) centerOnNode(); else fitMapToStations();
    leafletFitted = true;
  }
}

// ---------------------------------------------------------------------------
// Refresh loop
// ---------------------------------------------------------------------------
async function loadActivity() {
  const activity = await api("/api/activity");
  latestActivity = activity;
  showHealthError("");
  renderStatus(activity);
  renderOverview(activity);
  renderMap(activity.map_stations || []);
  renderFeed();
}

setupFeed();
document.getElementById("map-fit").addEventListener("click", fitMapToStations);
document.getElementById("map-node").addEventListener("click", centerOnNode);
document.getElementById("detail-close").addEventListener("click", closeDetail);
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && selectedCall) closeDetail(); });
const unitsBtn = document.getElementById("units-toggle");
const showUnits = () => { unitsBtn.textContent = METRIC ? "Metric" : "Imperial"; };
showUnits();
unitsBtn.addEventListener("click", () => {
  METRIC = !METRIC;
  localStorage.setItem("pyaprs_units", METRIC ? "metric" : "imperial");
  showUnits();
  if (latestActivity) { renderOverview(latestActivity); renderFeed(); }
  if (selectedCall) showStation(selectedCall);
});
document.getElementById("theme-toggle").addEventListener("click", () => {
  const light = document.documentElement.classList.toggle("light");
  localStorage.setItem("pyaprs_theme", light ? "light" : "dark");
});
loadActivity().catch((error) => showHealthError(error.message));
window.setInterval(() => loadActivity().catch((error) => showHealthError(error.message)), 5000);
