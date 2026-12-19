// Synthetic input only. Never run Workshop scripts in Node.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('pkgs/scene/Transforms.inc', 'utf8');
const program = source.slice(source.indexOf('R"JS(') + 5, source.lastIndexOf(')JS"'));
const context = vm.createContext({});
vm.runInContext(program, context);
context.install([
    {id: 1, visible: {
        scriptproperties: {speed: {value: 4, user: 'orbitSpeed'}},
        script: `
            export var scriptProperties = createScriptProperties()
                .addSlider({name: "speed", value: 1}).finish();
            export function init(value) { shared.angle = 0; return value; }
            export function update(value) {
                shared.angle += engine.frametime * scriptProperties.speed;
                thisScene.getLayer("satellite").origin = new Vec3(shared.angle, 3, 5);
                return value;
            }
        `
    }},
    {id: 2, name: "satellite", angles: {
        value: "0 0 1.5707963267948966",
        script: 'export function update(value) { value.y = shared.angle; return value; }'
    }},
    {id: 3, name: 'static', origin: "1 2 3", scale: "2 2 2", visible: false}
]);
const initial = JSON.parse(context.tick(0));
assert.equal(initial.skipped, 0);
assert.deepEqual(initial.layers[1], [0,3,5,0,0,90,1,1,1,true,1,1,0]);
assert.deepEqual(initial.layers[2], [1,2,3,0,0,0,2,2,2,false,1,1,0]);
assert.deepEqual(JSON.parse(context.tick(1.5)).layers[1], [6,3,5,0,6,90,1,1,1,true,1,1,0]);
assert.equal(JSON.parse(context.tick(2)).layers[1][0], 8);
assert.equal(JSON.parse(context.tick(2)).layers[1][0], 8);

const custom = vm.createContext({});
vm.runInContext(program, custom);
custom.install([
    {id: 14, parent: 8, origin: {
        value: [1,3,4], script: 'export function init(v) { return v.add(thisLayer.parent.origin); }'
    }, scale: {user:'size',value:1}, alpha: {user:'alpha',value:1}},
    {id: 8, origin:'4 2 6', visible:{user:'show',value:true}},
    {id: 21, brightness: {value:.5, script:'export function update(v) { return missingAPI(v); }'},
        fov: {value:40,script:'export function update(v) { return 45+engine.runtime; }'}}
], {size:2, alpha:.75, show:false});
for (const time of [0,2,5]) {
    const {layers,skipped} = JSON.parse(custom.tick(time));
    assert.deepEqual(layers[0], [5,5,10,0,0,0,2,2,2,true,.75,1,0]);
    assert.equal(layers[1][9], false);
    assert.deepEqual(layers[2].slice(11), [.5,45+time]);
    assert.equal(skipped, 1);
}

const broken = vm.createContext({});
vm.runInContext(program, broken);
broken.install([
    {id: 20, origin:{value:'4 5 6',script:'export function update(v){v.y=shared.missing;return v;}'}},
    {id: 4, scale:{value:1,script:'export function update(v){return 1 + engine.runtime;}'}}]);
for (const time of [0,1.5,2]) {
    const {layers,skipped} = JSON.parse(broken.tick(time));
    assert.deepEqual(layers[0].slice(0,3),[4,5,6]);
    assert.deepEqual(layers[1].slice(6,9),Array(3).fill(1+time));
    assert.equal(skipped,1);
}
