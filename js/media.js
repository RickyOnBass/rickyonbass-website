const MediaPortfolio = (() => {
    "use strict";

    const CATEGORIES = [
        "Touring",
        "Studio",
        "Worship",
        "Bass Sessions",
        "Behind the Scenes"
    ];
    const PHOTO_CATEGORIES = [
        "Touring",
        "Live",
        "Worship",
        "Portraits",
        "Behind the Scenes"
    ];
    const SVG_NS = "http://www.w3.org/2000/svg";
    const INSTAGRAM_HOSTS = new Set(["instagram.com", "www.instagram.com"]);
    const YOUTUBE_HOSTS = new Set([
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "youtu.be",
        "www.youtube-nocookie.com"
    ]);
    const LISTENING_HOSTS = new Set([
        "open.spotify.com",
        "spotify.link",
        "music.apple.com",
        ...YOUTUBE_HOSTS
    ]);

    function isRecord(value) {
        return value !== null && typeof value === "object" && !Array.isArray(value);
    }

    function cleanText(value) {
        return typeof value === "string" ? value.trim() : "";
    }

    function secureUrl(value, allowedHosts) {
        if (typeof value !== "string" || value.length > 2048) {
            return null;
        }

        try {
            const url = new URL(value);
            if (url.protocol !== "https:" ||
                !allowedHosts.has(url.hostname.toLowerCase()) ||
                url.username ||
                url.password) {
                return null;
            }
            return url;
        } catch {
            return null;
        }
    }

    function youtubeId(url) {
        let id = "";
        if (url.hostname === "youtu.be") {
            id = url.pathname.split("/").filter(Boolean)[0] || "";
        } else if (url.pathname === "/watch") {
            id = url.searchParams.get("v") || "";
        } else {
            const match = url.pathname.match(/^\/(?:embed|shorts|live)\/([^/]+)/);
            id = match ? match[1] : "";
        }
        return /^[A-Za-z0-9_-]{11}$/.test(id) ? id : null;
    }

    function instagramPostPath(url) {
        const match = url.pathname.match(/^\/(reel|p|tv)\/([A-Za-z0-9_-]+)\/?$/);
        return match ? `/${match[1]}/${match[2]}` : null;
    }

    function videoDescriptor(item, defaultCategory = "") {
        if (!isRecord(item)) {
            return null;
        }

        const title = cleanText(item.title);
        const category = defaultCategory || cleanText(item.category);
        const platform = cleanText(item.platform).toLowerCase();
        if (!title || (!defaultCategory && !CATEGORIES.includes(category))) {
            return null;
        }

        if (platform === "youtube") {
            const url = secureUrl(item.url, YOUTUBE_HOSTS);
            const id = url ? youtubeId(url) : null;
            if (!url || !id) {
                return null;
            }
            return {
                title,
                category,
                platform,
                url: url.href,
                embedUrl: `https://www.youtube-nocookie.com/embed/${id}?rel=0`
            };
        }

        if (platform === "instagram") {
            const url = secureUrl(item.url, INSTAGRAM_HOSTS);
            const path = url ? instagramPostPath(url) : null;
            if (!url || !path) {
                return null;
            }
            return {
                title,
                category,
                platform,
                url: url.href,
                embedUrl: `https://www.instagram.com${path}/embed`
            };
        }

        return null;
    }

    function localImagePath(value) {
        if (typeof value !== "string" ||
            !value.startsWith("assets/images/media/") ||
            value.includes("\\") ||
            value.includes("%") ||
            value.split("/").some(part => part === "." || part === "..") ||
            !/^assets\/images\/media\/[A-Za-z0-9._/-]+\.(?:avif|jpe?g|png|webp)$/i.test(value)) {
            return null;
        }
        return value;
    }

    function photoDescriptor(photo) {
        if (!isRecord(photo)) {
            return null;
        }
        const position = cleanText(photo.objectPosition);
        if (!cleanText(photo.id) ||
            !localImagePath(photo.src) ||
            !cleanText(photo.title) ||
            !PHOTO_CATEGORIES.includes(photo.category) ||
            !cleanText(photo.alt) ||
            !Number.isInteger(photo.order) ||
            photo.order < 1 ||
            ![1, 2].includes(photo.desktopSpan) ||
            ![1, 2].includes(photo.mobileSpan) ||
            !/^\d+(?:\.\d+)?%\s+\d+(?:\.\d+)?%$/.test(position) ||
            (photo.photographerCredit !== undefined &&
                typeof photo.photographerCredit !== "string")) {
            return null;
        }
        return {
            id: cleanText(photo.id),
            src: photo.src,
            title: cleanText(photo.title),
            category: photo.category,
            alt: cleanText(photo.alt),
            order: photo.order,
            desktopSpan: photo.desktopSpan,
            mobileSpan: photo.mobileSpan,
            objectPosition: position,
            photographerCredit: cleanText(photo.photographerCredit)
        };
    }

    function validInstagramProfile(value) {
        const url = secureUrl(value, INSTAGRAM_HOSTS);
        if (!url || !/^\/[A-Za-z0-9._]+\/?$/.test(url.pathname)) {
            return null;
        }
        return url;
    }

    function validListeningLink(item) {
        if (!isRecord(item) || item.verified !== true || !cleanText(item.label)) {
            return null;
        }
        const url = secureUrl(item.url, LISTENING_HOSTS);
        return url ? { label: cleanText(item.label), url: url.href } : null;
    }

    function validateMediaData(data) {
        if (!isRecord(data) ||
            !isRecord(data.socialLinks) ||
            !(data.featuredVideo === null || isRecord(data.featuredVideo)) ||
            !Array.isArray(data.videos) ||
            !Array.isArray(data.recordings) ||
            !Array.isArray(data.photos)) {
            throw new TypeError("Media database has an invalid structure.");
        }
    }

    function element(document, tag, className, text) {
        const node = document.createElement(tag);
        if (className) {
            node.className = className;
        }
        if (text !== undefined) {
            node.textContent = text;
        }
        return node;
    }

    function svgElement(document, tag, attributes = {}) {
        const node = document.createElementNS(SVG_NS, tag);
        for (const [name, value] of Object.entries(attributes)) {
            node.setAttribute(name, value);
        }
        return node;
    }

    function instagramIcon(document) {
        const svg = svgElement(document, "svg", {
            viewBox: "0 0 24 24",
            "aria-hidden": "true",
            focusable: "false"
        });
        svg.append(
            svgElement(document, "rect", {
                x: "3",
                y: "3",
                width: "18",
                height: "18",
                rx: "5",
                fill: "none",
                stroke: "currentColor",
                "stroke-width": "1.8"
            }),
            svgElement(document, "circle", {
                cx: "12",
                cy: "12",
                r: "4",
                fill: "none",
                stroke: "currentColor",
                "stroke-width": "1.8"
            }),
            svgElement(document, "circle", {
                cx: "17.5",
                cy: "6.7",
                r: "1.1",
                fill: "currentColor"
            })
        );
        return svg;
    }

    function recordIcon(document) {
        const svg = svgElement(document, "svg", {
            viewBox: "0 0 120 120",
            "aria-hidden": "true",
            focusable: "false"
        });
        svg.append(
            svgElement(document, "circle", {
                cx: "60",
                cy: "60",
                r: "54",
                fill: "#D4AF37"
            }),
            svgElement(document, "circle", {
                cx: "60",
                cy: "60",
                r: "42",
                fill: "none",
                stroke: "#181818",
                "stroke-opacity": "0.55",
                "stroke-width": "2"
            }),
            svgElement(document, "circle", {
                cx: "60",
                cy: "60",
                r: "30",
                fill: "none",
                stroke: "#181818",
                "stroke-opacity": "0.55",
                "stroke-width": "2"
            }),
            svgElement(document, "circle", {
                cx: "60",
                cy: "60",
                r: "11",
                fill: "#181818"
            }),
            svgElement(document, "circle", {
                cx: "60",
                cy: "60",
                r: "3",
                fill: "#E9C878"
            })
        );
        return svg;
    }

    function externalLink(document, href, label, className = "media-direct-link") {
        const link = element(document, "a", className, label);
        link.href = href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        return link;
    }

    function videoCard(document, descriptor) {
        const card = element(document, "article", "media-card");
        const frame = element(document, "div", "media-video-frame");
        const loadButton = element(
            document,
            "button",
            "media-video-load",
            descriptor.platform === "instagram"
                ? "Load Instagram embed"
                : "Load video"
        );
        loadButton.type = "button";
        loadButton.setAttribute("aria-label", `Load ${descriptor.title}`);
        loadButton.addEventListener("click", () => {
            const iframe = element(document, "iframe", "media-video-embed");
            iframe.src = descriptor.embedUrl;
            iframe.title = descriptor.title;
            iframe.loading = "lazy";
            iframe.referrerPolicy = "strict-origin-when-cross-origin";
            iframe.allowFullscreen = true;
            if (descriptor.platform === "youtube") {
                iframe.allow = "encrypted-media; picture-in-picture; web-share";
            }
            frame.replaceChildren(iframe);
        });
        frame.appendChild(loadButton);

        const heading = element(document, "h4", "media-card-title", descriptor.title);
        const fallback = externalLink(
            document,
            descriptor.url,
            descriptor.platform === "instagram"
                ? "View on Instagram"
                : "Watch on YouTube"
        );
        card.append(frame, heading, fallback);
        return card;
    }

    function recordingCard(document, recording, onInvalid) {
        if (!isRecord(recording) ||
            !cleanText(recording.album) ||
            !cleanText(recording.artist) ||
            !cleanText(recording.role)) {
            onInvalid();
            return null;
        }

        const card = element(document, "article", "media-recording-card");
        const artwork = element(document, "div", "media-record-artwork");
        if (recording.artwork === null || recording.artwork === undefined) {
            artwork.appendChild(recordIcon(document));
        } else {
            const path = localImagePath(recording.artwork);
            if (path) {
                const image = element(document, "img", "media-record-image");
                image.src = path;
                image.alt = `Album artwork for ${cleanText(recording.album)}`;
                image.loading = "lazy";
                image.decoding = "async";
                artwork.appendChild(image);
            } else {
                onInvalid();
                artwork.appendChild(recordIcon(document));
            }
        }

        const details = element(document, "div", "media-record-details");
        details.append(
            element(document, "p", "media-record-label", "Album"),
            element(document, "h3", "", cleanText(recording.album)),
            element(document, "p", "media-record-artist", cleanText(recording.artist)),
            element(document, "p", "media-record-role", cleanText(recording.role))
        );

        if (recording.featuredSong !== null &&
            recording.featuredSong !== undefined) {
            const song = recording.featuredSong;
            if (isRecord(song) && cleanText(song.title) && cleanText(song.artist)) {
                const credit = element(document, "p", "media-record-song");
                credit.append(
                    element(document, "strong", "", `Includes "${cleanText(song.title)}"`),
                    document.createTextNode(` featuring ${cleanText(song.artist)}`)
                );
                details.appendChild(credit);
            } else {
                onInvalid();
            }
        }

        const links = Array.isArray(recording.listeningLinks)
            ? recording.listeningLinks
            : [];
        const verifiedLinks = links.map(validListeningLink).filter(Boolean);
        if (verifiedLinks.length) {
            const actions = element(document, "div", "media-record-links");
            for (const link of verifiedLinks) {
                actions.appendChild(
                    externalLink(document, link.url, `Listen: ${link.label}`, "button button-outline")
                );
            }
            details.appendChild(actions);
        }

        card.append(artwork, details);
        return card;
    }

    function photoCard(document, photo, index, onOpen) {
        const figure = element(document, "figure", "media-photo-card");
        const button = element(document, "button", "media-photo-button");
        button.type = "button";
        button.setAttribute("aria-label", `Open photo: ${photo.title}`);
        const image = element(document, "img", "media-photo-image");
        image.src = photo.src;
        image.alt = photo.alt;
        image.loading = index < 4 ? "eager" : "lazy";
        image.decoding = "async";
        if (index === 0) {
            image.fetchPriority = "high";
        }
        image.style.setProperty("--photo-position", photo.objectPosition);
        figure.style.setProperty("--desktop-span", photo.desktopSpan);
        figure.style.setProperty("--mobile-span", photo.mobileSpan);
        button.appendChild(image);
        button.addEventListener("click", () => onOpen(index));
        figure.appendChild(button);
        return figure;
    }

    function requiredElement(document, id) {
        const node = document.getElementById(id);
        if (!node) {
            throw new Error(`Media page is missing #${id}.`);
        }
        return node;
    }

    function renderMedia(data, document) {
        validateMediaData(data);

        const featuredSection = requiredElement(document, "featured-video");
        const featuredContent = requiredElement(document, "featured-video-content");
        const videosSection = requiredElement(document, "performance-videos");
        const videoCategories = requiredElement(document, "video-categories");
        const instagramSection = requiredElement(document, "instagram-section");
        const instagramProfile = requiredElement(document, "instagram-profile");
        const recordingsSection = requiredElement(document, "recordings-section");
        const recordingsList = requiredElement(document, "recordings-list");
        const gallerySection = requiredElement(document, "photo-gallery");
        const galleryFilters = requiredElement(document, "photo-gallery-filters");
        const galleryGrid = requiredElement(document, "photo-gallery-grid");
        const notice = requiredElement(document, "media-notice");
        const dialog = requiredElement(document, "photo-dialog");
        const dialogImage = requiredElement(document, "photo-dialog-image");
        const dialogCaption = requiredElement(document, "photo-dialog-caption");
        const dialogCounter = requiredElement(document, "photo-dialog-counter");
        const dialogClose = requiredElement(document, "photo-dialog-close");
        const dialogPrevious = requiredElement(document, "photo-dialog-previous");
        const dialogNext = requiredElement(document, "photo-dialog-next");

        for (const node of [
            featuredContent,
            videoCategories,
            instagramProfile,
            recordingsList,
            galleryFilters,
            galleryGrid
        ]) {
            node.replaceChildren();
        }
        for (const section of [
            featuredSection,
            videosSection,
            instagramSection,
            recordingsSection,
            gallerySection,
            notice
        ]) {
            section.hidden = true;
        }

        let invalidItems = 0;
        const invalid = () => {
            invalidItems += 1;
        };

        if (data.featuredVideo !== null) {
            const featured = videoDescriptor(data.featuredVideo, "Featured Performance");
            if (featured) {
                featuredContent.appendChild(videoCard(document, featured));
                featuredSection.hidden = false;
            } else {
                invalid();
            }
        }

        const videosByCategory = new Map();
        for (const video of data.videos) {
            const descriptor = videoDescriptor(video);
            if (!descriptor) {
                invalid();
                continue;
            }
            if (!videosByCategory.has(descriptor.category)) {
                videosByCategory.set(descriptor.category, []);
            }
            videosByCategory.get(descriptor.category).push(descriptor);
        }

        for (const category of CATEGORIES) {
            const videos = videosByCategory.get(category) || [];
            if (!videos.length) {
                continue;
            }
            const group = element(document, "section", "media-category");
            const heading = element(document, "h3", "media-category-title", category);
            const grid = element(document, "div", "media-grid");
            for (const video of videos) {
                grid.appendChild(videoCard(document, video));
            }
            group.append(heading, grid);
            videoCategories.appendChild(group);
        }
        videosSection.hidden = videoCategories.children.length === 0;

        const instagram = data.socialLinks.instagram;
        if (instagram !== null && instagram !== undefined) {
            const profileUrl = isRecord(instagram)
                ? validInstagramProfile(instagram.url)
                : null;
            const handle = isRecord(instagram) ? cleanText(instagram.handle) : "";
            if (profileUrl && handle) {
                const card = element(document, "a", "media-instagram-card");
                card.href = profileUrl.href;
                card.target = "_blank";
                card.rel = "noopener noreferrer";
                card.append(
                    instagramIcon(document),
                    element(document, "span", "media-instagram-copy", "Follow on Instagram"),
                    element(document, "strong", "media-instagram-handle", handle)
                );
                instagramProfile.appendChild(card);
                instagramSection.hidden = false;
            } else {
                invalid();
            }
        }

        let recordingCount = 0;
        for (const recording of data.recordings) {
            const card = recordingCard(document, recording, invalid);
            if (card) {
                recordingsList.appendChild(card);
                recordingCount += 1;
            }
        }
        recordingsSection.hidden = recordingCount === 0;

        let activePhotos = [];
        let activePhotoIndex = 0;
        let returnFocusTarget = null;
        let previousBodyOverflow = "";
        let touchStart = null;

        const finishDialog = () => {
            if (document.body) {
                document.body.style.overflow = previousBodyOverflow;
            }
            if (returnFocusTarget && typeof returnFocusTarget.focus === "function") {
                returnFocusTarget.focus();
            }
            returnFocusTarget = null;
        };
        const closeDialog = () => {
            if (typeof dialog.close === "function") {
                dialog.close();
            } else {
                dialog.removeAttribute("open");
            }
            finishDialog();
        };
        const showPhoto = index => {
            if (!activePhotos.length) {
                return;
            }
            activePhotoIndex = (index + activePhotos.length) % activePhotos.length;
            const photo = activePhotos[activePhotoIndex];
            dialogImage.src = photo.src;
            dialogImage.alt = photo.alt;
            dialogImage.style.objectPosition = photo.objectPosition;
            dialogCaption.textContent = photo.photographerCredit
                ? `${photo.title} · Photo: ${photo.photographerCredit}`
                : photo.title;
            dialogCounter.textContent =
                `${activePhotoIndex + 1} / ${activePhotos.length}`;
            dialogPrevious.disabled = activePhotos.length < 2;
            dialogNext.disabled = activePhotos.length < 2;
        };
        const openPhoto = (index, photos) => {
            activePhotos = photos;
            returnFocusTarget = document.activeElement;
            previousBodyOverflow = document.body
                ? document.body.style.overflow
                : "";
            showPhoto(index);
            if (typeof dialog.showModal === "function") {
                dialog.showModal();
            } else {
                dialog.setAttribute("open", "");
                dialog.setAttribute("role", "dialog");
                dialog.setAttribute("aria-modal", "true");
            }
            if (document.body) {
                document.body.style.overflow = "hidden";
            }
            dialogClose.focus();
        };

        dialogClose.addEventListener("click", closeDialog);
        dialogPrevious.addEventListener("click", () => {
            showPhoto(activePhotoIndex - 1);
        });
        dialogNext.addEventListener("click", () => {
            showPhoto(activePhotoIndex + 1);
        });
        dialog.addEventListener("close", finishDialog);
        dialog.addEventListener("cancel", event => {
            event.preventDefault();
            closeDialog();
        });
        dialog.addEventListener("keydown", event => {
            if (event.key === "ArrowLeft") {
                event.preventDefault();
                showPhoto(activePhotoIndex - 1);
            } else if (event.key === "ArrowRight") {
                event.preventDefault();
                showPhoto(activePhotoIndex + 1);
            } else if (event.key === "Escape") {
                event.preventDefault();
                closeDialog();
            }
        });
        dialog.addEventListener("touchstart", event => {
            const touch = event.changedTouches && event.changedTouches[0];
            touchStart = touch ? { x: touch.clientX, y: touch.clientY } : null;
        }, { passive: true });
        dialog.addEventListener("touchend", event => {
            const touch = event.changedTouches && event.changedTouches[0];
            if (!touchStart || !touch) {
                return;
            }
            const deltaX = touch.clientX - touchStart.x;
            const deltaY = touch.clientY - touchStart.y;
            if (Math.abs(deltaX) > 50 && Math.abs(deltaX) > Math.abs(deltaY)) {
                showPhoto(activePhotoIndex + (deltaX < 0 ? 1 : -1));
            }
            touchStart = null;
        }, { passive: true });

        const photoIds = new Set();
        const photoPaths = new Set();
        const photoOrders = new Set();
        const photos = [];
        for (const entry of data.photos) {
            const photo = photoDescriptor(entry);
            if (!photo ||
                photoIds.has(photo.id) ||
                photoPaths.has(photo.src) ||
                photoOrders.has(photo.order)) {
                invalid();
                continue;
            }
            photoIds.add(photo.id);
            photoPaths.add(photo.src);
            photoOrders.add(photo.order);
            photos.push(photo);
        }
        photos.sort((first, second) => first.order - second.order);

        let selectedCategory = "All";
        const renderGallery = () => {
            const filteredPhotos = selectedCategory === "All"
                ? photos
                : photos.filter(photo => photo.category === selectedCategory);
            galleryGrid.replaceChildren();
            galleryGrid.setAttribute(
                "data-filtered",
                selectedCategory === "All" ? "false" : "true"
            );
            filteredPhotos.forEach((photo, index) => {
                galleryGrid.appendChild(
                    photoCard(
                        document,
                        photo,
                        index,
                        selectedIndex => openPhoto(selectedIndex, filteredPhotos)
                    )
                );
            });
            for (const filter of galleryFilters.children) {
                const selected = filter.getAttribute("data-category") === selectedCategory;
                filter.setAttribute("aria-pressed", String(selected));
            }
        };
        const availableCategories = PHOTO_CATEGORIES.filter(category =>
            photos.some(photo => photo.category === category)
        );
        const categories = ["All", ...availableCategories];
        for (const category of categories) {
            const filter = element(document, "button", "media-gallery-filter", category);
            filter.type = "button";
            filter.setAttribute("data-category", category);
            filter.setAttribute("aria-pressed", String(category === selectedCategory));
            filter.addEventListener("click", () => {
                selectedCategory = category;
                renderGallery();
            });
            galleryFilters.appendChild(filter);
        }
        renderGallery();
        const photoCount = photos.length;
        gallerySection.hidden = photoCount === 0;

        if (invalidItems) {
            notice.textContent =
                "Some media items were skipped because required information or a supported URL was missing or invalid.";
            notice.hidden = false;
        }

        return {
            featuredVisible: !featuredSection.hidden,
            videosVisible: !videosSection.hidden,
            instagramVisible: !instagramSection.hidden,
            recordingsVisible: !recordingsSection.hidden,
            galleryVisible: !gallerySection.hidden,
            invalidItems
        };
    }

    async function initializeMedia(
        document = globalThis.document,
        fetcher = globalThis.fetch,
        logger = globalThis.console
    ) {
        if (!document) {
            return false;
        }

        const error = document.getElementById("media-error");
        try {
            if (typeof fetcher !== "function") {
                throw new Error("Fetch is unavailable.");
            }
            const response = await fetcher("data/media.json");
            if (!response || !response.ok) {
                throw new Error("Media database request failed.");
            }
            const data = await response.json();
            renderMedia(data, document);
            return true;
        } catch (reason) {
            if (error) {
                error.textContent =
                    "The media portfolio could not be loaded. Please try again later.";
                error.hidden = false;
            }
            if (logger && typeof logger.error === "function") {
                logger.error("Unable to load the media database.", reason);
            }
            return false;
        }
    }

    return {
        CATEGORIES,
        initializeMedia,
        instagramPostPath,
        localImagePath,
        renderMedia,
        secureUrl,
        validateMediaData,
        validInstagramProfile,
        videoDescriptor
    };
})();

if (typeof module !== "undefined" && module.exports) {
    module.exports = MediaPortfolio;
}

if (typeof document !== "undefined") {
    const start = () => {
        void MediaPortfolio.initializeMedia();
    };
    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start, { once: true });
    } else {
        start();
    }
}
