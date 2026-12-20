// Supplement a project's own Web Storage for controls it only keeps in memory.
// Do not replay button actions or store text, passwords or files.
(() => {
    "use strict";
    const key = "izmaylovo.controls.v1";
    const selector = "input[type=range],input[type=checkbox],input[type=radio],input[type=color],select:not([multiple])";
    const limit = 65536;
    let restoring = false;

    function read() {
        try {
            const data = localStorage.getItem(key);
            if (data && data.length <= limit) return new Map(JSON.parse(data));
        } catch { /* Missing storage or an obsolete setting must not stop playback. */ }
        return new Map();
    }

    function write(state) {
        try {
            if (!state.size) return localStorage.removeItem(key);
            const data = JSON.stringify([...state]);
            if (data.length <= limit) localStorage.setItem(key, data);
        } catch { /* Storage unavailable or out of quota. */ }
    }

    function identity(field) {
        const {id, name, type} = field;
        if (type === "radio" && name) return JSON.stringify([type, "group", name]);
        if (id) return JSON.stringify([type, "id", id]);
        // Many generated sliders have no id or name but have a label in the same row.
        const label = field.getAttribute("aria-label") || field.labels?.[0]?.textContent?.trim() ||
            field.parentElement?.querySelector(":scope > label")?.textContent?.trim();
        if (label) return JSON.stringify([type, name, "label", label.slice(0, 120)]);
        const peers = [...document.querySelectorAll(selector)].filter(f => f.type === type && f.name === name);
        return JSON.stringify([type, name, "index", peers.indexOf(field)]);
    }

    function radioOption(field) {
        return field.id || (field.hasAttribute("value") ? field.value :
            [...document.getElementsByName(field.name)].indexOf(field));
    }

    function save(event) {
        const field = event.target;
        if (restoring || !field.matches?.(selector) || (field.type === "radio" && !field.checked)) return;
        const state = read();
        const id = identity(field);
        const value = field.type === "checkbox" ? field.checked :
            field.type === "radio" ? radioOption(field) : field.value;
        if (state.get(id) !== value) {
            state.set(id, value);
            write(state);
        }
    }

    function apply(field, saved) {
        if (field.type === "radio") {
            if (radioOption(field) !== saved || field.checked) return;
            field.checked = true;
        } else if (field.type === "checkbox") {
            if (typeof saved !== "boolean" || field.checked === saved) return;
            field.checked = saved;
        } else {
            if (typeof saved !== "string" || field.value === saved) return;
            if (field.type === "select-one" &&
                ![...field.options].some(option => option.value === saved)) return;
            if (field.type === "range" && !Number.isFinite(Number(saved))) return;
            field.value = saved;
        }
        // Update the running scene as well as the visible control.
        field.dispatchEvent(new Event("input", {bubbles: true}));
        field.dispatchEvent(new Event("change", {bubbles: true}));
    }

    function restore() {
        const state = read();
        if (!state.size) return;
        restoring = true;
        try {
            for (const field of document.querySelectorAll(selector)) {
                if (!field.isConnected || field.disabled) continue;
                const id = identity(field);
                if (state.has(id)) apply(field, state.get(id));
            }
        } finally {
            restoring = false;
        }
    }

    // Wait until the scene has populated the DOM and applied its own defaults.
    window.addEventListener("load", () => {
        setTimeout(() => {
            restore();
            window.addEventListener("input", save, true);
            window.addEventListener("change", save, true);
            window.addEventListener("reset", event => {
                const state = read();
                for (const field of event.target.querySelectorAll(selector)) state.delete(identity(field));
                write(state);
            }, true);
            // Custom settings drawers often reset by removing their own key and
            // immediately reloading. Clear the fallback before that navigation.
            window.addEventListener("click", event => {
                const button = event.target.closest?.("button, [role=button]");
                if (button && /^reset (all|to defaults)\b/i.test(button.textContent.trim()))
                    write(new Map());
            }, true);
        }, 0);
    }, {once: true});
})();
