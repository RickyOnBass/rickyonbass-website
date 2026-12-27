
// RickyOnBass — Dynamic Tour Schedule
// Version 0.3.0

document.addEventListener("DOMContentLoaded", async () => {

    const list = document.getElementById("performance-list");
    const count = document.getElementById("tour-result-count");

    const artistFilter = document.getElementById("artist-filter");
    const yearFilter = document.getElementById("year-filter");
    const typeFilter = document.getElementById("type-filter");

    let performances = [];
    let currentView = "upcoming";

    function localDateString() {
        const now = new Date();

        return [
            now.getFullYear(),
            String(now.getMonth() + 1).padStart(2, "0"),
            String(now.getDate()).padStart(2, "0")
        ].join("-");
    }

    function isUpcoming(p) {
        return p.status === "scheduled" &&
               p.date >= localDateString();
    }

    function isPast(p) {
        return p.status === "completed" ||
               p.date < localDateString();
    }

    function unique(values) {
        return [...new Set(values.filter(Boolean))];
    }

    function setStat(id, value) {
        document.getElementById(id).textContent = value;
    }

    function updateStats() {

        setStat(
            "stat-upcoming",
            performances.filter(isUpcoming).length
        );

        setStat(
            "stat-completed",
            performances.filter(
                p => p.status === "completed"
            ).length
        );

        setStat(
            "stat-cities",
            unique(performances.map(
                p => [p.city, p.state, p.country].join("|")
            )).length
        );

        setStat(
            "stat-states",
            unique(performances.map(
                p => [p.state, p.country].join("|")
            )).length
        );

        setStat(
            "stat-countries",
            unique(performances.map(p => p.country)).length
        );

        setStat(
            "stat-artists",
            unique(performances.map(p => p.artist)).length
        );
    }

    function populateFilter(element, values) {

        unique(values).sort().forEach(value => {

            const option = document.createElement("option");

            option.value = value;
            option.textContent = value;

            element.appendChild(option);

        });
    }

    function makeElement(tag, className, text) {

        const element = document.createElement(tag);

        element.className = className;

        if (text !== undefined) {
            element.textContent = text;
        }

        return element;
    }

    function createPerformanceCard(p) {

        const card = makeElement("article", "performance-card");

        const date = new Date(p.date + "T12:00:00Z");

        const dateBox = makeElement("div", "performance-date");

        dateBox.append(
            makeElement(
                "span",
                "performance-month",
                date.toLocaleDateString("en-US", {
                    month: "short",
                    timeZone: "UTC"
                })
            ),
            makeElement(
                "strong",
                "performance-day",
                String(date.getUTCDate()).padStart(2, "0")
            ),
            makeElement(
                "span",
                "performance-year",
                String(date.getUTCFullYear())
            )
        );

        const details = makeElement(
            "div",
            "performance-details"
        );

        details.append(
            makeElement(
                "p",
                "performance-artist",
                p.artist
            ),
            makeElement(
                "h3",
                "performance-event",
                p.event || p.venue
            ),
            makeElement(
                "p",
                "performance-venue",
                p.venue
            ),
            makeElement(
                "p",
                "performance-location",
                [p.city, p.state, p.country]
                    .filter(Boolean).join(", ")
            ),
            makeElement(
                "p",
                "performance-role",
                p.role
            )
        );

        const meta = makeElement(
            "div",
            "performance-meta"
        );

        meta.appendChild(
            makeElement(
                "span",
                "performance-type",
                p.type
            )
        );

        if (p.status === "completed") {

            meta.appendChild(
                makeElement(
                    "span",
                    "performance-status completed",
                    "Completed"
                )
            );

        } else if (isUpcoming(p)) {

            meta.appendChild(
                makeElement(
                    "span",
                    "performance-status scheduled",
                    "Upcoming"
                )
            );

        } else {

            meta.appendChild(
                makeElement(
                    "span",
                    "performance-status",
                    "Past date"
                )
            );

        }

        if (p.eventUrl) {

            try {

                const url = new URL(p.eventUrl);

                if (["https:", "http:"].includes(url.protocol)) {

                    const link = makeElement(
                        "a",
                        "performance-link",
                        "Event Info"
                    );

                    link.href = url.href;
                    link.target = "_blank";
                    link.rel = "noopener noreferrer";

                    meta.appendChild(link);
                }

            } catch {
                // Ignore invalid optional event URLs.
            }
        }

        card.append(dateBox, details, meta);

        return card;
    }

    function renderPerformances() {

        let filtered = performances.filter(p => {

            if (currentView === "upcoming" &&
                !isUpcoming(p)) return false;

            if (currentView === "past" &&
                !isPast(p)) return false;

            if (artistFilter.value &&
                p.artist !== artistFilter.value) return false;

            if (yearFilter.value &&
                p.date.slice(0, 4) !== yearFilter.value) {
                return false;
            }

            if (typeFilter.value &&
                p.type !== typeFilter.value) return false;

            return true;
        });

        filtered.sort((a, b) => {

            return currentView === "past"
                ? b.date.localeCompare(a.date)
                : a.date.localeCompare(b.date);

        });

        list.replaceChildren();

        count.textContent =
            `${filtered.length} performance` +
            (filtered.length === 1 ? "" : "s");

        if (!filtered.length) {

            list.appendChild(
                makeElement(
                    "div",
                    "tour-empty",
                    "No performances match this selection."
                )
            );

            return;
        }

        filtered.forEach(p => {
            list.appendChild(createPerformanceCard(p));
        });
    }

    document.querySelectorAll(".tour-tab").forEach(button => {

        button.addEventListener("click", () => {

            currentView = button.dataset.view;

            document.querySelectorAll(".tour-tab")
                .forEach(tab => {

                    const active = tab === button;

                    tab.classList.toggle("active", active);

                    tab.setAttribute(
                        "aria-pressed",
                        String(active)
                    );

                });

            renderPerformances();

        });

    });

    [artistFilter, yearFilter, typeFilter].forEach(filter => {

        filter.addEventListener("change", renderPerformances);

    });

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

        performances = data.filter(p =>
            p.status !== "cancelled"
        );

        updateStats();

        populateFilter(
            artistFilter,
            performances.map(p => p.artist)
        );

        populateFilter(
            yearFilter,
            performances.map(p => p.date.slice(0, 4))
        );

        populateFilter(
            typeFilter,
            performances.map(p => p.type)
        );

        renderPerformances();

    } catch (error) {

        console.error(error);

        count.textContent = "Performance schedule unavailable.";

        list.replaceChildren(
            makeElement(
                "div",
                "tour-empty",
                "Unable to load performances. Please try again later."
            )
        );
    }

});
