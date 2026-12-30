import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";

const { window } = new JSDOM("<p>fixtures</p>", { url: "https://ha.example/" });
for (const name of ["customElements", "HTMLElement", "document", "window"]) globalThis[name] = window[name];

await import("../custom_components/watercryst/strategy.js");

const entries = [
  { platform: "watercryst", disabled_by: null, config_entry_id: "a", device_id: "d1", unique_id: "1_online", entity_id: "binary_sensor.leitung" },
  { platform: "watercryst", disabled_by: null, config_entry_id: "a", device_id: "d1", unique_id: "1_problem", entity_id: "binary_sensor.problem" },
  { platform: "watercryst", disabled_by: null, config_entry_id: "b", device_id: "d2", unique_id: "2_online", entity_id: "binary_sensor.keller" },
];
const states = Object.fromEntries(entries.map((e) => [e.entity_id, {}]));
const devices = [
  { id: "d1", name: "Waschraum", name_by_user: "" },
  { id: "d2", name: "Keller", name_by_user: "Kellerzentrale" },
];
const hass = {
  language: "de",
  states,
  callWS: async (msg) => (msg.type === "config/entity_registry/list" ? entries : devices),
};

test("strategy types are offered in the native dialogs", () => {
  const entry = globalThis.customStrategies.find((s) => s.type === "watercryst");
  assert.equal(entry.strategyType, "dashboard");
  assert.equal(entry.name, "BIOCAT");
  assert.ok(entry.description);
  assert.ok(entry.documentationURL.includes("watercryst-homeassistant/blob/main/docs/DASHBOARD.md"));
  assert.deepEqual(customElements.get("ll-strategy-dashboard-watercryst").getCreateSuggestions(), { title: "BIOCAT", icon: "mdi:water" });
});

test("dashboard strategy generate: one name tab per device", async () => {
  const result = await customElements.get("ll-strategy-dashboard-watercryst").generate({}, hass);
  assert.deepEqual(result.views.map((v) => v.title), ["Waschraum", "Kellerzentrale"]);
  assert.ok(!("icon" in result.views[0]));
  assert.ok(!("title" in result), "dashboard title stays with the user");
  assert.equal(result.views[0].strategy.type, "custom:watercryst-device");
  assert.equal(result.views[0].strategy.ids.online, "binary_sensor.leitung");
});

test("dashboard strategy generate: no devices and foreign entities rejected", async () => {
  const DashboardStrategy = customElements.get("ll-strategy-dashboard-watercryst");
  await assert.rejects(DashboardStrategy.generate({}, { ...hass, states: {} }), /keine geladenen/i);
  const onlyForeign = await DashboardStrategy.generate({}, { ...hass, callWS: async () => [] }).then(
    () => "unexpected",
    () => "rejected",
  );
  assert.equal(onlyForeign, "rejected");
});

test("view strategy generate: cards from the passed ids", async () => {
  const result = await customElements.get("ll-strategy-view-watercryst-device").generate(
    { ids: { online: "binary_sensor.leitung" } },
    hass,
  );
  assert.equal(result.cards[0].type, "tile");
  assert.equal(result.cards[0].color, "green");
});

test("the module registers no sidebar panel or installer", async () => {
  const module = await import("../custom_components/watercryst/strategy.js");
  assert.equal(customElements.get("watercryst-setup-panel"), undefined);
  assert.equal(module.install, undefined);
});

test("reloading the strategy preserves a single native dashboard choice", async () => {
  const original = customElements.get("ll-strategy-dashboard-watercryst");
  await import("../custom_components/watercryst/strategy.js?reload");
  assert.equal(customElements.get("ll-strategy-dashboard-watercryst"), original);
  assert.equal(globalThis.customStrategies.filter((item) => item.type === "watercryst").length, 1);
});

test("generating a dashboard only reads registries and follows renames", async () => {
  const calls = [];
  const dashboard = customElements.get("ll-strategy-dashboard-watercryst");
  const result = await dashboard.generate({}, {
    ...hass,
    callWS: async ({ type }) => {
      calls.push(type);
      if (type === "config/entity_registry/list") return entries;
      if (type === "config/device_registry/list") return [{ ...devices[0], name_by_user: "Technik" }];
      throw Error(type);
    },
  });
  assert.equal(result.views[0].title, "Technik");
  assert.deepEqual(calls.sort(), ["config/device_registry/list", "config/entity_registry/list"]);
});

test.after(() => window.close());
