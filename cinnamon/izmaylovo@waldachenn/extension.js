// Izmaylovo 0.6.1, GPL-3.0-or-later. Only add non-interactive content
// above the stock background. Never replace the shield or handle input.
const {Clutter, Cogl, Gio, GLib, Meta, UPowerGlib} = imports.gi;
const Main = imports.ui.main;
const APP = 'io.github.waldachenn.Izmaylovo';
const CONFIG = GLib.build_filenamev([GLib.get_home_dir(), '.var', 'app', APP,
    'config', 'izmaylovo', 'config.json']);
const RUNTIME = GLib.build_filenamev([GLib.get_user_runtime_dir(), 'app', APP]);
const logFailure = e => global.logWarning('Izmaylovo: ' + e);
let instance = null;

function allowed(config, battery, percent) {
    const threshold = config.lock_battery_threshold ?? 20;
    return config.lock_video === true && config.mode === 'MODE_VIDEO' &&
        Number.isInteger(threshold) && threshold >= 0 && threshold <= 100 &&
        (!battery || (Number.isFinite(percent) && percent > threshold));
}

function lockFps(config) {
    const fps = config.lock_fps;
    return Number.isInteger(fps) && fps >= 1 && fps <= 60 ? fps : 15;
}

class Film {
    constructor(layer, monitor, source, fps) {
        this.layer = layer;
        this.stopped = false;
        this.pending = false;
        this.shown = 0;
        const scale = Math.min(1, 1280 / monitor.width, 720 / monitor.height);
        this.w = Math.max(2, 2 * Math.floor(monitor.width * scale / 2));
        this.h = Math.max(2, 2 * Math.floor(monitor.height * scale / 2));
        this.image = new Clutter.Image();
        this.actor = new Clutter.Actor({reactive: false, content: this.image,
            x: monitor.x, y: monitor.y, width: monitor.width, height: monitor.height});
        const dark = new Clutter.BrightnessContrastEffect();
        dark.set_brightness(-0.7);
        this.actor.add_effect(dark);
        const name = 'lock-' + GLib.uuid_string_random() + '.rgb';
        const path = RUNTIME + '/' + name;
        this.file = Gio.File.new_for_path(path);
        // The helper validates the configured project inside its own Flatpak.
        // Both FFmpeg and the hidden GL renderer publish one atomic RGB frame.
        this.process = Gio.Subprocess.new([
            '/usr/bin/flatpak', 'run', '--die-with-parent', '--unshare=network',
            '--no-talk-name=org.freedesktop.Flatpak', '--command=izmaylovo-lock', APP,
            source, name, String(this.w), String(this.h), String(fps)
        ], Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_SILENCE);
        this.process.wait_async(null, (proc, result) => {
            try { proc.wait_finish(result); } catch (e) { logFailure(e); }
            this.process = null;
            this.stop();
            GLib.unlink(path);
            GLib.unlink(path + '.tmp');
        });
        this.started = this.lastFrame = GLib.get_monotonic_time();
        this.interval = 1000000 / fps;
        this.nextFrame = this.started;
        this.schedule();
    }

    schedule() {
        // Absolute deadlines avoid rounding 60 FPS to a fixed 17 ms interval.
        const now = GLib.get_monotonic_time();
        this.nextFrame += this.interval;
        if (this.nextFrame <= now) this.nextFrame = now + this.interval;
        const delay = Math.ceil((this.nextFrame - now) / 1000);
        this.timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => this.tick());
    }

    tick() {
        if (this.stopped) return GLib.SOURCE_REMOVE;
        if (GLib.get_monotonic_time() - this.lastFrame > (this.shown ? 10000000 : 25000000)) {
            this.timer = 0;
            this.stop();
            return GLib.SOURCE_REMOVE;
        }
        if (!this.pending) {
            this.pending = true;
            this.file.load_bytes_async(null, (file, result) => {
                this.pending = false;
                if (this.stopped) return;
                try {
                    const [bytes, tag] = file.load_bytes_finish(result);
                    if (tag && tag === this.lastTag) return;
                    if (bytes.get_size() !== this.w * this.h * 3) return;
                    this.image.set_bytes(bytes, Cogl.PixelFormat.RGB_888, this.w, this.h, this.w * 3);
                    this.lastTag = tag;
                    this.lastFrame = GLib.get_monotonic_time();
                    if (!this.shown) this.layer.add_child(this.actor);
                    this.shown++;
                } catch (e) {
                    if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.NOT_FOUND)) {
                        logFailure(e);
                        this.stop();
                    }
                }
            });
        }
        this.schedule();
        return GLib.SOURCE_REMOVE;
    }

    stop() {
        if (this.stopped) return;
        this.stopped = true;
        if (this.timer) GLib.source_remove(this.timer);
        this.actor.destroy();
        if (this.process) {
            const proc = this.process;
            try {
                const input = proc.get_stdin_pipe();
                input.write_bytes(new GLib.Bytes([113, 10]), null); // Both backends accept q.
                input.close(null);
            } catch (e) { logFailure(e); }
            GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1800, () => {
                if (this.process === proc) proc.force_exit();
                return GLib.SOURCE_REMOVE;
            });
        }
    }
}

class LockBackground {
    constructor(shield, layer) {
        this.shield = shield;
        this.layer = layer;
        this.films = [];
        this.signals = [];
        this.running = false;
        this.client = UPowerGlib.Client.new();
        this.device = this.client.get_display_device();
        this.display = null;
        this.disposed = false;
    }

    connect(object, signal, callback) {
        this.signals.push([object, object.connect(signal, callback)]);
    }

    start() {
        this.watch = Gio.bus_watch_name(Gio.BusType.SESSION, APP + '.server',
            Gio.BusNameWatcherFlags.NONE, () => { this.running = true; this.refresh(); },
            () => { this.running = false; this.clear(); });
        this.connect(this.shield, 'notify::visible', () => this.refresh());
        this.connect(Main.layoutManager, 'monitors-changed', () => this.refresh());
        this.connect(this.client, 'notify::on-battery', () => this.refresh());
        if (this.device) this.connect(this.device, 'notify::percentage', () => this.sync());
        // Muffin is served by this same process. Never wait on its D-Bus
        // reply from Cinnamon's main thread.
        Gio.DBusProxy.new_for_bus(Gio.BusType.SESSION,
            Gio.DBusProxyFlags.DO_NOT_AUTO_START, null, 'org.cinnamon.Muffin.DisplayConfig',
            '/org/cinnamon/Muffin/DisplayConfig', 'org.cinnamon.Muffin.DisplayConfig', null,
            (_, result) => {
                if (this.disposed) return;
                try {
                    this.display = Gio.DBusProxy.new_for_bus_finish(result);
                    this.connect(this.display, 'g-properties-changed', () => this.refresh());
                    this.refresh();
                } catch (e) { logFailure(e); }
            });
        this.refresh();
    }

    clear() {
        this.generation = (this.generation || 0) + 1;
        this.config = null;
        this.stopFilms();
    }

    stopFilms() {
        for (const film of this.films) film.stop();
        this.films = [];
    }

    refresh() {
        this.clear();
        if (this.disposed || !this.display) return;
        const power = this.display.get_cached_property('PowerSaveMode')?.unpack();
        if (!this.running || !this.shield.visible || power > 0) return;
        const generation = this.generation;
        Gio.File.new_for_path(CONFIG).load_contents_async(null, (file, result) => {
            if (generation !== this.generation) return;
            try {
                const [, bytes] = file.load_contents_finish(result);
                this.config = JSON.parse(new TextDecoder().decode(bytes));
                this.sync();
            } catch (e) { logFailure(e); }
        });
    }

    sync() {
        const c = this.config;
        if (!c || !allowed(c, this.client.on_battery, this.device?.percentage)) {
            this.stopFilms();
            return;
        }
        if (this.films.length) return;
        const manager = Meta.MonitorManager.get();
        const sources = new Map();
        for (const [connector, path] of Object.entries(c.data_source)) {
            if (connector !== 'Default' && path)
                sources.set(manager.get_monitor_for_connector(connector), path);
        }
        for (const monitor of Main.layoutManager.monitors) {
            const source = sources.get(monitor.index) || c.data_source.Default;
            if (typeof source !== 'string' || !source.startsWith('/') ||
                GLib.canonicalize_filename(source, null) !== source) continue;
            try { this.films.push(new Film(this.layer, monitor, source, lockFps(c))); }
            catch (e) { logFailure(e); }
        }
    }

    dispose() {
        this.disposed = true;
        if (this.watch) Gio.bus_unwatch_name(this.watch);
        for (const [object, id] of this.signals) object.disconnect(id);
        this.clear();
    }
}

function init() {}
function enable() {
    const child = (actor, name) => actor?.get_children().find(a => a.name === name);
    const shield = child(child(global.stage, 'screenShieldGroup'), 'screenShield');
    const layer = child(shield, 'screenShieldBackground');
    if (!layer) { logFailure('No internal screen shield'); return; }
    instance = new LockBackground(shield, layer);
    instance.start();
}
function disable() {
    instance?.dispose();
    instance = null;
}
