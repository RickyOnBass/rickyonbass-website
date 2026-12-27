
// RickyOnBass — Animated Tour Map
// Version 0.4.0

document.addEventListener("DOMContentLoaded", async () => {

    const $ = id => document.getElementById(id);

    const reducedMotion = window.matchMedia(
        "(prefers-reduced-motion: reduce)"
    ).matches;

    const PLAYBACK_INTERVAL = 7000;

    let allPerformances = [];
    let performances = [];
    let currentIndex = 0;
    let playing = false;
    let timer = null;
    let animationFrame = null;

    const message = $("map-message");

    if (typeof L === "undefined") {
        message.textContent =
            "Map library unavailable. Please refresh the page.";
        return;
    }

    // Initialize the geographic map.

    const map = L.map("tour-map", {
        scrollWheelZoom: false,
        zoomControl: true,
        worldCopyJump: true
    }).setView([39.5, -98.35], 4);

    L.tileLayer(
    "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    {
        attribution:
            '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        maxZoom: 19,
        className: "dark-map-tiles"
    }
).addTo(map);

    const markers = L.layerGroup().addTo(map);
    const routes = L.layerGroup().addTo(map);
    const activeLayer = L.layerGroup().addTo(map);

    function coordinates(p) {
        return [p.latitude, p.longitude];
    }

    function hasCoordinates(p) {
        return Number.isFinite(p.latitude) &&
               Number.isFinite(p.longitude) &&
               Math.abs(p.latitude) <= 90 &&
               Math.abs(p.longitude) <= 180;
    }

    function today() {
        const d = new Date();

        return [
            d.getFullYear(),
            String(d.getMonth() + 1).padStart(2, "0"),
            String(d.getDate()).padStart(2, "0")
        ].join("-");
    }

    function unique(values) {
        return [...new Set(values.filter(Boolean))];
    }

    function updateStatistics() {

        $("map-stat-shows").textContent =
            performances.length;

        $("map-stat-cities").textContent =
            unique(performances.map(p =>
                [p.city, p.state, p.country].join("|")
            )).length;

        $("map-stat-states").textContent =
            unique(performances.map(p =>
                [p.state, p.country].join("|")
            )).length;

        $("map-stat-countries").textContent =
            unique(performances.map(p => p.country)).length;

        $("map-stat-artists").textContent =
            unique(performances.map(p => p.artist)).length;
    }

    function populateFilter(element, values) {

        unique(values).sort().forEach(value => {

            const option = document.createElement("option");

            option.value = value;
            option.textContent = value;

            element.appendChild(option);
        });
    }

    function stopAnimation() {

        if (animationFrame !== null) {
            cancelAnimationFrame(animationFrame);
            animationFrame = null;
        }
    }

    function stopPlayback() {

        playing = false;

        clearTimeout(timer);
        timer = null;

        $("journey-play").textContent = "▶";
        $("journey-play").setAttribute(
            "aria-label", "Play journey"
        );

        stopAnimation();
        map.stop();
    }

    function showOverview() {

        if (!performances.length) return;

        map.stop();

        const bounds = L.latLngBounds(
            performances.map(coordinates)
        );

        map.fitBounds(bounds, {
            padding: [70, 70],
            maxZoom: 4,
            animate: !reducedMotion
        });
    }

    function createPopup(p) {

        const popup = document.createElement("div");

        const artist = document.createElement("strong");
        artist.textContent = p.artist;

        const event = document.createElement("p");
        event.textContent = p.event || p.venue;

        const location = document.createElement("p");
        location.textContent =
            [p.city, p.state].filter(Boolean).join(", ");

        const date = document.createElement("p");
        date.textContent = p.date;

        popup.append(artist, event, location, date);

        return popup;
    }

    function drawMarkers() {

        markers.clearLayers();

        performances.forEach((p, index) => {

            const color = p.status === "completed"
                ? "#F5F1E8"
                : "#00B8C8";

            const marker = L.circleMarker(
                coordinates(p),
                {
                    radius: 6,
                    color: "#080808",
                    weight: 2,
                    fillColor: color,
                    fillOpacity: 1
                }
            ).addTo(markers);

            marker.bindPopup(createPopup(p));

            marker.on("click", () => {
                stopPlayback();
                selectDestination(index, false);
            });
        });
    }

    function animateRoute(from, to) {

        stopAnimation();

        if (from[0] === to[0] &&
            from[1] === to[1]) return;

        L.polyline([from, to], {
            color: "#D4AF37",
            weight: 2,
            opacity: 0.85,
            dashArray: "7 8",
            interactive: false
        }).addTo(routes);

        if (reducedMotion) return;

        const startPoint = map.project(L.latLng(from), 0);
const endPoint = map.project(L.latLng(to), 0);

const heading = Math.atan2(
    endPoint.x - startPoint.x,
    -(endPoint.y - startPoint.y)
) * 180 / Math.PI;

const planeIcon = L.divIcon({
    className: "travel-plane-icon",
    html: `
        <div class="travel-plane"
             style="transform: rotate(${heading}deg)">
            <svg viewBox="0 0 24 24"
                 width="32"
                 height="32">
                <path
                    d="M21 16v-2l-8-5V3.5
                       a1.5 1.5 0 0 0-3 0V9
                       l-8 5v2l8-2.5V19
                       l-2 1.5V22l3.5-1
                       3.5 1v-1.5L13 19
                       v-5.5z"
                    fill="#E9C878"
                    stroke="#080808"
                    stroke-width="0.6"
                />
            </svg>
        </div>
    `,
    iconSize: [32, 32],
    iconAnchor: [16, 16]
});

const traveler = L.marker(from, {
    icon: planeIcon,
    interactive: false,
    keyboard: false,
    zIndexOffset: 2000
}).addTo(activeLayer);

        const start = performance.now();
        const duration = 3500;

        function frame(time) {

            const progress = Math.min(
                (time - start) / duration, 1
            );

            const latitude =
                from[0] + (to[0] - from[0]) * progress;

            const longitude =
                from[1] + (to[1] - from[1]) * progress;

            traveler.setLatLng([latitude, longitude]);

            if (progress < 1) {

                animationFrame =
                    requestAnimationFrame(frame);

            } else {

                activeLayer.removeLayer(traveler);
                animationFrame = null;
            }
        }

        animationFrame = requestAnimationFrame(frame);
    }

    function updateDetails(p) {

        const date = new Date(p.date + "T12:00:00Z");

        $("journey-day").textContent =
            String(date.getUTCDate()).padStart(2, "0");

        $("journey-month").textContent =
            date.toLocaleDateString("en-US", {
                month: "short",
                timeZone: "UTC"
            });

        $("journey-year").textContent =
            date.getUTCFullYear();

        $("journey-artist").textContent = p.artist;

        $("journey-event").textContent =
            p.event || p.venue;

        $("journey-venue").textContent = p.venue;

        $("journey-location").textContent =
            [p.city, p.state, p.country]
                .filter(Boolean).join(", ");

        $("journey-role").textContent =
            [p.role, p.type].filter(Boolean).join(" · ");

        $("journey-status").textContent =
            p.status === "completed"
                ? "Completed engagement"
                : p.date >= today()
                    ? "Upcoming engagement"
                    : "Past scheduled date";

        $("journey-counter").textContent =
            String(currentIndex + 1).padStart(2, "0") +
            " / " +
            String(performances.length).padStart(2, "0");

        $("journey-progress-bar").style.width =
            ((currentIndex + 1) /
                performances.length * 100) + "%";
    }

    function selectDestination(index, animate = true) {

        if (!performances.length) return;

        stopAnimation();

        currentIndex =
            (index + performances.length) %
            performances.length;

        const p = performances[currentIndex];

        const destination = coordinates(p);

        activeLayer.clearLayers();
        routes.clearLayers();

        // Display the chronological route up to this stop.

        for (let i = 1; i < currentIndex; i++) {

            L.polyline([
                coordinates(performances[i - 1]),
                coordinates(performances[i])
            ], {
                color: "#D4AF37",
                weight: 2,
                opacity: 0.4,
                dashArray: "7 8",
                interactive: false
            }).addTo(routes);
        }

        if (currentIndex > 0) {

            animateRoute(
                coordinates(performances[currentIndex - 1]),
                destination
            );
        }

        // Highlight the current city.

        const activeIcon = L.divIcon({
            className: "active-city-icon",
            html: '<span class="city-pulse"></span>' +
                  '<span class="city-center"></span>',
            iconSize: [32, 32],
            iconAnchor: [16, 16]
        });

        L.marker(destination, {
            icon: activeIcon,
            interactive: false,
            zIndexOffset: 1000
        }).addTo(activeLayer);

        updateDetails(p);

        if (animate) {

            if (currentIndex > 0) {

                const bounds = L.latLngBounds([
                    coordinates(performances[currentIndex - 1]),
                    destination
                ]);

                map.flyToBounds(bounds, {
                    padding: [70, 70],
                    maxZoom: 4,
                    duration: reducedMotion ? 0 : 1.4,
                    animate: !reducedMotion
                });

            } else {

                showOverview();
            }
        }
    }

    function scheduleNext() {

        clearTimeout(timer);

        if (!playing) return;

        timer = setTimeout(() => {

            selectDestination(currentIndex + 1);
            scheduleNext();

        }, PLAYBACK_INTERVAL);
    }

    function startPlayback() {

        if (performances.length < 2) return;

        playing = true;

        $("journey-play").textContent = "Ⅱ";

        $("journey-play").setAttribute(
            "aria-label", "Pause journey"
        );

        scheduleNext();
    }

    function clearDetails() {

        [
            "journey-day",
            "journey-month",
            "journey-year",
            "journey-artist",
            "journey-event",
            "journey-venue",
            "journey-location",
            "journey-role",
            "journey-status"
        ].forEach(id => {
            $(id).textContent = "—";
        });

        $("journey-counter").textContent = "00 / 00";
        $("journey-progress-bar").style.width = "0%";
    }

    function applyFilters() {

        stopPlayback();

        const artist = $("map-artist-filter").value;
        const year = $("map-year-filter").value;
        const mode = $("map-mode").value;

        performances = allPerformances.filter(p => {

            if (artist && p.artist !== artist)
                return false;

            if (year && p.date.slice(0, 4) !== year)
                return false;

            if (mode === "upcoming" &&
                !(p.status === "scheduled" &&
                  p.date >= today()))
                return false;

            if (mode === "completed" &&
                p.status !== "completed")
                return false;

            return true;
        });

        currentIndex = 0;

        markers.clearLayers();
        routes.clearLayers();
        activeLayer.clearLayers();

        updateStatistics();

        $("journey-prev").disabled =
            performances.length < 2;

        $("journey-next").disabled =
            performances.length < 2;

        $("journey-play").disabled =
            performances.length < 2;

        $("journey-overview").disabled =
            performances.length === 0;

        if (!performances.length) {

            clearDetails();

            message.textContent =
                "No mapped engagements match this selection.";

            return;
        }

        message.textContent =
            performances.length +
            " mapped engagement" +
            (performances.length === 1 ? "" : "s");

        drawMarkers();
        showOverview();
        selectDestination(0, false);

        if (!reducedMotion) {
            startPlayback();
        }
    }

    $("journey-play").addEventListener("click", () => {

        if (playing) {
            stopPlayback();
        } else {
            startPlayback();
        }
    });

    $("journey-prev").addEventListener("click", () => {
        stopPlayback();
        selectDestination(currentIndex - 1);
    });

    $("journey-next").addEventListener("click", () => {
        stopPlayback();
        selectDestination(currentIndex + 1);
    });

    $("journey-overview").addEventListener("click", () => {
        stopPlayback();
        showOverview();
    });

    [
        "map-artist-filter",
        "map-year-filter",
        "map-mode"
    ].forEach(id => {
        $(id).addEventListener("change", applyFilters);
    });

    map.on("dragstart", stopPlayback);

    document.addEventListener("visibilitychange", () => {
        if (document.hidden) stopPlayback();
    });

    window.addEventListener("pagehide", stopPlayback);

    try {

        const response = await fetch(
            "data/performances.json",
            { cache: "no-cache" }
        );

        if (!response.ok) {
            throw new Error("Unable to load performance data");
        }

        const data = await response.json();

        if (!Array.isArray(data)) {
            throw new Error("Invalid performance data");
        }

        allPerformances = data
            .filter(p => p.status !== "cancelled")
            .filter(hasCoordinates)
            .sort((a, b) => a.date.localeCompare(b.date));

        populateFilter(
            $("map-artist-filter"),
            allPerformances.map(p => p.artist)
        );

        populateFilter(
            $("map-year-filter"),
            allPerformances.map(p => p.date.slice(0, 4))
        );

        applyFilters();

    } catch (error) {

        console.error(error);

        message.textContent =
            "Unable to load the tour journey. " +
            "Please try again later.";
    }

});
