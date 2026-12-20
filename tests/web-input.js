const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

class MouseEvent {
    constructor(type, data) {
        this.type = type;
        Object.assign(this, data);
    }
}
const script = fs.readFileSync(path.join(__dirname, "../src/izmaylovo/player/web_input.js"), "utf8");
const window = {};
let time = 0, hit;
const document = {elementFromPoint: () => hit};
vm.runInNewContext(script, {
    window, document, getComputedStyle: e => e.style, performance: {now: () => time},
    MouseEvent, PointerEvent: MouseEvent, WheelEvent: MouseEvent, Event: MouseEvent,
});
const send = window.izmaylovoInput;
const events = [];
const element = {
    isConnected: true, closest: () => false, matches: () => false, style: {},
    dispatchEvent(e) { events.push(e.type); return true; },
};
hit = element;
send("press", 30, 20);
send("move", 120, 45);
send("release", 120, 45);
hit = {...element, closest: () => true};
send("press", 30, 20);
send("click", 30, 20);
assert.deepEqual(events, []);
hit = element;
send("press", 30, 20);
send("click", 30, 20);
assert.deepEqual(events.splice(0), ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]);
const box = {
    scrollHeight: 1000, clientHeight: 300, scrollTop: 0,
    style: {overflowY: "auto"},
};
const range = {
    ...element, style: {writingMode: "horizontal-tb"}, getAttribute: () => null,
    parentElement: box, matches: s => s === "input[type=range]",
    getBoundingClientRect: () => ({left: 0, top: 0, width: 116, height: 16}),
    valueAsNumber: 1.5, min: "1", max: "2", step: "0.1",
    get value() { return String(this.valueAsNumber); },
    stepDown() { this.valueAsNumber = Math.max(1, this.valueAsNumber - 0.1); },
    stepUp() { this.valueAsNumber = Math.min(2, this.valueAsNumber + 0.1); },
};
hit = range;
send("press", 58, 8);
hit = element; // Crossing another element must not transfer the drag.
send("move", 78, 20);
assert.equal(range.value, "1.7");
send("release", 350, 50);
assert.equal(range.value, "2");
assert.deepEqual(events.splice(0), ["input", "input", "change"]);
hit = range;
send("press", 108, 8);
send("cancel", 0, 0);
send("move", 60, 8);
send("release", 60, 8);
send("up", 60, 8);
assert.equal(range.value, "2");
assert.deepEqual(events, []);
send("down", 60, 8);
assert.equal(range.value, "1.9");
assert.equal(box.scrollTop, 0);
assert.deepEqual(events.splice(0), ["input", "change"]);
hit = {...element, parentElement: box};
send("down", 65, 8);
assert.equal(box.scrollTop, 64);
hit = range;
time += 100;
send("down", 65, 8);
assert.equal(box.scrollTop, 128);
assert.equal(range.value, "1.9");
time += 500;
send("up", 65, 8);
assert.equal(range.value, "2");
assert.equal(box.scrollTop, 128);
range.style.direction = "rtl";
send("press", 110, 8);
send("click", 110, 8);
assert.equal(range.value, "1");

// A narrow overlay scrollbar can make WebKit report a scroll container
// instead of a checkbox at the right edge. Never expand its actual bounds.
const checkbox = {...element, getBoundingClientRect: () =>
    ({left: 315, right: 327, top: 120, bottom: 132})};
const panel = {...box, ...element, getBoundingClientRect: () => ({left: 0, right: 340}),
    querySelectorAll: () => [checkbox], dispatchEvent() { return true; }};
document.elementFromPoint = x => x === 316 ? checkbox : panel;
events.length = 0;
send("press", 321, 126);
send("click", 321, 126);
assert.equal(events.at(-1), "click");
events.length = 0;
send("press", 330, 126);
send("click", 330, 126);
assert.equal(events.length, 0);
