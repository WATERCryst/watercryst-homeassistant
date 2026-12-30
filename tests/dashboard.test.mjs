import test from 'node:test';
import assert from 'node:assert/strict';
import { groups, deviceViews, deviceCards } from '../custom_components/watercryst/strategy.js';

const keys = "online problem microleakage_detected leakage_protection_paused mode_id event_id event_category device_event ml_state pause_leakage_protection_until water_temp pressure flow_rate last_water_tap_volume last_water_tap_duration todays_consumption total_consumption absence_mode leakage_pause_duration water_supply pause_leakage_protection resume_leakage_protection acknowledge_event self_test start_microleakage_measurement".split(" ");
const controlKeys = "water_supply pause_leakage_protection resume_leakage_protection acknowledge_event self_test start_microleakage_measurement".split(" ");
const ids = Object.fromEntries(keys.map((key, i) => [key, `sensor.read_${i}`]));
const rows = keys.map((key, i) => ({ entity_id: `sensor.read_${i}`, platform: "watercryst", config_entry_id: "a", device_id: "dev", unique_id: `123_${key}` }));
const states = Object.fromEntries(rows.map((r) => [r.entity_id, {}]));
const buttonEntities = controlKeys.map((k) => ids[k]);

test("groups: one ids map per config entry", () => {
  const found = groups(rows, states);
  assert.equal(found.length, 1);
  assert.equal(found[0].device_id, "dev");
  assert.deepEqual(found[0].ids, ids);
});

test("groups: ignores disabled, foreign platform and missing states", () => {
  const noisy = [
    { ...rows[0], entity_id: "sensor.disabled", disabled_by: "user" },
    { ...rows[0], entity_id: "sensor.foreign", platform: "other" },
    { ...rows[0], entity_id: "sensor.nostate", config_entry_id: "b" },
    { ...rows[0], entity_id: "sensor.nosuffix" },
  ];
  const found = groups([...rows, ...noisy], states);
  assert.equal(found.length, 1);
  assert.deepEqual(found[0].ids, ids);
});

test("deviceViews: tab titles are device names, no icon, embedded view strategy", () => {
  const devices = new Map([["dev", { name_by_user: "", name: "Keller" }], ["dev2", { name: "Waschküche" }]]);
  const views = deviceViews([{ device_id: "dev", ids: {} }, { device_id: "dev2", ids: {} }, { device_id: "unknown", ids: {} }], devices, true);
  assert.deepEqual(views.map((v) => v.title), ["Keller", "Waschküche", "BIOCAT 3"]);
  assert.deepEqual(views.map((v) => v.path), ["keller", "waschkueche", "biocat-3"]);
  for (const view of views) {
    assert.ok(!("icon" in view), "tabs show names, no water drop");
    assert.equal(view.strategy.type, "custom:watercryst-device");
  }
});

test("deviceViews: duplicate names still get unique paths", () => {
  const devices = new Map([["a", { name: "Bad" }], ["b", { name: "Bad" }], ["c", { name: "Bad" }]]);
  const views = deviceViews([{ device_id: "a", ids: {} }, { device_id: "b", ids: {} }, { device_id: "c", ids: {} }], devices, false);
  assert.deepEqual(views.map((v) => v.path), ["bad", "bad-2", "bad-3"]);
});

test("deviceCards: green connection tile, status glance, 25 keys elsewhere, confirmed buttons", () => {
  const cards = deviceCards(ids, true);
  const tile = cards[0];
  assert.equal(tile.type, "tile");
  assert.equal(tile.entity, ids.online);
  assert.equal(tile.color, "green");

  const glance = cards.find((c) => c.type === "glance");
  assert.equal(glance.title, "Gerätestatus");
  const keyByEntity = Object.fromEntries(Object.entries(ids).map(([k, v]) => [v, k]));
  assert.deepEqual(glance.entities.map((e) => keyByEntity[e.entity]),
    ["problem", "microleakage_detected", "leakage_protection_paused", "water_supply"]);

  const buttonOnly = "pause_leakage_protection resume_leakage_protection acknowledge_event self_test start_microleakage_measurement".split(" ");
  const shown = [tile.entity, ...cards.flatMap((c) => c.entities?.map((e) => e.entity || e) ?? [])];
  const expected = keys.filter((k) => !buttonOnly.includes(k)).map((k) => ids[k]);
  assert.deepEqual([...new Set(shown)].sort(), [...new Set(expected)].sort());
  assert.equal(shown.length - new Set(shown).size, 2, "only the charts repeat flow and total");

  const graphs = cards.filter((c) => c.type === "history-graph" || c.type === "statistics-graph");
  assert.equal(graphs.length, 2);

  const buttons = cards.flatMap((c) => c.cards ?? []);
  assert.equal(buttons.length, 7);
  for (const button of buttons) {
    assert.ok(button.tap_action.confirmation.text);
    assert.equal(button.entity, button.tap_action.target.entity_id);
    assert.equal(button.tap_action.action, "perform-action");
  }
  assert.deepEqual([...new Set(buttons.map((b) => b.entity))].sort(), [...buttonEntities].sort());
  assert.deepEqual(cards.filter((c) => c.type === "grid").map((c) => c.title), ["Wasserzufuhr", "Leckageschutz", "Wartung und Tests"]);
});

test("deviceCards: English titles and missing keys tolerated", () => {
  const cards = deviceCards({ online: ids.online, problem: ids.problem }, false);
  assert.equal(cards.length, 2);
  assert.equal(cards[0].type, "tile");
  assert.equal(cards[1].title, "Device status");
});
