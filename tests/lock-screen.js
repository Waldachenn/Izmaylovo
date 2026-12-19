// Run with node tests/lock-screen.js from the repository root.
const vm = require('node:vm');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const context = {imports: {gi: {GLib: {get_home_dir: () => "", get_user_runtime_dir: () => "", build_filenamev: p => p.join("/")}}, ui: {}}};
const extension = fs.readFileSync('cinnamon/izmaylovo@waldachenn/extension.js', 'utf8');
vm.runInNewContext(extension, context);
const c = {lock_video: true, mode: 'MODE_VIDEO'};
assert.equal(context.allowed(c, true, 21), true);
assert.equal(context.allowed(c, true, 20), false);
assert.equal(context.allowed(c, true, 19), false);
assert.equal(context.allowed(c, false, 10), true);
c.lock_battery_threshold = 47;
assert.equal(context.allowed(c, true, 47), false);
assert.equal(context.allowed(c, true, 48), true);
assert.equal(context.allowed(c, true, undefined), false);
assert.equal(context.allowed({...c, lock_video: false}, false, 100), false);
assert.equal(context.allowed({...c, mode: 'MODE_WEBPAGE'}, false, 100), false);
assert.equal(context.allowed({...c, mode: 'MODE_STREAM'}, false, 100), false);
for (const fps of [1, 12, 24, 30, 47, 60]) assert.equal(context.lockFps({lock_fps: fps}), fps);
for (const fps of [undefined, null, 0, 61, 2.5, '30', true])
    assert.equal(context.lockFps({lock_fps: fps}), 15);

// Exercise the real monitor selection, argv construction and stop path with
// no display or running Cinnamon session.
const calls = [];
const closed = [];
const monitor = (index, width, height) => ({index, x: 0, y: 0, width, height});
const gi = context.imports.gi;
Object.assign(gi.GLib, {
    canonicalize_filename: path => path,
    uuid_string_random: () => 'test',
    get_monotonic_time: () => 1,
    timeout_add: () => 1, source_remove() {}, Bytes: class {},
});
gi.Clutter = {
    Image: class {},
    Actor: class {
        constructor(options) { assert.equal(options.reactive, false); }
        add_effect() {}
        destroy() { closed.push(true); }
    },
    BrightnessContrastEffect: class { set_brightness() {} },
};
gi.Gio = {
    File: {new_for_path: path => path},
    SubprocessFlags: {STDIN_PIPE: 1, STDOUT_SILENCE: 2},
    Subprocess: {new: argv => {
        calls.push(argv);
        return {wait_async() {}, get_stdin_pipe: () => ({write_bytes() {}, close() {}})};
    }},
};
gi.Meta = {MonitorManager: {get: () => ({
    get_monitor_for_connector: connector => connector === 'eDP' ? 0 : 1,
})}};
gi.UPowerGlib = {Client: {new: () => ({
    on_battery: true, get_display_device: () => ({percentage: 26}),
})}};
context.imports.ui.main = {layoutManager: {monitors: [monitor(0, 1920, 1080), monitor(1, 3440, 1440)]}};
const background = vm.runInNewContext(extension + '\nnew LockBackground({}, {});',
    {imports: context.imports});
const scene = '/run/user/1000/doc/abc/Wallpaper Engine/123/project.json';
const video = '/home/person/Videos/Izmaylovo/local video.mp4';
background.config = {mode: 'MODE_VIDEO', lock_video: true, lock_fps: 23, lock_battery_threshold: 25,
    data_source: {Default: video, eDP: scene}};
background.sync();
assert.equal(calls.length, 2);
for (const args of calls) {
    assert.ok(args.includes('--command=izmaylovo-lock'));
    assert.ok(args.includes('--unshare=network'));
    assert.equal(args.at(-1), '23');
}
assert.equal(calls[0].at(-5), scene);
assert.equal(calls[1].at(-5), video);
assert.equal(calls[0].at(-2), '720');
assert.equal(calls[1].at(-2), '534');
background.device.percentage = 25;
background.sync();
assert.equal(closed.length, 2);
assert.equal(background.films.length, 0);
