const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const script = fs.readFileSync(path.join(__dirname, "../src/izmaylovo/player/web_preferences.js"), "utf8");

function open(fields, storage) {
    const handlers = {};
    const window = {addEventListener(key, handler) { handlers[key] = handler; }};
    const document = {querySelectorAll: () => fields};
    const localStorage = {
        getItem: key => storage.get(key),
        setItem: (key, value) => storage.set(key, value),
        removeItem: key => storage.delete(key),
    };
    class Event { constructor(type) { this.type = type; } }
    vm.runInNewContext(script, {window, localStorage, document, Event, setTimeout: fn => fn()});
    handlers.load();
    return (event, target) => handlers[event]({target});
}
function control(id, type, value) {
    return {
        id, type, value, checked: false, name: "", events: [], isConnected: true,
        matches: selector => selector.includes("type=" + type + "]"),
        getAttribute: () => null,
        dispatchEvent(event) { this.events.push(event.type); },
    };
}

const storage = new Map();
const zoom = control("zoom", "range", "180");
const check = control("auto", "checkbox");
check.checked = true;
const send = open([zoom, check], storage);
send("input", zoom);
send("change", check);
const before = [...storage.values()];
for (const type of ["file", "password", "text"]) send("input", control(type, type, "private"));
assert.deepEqual([...storage.values()], before);
const slider = control("zoom", "range", "100");
const auto = control("auto", "checkbox");
const restored = open([auto, slider], storage);
assert.equal(slider.value, "180");
assert.equal(auto.checked, true);
assert.deepEqual(auto.events, ["input", "change"]);
assert.deepEqual(slider.events, ["input", "change"]);
const same = control("zoom", "range", "180");
open([same], storage);
assert.deepEqual(same.events, []);
restored("reset", {querySelectorAll: () => [slider]});
const reset = control("zoom", "range", "100");
const kept = control("auto", "checkbox");
open([reset, kept], storage);
assert.equal(reset.value, "100");
assert.equal(kept.checked, true);
restored("click", {closest: () => ({textContent: "RESET ALL TO DEFAULTS"})});
assert.equal(storage.size, 0);
storage.set("izmaylovo.controls.v1", "invalid");
assert.doesNotThrow(() => open([reset], storage));
