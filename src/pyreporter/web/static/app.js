function setText(id, value) {
  const element = document.getElementById(id);
  if (element) element.textContent = value || "-";
}

function formatTime(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString();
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

function packetPayload(packet) {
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
  if (packet.altitude_ft != null) items.push(`alt ${packet.altitude_ft} ft`);
  if (packet.range_miles != null) items.push(`range ${packet.range_miles} mi`);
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

function formatDetailValue(value) {
  if (value == null || value === "") return "-";
  if (Array.isArray(value)) return value.length ? value.join(", ") : "-";
  if (typeof value === "object") return Object.keys(value).length ? JSON.stringify(value) : "-";
  return String(value);
}

function showPacketDetail(packet) {
  const detail = document.getElementById("packet-detail");
  if (!detail) return;
  detail.replaceChildren();
  if (!packet) {
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = "Packet";
    dd.textContent = "No APRS activity matches the current filters.";
    detail.appendChild(dt);
    detail.appendChild(dd);
    return;
  }
  const rows = [
    ["Received", formatTime(packet.received_at)],
    ["Source", packet.source],
    ["Destination", packet.destination],
    ["Path", packetPath(packet)],
    ["Channel", packet.channel],
    ["Data Type", `${packet.category || "other"} (${packet.type_code || "-"})`],
    ["Symbol", packetSymbol(packet)],
    ["Position", packetPosition(packet)],
    ["Course/Speed", packet.course == null ? "" : `${packet.course} / ${packet.speed || 0} kt`],
    ["Altitude", packet.altitude_ft == null ? "" : `${packet.altitude_ft} ft`],
    ["Range", packet.range_miles == null ? "" : `${packet.range_miles} mi`],
    ["PHG", packet.phg],
    ["Extensions", packetExtensions(packet)],
    ["Addressee", packet.addressee],
    ["Message Kind", packet.message_kind],
    ["Message ID", packet.message_id],
    ["Object", packet.object_name],
    ["Item", packet.item_name],
    ["Weather", renderWeather(packet.weather)],
    ["Payload", packetPayload(packet)],
    ["Raw Comment", packet.comment],
  ];
  for (const [label, value] of rows) {
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = label;
    dd.textContent = formatDetailValue(value);
    dd.title = aprsSentence(packet);
    detail.appendChild(dt);
    detail.appendChild(dd);
  }
}

let latestActivity = null;
let selectedPacketKey = "";
const pagination = {
  activity: {page: 0, size: 25},
  station: {page: 0, size: 25},
  message: {page: 0, size: 10},
};

function filterValue(id) {
  const element = document.getElementById(id);
  return element ? element.value.trim() : "";
}

function distanceKm(aLat, aLon, bLat, bLon) {
  const toRad = (value) => value * Math.PI / 180;
  const earthKm = 6371;
  const dLat = toRad(bLat - aLat);
  const dLon = toRad(bLon - aLon);
  const lat1 = toRad(aLat);
  const lat2 = toRad(bLat);
  const h = Math.sin(dLat / 2) ** 2
    + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) ** 2;
  return 2 * earthKm * Math.asin(Math.sqrt(h));
}

function packetMatchesFilters(packet, node) {
  const source = filterValue("activity-filter-source").toUpperCase();
  const type = filterValue("activity-filter-type");
  const path = filterValue("activity-filter-path").toUpperCase();
  const symbol = filterValue("activity-filter-symbol");
  const channel = filterValue("activity-filter-channel");
  const packetClass = filterValue("activity-filter-class");
  const range = Number.parseFloat(filterValue("activity-filter-range"));

  if (source && !packet.source.toUpperCase().includes(source)) return false;
  if (type && packet.category !== type) return false;
  if (path && !packetPath(packet).toUpperCase().includes(path)) return false;
  if (symbol && packetSymbol(packet) !== symbol) return false;
  if (channel && packet.channel !== channel) return false;
  if (packetClass === "positioned" && (packet.latitude == null || packet.longitude == null)) return false;
  if (packetClass === "weather" && !packet.weather) return false;
  if (packetClass === "object-item" && !["object", "item"].includes(packet.category)) return false;
  if (packetClass === "message" && packet.category !== "message") return false;
  if (!Number.isNaN(range) && range > 0) {
    if (packet.latitude == null || packet.longitude == null || node.latitude == null || node.longitude == null) {
      return false;
    }
    if (distanceKm(node.latitude, node.longitude, packet.latitude, packet.longitude) > range) {
      return false;
    }
  }
  return true;
}

function updateTypeFilterOptions(packets) {
  const select = document.getElementById("activity-filter-type");
  if (!select) return;
  const current = select.value;
  const types = [...new Set(packets.map((packet) => packet.category).filter(Boolean))].sort();
  select.replaceChildren();
  const all = document.createElement("option");
  all.value = "";
  all.textContent = "All types";
  select.appendChild(all);
  for (const type of types) {
    const option = document.createElement("option");
    option.value = type;
    option.textContent = type;
    select.appendChild(option);
  }
  select.value = types.includes(current) ? current : "";
}

function filteredActivityPackets() {
  if (!latestActivity) return [];
  return (latestActivity.packets || []).filter((packet) => packetMatchesFilters(packet, latestActivity.node || {}));
}

function pageRows(kind, rows) {
  const state = pagination[kind];
  if (!state) return rows;
  const totalPages = Math.max(1, Math.ceil(rows.length / state.size));
  state.page = Math.min(Math.max(0, state.page), totalPages - 1);
  return rows.slice(state.page * state.size, state.page * state.size + state.size);
}

function updatePagination(kind, total) {
  const state = pagination[kind];
  if (!state) return;
  const totalPages = Math.max(1, Math.ceil(total / state.size));
  state.page = Math.min(Math.max(0, state.page), totalPages - 1);
  const start = total === 0 ? 0 : state.page * state.size + 1;
  const end = Math.min(total, (state.page + 1) * state.size);
  const info = document.getElementById(`${kind}-page-info`);
  const prev = document.getElementById(`${kind}-page-prev`);
  const next = document.getElementById(`${kind}-page-next`);
  const size = document.getElementById(`${kind}-page-size`);
  if (info) info.textContent = `${start}-${end} of ${total}`;
  if (prev) prev.disabled = state.page <= 0;
  if (next) next.disabled = state.page >= totalPages - 1;
  if (size && String(state.size) !== size.value) size.value = String(state.size);
}

function renderFilteredActivity() {
  const packets = filteredActivityPackets();
  renderActivity(packets);
}

function renderStationHistory(packets) {
  const body = document.getElementById("station-history");
  body.replaceChildren();
  if (!packets.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 5;
    cell.textContent = "No packet history for this station.";
    row.appendChild(cell);
    body.appendChild(row);
    return;
  }
  for (const packet of packets) {
    const row = document.createElement("tr");
    const values = [
      formatTime(packet.received_at),
      packet.category,
      packetPayload(packet),
      packetPath(packet),
      packet.channel,
    ];
    for (const value of values) {
      const cell = document.createElement("td");
      cell.textContent = value || "-";
      row.appendChild(cell);
    }
    body.appendChild(row);
  }
}

async function showStationDetail(station) {
  const detail = document.getElementById("station-detail");
  detail.replaceChildren();
  let packets = [];
  try {
    const data = await api(`/api/stations/${encodeURIComponent(station.call)}`);
    station = data.station || station;
    packets = data.packets || [];
  } catch (error) {
    packets = [];
  }
  const rows = [
    ["Station", station.call],
    ["Last Heard", formatTime(station.last_heard)],
    ["Channel", station.channel],
    ["Position", station.latitude == null ? "-" : `${station.latitude.toFixed(5)}, ${station.longitude.toFixed(5)}`],
    ["Symbol", `${station.symbol_table || ""}${station.symbol_code || ""}`],
    ["Course/Speed", station.course == null ? "-" : `${station.course} / ${station.speed || 0} kt`],
    ["Altitude", station.altitude_ft == null ? "-" : `${station.altitude_ft} ft`],
    ["Range", station.range_miles == null ? "-" : `${station.range_miles} mi`],
    ["PHG", station.phg],
    ["Extensions", packetExtensions(station)],
    ["Weather", renderWeather(station.weather)],
    ["Packets", String(station.packets)],
    ["Path", packetPath(station)],
    ["Payload", packetPayload(station)],
    ["Raw Comment", station.comment],
  ];
  for (const [label, value] of rows) {
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = label;
    dd.textContent = value || "-";
    detail.appendChild(dt);
    detail.appendChild(dd);
  }
  renderStationHistory(packets);
}

function renderActivity(packets) {
  const body = document.getElementById("activity-body");
  body.replaceChildren();
  updatePagination("activity", packets.length);
  const visiblePackets = pageRows("activity", packets);
  if (!packets.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 10;
    cell.textContent = "No local APRS activity heard yet.";
    row.appendChild(cell);
    body.appendChild(row);
    showPacketDetail(null);
    return;
  }
  const selected = packets.find((packet) => packetKey(packet) === selectedPacketKey) || visiblePackets[0] || packets[0];
  selectedPacketKey = packetKey(selected);
  for (const packet of visiblePackets) {
    const row = document.createElement("tr");
    row.className = "clickable-row";
    if (packetKey(packet) === selectedPacketKey) row.classList.add("selected-row");
    row.title = aprsSentence(packet);
    row.addEventListener("click", () => {
      selectedPacketKey = packetKey(packet);
      renderActivity(packets);
    });
    const values = [
      formatTime(packet.received_at),
      packet.source,
      packetEntity(packet),
      packet.destination,
      packetPath(packet),
      packet.category,
      packetSymbol(packet),
      packetPosition(packet),
      packetPayload(packet),
      packet.channel || (packet.port == null ? "-" : `port ${packet.port}`),
    ];
    for (const [index, value] of values.entries()) {
      const cell = document.createElement("td");
      cell.textContent = value || "-";
      cell.title = aprsSentence(packet);
      if (index === 8) cell.className = "payload-cell";
      row.appendChild(cell);
    }
    body.appendChild(row);
  }
  showPacketDetail(selected);
}

function renderMessages(messages) {
  const body = document.getElementById("message-body");
  body.replaceChildren();
  updatePagination("message", messages.length);
  const visibleMessages = pageRows("message", messages);
  if (!messages.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 7;
    cell.textContent = "No APRS-IS messages heard yet.";
    row.appendChild(cell);
    body.appendChild(row);
    return;
  }
  for (const packet of visibleMessages) {
    const row = document.createElement("tr");
    const values = [
      formatTime(packet.received_at),
      packet.source,
      packet.addressee,
      packet.message_kind || "message",
      packetPayload(packet),
      packet.message_id,
      packetPath(packet),
    ];
    for (const value of values) {
      const cell = document.createElement("td");
      cell.textContent = value || "-";
      cell.title = aprsSentence(packet);
      row.appendChild(cell);
    }
    body.appendChild(row);
  }
}

function renderStations(stations) {
  const body = document.getElementById("station-body");
  body.replaceChildren();
  updatePagination("station", stations.length);
  const visibleStations = pageRows("station", stations);
  if (!stations.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 7;
    cell.textContent = "No positioned stations yet.";
    row.appendChild(cell);
    body.appendChild(row);
    return;
  }
  for (const station of visibleStations) {
    const row = document.createElement("tr");
    row.className = "clickable-row";
    row.addEventListener("click", () => showStationDetail(station));
    const values = [
      station.call,
      packetEntity(station),
      formatTime(station.last_heard),
      station.latitude == null ? "-" : station.latitude.toFixed(5),
      station.longitude == null ? "-" : station.longitude.toFixed(5),
      packetPayload(station),
      station.channel,
    ];
    for (const [index, value] of values.entries()) {
      const cell = document.createElement("td");
      cell.textContent = value || "-";
      if (index === 5) cell.className = "payload-cell";
      row.appendChild(cell);
    }
    body.appendChild(row);
  }
}

let leafletMap = null;
let leafletMarkers = [];

function renderGridMap(map, stations) {
  map.replaceChildren();
  if (!stations.length) {
    const empty = document.createElement("div");
    empty.className = "map-empty";
    empty.textContent = "No positioned stations yet.";
    map.appendChild(empty);
    return;
  }
  const lats = stations.map((station) => station.latitude);
  const lons = stations.map((station) => station.longitude);
  const minLat = Math.min(...lats);
  const maxLat = Math.max(...lats);
  const minLon = Math.min(...lons);
  const maxLon = Math.max(...lons);
  const latSpan = Math.max(maxLat - minLat, 0.01);
  const lonSpan = Math.max(maxLon - minLon, 0.01);
  for (const station of stations) {
    const marker = document.createElement("div");
    marker.className = "map-marker";
    marker.title = `${station.call} ${station.latitude}, ${station.longitude}`;
    marker.style.left = `${((station.longitude - minLon) / lonSpan) * 90 + 5}%`;
    marker.style.top = `${95 - (((station.latitude - minLat) / latSpan) * 90 + 5)}%`;
    marker.textContent = station.call;
    marker.addEventListener("click", () => showStationDetail(station));
    map.appendChild(marker);
  }
}

function renderMap(stations) {
  const map = document.getElementById("station-map");
  if (!window.L) {
    renderGridMap(map, stations);
    return;
  }
  if (!stations.length) {
    if (leafletMap) {
      leafletMarkers.forEach((marker) => marker.remove());
      leafletMarkers = [];
    } else {
      renderGridMap(map, stations);
    }
    return;
  }
  if (!leafletMap) {
    map.replaceChildren();
    leafletMap = L.map("station-map");
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(leafletMap);
  }
  leafletMarkers.forEach((marker) => marker.remove());
  leafletMarkers = [];
  const bounds = [];
  for (const station of stations) {
    const latlng = [station.latitude, station.longitude];
    bounds.push(latlng);
    const marker = L.marker(latlng)
      .addTo(leafletMap)
      .bindPopup(`<strong>${station.call}</strong><br>${station.comment || station.info || ""}`);
    marker.on("click", () => showStationDetail(station));
    leafletMarkers.push(marker);
  }
  if (bounds.length === 1) {
    leafletMap.setView(bounds[0], 11);
  } else {
    leafletMap.fitBounds(bounds, {padding: [30, 30], maxZoom: 12});
  }
}

async function loadActivity() {
  const activity = await api("/api/activity");
  latestActivity = activity;
  setText("health", `Service online, version ${activity.version}`);
  setText("public-node-call", activity.node.call);
  setText("public-node-name", activity.node.name);
  setText("public-node-locator", activity.node.locator);
  setText("public-rf-state", activity.aprs.receive);
  setText("public-frames", String(activity.aprs.receiver.frames_received));
  setText("public-packets", String(activity.aprs.receiver.packets_received));
  setText("public-stations", String(activity.aprs.heard.stations));
  setText("public-aprs-is", activity.aprs.aprs_is);
  updateTypeFilterOptions(activity.packets || []);
  renderStations(activity.map_stations || []);
  renderMap(activity.map_stations || []);
  renderMessages(activity.aprs_is_messages || []);
  renderFilteredActivity();
}

function setupActivityFilters() {
  const ids = [
    "activity-filter-source",
    "activity-filter-type",
    "activity-filter-path",
    "activity-filter-symbol",
    "activity-filter-channel",
    "activity-filter-range",
    "activity-filter-class",
  ];
  for (const id of ids) {
    const element = document.getElementById(id);
    if (!element) continue;
    element.addEventListener("input", () => {
      selectedPacketKey = "";
      pagination.activity.page = 0;
      renderFilteredActivity();
    });
    element.addEventListener("change", () => {
      selectedPacketKey = "";
      pagination.activity.page = 0;
      renderFilteredActivity();
    });
  }
  const reset = document.getElementById("activity-filter-reset");
  if (reset) {
    reset.addEventListener("click", () => {
      for (const id of ids) {
        const element = document.getElementById(id);
        if (element) element.value = "";
      }
      selectedPacketKey = "";
      pagination.activity.page = 0;
      renderFilteredActivity();
    });
  }
}

function setupPagination() {
  for (const kind of Object.keys(pagination)) {
    const prev = document.getElementById(`${kind}-page-prev`);
    const next = document.getElementById(`${kind}-page-next`);
    const size = document.getElementById(`${kind}-page-size`);
    const render = () => {
      if (kind === "activity") renderFilteredActivity();
      if (kind === "station") renderStations(latestActivity?.map_stations || []);
      if (kind === "message") renderMessages(latestActivity?.aprs_is_messages || []);
    };
    if (prev) {
      prev.addEventListener("click", () => {
        pagination[kind].page = Math.max(0, pagination[kind].page - 1);
        render();
      });
    }
    if (next) {
      next.addEventListener("click", () => {
        pagination[kind].page += 1;
        render();
      });
    }
    if (size) {
      size.addEventListener("change", () => {
        pagination[kind].size = Number.parseInt(size.value, 10) || pagination[kind].size;
        pagination[kind].page = 0;
        render();
      });
    }
  }
}

setupActivityFilters();
setupPagination();
loadActivity().catch((error) => setText("health", error.message));
window.setInterval(() => {
  loadActivity().catch((error) => setText("health", error.message));
}, 5000);
