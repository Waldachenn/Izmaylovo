const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../src/izmaylovo/player/web_scene.js"), "utf8");
const frames = [];
let load, properties, fps, paused;
const window = {
    requestAnimationFrame: callback => frames.push(callback),
    addEventListener(event, callback) {
        assert.equal(event, "load");
        load = callback;
    },
};
const animation = {
    playState: "running",
    pause() { this.playState = "paused"; },
    play() { this.playState = "running"; },
};
const document = {getAnimations: () => [animation]};
vm.runInNewContext(`(${script})({wind: {value: 20}}, 30)`, {window, document});
window.wallpaperPropertyListener = {
    applyGeneralProperties(p) { fps = p.fps; },
    applyUserProperties(p) { properties = p; },
    setPaused(p) { paused = p; },
};
load();
assert.equal(fps, 30);
assert.equal(properties.wind.value, 20);

let count = 0;
function draw() {
    count++;
    window.requestAnimationFrame(draw);
}
window.requestAnimationFrame(draw);
window.cancelAnimationFrame(window.requestAnimationFrame(() => { throw Error("cancelled"); }));
for (let i = 0; i < 60; i++) frames.shift()(i * 1000 / 60);
assert.equal(count, 30);
window.izmaylovoPause(true);
assert.equal(paused, true);
frames.shift()(1000);
assert.equal(count, 30);
assert.equal(frames.length, 0);
assert.equal(animation.playState, "paused");
window.izmaylovoPause(false);
assert.equal(paused, false);
assert.equal(animation.playState, "running");
frames.shift()(2000);
assert.equal(count, 31);

// Projects can restore a subset of properties during their own startup.
// Never overwrite them when the project.json defaults are delivered.
function scene() {
    const target = {...window, addEventListener(event, callback) { this.loaded = callback; }};
    delete target.wallpaperPropertyListener;
    vm.runInNewContext(`(${script})({wind: {value: 20}, sun: {value: true}}, 24)`,
        {window: target, document});
    return target;
}
for (const complete of [false, true]) {
    const web = scene(), received = [];
    function apply(values) { received.push(Object.keys(values)); }
    web.wallpaperPropertyListener = {applyUserProperties: apply};
    const values = {wind: {value: 75}};
    if (complete) values.sun = {value: false};
    web.wallpaperPropertyListener.applyUserProperties(values);
    web.loaded();
    assert.equal(web.wallpaperPropertyListener.applyUserProperties, apply);
    assert.deepEqual(received, complete ? [["wind", "sun"]] : [["wind"], ["sun"]]);
}
const late = scene();
late.loaded();
assert.equal("wallpaperPropertyListener" in late, false);
