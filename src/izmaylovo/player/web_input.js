// Runs in a private WebKit world. Nemo owns the real mouse, so we handle
// slider capture and wheel routing here without a browser pointer grab.
(() => {
    "use strict";
    let press = null, scrolling = null;
    const enabled = element => element?.isConnected &&
        !element.closest(":disabled, input[type=file], [inert]");
    const emit = (element, type) => element.dispatchEvent(
        new Event(type, {bubbles: true, composed: true}));

    function hit(x, y) {
        const box = document.elementFromPoint(x, y);
        // WebKit can return the scrolling container for the part of a small
        // checkbox under an overlay scrollbar. Only accept the checkbox if
        // the cursor is inside its bounds and its exposed edge is hittable.
        if (box && box.scrollHeight > box.clientHeight) {
            const rect = box.getBoundingClientRect();
            if (Math.min(x - rect.left, rect.right - x) <= 24) {
                for (const field of box.querySelectorAll("input[type=checkbox],input[type=radio]")) {
                    const r = field.getBoundingClientRect();
                    if (x >= r.left && x < r.right && y >= r.top && y < r.bottom &&
                        [r.left + 1, r.right - 1].some(px => document.elementFromPoint(px, y) === field))
                        return field;
                }
            }
        }
        return box;
    }

    function click(target, clientX, clientY) {
        const event = {clientX, clientY, bubbles: true, cancelable: true, composed: true,
                       view: window, button: 0, detail: 1, pointerId: 1,
                       pointerType: "mouse", isPrimary: true};
        const send = (type, ctor, buttons) =>
            target.dispatchEvent(new ctor(type, {...event, buttons}));
        const mouse = send("pointerdown", PointerEvent, 1);
        if (mouse) send("mousedown", MouseEvent, 1);
        send("pointerup", PointerEvent, 0);
        if (mouse) send("mouseup", MouseEvent, 0);
        if (target.isConnected) send("click", PointerEvent, 0);
    }

    function limits(range) {
        return [Number(range.min || 0), Number(range.max || 100)];
    }

    function slider(range, x, y) {
        const bounds = range.getBoundingClientRect();
        const style = getComputedStyle(range);
        const vertical = style.writingMode.startsWith("vertical") ||
            range.getAttribute("orient") === "vertical";
        const reverse = style.direction === "rtl";
        const length = vertical ? bounds.height : bounds.width;
        const radius = Math.min(8, length / 4);
        const track = length - 2 * radius;
        const [min, max] = limits(range);
        if (track <= 0 || !(max > min)) return null;
        const position = (px, py) => {
            const distance = vertical ? py - bounds.top : px - bounds.left;
            return (reverse ? length - distance : distance) - radius;
        };
        // A press on the thumb preserves its exact value until the mouse moves.
        const initial = range.value;
        const offset = position(x, y) - track * (range.valueAsNumber - min) / (max - min);
        const grab = Math.abs(offset) <= radius ? offset : 0;
        return (px, py, finish) => {
            const previous = range.value;
            const ratio = Math.max(0, Math.min(1, (position(px, py) - grab) / track));
            // The native value setter rounds to step and handles decimal sliders.
            range.valueAsNumber = min + ratio * (max - min);
            if (previous !== range.value) emit(range, "input");
            if (finish && initial !== range.value) emit(range, "change");
        };
    }

    function step(range, direction) {
        const previous = range.value;
        if (range.step === "any") {
            const [min, max] = limits(range);
            if (max > min) range.valueAsNumber -= direction * (max - min) / 100;
        } else if (direction > 0) range.stepDown();
        else range.stepUp();
        if (previous !== range.value) {
            emit(range, "input");
            emit(range, "change");
        }
    }

    function wheel(target, x, y, direction) {
        const now = performance.now();
        // Keep a burst of wheel ticks scrolling even as sliders pass underneath.
        const continuing = scrolling && now - scrolling.time < 350 &&
            Math.hypot(scrolling.x - x, scrolling.y - y) < 6;
        const deltaY = direction * 64;
        if (!continuing && target.matches("input[type=range]") && enabled(target)) {
            scrolling = null;
            step(target, direction);
            return;
        }
        scrolling = null;
        for (let box = target; box; box = box.parentElement) {
            const style = getComputedStyle(box);
            if (!(["auto", "scroll", "overlay"].includes(style.overflowY) ||
                  (box === document.scrollingElement && style.overflowY === "visible"))) continue;
            if (box.scrollHeight <= box.clientHeight) continue;
            const top = box.scrollTop;
            box.scrollTop += deltaY;
            scrolling = {x, y, time: now};
            if (box.scrollTop !== top || ["contain", "none"].includes(style.overscrollBehaviorY)) return;
        }
        // WebKit can also scroll for synthetic wheel events. Only dispatch on
        // custom surfaces, never on a scrollable panel or range.
        if (!scrolling) target.dispatchEvent(new WheelEvent("wheel", {
            clientX: x, clientY: y, deltaY, view: window, bubbles: true,
            cancelable: true, composed: true,
        }));
    }

    window.izmaylovoInput = (phase, x, y) => {
        if (phase === "cancel") {
            press = scrolling = null;
        } else if (phase === "up" || phase === "down") {
            const target = document.elementFromPoint(x, y);
            if (target) wheel(target, x, y, phase === "up" ? -1 : 1);
        } else if (phase === "press") {
            press = scrolling = null;
            const target = hit(x, y);
            if (!enabled(target)) return;
            const drag = target.matches("input[type=range]") ? slider(target, x, y) : null;
            press = {target, x, y, drag};
            drag?.(x, y, false);
        } else if (press) {
            const start = press;
            if (phase !== "move") press = null;
            if (!enabled(start.target)) return;
            if (start.drag) start.drag(x, y, phase !== "move");
            else if (phase === "click" && hit(start.x, start.y) === start.target)
                click(start.target, start.x, start.y);
        }
    };
})();
