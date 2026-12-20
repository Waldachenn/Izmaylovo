function installWallpaperBridge(properties, fps) {
    // A project may restore its own properties from localStorage before load.
    // Send defaults only for the remaining properties. Stop observing once
    // startup finishes and leave the project's listener intact.
    let finishStartup = () => true;
    if (!("wallpaperPropertyListener" in window)) {
        const key = "wallpaperPropertyListener";
        function onListener(listener) {
            Object.defineProperty(window, key, {
                configurable: true, enumerable: true, writable: true, value: listener,
            });
            const method = listener?.applyUserProperties;
            if (typeof method !== "function" ||
                !Object.getOwnPropertyDescriptor(listener, "applyUserProperties")?.writable) return;
            const applied = new Set();
            function observe(values, ...args) {
                const result = method.call(this, values, ...args);
                for (const name of Object.keys(values ?? {})) applied.add(name);
                return result;
            }
            listener.applyUserProperties = observe;
            finishStartup = () => {
                if (listener.applyUserProperties !== observe) return true;
                listener.applyUserProperties = method;
                if (listener !== window[key] || !applied.size) return true;
                for (const name of applied) delete properties[name];
                return Object.keys(properties).length > 0;
            };
        }
        Object.defineProperty(window, key, {configurable: true, set: onListener});
        finishStartup = () => {
            if (Object.getOwnPropertyDescriptor(window, key)?.set === onListener) delete window[key];
            return true;
        };
    }

    let paused = false;
    const pending = new Map();
    const request = window.requestAnimationFrame.bind(window);
    let nextId = 0, scheduled = false, due = 0;
    function schedule() {
        if (scheduled || paused || !pending.size) return;
        scheduled = true;
        request(now => {
            scheduled = false;
            if (paused) return;
            if (now >= due - 1) {
                const interval = 1000 / fps;
                due = (due && now - due < interval ? due : now) + interval;
                for (const [id, callback] of [...pending]) {
                    if (pending.delete(id)) {
                        try { callback(now); } catch (error) { console.error(error); }
                    }
                }
            }
            schedule();
        });
    }
    window.requestAnimationFrame = callback => {
        pending.set(++nextId, callback);
        schedule();
        return nextId;
    };
    window.cancelAnimationFrame = id => pending.delete(id);
    const suspended = new Set();
    window.izmaylovoPause = value => {
        paused = value;
        if (paused) {
            for (const animation of document.getAnimations()) {
                if (animation.playState === "running") {
                    suspended.add(animation);
                    animation.pause();
                }
            }
        } else {
            for (const animation of suspended) {
                if (animation.playState === "paused") animation.play();
            }
            suspended.clear();
            due = 0;
            schedule();
        }
        window.wallpaperPropertyListener?.setPaused?.(paused);
    };
    window.addEventListener("load", () => {
        const sendDefaults = finishStartup();
        const listener = window.wallpaperPropertyListener;
        listener?.applyGeneralProperties?.({fps});
        if (sendDefaults) listener?.applyUserProperties?.(properties);
    }, {once: true});
}
