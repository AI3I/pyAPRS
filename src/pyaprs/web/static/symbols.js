// APRS symbol -> [emoji, name]. Primary table "/", alternate table "\" (also used with overlay characters).
const APRS_PRIMARY = {
  "!": ["🚓", "Police"], "#": ["🔁", "Digipeater"], "$": ["☎️", "Phone"], "%": ["🌐", "DX cluster"],
  "&": ["🌉", "HF gateway"], "'": ["🛩️", "Small aircraft"], "(": ["🛰️", "Mobile satellite station"],
  ")": ["♿", "Wheelchair"], "*": ["🛷", "Snowmobile"], "+": ["⛑️", "Red Cross"], ",": ["⚜️", "Scouts"],
  "-": ["🏠", "House"], ".": ["❌", "X"], "/": ["🔴", "Dot"], ":": ["🔥", "Fire"], ";": ["⛺", "Campground"],
  "<": ["🏍️", "Motorcycle"], "=": ["🚂", "Railroad engine"], ">": ["🚗", "Car"], "?": ["🖥️", "Server"],
  "@": ["🌀", "Hurricane (predicted)"], "A": ["⛑️", "Aid station"], "B": ["📋", "BBS"], "C": ["🛶", "Canoe"],
  "E": ["👁️", "Eyeball event"], "F": ["🚜", "Tractor"], "G": ["🔲", "Grid square"], "H": ["🏨", "Hotel"],
  "I": ["💻", "TCP/IP"], "K": ["🏫", "School"], "L": ["💻", "PC user"], "M": ["🍎", "MacAPRS"],
  "N": ["📨", "NTS station"], "O": ["🎈", "Balloon"], "P": ["🚓", "Police"], "R": ["🚐", "RV"],
  "S": ["🚀", "Shuttle"], "T": ["📺", "SSTV"], "U": ["🚌", "Bus"], "V": ["📹", "ATV"],
  "W": ["🌦️", "NWS site"], "X": ["🚁", "Helicopter"], "Y": ["⛵", "Sailboat"], "Z": ["🪟", "WinAPRS"],
  "[": ["🏃", "Person"], "\\": ["🔺", "DF triangle"], "]": ["📬", "Mailbox / PBBS"], "^": ["✈️", "Large aircraft"],
  "_": ["🌡️", "Weather station"], "`": ["📡", "Dish antenna"], "a": ["🚑", "Ambulance"], "b": ["🚲", "Bicycle"],
  "c": ["🎯", "Incident command"], "d": ["🚒", "Fire department"], "e": ["🐎", "Horse"], "f": ["🚒", "Fire truck"],
  "g": ["🪂", "Glider"], "h": ["🏥", "Hospital"], "i": ["🏝️", "IOTA"], "j": ["🚙", "Jeep"], "k": ["🛻", "Truck"],
  "l": ["💻", "Laptop"], "m": ["📶", "Mic-E repeater"], "n": ["🔵", "Node"], "o": ["🏛️", "EOC"],
  "p": ["🐕", "Rover / dog"], "q": ["🔲", "Grid square"], "r": ["📶", "Repeater"], "s": ["⛴️", "Ship"],
  "t": ["⛽", "Truck stop"], "u": ["🚛", "Semi truck"], "v": ["🚐", "Van"], "w": ["💧", "Water station"],
  "x": ["🐧", "Xastir"], "y": ["📡", "Yagi at QTH"], "z": ["🏚️", "Shelter"],
};
const APRS_ALTERNATE = {
  "!": ["⚠️", "Emergency"], "#": ["🔁", "Digipeater (overlay)"], "$": ["🏧", "Bank / ATM"], "%": ["🏭", "Power plant"],
  "&": ["🌉", "Gateway"], "'": ["💥", "Crash site"], "(": ["☁️", "Cloudy"], ")": ["🛡️", "Firenet MEO"],
  "*": ["❄️", "Snow"], "+": ["⛪", "Church"], ",": ["⚜️", "Girl Scouts"], "-": ["🏠", "House (HF)"],
  ".": ["❓", "Unknown position"], "/": ["🧭", "Waypoint"], "0": ["⭕", "Circle"], "8": ["📶", "802.11 network"],
  "9": ["⛽", "Gas station"], ":": ["🌨️", "Hail"], ";": ["🏞️", "Park"], "<": ["🚩", "Advisory"],
  "=": ["📞", "APRStt"], ">": ["🚗", "Car"], "?": ["ℹ️", "Info kiosk"], "@": ["🌀", "Hurricane"],
  "A": ["📦", "Box"], "B": ["🌬️", "Blowing snow"], "C": ["⚓", "Coast Guard"], "D": ["🌦️", "Drizzle"],
  "E": ["💨", "Smoke"], "F": ["🧊", "Freezing rain"], "G": ["🌨️", "Snow shower"], "H": ["🌫️", "Haze"],
  "I": ["🌧️", "Rain shower"], "J": ["🌩️", "Lightning"], "K": ["📻", "Kenwood radio"], "L": ["🗼", "Lighthouse"],
  "N": ["🛟", "Navigation buoy"], "O": ["🚀", "Rocket"], "P": ["🅿️", "Parking"], "Q": ["🌋", "Earthquake"],
  "R": ["🍴", "Restaurant"], "S": ["🛰️", "Satellite"], "T": ["⛈️", "Thunderstorm"], "U": ["☀️", "Sunny"],
  "V": ["🧭", "VORTAC"], "W": ["🌦️", "NWS site"], "X": ["💊", "Pharmacy"], "[": ["🌪️", "Wall cloud"],
  "^": ["✈️", "Aircraft"], "_": ["🌡️", "Weather station"], "`": ["🌧️", "Rain"], "a": ["♦️", "ARES / RACES"],
  "b": ["🌪️", "Blowing dust"], "c": ["🛡️", "Civil defense"], "d": ["📡", "DX spot"], "e": ["🌨️", "Sleet"],
  "f": ["🌪️", "Funnel cloud"], "g": ["🚩", "Gale flags"], "h": ["🏪", "Store"], "i": ["📦", "Point of interest"],
  "j": ["🚧", "Work zone"], "k": ["🚙", "SUV"], "m": ["🪧", "Milepost"], "n": ["🔺", "Triangle"],
  "o": ["⚪", "Small circle"], "p": ["⛅", "Partly cloudy"], "r": ["🚻", "Restrooms"], "s": ["⛴️", "Ship"],
  "t": ["🌪️", "Tornado"], "u": ["🚚", "Truck"], "v": ["🚐", "Van"], "w": ["🌊", "Flooding"],
  "y": ["⚡", "Skywarn"], "z": ["🏚️", "Shelter"],
};

function aprsSymbolInfo(table, code) {
  if (!code) return null;
  const map = table === "/" ? APRS_PRIMARY : APRS_ALTERNATE;
  return map[code] || null;
}
