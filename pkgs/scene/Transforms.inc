R"JS(
// Only data and math are exposed to model scripts. No native bindings.
class Vec3 {
    constructor(x=0,y=x,z=x) {
        if (typeof x==='object') ({x,y,z}=x);
        this.x=x; this.y=y; this.z=z;
    }
    copy() { return new Vec3(this); }
    add(v) { v=new Vec3(v); return new Vec3(this.x+v.x,this.y+v.y,this.z+v.z); }
    subtract(v) { v=new Vec3(v); return new Vec3(this.x-v.x,this.y-v.y,this.z-v.z); }
    multiply(v) { v=new Vec3(v); return new Vec3(this.x*v.x,this.y*v.y,this.z*v.z); }
    length() { return Math.hypot(this.x,this.y,this.z); }
    normalize() { return this.multiply(1/(this.length() || 1)); }
}
class Vec2 {
    constructor(x=0,y=x) { this.x=x; this.y=y; }
    copy() { return new Vec2(this.x,this.y); }
}
const engine = {runtime:0, frametime:0, userProperties:{}, screenResolution:new Vec2()};
const shared = Object.create(null);
const input = {cursorWorldPosition:null};
// A private, ephemeral store for camera defaults. No host files are exposed.
const localStorage = new Map();
const console = {log() {}, warn() {}, error() {}};
const layers = new Map(), byName = new Map(), updates = [];
const thisScene = {
    getLayer: key => layers.get(key) || byName.get(key),
    getLayerCount: () => layers.size,
    getLayerByIndex: i => Array.from(layers.values())[i]
};
function scalar(x) {
    if (typeof x?.user==='string' && Object.hasOwn(engine.userProperties,x.user))
        return engine.userProperties[x.user];
    return x?.value ?? x;
}
function vector(v, fallback) {
    let a=scalar(v);
    if (typeof a==='string') a=a.trim().split(/\s+/).map(Number);
    if (Array.isArray(a)) return new Vec3(a[0],a[1],a[2] ?? fallback);
    if (typeof a==='number' || typeof a?.x==='number') return new Vec3(a);
    return new Vec3(fallback);
}
function propertyBuilder(spec) {
    const defaults = Object.create(null);
    const add = function(p) { defaults[p.name]=p.value; return this; };
    return {
        addSlider:add, addCombo:add, addCheckbox:add, addColor:add, addText:add,
        finish() {
            for (const [k,v] of Object.entries(spec.scriptproperties || {}))
                defaults[k] = scalar(v);
            return defaults;
        }
    };
}
let skipped=0;
const fallbackLayers=new Map();
function install(objects, user={}, width=1920, height=1080) {
    engine.userProperties=user;
    engine.screenResolution=new Vec2(width,height);
    engine.canvasSize=engine.screenResolution.copy();
    for (const o of objects) {
        const layer = {
            id:o.id, name:o.name, origin:vector(o.origin,0), scale:vector(o.scale,1),
            angles:vector(o.angles,0), visible:!!(scalar(o.visible) ?? true),
            alpha:scalar(o.alpha) ?? 1, brightness:scalar(o.brightness) ?? 1,
            fov:scalar(o.fov) ?? 0
        };
        // Stored rotations use radians, SceneScript exposes degrees.
        for (const k of ['x','y','z']) layer.angles[k] *= 180 / Math.PI;
        fallbackLayers.set(o.id, [layer.origin.copy(), layer.angles.copy(), layer.scale.copy()]);
        layers.set(o.id, layer);
        if (o.name) byName.set(o.name, layer);
    }
    for (const o of objects) {
        const layer = layers.get(o.id);
        layer.parent = layers.get(o.parent);
        for (const key of ['visible','origin','angles','scale','alpha','brightness','fov']) {
            const spec=o[key];
            if (typeof spec?.script !== 'string') continue;
            try {
                const factory = Function('createScriptProperties','thisLayer',
                    spec.script.replace(/\bexport\s+(?=(function|let|var|const)\b)/g,'') +
                    '\nreturn {init:typeof init==="function"?init:null,update:typeof update==="function"?update:null,'+
                    'props:typeof applyUserProperties==="function"?applyUserProperties:null}');
                const script=factory(()=>propertyBuilder(spec),layer);
                const apply=fn=>{
                    const result=fn(layer[key]);
                    if (result!==undefined) layer[key]=result;
                };
                if (script.init) apply(script.init);
                if (script.props) script.props(user);
                if (script.update) updates.push(()=>apply(script.update));
            } catch (_) { ++skipped; }
        }
    }
}
function tick(time) {
    engine.frametime=Math.max(0,time-engine.runtime);
    engine.runtime=time;
    for (let i=0;i<updates.length;i++) {
        if (!updates[i]) continue;
        try { updates[i](); } catch (_) { updates[i]=null; ++skipped; }
    }
    const result=[];
    for (const layer of layers.values()) {
        const {origin,angles,scale,visible,alpha,brightness,fov}=layer;
        const defaults=fallbackLayers.get(layer.id);
        const row=[];
        for (const [index,vector] of [origin,angles,scale].entries()) {
            const v=typeof vector==='number' ? new Vec3(vector) : vector;
            for (const key of ['x','y','z']) {
                const n=v?.[key];
                if (!Number.isFinite(n) && !defaults.warned) {
                    ++skipped; defaults.warned=true;
                }
                row.push(Number.isFinite(n) ? n : defaults[index][key]);
            }
        }
        row.push(!!visible,alpha,brightness,fov);
        result.push(row);
    }
    return JSON.stringify({layers:result,skipped});
}
)JS"
