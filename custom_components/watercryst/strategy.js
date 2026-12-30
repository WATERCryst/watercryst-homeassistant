/*
 * Custom dashboard strategies for WATERCryst / BIOCAT, following the official
 * mechanism documented by Home Assistant:
 * https://developers.home-assistant.io/docs/frontend/custom-ui/custom-strategy/
 *
 * Contents:
 *  - Dashboard strategy `custom:watercryst`
 *      One tab per device, created live from the entity/device registries.
 *      Tab titles are the device names, Lovelace regenerates automatically
 *      when devices are added, removed or renamed.
 *  - View strategy `custom:watercryst-device`
 *      Delayed ("lazy") card generation for a single device.
 *  - Registration in `window.customStrategies` so the native
 *      "Add dashboard" dialog offers this strategy to administrators.
 */

const DASHBOARD_TYPE = "watercryst";
const VIEW_TYPE = "watercryst-device";
const DOCUMENTATION_URL = "https://github.com/WATERCryst/watercryst-homeassistant/blob/main/docs/DASHBOARD.md";

const KEYS = [
  "online", "problem", "microleakage_detected", "leakage_protection_paused",
  "mode_id", "event_id", "event_category", "device_event", "ml_state",
  "pause_leakage_protection_until",
  "water_temp", "pressure", "flow_rate", "last_water_tap_volume",
  "last_water_tap_duration", "todays_consumption", "total_consumption",
  "absence_mode", "leakage_pause_duration", "water_supply",
  "pause_leakage_protection", "resume_leakage_protection",
  "acknowledge_event", "self_test", "start_microleakage_measurement",
];

const T = (de) => (a, b) => (de ? a : b);

/** Map entity-registry entries (array) to one ids-keyed group per config entry. */
export function groups(entries, states) {
  const map = new Map();
  for (const e of entries ?? []) {
    if (e.platform !== "watercryst" || e.disabled_by || !e.config_entry_id) continue;
    if (!states || !states[e.entity_id]) continue;
    const uid = String(e.unique_id ?? "");
    const key = uid.includes("_") ? uid.slice(uid.indexOf("_") + 1) : uid;
    if (!KEYS.includes(key)) continue;
    if (!map.has(e.config_entry_id)) map.set(e.config_entry_id, { device_id: e.device_id, ids: {} });
    const group = map.get(e.config_entry_id);
    if (!(key in group.ids)) group.ids[key] = e.entity_id;
  }
  return [...map.values()];
}

const SLUG_MAP = { ä: "ae", ö: "oe", ü: "ue", ß: "ss" };

/** Build one view per device group. Tabs show the device name, no icon. */
export function deviceViews(groups, devices, de) {
  const used = new Set();
  return groups.map((group, i) => {
    const device = devices.get?.(group.device_id);
    const name = (device && (device.name_by_user || device.name)) || `BIOCAT ${i + 1}`;
    let path = String(name).toLowerCase().replace(/[äöüß]/g, (m) => SLUG_MAP[m] || m)
      .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
    if (!path) path = `device-${i + 1}`;
    const base = path;
    for (let n = 2; used.has(path); n += 1) path = `${base}-${n}`;
    used.add(path);
    return {
      title: name,
      path,
      type: "masonry",
      strategy: { type: `custom:${VIEW_TYPE}`, ids: group.ids },
    };
  });
}

/** Cards for one device; `ids` maps WATERCryst keys to entity ids. */
export function deviceCards(ids, de) {
  const t = T(de);
  const cards = [];
  const list = (title, keys, type = "entities") => {
    const entities = keys.filter((k) => ids[k]).map((k) => ({ entity: ids[k] }));
    if (entities.length) cards.push({ type, title, entities, ...(type === "entities" ? { show_header_toggle: false } : { show_state: true }) });
  };
  // Connection: green tile while connected (binary sensor "on" is active).
  if (ids.online) {
    cards.push({ type: "tile", entity: ids.online, color: "green", vertical: false });
  }
  list(t("Gerätestatus", "Device status"), ["problem", "microleakage_detected", "leakage_protection_paused", "water_supply"], "glance");
  list(t("Betriebszustand", "Operating state"), ["mode_id", "event_id", "event_category", "device_event", "ml_state", "pause_leakage_protection_until"]);
  list(t("Messwerte", "Measurements"), ["water_temp", "pressure", "flow_rate", "last_water_tap_volume", "last_water_tap_duration"]);
  list(t("Wasserverbrauch", "Consumption"), ["todays_consumption", "total_consumption"]);
  if (ids.flow_rate) cards.push({ type: "history-graph", title: t("Volumenstrom · 6 Stunden", "Flow · 6 hours"), hours_to_show: 6, entities: [ids.flow_rate] });
  if (ids.total_consumption) cards.push({ type: "statistics-graph", title: t("Tagesverbrauch · 14 Tage", "Daily consumption · 14 days"), chart_type: "bar", period: "day", days_to_show: 14, stat_types: ["change"], entities: [ids.total_consumption] });
  list(t("Schutzeinstellungen", "Protection settings"), ["absence_mode", "leakage_pause_duration"]);
  const controls = (title, specs) => {
    const buttons = specs.filter(([key]) => ids[key]).map(([key, name, text, action = "button.press", icon]) => ({
      type: "button",
      entity: ids[key],
      name,
      icon,
      show_state: key === "water_supply",
      tap_action: { action: "perform-action", perform_action: action, target: { entity_id: ids[key] }, confirmation: { text } },
      hold_action: { action: "none" },
      double_tap_action: { action: "none" },
    }));
    if (buttons.length) cards.push({ type: "grid", title, square: false, columns: Math.min(2, buttons.length), cards: buttons });
  };
  controls(t("Wasserzufuhr", "Water supply"), [
    ["water_supply", t("Schließen", "Close"), t("Wasserzufuhr schließen?", "Close the water supply?"), "valve.close_valve", "mdi:water-off"],
    ["water_supply", t("Öffnen", "Open"), t("Alarmursache geprüft? Öffnen quittiert auch Warnungen und Fehler.", "Checked the alarm cause? Opening also acknowledges warnings and errors."), "valve.open_valve", "mdi:water-check"],
  ]);
  controls(t("Leckageschutz", "Leakage protection"), [
    ["pause_leakage_protection", t("Pausieren", "Pause"), t("Schutz für die eingestellte Dauer pausieren?", "Pause protection for the selected duration?")],
    ["resume_leakage_protection", t("Fortsetzen", "Resume"), t("Schutz fortsetzen?", "Resume protection?")],
  ]);
  controls(t("Wartung und Tests", "Maintenance"), [
    ["acknowledge_event", t("Quittieren", "Acknowledge"), t("Warnung oder Fehler quittieren?", "Acknowledge warning or error?")],
    ["self_test", t("Selbsttest", "Self-test"), t("Selbsttest mit Spülung starten?", "Start self-test and flushing?")],
    ["start_microleakage_measurement", t("Mikroleckagetest", "Microleak test"), t("Test starten? Wasser wird kurz abgesperrt.", "Start test? Water will be briefly shut off.")],
  ]);
  return cards;
}

function registerStrategies() {
  class WatercrystDashboardStrategy extends globalThis.HTMLElement {
    /** Suggestions for the native "Add dashboard" dialog. */
    static getCreateSuggestions() {
      return { title: "BIOCAT", icon: "mdi:water" };
    }

    /** One view (tab) per WATERCryst device; empty keys are filtered by `groups`. */
    static async generate(config, hass) {
      const de = String(hass.language ?? "").startsWith("de");
      const [entries, deviceList] = await Promise.all([
        hass.callWS({ type: "config/entity_registry/list" }),
        hass.callWS({ type: "config/device_registry/list" }),
      ]);
      const devices = new Map(deviceList.map((d) => [d.id, d]));
      const found = groups(entries, hass.states);
      if (!found.length) {
        throw Error(de ? "Keine geladenen WATERCryst-Geräte gefunden." : "No loaded WATERCryst devices found.");
      }
      return { views: deviceViews(found, devices, de) };
    }
  }

  class WatercrystDeviceViewStrategy extends globalThis.HTMLElement {
    static async generate(config, hass) {
      const de = String(hass.language ?? "").startsWith("de");
      return { cards: deviceCards(config?.ids ?? {}, de) };
    }
  }

  if (!customElements.get(`ll-strategy-dashboard-${DASHBOARD_TYPE}`)) {
    customElements.define(`ll-strategy-dashboard-${DASHBOARD_TYPE}`, WatercrystDashboardStrategy);
  }
  if (!customElements.get(`ll-strategy-view-${VIEW_TYPE}`)) {
    customElements.define(`ll-strategy-view-${VIEW_TYPE}`, WatercrystDeviceViewStrategy);
  }

  globalThis.customStrategies ??= [];
  if (!globalThis.customStrategies.some((s) => s.type === DASHBOARD_TYPE && s.strategyType === "dashboard")) {
    globalThis.customStrategies.push({
      type: DASHBOARD_TYPE,
      strategyType: "dashboard",
      name: "BIOCAT",
      description: "A tab per WATERCryst/BIOCAT device with status, water values, consumption and controls.",
      documentationURL: DOCUMENTATION_URL,
    });
  }
}

if (typeof globalThis.HTMLElement === "function" && globalThis.customElements) {
  registerStrategies();
}
