const assert = require("node:assert/strict");
const test = require("node:test");

const {
    simplifyRoute,
    normalizeHeading,
    smoothHeading,
    travelDirection
} = require("../js/travel-geometry.js");

test("route simplification removes sub-tolerance wiggles and keeps endpoints", () => {
    const route = [
        [32, -97],
        [32.00001, -96.999],
        [32, -96.998],
        [32.000005, -96.997],
        [32, -96.996]
    ];

    const simplified = simplifyRoute(route, 5);

    assert.deepEqual(simplified[0], route[0]);
    assert.deepEqual(simplified.at(-1), route.at(-1));
    assert.ok(simplified.length < route.length);
});

test("route simplification preserves major bends", () => {
    const curve = [
        [0, 0],
        [0, 0.001],
        [0.001, 0.001],
        [0.001, 0.002]
    ];

    const simplified = simplifyRoute(curve, 10);

    assert.deepEqual(simplified, curve);
});

test("heading interpolation crosses 0/360 by the shortest direction", () => {
    assert.equal(normalizeHeading(-1), 359);
    assert.ok(Math.abs(smoothHeading(359, 1, 0.5)) < 1e-9);
    assert.ok(Math.abs(smoothHeading(1, 359, 0.5)) < 1e-9);
    assert.ok(Math.abs(smoothHeading(359, 1, 0.25) - 359.5) < 1e-9);
});

test("overall leg direction faces east or west without following road turns", () => {
    assert.equal(travelDirection(-96.95, -96.79), "eastbound");
    assert.equal(travelDirection(-96.79, -96.95), "westbound");
    assert.equal(travelDirection(179, -179), "eastbound");
    assert.equal(travelDirection(-179, 179), "westbound");
});
