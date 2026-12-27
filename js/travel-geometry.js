(function (root, factory) {
    const geometry = factory();
    if (typeof module === "object" && module.exports) {
        module.exports = geometry;
    } else {
        root.RobTravelGeometry = geometry;
    }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
    "use strict";

    const EARTH_RADIUS_METERS = 6371008.8;

    function projectedPoints(points) {
        const latitude = points.reduce((sum, point) => sum + point[0], 0) /
            points.length * Math.PI / 180;
        const longitudeScale = Math.cos(latitude);
        return points.map(([lat, lon]) => [
            EARTH_RADIUS_METERS * lon * Math.PI / 180 * longitudeScale,
            EARTH_RADIUS_METERS * lat * Math.PI / 180
        ]);
    }

    function distanceToSegment(point, start, end) {
        const dx = end[0] - start[0];
        const dy = end[1] - start[1];
        const lengthSquared = dx * dx + dy * dy;
        if (lengthSquared === 0) {
            return Math.hypot(point[0] - start[0], point[1] - start[1]);
        }
        const position = Math.max(0, Math.min(1,
            ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) /
                lengthSquared
        ));
        return Math.hypot(
            point[0] - (start[0] + position * dx),
            point[1] - (start[1] + position * dy)
        );
    }

    function simplifyRoute(points, toleranceMeters) {
        if (!Array.isArray(points) || points.length <= 2) {
            return Array.isArray(points) ? points.map(point => [...point]) : [];
        }
        const tolerance = Number.isFinite(toleranceMeters)
            ? Math.max(0, toleranceMeters)
            : 0;
        if (tolerance === 0) return points.map(point => [...point]);

        const projected = projectedPoints(points);
        const keep = new Uint8Array(points.length);
        const ranges = [[0, points.length - 1]];
        keep[0] = 1;
        keep[points.length - 1] = 1;

        while (ranges.length) {
            const [start, end] = ranges.pop();
            let farthest = -1;
            let maximumDistance = tolerance;
            for (let index = start + 1; index < end; index++) {
                const distance = distanceToSegment(
                    projected[index], projected[start], projected[end]
                );
                if (distance > maximumDistance) {
                    maximumDistance = distance;
                    farthest = index;
                }
            }
            if (farthest !== -1) {
                keep[farthest] = 1;
                ranges.push([start, farthest], [farthest, end]);
            }
        }
        return points.filter((point, index) => keep[index])
            .map(point => [...point]);
    }

    function normalizeHeading(degrees) {
        return ((degrees % 360) + 360) % 360;
    }

    function smoothHeading(current, target, amount) {
        const alpha = Math.max(0, Math.min(1, amount));
        const from = normalizeHeading(current);
        const to = normalizeHeading(target);
        const difference = ((to - from + 540) % 360) - 180;
        return normalizeHeading(from + difference * alpha);
    }

    function travelDirection(startLongitude, endLongitude) {
        const difference =
            ((endLongitude - startLongitude + 540) % 360) - 180;
        return difference < 0 ? "westbound" : "eastbound";
    }

    return Object.freeze({
        simplifyRoute,
        normalizeHeading,
        smoothHeading,
        travelDirection
    });
});
