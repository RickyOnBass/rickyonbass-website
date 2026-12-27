const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const Media = require("../js/media.js");
const ROOT = path.resolve(__dirname, "..");
const DATA = JSON.parse(
    fs.readFileSync(path.join(ROOT, "data/media.json"), "utf8")
);

class FakeElement {
    constructor(tagName) {
        this.tagName = tagName;
        this.children = [];
        this.attributes = {};
        this.listeners = {};
        this.hidden = false;
        this._textContent = "";
        this.style = {
            overflow: "",
            setProperty: (name, value) => {
                this.style[name] = String(value);
            }
        };
    }

    append(...nodes) {
        for (const node of nodes) {
            this.appendChild(node);
        }
    }

    appendChild(node) {
        this.children.push(node);
        return node;
    }

    replaceChildren(...nodes) {
        this.children = [];
        this._textContent = "";
        this.append(...nodes);
    }

    setAttribute(name, value) {
        this.attributes[name] = String(value);
    }

    getAttribute(name) {
        return this.attributes[name] ?? null;
    }

    removeAttribute(name) {
        delete this.attributes[name];
    }

    addEventListener(name, callback) {
        (this.listeners[name] ||= []).push(callback);
    }

    dispatch(name, event = {}) {
        for (const callback of this.listeners[name] || []) {
            callback({
                preventDefault() {},
                ...event
            });
        }
    }

    click() {
        this.focus();
        this.dispatch("click", { target: this });
    }

    focus() {
        if (this.ownerDocument) {
            this.ownerDocument.activeElement = this;
        }
    }

    showModal() {
        this.open = true;
    }

    close() {
        this.open = false;
        this.dispatch("close");
    }

    set textContent(value) {
        this._textContent = String(value);
        this.children = [];
    }

    get textContent() {
        return this._textContent +
            this.children.map(child => child.textContent || "").join("");
    }
}

class FakeDocument {
    constructor() {
        this.nodes = new Map();
        const elements = {
            "featured-video": "section",
            "featured-video-content": "div",
            "performance-videos": "section",
            "video-categories": "div",
            "instagram-section": "section",
            "instagram-profile": "div",
            "recordings-section": "section",
            "recordings-list": "div",
            "photo-gallery": "section",
            "photo-gallery-filters": "div",
            "photo-gallery-grid": "div",
            "media-notice": "p",
            "media-error": "p",
            "photo-dialog": "dialog",
            "photo-dialog-image": "img",
            "photo-dialog-caption": "p",
            "photo-dialog-counter": "p",
            "photo-dialog-close": "button",
            "photo-dialog-previous": "button",
            "photo-dialog-next": "button"
        };
        for (const [id, tag] of Object.entries(elements)) {
            const node = new FakeElement(tag);
            node.ownerDocument = this;
            this.nodes.set(id, node);
        }
        this.body = { style: { overflow: "scroll" } };
        this.activeElement = new FakeElement("main");
        this.activeElement.ownerDocument = this;
    }

    getElementById(id) {
        return this.nodes.get(id) || null;
    }

    createElement(tagName) {
        const node = new FakeElement(tagName);
        node.ownerDocument = this;
        return node;
    }

    createElementNS(_namespace, tagName) {
        return this.createElement(tagName);
    }

    createTextNode(value) {
        const node = new FakeElement("#text");
        node.ownerDocument = this;
        node.textContent = value;
        return node;
    }
}

function allNodes(node, predicate) {
    const matches = predicate(node) ? [node] : [];
    return matches.concat(...node.children.map(child => allNodes(child, predicate)));
}

function cloneData() {
    return JSON.parse(JSON.stringify(DATA));
}

test("media database registers the ordered photographs and preserves confirmed credits", () => {
    Media.validateMediaData(DATA);
    assert.deepEqual(DATA.socialLinks.instagram, {
        handle: "@RickyOnBass",
        url: "https://www.instagram.com/rickyonbass/"
    });
    assert.equal(DATA.featuredVideo, null);
    assert.deepEqual(DATA.videos, []);
    const registry = [
        ["P01", "A1122D72", "Live", 1],
        ["P02", "4093C160", "Touring", 1],
        ["P03", "E2B525A2", "Worship", 1],
        ["P05", "5BE75210", "Touring", 1],
        ["P06", "88C4858D", "Portraits", 1],
        ["P07", "695E150B", "Portraits", 1],
        ["P09", "58F6DBCE", "Portraits", 1],
        ["P10", "EBDA3B24", "Live", 1],
        ["P12", "7AB233F6", "Behind the Scenes", 1],
        ["P14", "D88561D6", "Live", 1],
        ["P16", "E58CE981", "Live", 2],
        ["P04", "B8966093", "Touring", 2],
        ["P11", "726C5C3F", "Live", 2],
        ["P13", "A8EE17EC", "Live", 2],
        ["P15", "E8F85468", "Live", 1],
        ["P08", "0035CEA1", "Portraits", 1]
    ];
    assert.equal(DATA.photos.length, 16);
    assert.equal(new Set(DATA.photos.map(photo => photo.order)).size, 16);
    assert.deepEqual(
        DATA.photos.map(photo =>
            [photo.id, path.basename(photo.src).slice(0, 8), photo.category, photo.desktopSpan]
        ),
        registry
    );
    assert.equal(new Set(DATA.photos.map(photo => photo.id)).size, 16);
    assert.equal(new Set(DATA.photos.map(photo => photo.src)).size, 16);
    assert.ok(DATA.photos
        .filter(photo => photo.desktopSpan === 2)
        .every(photo => photo.mobileSpan === 2));
    const imageFiles = fs.readdirSync(path.join(ROOT, "assets/images/media"))
        .filter(file => file.endsWith(".webp"));
    assert.equal(imageFiles.length, 16);
    for (const photo of DATA.photos) {
        assert.ok(fs.existsSync(path.join(ROOT, photo.src)), photo.src);
        assert.equal(
            imageFiles.filter(file => file.startsWith(path.basename(photo.src).slice(0, 8))).length,
            1
        );
    }
    assert.deepEqual(DATA.recordings[0], {
        album: "Declarations",
        artist: "Calvary Worship",
        role: "Production and Playback Engineer",
        featuredSong: {
            title: "Accepted",
            artist: "Israel Houghton"
        },
        artwork: null,
        listeningLinks: []
    });
});

test("empty media sections stay hidden and confirmed profile and credit render", () => {
    const data = cloneData();
    data.photos = [];
    const document = new FakeDocument();
    const result = Media.renderMedia(data, document);

    assert.equal(result.featuredVisible, false);
    assert.equal(result.videosVisible, false);
    assert.equal(result.instagramVisible, true);
    assert.equal(result.recordingsVisible, true);
    assert.equal(result.galleryVisible, false);
    assert.equal(document.getElementById("featured-video").hidden, true);
    assert.equal(document.getElementById("performance-videos").hidden, true);
    assert.equal(document.getElementById("photo-gallery").hidden, true);

    const profile = document.getElementById("instagram-profile").children[0];
    assert.equal(profile.href, "https://www.instagram.com/rickyonbass/");
    assert.equal(profile.target, "_blank");
    assert.equal(profile.rel, "noopener noreferrer");
    assert.match(profile.textContent, /@RickyOnBass/);

    const credits = document.getElementById("recordings-list");
    assert.match(credits.textContent, /Declarations/);
    assert.match(credits.textContent, /Calvary Worship/);
    assert.match(credits.textContent, /Production and Playback Engineer/);
    assert.match(credits.textContent, /Accepted/);
    assert.match(credits.textContent, /Israel Houghton/);
    assert.equal(allNodes(credits, node => node.tagName === "a").length, 0);
    assert.equal(allNodes(credits, node => node.tagName === "svg").length, 1);
});

test("YouTube and Instagram media validate, group, and load only on request", () => {
    const data = cloneData();
    data.videos = [
        {
            title: "Tour night",
            category: "Touring",
            platform: "youtube",
            url: "https://youtu.be/AbCdEfGhI12"
        },
        {
            title: "Soundcheck",
            category: "Behind the Scenes",
            platform: "instagram",
            url: "https://www.instagram.com/reel/C8abc_DEF12/"
        }
    ];
    const document = new FakeDocument();
    const result = Media.renderMedia(data, document);

    assert.equal(result.videosVisible, true);
    const categories = document.getElementById("video-categories").children;
    assert.deepEqual(
        categories.map(category => category.children[0].textContent),
        ["Touring", "Behind the Scenes"]
    );
    const iframes = allNodes(
        document.getElementById("video-categories"),
        node => node.tagName === "iframe"
    );
    assert.equal(iframes.length, 0);

    const buttons = allNodes(
        document.getElementById("video-categories"),
        node => node.className === "media-video-load"
    );
    buttons[0].click();
    const iframe = allNodes(
        document.getElementById("video-categories"),
        node => node.tagName === "iframe"
    )[0];
    assert.equal(
        iframe.src,
        "https://www.youtube-nocookie.com/embed/AbCdEfGhI12?rel=0"
    );
    assert.doesNotMatch(iframe.src, /autoplay/i);
    assert.equal(iframe.title, "Tour night");

    const directLinks = allNodes(
        document.getElementById("video-categories"),
        node => node.tagName === "a"
    );
    assert.ok(directLinks.some(link =>
        link.href === "https://www.instagram.com/reel/C8abc_DEF12/"
    ));
    assert.ok(directLinks.some(link => link.textContent === "View on Instagram"));
});

test("invalid and missing URLs are skipped without unsafe links", () => {
    const data = cloneData();
    data.featuredVideo = {
        title: "Missing URL",
        platform: "youtube",
        category: "Touring"
    };
    data.videos = [
        {
            title: "Bad host",
            category: "Studio",
            platform: "youtube",
            url: "https://youtube.com.evil.example/watch?v=AbCdEfGhI12"
        },
        {
            title: "Script URL",
            category: "Bass Sessions",
            platform: "instagram",
            url: "javascript:alert(1)"
        }
    ];
    data.socialLinks.instagram.url = "https://instagram.example/rickyonbass";
    data.photos = [
        { src: "assets/images/media/../private.jpg", alt: "Invalid path" },
        { src: "https://images.example/photo.jpg", alt: "External image" },
        { src: "assets/images/media/no-alt.jpg" }
    ];
    data.recordings[0].listeningLinks = [
        {
            label: "Unverified Spotify",
            url: "https://open.spotify.com/album/example",
            verified: false
        },
        {
            label: "Spoofed service",
            url: "https://open.spotify.com.evil.example/album/example",
            verified: true
        }
    ];

    const document = new FakeDocument();
    const result = Media.renderMedia(data, document);
    assert.equal(result.featuredVisible, false);
    assert.equal(result.videosVisible, false);
    assert.equal(result.instagramVisible, false);
    assert.equal(result.galleryVisible, false);
    assert.equal(result.recordingsVisible, true);
    assert.ok(result.invalidItems >= 6);
    assert.equal(document.getElementById("media-notice").hidden, false);
    assert.match(document.getElementById("media-notice").textContent, /skipped/);
    assert.equal(
        allNodes(document.getElementById("recordings-list"),
            node => node.tagName === "a").length,
        0
    );
});

test("gallery filters are generated from available photo categories in display order", () => {
    const document = new FakeDocument();
    const result = Media.renderMedia(DATA, document);
    assert.equal(result.galleryVisible, true);

    const filters = document.getElementById("photo-gallery-filters").children;
    assert.deepEqual(
        filters.map(filter => filter.textContent),
        ["All", "Touring", "Live", "Worship", "Portraits", "Behind the Scenes"]
    );
    const gallery = document.getElementById("photo-gallery-grid");
    assert.equal(gallery.children.length, 16);
    assert.equal(gallery.getAttribute("data-filtered"), "false");
    assert.equal(gallery.children[10].style["--desktop-span"], "2");
    assert.equal(gallery.children[10].style["--mobile-span"], "2");

    filters[2].click();
    assert.equal(filters[2].getAttribute("aria-pressed"), "true");
    assert.equal(gallery.getAttribute("data-filtered"), "true");
    assert.deepEqual(
        gallery.children.map(card => card.children[0].children[0].src),
        DATA.photos
            .filter(photo => photo.category === "Live")
            .map(photo => photo.src)
    );
    assert.equal(gallery.children.length, 7);

    const liveOnly = cloneData();
    liveOnly.photos = liveOnly.photos.filter(photo => photo.category === "Live");
    const filteredDocument = new FakeDocument();
    Media.renderMedia(liveOnly, filteredDocument);
    assert.deepEqual(
        filteredDocument.getElementById("photo-gallery-filters").children
            .map(filter => filter.textContent),
        ["All", "Live"]
    );
});

test("lightbox navigates only filtered photos and restores focus and scrolling", () => {
    const document = new FakeDocument();
    Media.renderMedia(DATA, document);
    const gallery = document.getElementById("photo-gallery-grid");
    const liveFilter = document.getElementById("photo-gallery-filters").children[2];
    liveFilter.click();

    const opener = gallery.children[0].children[0];
    opener.click();
    const dialog = document.getElementById("photo-dialog");
    const dialogImage = document.getElementById("photo-dialog-image");
    const counter = document.getElementById("photo-dialog-counter");
    assert.equal(dialog.open, true);
    assert.equal(dialogImage.src, DATA.photos[0].src);
    assert.equal(counter.textContent, "1 / 7");
    assert.equal(document.body.style.overflow, "hidden");
    assert.equal(document.activeElement, document.getElementById("photo-dialog-close"));

    dialog.dispatch("keydown", {
        key: "ArrowRight",
        preventDefault() {}
    });
    assert.equal(dialogImage.src, DATA.photos[7].src);
    assert.equal(counter.textContent, "2 / 7");
    dialog.dispatch("touchstart", {
        changedTouches: [{ clientX: 180, clientY: 120 }]
    });
    dialog.dispatch("touchend", {
        changedTouches: [{ clientX: 90, clientY: 124 }]
    });
    assert.equal(dialogImage.src, DATA.photos[9].src);
    assert.equal(counter.textContent, "3 / 7");

    document.getElementById("photo-dialog-previous").click();
    assert.equal(dialogImage.src, DATA.photos[7].src);
    document.getElementById("photo-dialog-close").click();
    assert.equal(dialog.open, false);
    assert.equal(document.body.style.overflow, "scroll");
    assert.equal(document.activeElement, opener);

    opener.click();
    dialog.dispatch("keydown", { key: "Escape" });
    assert.equal(dialog.open, false);
    assert.equal(document.activeElement, opener);
});

test("first gallery photos load promptly and object-fit metadata reaches the cards", () => {
    const data = cloneData();
    data.photos = data.photos.slice(0, 5);
    const document = new FakeDocument();
    const result = Media.renderMedia(data, document);

    assert.equal(result.galleryVisible, true);
    const images = allNodes(
        document.getElementById("photo-gallery-grid"),
        node => node.tagName === "img"
    );
    assert.deepEqual(images.map(image => image.loading),
        ["eager", "eager", "eager", "eager", "lazy"]);
    assert.equal(images[0].fetchPriority, "high");
    assert.equal(images[0].style["--photo-position"], "50% 50%");
});

test("failed media database load shows an accessible error", async () => {
    const document = new FakeDocument();
    const success = await Media.initializeMedia(
        document,
        async () => { throw new Error("network unavailable"); },
        { error() {} }
    );
    assert.equal(success, false);
    assert.equal(document.getElementById("media-error").hidden, false);
    assert.match(
        document.getElementById("media-error").textContent,
        /could not be loaded/
    );
});

test("media page and styles include mobile viewport and responsive grids", () => {
    const html = fs.readFileSync(path.join(ROOT, "media.html"), "utf8");
    const css = fs.readFileSync(path.join(ROOT, "css/styles.css"), "utf8");
    const script = fs.readFileSync(path.join(ROOT, "js/media.js"), "utf8");

    assert.match(html, /name="viewport"/);
    assert.match(css, /@media \(max-width: 850px\)/);
    assert.match(css, /@media \(max-width: 560px\)/);
    assert.match(css, /grid-template-columns: repeat\(4, minmax\(0, 1fr\)\)/);
    assert.match(css, /grid-template-columns: repeat\(3, minmax\(0, 1fr\)\)/);
    assert.match(css, /grid-template-columns: repeat\(2, minmax\(0, 1fr\)\)/);
    assert.match(css, /grid-auto-rows: clamp\(/);
    assert.match(css, /min-width: 0/);
    assert.doesNotMatch(script, /\binnerHTML\b/);
});
