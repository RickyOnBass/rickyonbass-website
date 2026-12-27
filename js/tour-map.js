// RickyOnBass — Animated Tour Map
// Version 0.4.4

document.addEventListener("DOMContentLoaded", async () => {
    const $ = id => document.getElementById(id);
    const reducedMotion = window.matchMedia(
        "(prefers-reduced-motion: reduce)"
    ).matches;
    const { simplifyRoute, travelDirection } =
        window.RobTravelGeometry;
    const message = $("map-message");
    let allPerformances = [];
    let allSegments = [];
    let performances = [];
    let segments = [];
    let performanceById = new Map();
    let currentIndex = -1;
    let playing = false;
    let timer = null;
    let animationFrame = null;
    let currentAnimation = null;
    let cameraCancel = null;
    let segmentCompleted = false;

    if (typeof L === "undefined") {
        message.textContent = "Map library unavailable. Please refresh the page.";
        return;
    }

    const map = L.map("tour-map", {
        scrollWheelZoom: false,
        zoomControl: true,
        worldCopyJump: true
    }).setView([39.5, -98.35], 4);

    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        attribution:
            '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
        maxZoom: 19,
        className: "dark-map-tiles"
    }).addTo(map);

    const markers = L.layerGroup().addTo(map);
    const homeLayer = L.layerGroup().addTo(map);
    const routes = L.layerGroup().addTo(map);
    const activeLayer = L.layerGroup().addTo(map);

    function coordinates(record) {
        return [record.latitude, record.longitude];
    }

    function hasCoordinates(record) {
        return Number.isFinite(record.latitude) &&
            Number.isFinite(record.longitude) &&
            Math.abs(record.latitude) <= 90 &&
            Math.abs(record.longitude) <= 180;
    }

    function validRoute(points) {
        return Array.isArray(points) && points.length > 1 &&
            points.every(point =>
                Array.isArray(point) && point.length === 2 &&
                Number.isFinite(point[0]) && Number.isFinite(point[1]) &&
                Math.abs(point[0]) <= 90 && Math.abs(point[1]) <= 180
            );
    }

    function today() {
        const date = new Date();
        return [
            date.getFullYear(),
            String(date.getMonth() + 1).padStart(2, "0"),
            String(date.getDate()).padStart(2, "0")
        ].join("-");
    }

    function unique(values) {
        return [...new Set(values.filter(Boolean))];
    }

    function populateFilter(element, values) {
        unique(values).sort().forEach(value => {
            const option = document.createElement("option");
            option.value = value;
            option.textContent = value;
            element.appendChild(option);
        });
    }

    function updateStatistics() {
        $("map-stat-shows").textContent = performances.length;
        $("map-stat-cities").textContent = unique(performances.map(p =>
            [p.city, p.state, p.country].join("|")
        )).length;
        $("map-stat-states").textContent = unique(performances.map(p =>
            [p.state, p.country].join("|")
        )).length;
        $("map-stat-countries").textContent =
            unique(performances.map(p => p.country)).length;
        $("map-stat-artists").textContent =
            unique(performances.map(p => p.artist)).length;
    }

    function clearTimer() {
        if (timer !== null) {
            clearTimeout(timer);
            timer = null;
        }
    }

    function cancelCameraWait() {
        if (cameraCancel) {
            cameraCancel();
            cameraCancel = null;
        }
    }

    function removeTraveler() {
        if (animationFrame !== null) {
            cancelAnimationFrame(animationFrame);
            animationFrame = null;
        }
        if (currentAnimation) {
            activeLayer.removeLayer(currentAnimation.marker);
            currentAnimation = null;
        }
    }

    function stopPlayback() {
        playing = false;
        clearTimer();
        cancelCameraWait();
        removeTraveler();
        map.stop();
        $("journey-play").textContent = "▶";
        $("journey-play").setAttribute("aria-label", "Play journey");
    }

    function pausePlayback() {
        playing = false;
        clearTimer();
        cancelCameraWait();
        map.stop();
        if (currentAnimation && animationFrame !== null) {
            currentAnimation.elapsed +=
                performance.now() - currentAnimation.startedAt;
            cancelAnimationFrame(animationFrame);
            animationFrame = null;
        }
        $("journey-play").textContent = "▶";
        $("journey-play").setAttribute("aria-label", "Play journey");
    }

    function locationBounds(segment) {
        const points = segment && validRoute(segment.routeCoordinates)
            ? segment.routeCoordinates
            : segment && segment.arrival
                ? [[segment.arrival.latitude, segment.arrival.longitude]]
                : [];
        return points;
    }

    function fitBounds(points, maxZoom) {
        if (!points.length) return;
        const size = map.getSize();
        const padding = Math.max(24, Math.min(70, Math.round(
            Math.min(size.x, size.y) * 0.12
        )));
        map.fitBounds(L.latLngBounds(points), {
            padding: [padding, padding],
            maxZoom,
            animate: !reducedMotion
        });
    }

    function showOverview() {
        if (!performances.length) return;
        map.stop();
        const points = performances.map(coordinates);
        const home = window.travelConfig.homeBase;
        points.push([home.latitude, home.longitude]);
        segments.forEach(segment => {
            if (segment.type === "travel" && validRoute(segment.routeCoordinates)) {
                points.push(...segment.routeCoordinates);
            }
        });
        fitBounds(points, window.travelConfig.zoom.national);
    }

    function createPopup(p) {
        const popup = document.createElement("div");
        const artist = document.createElement("strong");
        artist.textContent = p.artist;
        const event = document.createElement("p");
        event.textContent = p.event || p.venue;
        const location = document.createElement("p");
        location.textContent = [p.city, p.state].filter(Boolean).join(", ");
        const date = document.createElement("p");
        date.textContent = p.date;
        popup.append(artist, event, location, date);
        return popup;
    }

    function drawHomeMarker() {
        const home = window.travelConfig.homeBase;
        const icon = L.divIcon({
            className: "home-base-icon",
            html: `<svg viewBox="0 0 32 32" aria-hidden="true">
                <path d="M3 15 16 4l13 11h-4v13H7V15z"
                    fill="#D4AF37" stroke="#080808" stroke-width="2"/>
                <path d="M13 28v-9h6v9" fill="#080808"/>
            </svg>`,
            iconSize: [34, 34],
            iconAnchor: [17, 29]
        });
        L.marker([home.latitude, home.longitude], {
            icon,
            keyboard: false,
            zIndexOffset: 1500
        }).addTo(homeLayer).bindTooltip("Home Base", {
            permanent: true,
            direction: "top",
            offset: [0, -22],
            className: "home-base-tooltip"
        });
    }

    function drawMarkers() {
        markers.clearLayers();
        performances.forEach(p => {
            const marker = L.circleMarker(coordinates(p), {
                radius: 6,
                color: "#080808",
                weight: 2,
                fillColor: p.status === "completed" ? "#F5F1E8" : "#00B8C8",
                fillOpacity: 1
            }).addTo(markers);
            marker.bindPopup(createPopup(p));
            marker.on("click", () => {
                stopPlayback();
                const segmentIndex = segments.findIndex(segment =>
                    segment.type === "performance" &&
                    segment.performanceId === p.id
                );
                if (segmentIndex >= 0) activateSegment(segmentIndex, true, false);
            });
        });
    }

    function drawRoutes(activeIndex = -1) {
        routes.clearLayers();
        segments.forEach((segment, index) => {
            if (segment.type !== "travel" ||
                !validRoute(segment.routeCoordinates) ||
                index === activeIndex) return;
            const illustrative = segment.routeSource === "illustrative-fallback";
            L.polyline(segment.routeCoordinates, {
                color: "#D4AF37",
                weight: 2,
                opacity: 0.45,
                dashArray: segment.transportMode === "fly"
                    ? "7 8"
                    : illustrative ? "2 7" : null,
                interactive: false
            }).addTo(routes);
        });
    }

    function distanceMeters(a, b) {
        return L.latLng(a[0], a[1]).distanceTo(L.latLng(b[0], b[1]));
    }

    function routeDistance(points) {
        const cumulative = [0];
        for (let index = 1; index < points.length; index++) {
            cumulative.push(
                cumulative[index - 1] +
                distanceMeters(points[index - 1], points[index])
            );
        }
        return { cumulative, total: cumulative[cumulative.length - 1] };
    }

    function pointAtDistance(points, cumulative, distance) {
        let index = 1;
        while (index < cumulative.length - 1 && cumulative[index] < distance) {
            index++;
        }
        const sectionLength = cumulative[index] - cumulative[index - 1];
        const progress = sectionLength
            ? (distance - cumulative[index - 1]) / sectionLength
            : 0;
        const from = points[index - 1];
        const to = points[index];
        return {
            point: [
                from[0] + (to[0] - from[0]) * progress,
                from[1] + (to[1] - from[1]) * progress
            ],
            next: to
        };
    }

    function travelerIcon(segment) {
        if (segment.transportMode === "drive") {
            const direction = travelDirection(
                segment.departure.longitude,
                segment.arrival.longitude
            );
            const icon = L.divIcon({
                className: "travel-car-icon",
                html: `<div class="travel-car ${direction}">
                    <svg viewBox="0 0 48 32" width="36" height="24"
                         shape-rendering="geometricPrecision"
                         aria-hidden="true">
                        <circle cx="12.5" cy="21.5" r="5"
                            fill="#080808"/>
                        <circle cx="35.5" cy="21.5" r="5"
                            fill="#080808"/>
                        <path d="m3 19 2.2-6.1c.5-1.3 1.6-2.2 3-2.4l5.5-.8
                            4.1-5c.8-1 2-1.5 3.3-1.5h8.3c1.6 0 3.1.8
                            4 2.1l3.4 4.6 5.4 1.5c1.6.4 2.7 1.9
                            2.7 3.5V20H3z"
                            fill="#D4AF37" stroke="#080808"
                            stroke-width="1.4" stroke-linejoin="round"/>
                        <path d="m15 9.8 4-4.9h10.4c.8 0 1.5.4 2 1l2.8 3.9z"
                            fill="#181818" stroke="#080808"
                            stroke-width="0.8" stroke-linejoin="round"/>
                        <path d="M25 5v4.8" stroke="#D4AF37"
                            stroke-width="0.8"/>
                        <circle cx="12.5" cy="21.5" r="2.2"
                            fill="#E9C878" stroke="#080808"
                            stroke-width="0.8"/>
                        <circle cx="35.5" cy="21.5" r="2.2"
                            fill="#E9C878" stroke="#080808"
                            stroke-width="0.8"/>
                    </svg>
                </div>`,
                iconSize: [36, 28],
                iconAnchor: [18, 14]
            });
            return { icon };
        }
        const icon = L.divIcon({
            className: "travel-plane-icon",
            html: `<div class="travel-plane">
                <svg viewBox="0 0 24 24" width="32" height="32"
                     aria-hidden="true">
                    <path d="M21 16v-2l-8-5V3.5a1.5 1.5 0 0 0-3 0V9l-8 5v2
                        l8-2.5V19l-2 1.5V22l3.5-1 3.5 1v-1.5L13 19v-5.5z"
                        fill="#E9C878" stroke="#080808" stroke-width="0.6"/>
                </svg>
            </div>`,
            iconSize: [32, 32],
            iconAnchor: [16, 16]
        });
        return { icon };
    }

    function animateTravel(segment, onComplete) {
        const driving = segment.transportMode === "drive";
        const points = driving
            ? simplifyRoute(
                segment.routeCoordinates,
                window.travelConfig.animation.routeSimplificationToleranceMeters
            )
            : segment.routeCoordinates;
        const { cumulative, total } = routeDistance(points);
        const duration = reducedMotion
            ? 0
            : Number(segment.transportMode === "drive"
                ? window.travelConfig.animation.driveDuration
                : window.travelConfig.animation.flightDuration);
        if (!total || !duration) {
            onComplete();
            return;
        }

        const traveler = travelerIcon(segment);
        const marker = L.marker(points[0], {
            icon: traveler.icon,
            interactive: false,
            keyboard: false,
            zIndexOffset: 2000
        }).addTo(activeLayer);
        const markerElement = marker.getElement();
        const rotor = markerElement
            ? markerElement.querySelector(
                driving ? ".travel-car" : ".travel-plane"
            )
            : null;
        currentAnimation = {
            marker,
            rotor,
            points,
            cumulative,
            total,
            duration,
            elapsed: 0,
            startedAt: 0,
            onComplete,
            driving
        };
        resumeAnimation();
    }

    function resumeAnimation() {
        const animation = currentAnimation;
        if (!animation || animationFrame !== null) return;
        animation.startedAt = performance.now();
        function frame(time) {
            if (currentAnimation !== animation) return;
            const elapsed = animation.elapsed + time - animation.startedAt;
            const progress = Math.min(elapsed / animation.duration, 1);
            const easedProgress = animation.driving
                ? progress * progress * (3 - 2 * progress)
                : progress;
            const traveledDistance = animation.total * easedProgress;
            const current = pointAtDistance(
                animation.points,
                animation.cumulative,
                traveledDistance
            );
            animation.marker.setLatLng(current.point);
            if (progress < 1 && !animation.driving && animation.rotor) {
                const from = map.latLngToLayerPoint(current.point);
                const to = map.latLngToLayerPoint(current.next);
                const degrees = Math.atan2(
                    to.x - from.x, -(to.y - from.y)
                ) * 180 / Math.PI;
                animation.rotor.style.transform = `rotate(${degrees}deg)`;
            }
            if (progress < 1) {
                animationFrame = requestAnimationFrame(frame);
            } else {
                animationFrame = null;
                activeLayer.removeLayer(animation.marker);
                currentAnimation = null;
                animation.onComplete();
            }
        }
        animationFrame = requestAnimationFrame(frame);
    }

    function performanceStatus(p) {
        if (p.status === "completed") return "Completed engagement";
        return p.date >= today() ? "Upcoming engagement" : "Past scheduled date";
    }

    function updatePerformanceDetails(p) {
        const date = new Date(p.date + "T12:00:00Z");
        $("journey-day").textContent =
            String(date.getUTCDate()).padStart(2, "0");
        $("journey-month").textContent = date.toLocaleDateString("en-US", {
            month: "short",
            timeZone: "UTC"
        });
        $("journey-year").textContent = date.getUTCFullYear();
        $("journey-artist").textContent = p.artist || "—";
        $("journey-event").textContent = p.event || p.venue || "—";
        $("journey-venue").textContent = p.venue || "—";
        $("journey-location").textContent =
            [p.city, p.state, p.country].filter(Boolean).join(", ");
        $("journey-role").textContent =
            [p.role, p.type].filter(Boolean).join(" · ") || "—";
        $("journey-status").textContent = performanceStatus(p);
    }

    function updateCounter() {
        const completedPerformances = segments
            .slice(0, currentIndex + 1)
            .filter(segment => segment.type === "performance").length;
        const completedTravel = segments
            .slice(0, currentIndex + 1)
            .filter(segment => segment.type === "travel").length;
        $("journey-counter").textContent =
            `Performance ${String(completedPerformances).padStart(2, "0")} / ` +
            `${String(performances.length).padStart(2, "0")} · Travel ` +
            `${String(completedTravel).padStart(2, "0")} / ` +
            `${String(segments.filter(s => s.type === "travel").length).padStart(2, "0")}`;
        $("journey-progress-bar").style.width =
            segments.length ? `${((currentIndex + 1) / segments.length) * 100}%` : "0%";
    }

    function updateSegmentDetails(segment) {
        const p = performanceById.get(segment.performanceId);
        if (p) updatePerformanceDetails(p);

        const mode = segment.transportMode;
        if (segment.type === "performance") {
            $("journey-mode").textContent = "Performance";
            return;
        }
        const modeLabel = mode === "drive" ? "Driving" : "Flying";
        const fallback =
            segment.routeSource === "illustrative-fallback";
        $("journey-mode").textContent = fallback
            ? "Illustrative drive · routing unavailable"
            : segment.isReturnHome
                ? `${modeLabel} · Return home`
                : modeLabel;
        if (segment.isReturnHome) {
            $("journey-event").textContent = "Returning Home";
            $("journey-location").textContent =
                [segment.arrival.city, segment.arrival.state,
                    segment.arrival.country].filter(Boolean).join(", ");
            $("journey-status").textContent = "Returning Home";
        } else {
            $("journey-event").textContent =
                `Traveling to ${segment.arrival.city}`;
            $("journey-status").textContent = fallback
                ? "Illustrative fallback; this is not a road route."
                : `En route by ${mode}`;
        }
    }

    function zoomFor(segment) {
        const zoom = window.travelConfig.zoom;
        const start = segment.departure;
        const end = segment.arrival;
        const distance = segment.transportMode === "drive" &&
            validRoute(segment.routeCoordinates)
            ? routeDistance(segment.routeCoordinates).total / 1000
            : distanceMeters(
                [start.latitude, start.longitude],
                [end.latitude, end.longitude]
            ) / 1000;
        if (segment.transportMode === "drive") {
            return distance <= 150 ? zoom.local : zoom.regional;
        }
        const normalizeCountry = country => {
            const value = String(country || "").trim().toLowerCase();
            return ["us", "usa", "united states", "united states of america"]
                .includes(value) ? "usa" : value;
        };
        return normalizeCountry(start.country) === normalizeCountry(end.country)
            ? zoom.national
            : zoom.international;
    }

    function prepareCamera(segment, callback) {
        cancelCameraWait();
        const points = locationBounds(segment);
        if (!points.length) {
            callback();
            return;
        }
        let settled = false;
        const finish = () => {
            if (settled) return;
            settled = true;
            clearTimer();
            map.off("moveend", finish);
            cameraCancel = null;
            callback();
        };
        cameraCancel = () => map.off("moveend", finish);
        map.once("moveend", finish);
        timer = setTimeout(finish, reducedMotion ? 0 : 1800);
        fitBounds(points, zoomFor(segment));
    }

    function scheduleAdvance(delay) {
        clearTimer();
        if (!playing) return;
        timer = setTimeout(() => {
            timer = null;
            activateSegment(currentIndex + 1, true, true);
        }, delay);
    }

    function finishSegment(segment) {
        segmentCompleted = true;
        if (!playing) return;
        const pause = segment.isReturnHome
            ? window.travelConfig.animation.homePause
            : segment.type === "performance"
                ? window.travelConfig.animation.destinationPause
                : 0;
        scheduleAdvance(pause);
    }

    function activateSegment(index, moveCamera, animate) {
        if (!segments.length) return;
        clearTimer();
        cancelCameraWait();
        removeTraveler();
        currentIndex = (index + segments.length) % segments.length;
        segmentCompleted = false;
        const segment = segments[currentIndex];
        activeLayer.clearLayers();
        updateSegmentDetails(segment);
        updateCounter();
        drawRoutes(currentIndex);

        if (segment.type === "travel" && validRoute(segment.routeCoordinates)) {
            L.polyline(segment.routeCoordinates, {
                color: "#D4AF37",
                weight: 4,
                opacity: 0.95,
                dashArray: segment.transportMode === "fly"
                    ? "7 8"
                    : segment.routeSource === "illustrative-fallback" ? "2 7" : null,
                interactive: false
            }).addTo(activeLayer);
        }

        const destination = segment.arrival;
        const activeIcon = L.divIcon({
            className: "active-city-icon",
            html: '<span class="city-pulse"></span><span class="city-center"></span>',
            iconSize: [32, 32],
            iconAnchor: [16, 16]
        });
        L.marker([destination.latitude, destination.longitude], {
            icon: activeIcon,
            interactive: false,
            zIndexOffset: 1000
        }).addTo(activeLayer);

        const begin = () => {
            if (segment.type === "travel" && animate) {
                animateTravel(segment, () => finishSegment(segment));
            } else {
                finishSegment(segment);
            }
        };
        if (moveCamera) prepareCamera(segment, begin);
        else begin();
    }

    function startPlayback() {
        if (segments.length < 2) return;
        playing = true;
        $("journey-play").textContent = "Ⅱ";
        $("journey-play").setAttribute("aria-label", "Pause journey");
        if (currentAnimation) {
            resumeAnimation();
        } else if (segmentCompleted) {
            activateSegment(currentIndex + 1, true, true);
        } else {
            activateSegment(currentIndex < 0 ? 0 : currentIndex, true, true);
        }
    }

    function clearDetails() {
        [
            "journey-day", "journey-month", "journey-year", "journey-artist",
            "journey-event", "journey-venue", "journey-location",
            "journey-role", "journey-status", "journey-mode"
        ].forEach(id => { $(id).textContent = "—"; });
        $("journey-counter").textContent =
            `Performance 00 / 00 · Travel 00 / 00`;
        $("journey-progress-bar").style.width = "0%";
    }

    function filteredSegments(selectedPerformances) {
        const selectedIds = new Set(selectedPerformances.map(p => p.id));
        return allSegments.filter(segment => {
            if (segment.type === "performance") {
                return selectedIds.has(segment.performanceId);
            }
            if (segment.type !== "travel" ||
                !selectedIds.has(segment.performanceId)) return false;
            return segment.isReturnHome ||
                !segment.fromPerformanceId ||
                selectedIds.has(segment.fromPerformanceId);
        });
    }

    function applyFilters() {
        stopPlayback();
        const artist = $("map-artist-filter").value;
        const year = $("map-year-filter").value;
        const view = $("map-mode").value;
        performances = allPerformances.filter(p => {
            if (artist && p.artist !== artist) return false;
            if (year && p.date.slice(0, 4) !== year) return false;
            if (view === "upcoming" &&
                !(p.status === "scheduled" && p.date >= today())) return false;
            if (view === "completed" && p.status !== "completed") return false;
            return true;
        });
        segments = filteredSegments(performances);
        currentIndex = -1;
        segmentCompleted = false;
        markers.clearLayers();
        routes.clearLayers();
        activeLayer.clearLayers();
        updateStatistics();
        $("journey-prev").disabled = segments.length < 2;
        $("journey-next").disabled = segments.length < 2;
        $("journey-play").disabled = segments.length < 2;
        $("journey-overview").disabled = performances.length === 0;
        if (!performances.length) {
            clearDetails();
            message.textContent = "No mapped engagements match this selection.";
            return;
        }
        drawMarkers();
        drawRoutes();
        showOverview();
        const travelCount = segments.filter(s => s.type === "travel").length;
        message.textContent =
            `${performances.length} mapped engagement${performances.length === 1 ? "" : "s"} · ` +
            `${travelCount} travel leg${travelCount === 1 ? "" : "s"}`;
        if (segments.length && !reducedMotion) {
            startPlayback();
        } else if (segments.length) {
            activateSegment(0, false, false);
            segmentCompleted = false;
        } else {
            clearDetails();
        }
    }

    $("journey-play").addEventListener("click", () => {
        if (playing || currentAnimation) pausePlayback();
        else startPlayback();
    });
    $("journey-prev").addEventListener("click", () => {
        stopPlayback();
        activateSegment(currentIndex - 1, true, true);
    });
    $("journey-next").addEventListener("click", () => {
        stopPlayback();
        activateSegment(currentIndex + 1, true, true);
    });
    $("journey-overview").addEventListener("click", () => {
        stopPlayback();
        showOverview();
    });
    ["map-artist-filter", "map-year-filter", "map-mode"].forEach(id => {
        $(id).addEventListener("change", applyFilters);
    });
    map.on("dragstart", stopPlayback);
    document.addEventListener("visibilitychange", () => {
        if (document.hidden) pausePlayback();
    });
    window.addEventListener("pagehide", stopPlayback);

    try {
        const [performanceResponse, journeyResponse, configResponse] =
            await Promise.all([
                fetch("data/performances.json", { cache: "no-cache" }),
                fetch("data/journeys.json", { cache: "no-cache" }),
                fetch("data/travel-config.json", { cache: "no-cache" })
            ]);
        if (!performanceResponse.ok || !journeyResponse.ok || !configResponse.ok) {
            throw new Error("Unable to load performance, itinerary, or travel configuration data");
        }
        const [performanceData, journeyData, travelConfig] = await Promise.all([
            performanceResponse.json(),
            journeyResponse.json(),
            configResponse.json()
        ]);
        if (!Array.isArray(performanceData) || !Array.isArray(journeyData) ||
            !travelConfig.homeBase || !travelConfig.animation || !travelConfig.zoom) {
            throw new Error("Invalid performance, itinerary, or travel configuration data");
        }
        window.travelConfig = travelConfig;
        allPerformances = performanceData
            .filter(p => p.status !== "cancelled")
            .filter(hasCoordinates)
            .sort((a, b) => a.date.localeCompare(b.date));
        performanceById = new Map(allPerformances.map(p => [p.id, p]));
        allSegments = journeyData.filter(segment =>
            (segment.type === "performance" &&
                performanceById.has(segment.performanceId)) ||
            (segment.type === "travel" &&
                performanceById.has(segment.performanceId) &&
                validRoute(segment.routeCoordinates))
        );
        populateFilter($("map-artist-filter"), allPerformances.map(p => p.artist));
        populateFilter($("map-year-filter"), allPerformances.map(p => p.date.slice(0, 4)));
        drawHomeMarker();
        applyFilters();
    } catch (error) {
        console.error(error);
        message.textContent =
            "Unable to load the tour journey. Please try again later.";
    }
});
