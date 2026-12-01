"use strict";

// Browser-contract tests without a package install. Run: node --test web/app.test.cjs
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

class Element extends EventTarget {
  constructor(tag = "div") {
    super();
    this.tagName = tag.toUpperCase();
    this.dataset = {};
    this.attributes = new Map();
    this.children = [];
    this.value = "";
    this.textContent = "";
    this.hidden = false;
    this.disabled = false;
    this.open = false;
    this.playCount = 0;
  }
  set innerHTML(_) { throw new Error("Untrusted content must never use innerHTML"); }
  setAttribute(key, value) { this.attributes.set(key, value); }
  getAttribute(key) { return this.attributes.get(key) ?? (key === "src" ? this.src : null); }
  removeAttribute(key) { this.attributes.delete(key); if (key === "src") this.src = ""; }
  toggleAttribute(key, enabled) { enabled ? this.attributes.set(key, "") : this.attributes.delete(key); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  scrollIntoView() {}
  pause() {}
  load() {}
  async play() { this.playCount += 1; }
}

function harness(options = {}) {
  const html = readFileSync(path.join(__dirname, "index.html"), "utf8");
  const elements = new Map([...html.matchAll(/<([a-z0-9]+)\b[^>]*\bid="([^"]+)"[^>]*>/g)].map(([source, tag, id]) => {
    const element = new Element(tag);
    element.hidden = /\bhidden\b/.test(source);
    return [id, element];
  }));
  const document = new EventTarget();
  document.getElementById = (id) => {
    assert.ok(elements.has(id), `Missing element #${id}`);
    return elements.get(id);
  };
  document.createElement = (tag) => new Element(tag);
  document.hidden = false;
  const stored = new Map(options.token ? [["nearby-voice.token", options.token]] : []);
  const calls = [];
  const tracks = [{ stopCount: 0, stop() { this.stopCount += 1; } }];
  let time = 0;
  let microphoneCalls = 0;
  let locationCalls = 0;
  let limitCallback;
  let lastRecorder;
  let grantMicrophone;
  class Recorder extends EventTarget {
    static isTypeSupported(type) { return type === "audio/mp4"; }
    constructor(stream, config) {
      super();
      this.stream = stream;
      this.mimeType = config?.mimeType || "audio/mp4";
      this.state = "inactive";
      lastRecorder = this;
    }
    start() { this.state = "recording"; }
    stop() {
      this.state = "inactive";
      const data = new Event("dataavailable");
      data.data = new Blob(["recorded audio"], { type: this.mimeType });
      this.dispatchEvent(data);
      queueMicrotask(() => this.dispatchEvent(new Event("stop")));
    }
  }
  const window = new EventTarget();
  Object.assign(window, {
    isSecureContext: options.secure !== false,
    location: new URL("https://voice.test/"),
    MediaRecorder: Recorder,
    setTimeout: (fn, ms) => { if (ms === 30000) { limitCallback = fn; return 0; } return setTimeout(fn, ms); },
    clearTimeout,
    setInterval,
    clearInterval,
    matchMedia: () => ({ matches: true }),
  });
  const navigator = {
    mediaDevices: {
      async getUserMedia() {
        microphoneCalls += 1;
        if (options.micError) throw options.micError;
        if (options.deferMic) await new Promise((resolve) => { grantMicrophone = resolve; });
        return { getTracks: () => tracks };
      },
    },
    geolocation: {
      getCurrentPosition(success, failure) {
        locationCalls += 1;
        options.geoError ? failure(options.geoError) : success({ coords: { latitude: 37.5, longitude: 127, accuracy: options.accuracy ?? 8 } });
      },
    },
  };
  const restaurants = options.restaurants || Array.from({ length: 5 }, (_, index) => ({ id: String(index), name: `식당 ${index + 1}`, distance_m: null, address: "서울", url: `https://example.com/restaurant/${index}` }));
  if (!options.restaurants) {
    restaurants[0].name = '<img src=x onerror="alert(1)">';
    restaurants[1].url = "javascript:alert(1)";
  }
  const result = {
    id: "job-1", status: "completed", transcript: "근처 식당 다섯 개 찾아줘", answer: "근처 식당을 찾았어!",
    restaurants, audio_url: options.audioUrl || "/api/queries/job-1/audio",
  };
  const fetch = async (url, config) => {
    calls.push({ url: url.href, pathname: url.pathname, ...config });
    if (options.fetch) return options.fetch(url, config, result);
    if (url.pathname === "/api/health") return Response.json({ ready: true, missing: [], busy: false });
    if (url.pathname === "/api/queries" || url.pathname === "/api/text-queries") return Response.json({ id: "job-1", status: "queued" }, { status: 202 });
    if (url.pathname === "/api/queries/job-1") return Response.json(result);
    if (url.pathname === "/api/queries/job-1/audio") return new Response(new Blob(["RIFFaudio"], { type: "audio/wav" }));
    throw new Error(`Unexpected URL: ${url}`);
  };
  class BrowserURL extends URL {
    static createObjectURL() { return "blob:https://voice.test/test-audio"; }
    static revokeObjectURL() {}
  }
  vm.runInNewContext(readFileSync(path.join(__dirname, "app.js"), "utf8"), {
    document, window, navigator, MediaRecorder: Recorder, sessionStorage: {
      getItem: (key) => stored.get(key) ?? null,
      setItem: (key, value) => stored.set(key, value),
      removeItem: (key) => stored.delete(key),
    },
    fetch, Headers, FormData, Blob, URL: BrowserURL, URLSearchParams, AbortController,
    performance: { now: () => time }, clearInterval, clearTimeout, console,
  }, { filename: "app.js" });
  return {
    $: (id) => elements.get(id), calls, stored, tracks, result, window, document,
    click: (id) => elements.get(id).dispatchEvent(new Event("click")),
    submit: (id) => elements.get(id).dispatchEvent(new Event("submit", { cancelable: true })),
    advance: (ms) => { time += ms; },
    limit: () => limitCallback(),
    grantMicrophone: () => grantMicrophone(),
    get recorder() { return lastRecorder; },
    get microphoneCalls() { return microphoneCalls; },
    get locationCalls() { return locationCalls; },
    cleanup() { window.dispatchEvent(new Event("pagehide")); },
  };
}

async function until(predicate) {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    if (predicate()) return;
    await new Promise((resolve) => setImmediate(resolve));
  }
  assert.ok(predicate(), "Expected UI state was not reached");
}

test("missing token opens settings before requesting permissions", async (t) => {
  const ui = harness(); t.after(() => ui.cleanup());
  ui.click("record-button");
  await until(() => ui.$("settings-dialog").open);
  assert.equal(ui.microphoneCalls, 0);
  assert.equal(ui.locationCalls, 0);
  assert.match(ui.$("error-message").textContent, /접속 토큰/);
});

test("token settings save to this session, authenticate health, and can be forgotten", async (t) => {
  const ui = harness(); t.after(() => ui.cleanup());
  ui.click("settings-open");
  ui.$("access-token").value = " secret-token ";
  ui.submit("settings-form");
  await until(() => ui.$("settings-status").textContent.startsWith("연결됐어요"));
  assert.equal(ui.stored.get("nearby-voice.token"), "secret-token");
  assert.equal(ui.calls[0].headers.get("Authorization"), "Bearer secret-token");
  ui.click("forget-token");
  assert.equal(ui.stored.has("nearby-voice.token"), false);
  assert.equal(ui.$("access-token").value, "");
});

test("insecure origins give an actionable HTTPS error without requesting permissions", async (t) => {
  const ui = harness({ token: "secret", secure: false }); t.after(() => ui.cleanup());
  ui.click("record-button");
  await until(() => !ui.$("error-banner").hidden);
  assert.match(ui.$("error-message").textContent, /HTTPS/);
  assert.equal(ui.microphoneCalls, 0);
  assert.equal(ui.locationCalls, 0);
});

test("typed request sends phone GPS, renders five safe rows, and loads authenticated audio without autoplay", async (t) => {
  const ui = harness({ token: "secret" }); t.after(() => ui.cleanup());
  ui.$("query-text").value = "근처 식당 다섯 개 찾아줘";
  ui.submit("text-form");
  await until(() => !ui.$("audio-area").hidden);
  const sent = ui.calls.find((call) => call.pathname === "/api/text-queries");
  assert.deepEqual(JSON.parse(sent.body), { text: "근처 식당 다섯 개 찾아줘", latitude: 37.5, longitude: 127, accuracy_m: 8 });
  assert.equal(sent.headers.get("Authorization"), "Bearer secret");
  const rows = ui.$("restaurant-list").children;
  assert.equal(rows.length, 5);
  assert.equal(rows[0].children[0].children[0].textContent, '<img src=x onerror="alert(1)">');
  assert.equal(rows[0].children[2].href, "https://example.com/restaurant/0");
  assert.equal(rows[0].children[2].textContent, "출처 보기");
  assert.equal(rows[1].children.some((child) => child.tagName === "A"), false);
  assert.equal(rows[0].children[0].children.length, 1, "No unverified distance should be displayed");
  assert.equal(ui.calls.at(-1).headers.get("Authorization"), "Bearer secret");
  assert.equal(ui.$("answer-audio").playCount, 0);
  ui.click("play-answer");
  await until(() => ui.$("answer-audio").playCount === 1);
});

test("Safari recording posts M4A and releases every microphone track", async (t) => {
  const ui = harness({ token: "secret" }); t.after(() => ui.cleanup());
  ui.click("record-button");
  await until(() => ui.recorder?.state === "recording");
  assert.equal(ui.recorder.mimeType, "audio/mp4");
  assert.equal(ui.$("mic-icon").attributes.has("hidden"), true);
  assert.equal(ui.$("send-icon").attributes.has("hidden"), false);
  ui.advance(1200);
  ui.click("record-button");
  await until(() => !ui.$("audio-area").hidden);
  const sent = ui.calls.find((call) => call.pathname === "/api/queries");
  assert.equal(sent.body.get("audio").type, "audio/mp4");
  assert.equal(sent.body.get("audio").name, "voice-query.m4a");
  assert.equal(sent.body.get("latitude"), "37.5");
  assert.equal(ui.tracks[0].stopCount, 1);
});

test("30 second recording limit stops and submits", async (t) => {
  const ui = harness({ token: "secret" }); t.after(() => ui.cleanup());
  ui.click("record-button");
  await until(() => ui.recorder?.state === "recording");
  ui.advance(30000);
  ui.limit();
  await until(() => !ui.$("audio-area").hidden);
  assert.equal(ui.recorder.state, "inactive");
  assert.equal(ui.calls.filter((call) => call.pathname === "/api/queries").length, 1);
});

test("leaving the visible page cancels recording without submitting audio", async (t) => {
  const ui = harness({ token: "secret" }); t.after(() => ui.cleanup());
  ui.click("record-button");
  await until(() => ui.recorder?.state === "recording");
  ui.document.hidden = true;
  ui.document.dispatchEvent(new Event("visibilitychange"));
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(ui.recorder.state, "inactive");
  assert.ok(ui.tracks[0].stopCount >= 1);
  assert.equal(ui.calls.some((call) => call.pathname === "/api/queries"), false);
  assert.match(ui.$("error-message").textContent, /녹음을 취소/);
});

test("permission errors explain the next action and leave controls available", async (t) => {
  const ui = harness({ token: "secret", micError: new DOMException("Denied", "NotAllowedError") }); t.after(() => ui.cleanup());
  ui.click("record-button");
  await until(() => !ui.$("error-banner").hidden);
  assert.match(ui.$("error-message").textContent, /마이크 접근을 허용/);
  assert.equal(ui.$("record-button").disabled, false);
  assert.equal(ui.$("text-submit").disabled, false);
});

test("a microphone permission granted after backgrounding is immediately released", async (t) => {
  const ui = harness({ token: "secret", deferMic: true }); t.after(() => ui.cleanup());
  ui.click("record-button");
  await until(() => ui.microphoneCalls === 1);
  ui.document.hidden = true;
  ui.document.dispatchEvent(new Event("visibilitychange"));
  ui.grantMicrophone();
  await until(() => ui.tracks[0].stopCount === 1);
  assert.equal(ui.recorder, undefined);
  assert.equal(ui.$("record-button").disabled, false);
  assert.equal(ui.calls.some((call) => call.pathname === "/api/queries"), false);
});

test("GPS denial never starts microphone capture", async (t) => {
  const ui = harness({ token: "secret", geoError: { code: 1 } }); t.after(() => ui.cleanup());
  ui.click("record-button");
  await until(() => !ui.$("error-banner").hidden);
  assert.match(ui.$("error-message").textContent, /위치 접근을 허용/);
  assert.equal(ui.microphoneCalls, 0);
});

test("GPS accuracy outside the server limit asks for a better fix before capture", async (t) => {
  const ui = harness({ token: "secret", accuracy: 1001 }); t.after(() => ui.cleanup());
  ui.click("record-button");
  await until(() => !ui.$("error-banner").hidden);
  assert.match(ui.$("error-message").textContent, /위치 오차/);
  assert.equal(ui.microphoneCalls, 0);
});

test("typed request limit matches the server's 300 character maximum", async (t) => {
  const ui = harness({ token: "secret" }); t.after(() => ui.cleanup());
  ui.$("query-text").value = "가".repeat(301);
  ui.submit("text-form");
  await until(() => !ui.$("error-banner").hidden);
  assert.match(ui.$("error-message").textContent, /300자/);
  assert.equal(ui.locationCalls, 0);
  assert.equal(ui.calls.some((call) => call.pathname === "/api/text-queries"), false);
  assert.match(readFileSync(path.join(__dirname, "index.html"), "utf8"), /id="query-text"[^>]*maxlength="300"/);
});

test("web source links exclude unsafe schemes, credentials, and local/private addresses", async (t) => {
  const unsafe = [
    "javascript:alert(1)", "//example.com/path", "/local-page",
    "http://localhost/", "http://service.local/", "http://printer.home.arpa/",
    "http://127.1/", "http://2130706433/", "http://10.0.0.1/",
    "http://192.168.1.1/", "http://172.30.4.9/", "http://100.64.0.1/",
    "http://169.254.1.1/", "http://[::1]/", "http://[fd00::1]/",
    "https://user:password@example.com/",
  ];
  for (const url of unsafe) {
    const ui = harness({ token: "secret", restaurants: [{ id: "r", name: "식당", url, distance_m: null }] });
    t.after(() => ui.cleanup());
    ui.$("query-text").value = "식당 찾아줘";
    ui.submit("text-form");
    await until(() => !ui.$("audio-area").hidden);
    assert.equal(ui.$("restaurant-list").children[0].children.some((child) => child.tagName === "A"), false, url);
  }
});

test("web results can omit addresses and keep public HTTP or HTTPS source links", async (t) => {
  const ui = harness({ token: "secret", restaurants: [
    { id: "a", name: "첫 식당", url: "http://example.com/first", distance_m: null },
    { id: "b", name: "둘째 식당", url: "https://example.org/second", distance_m: null },
  ] });
  t.after(() => ui.cleanup());
  ui.$("query-text").value = "식당 찾아줘";
  ui.submit("text-form");
  await until(() => !ui.$("audio-area").hidden);
  const rows = ui.$("restaurant-list").children;
  assert.equal(rows.length, 2);
  assert.equal(rows[0].children.length, 2, "Optional address must not create an empty row");
  assert.equal(rows[0].children[1].href, "http://example.com/first");
  assert.equal(rows[1].children[1].href, "https://example.org/second");
});

test("untrusted audio URL cannot send the token to another origin", async (t) => {
  const ui = harness({ token: "secret", audioUrl: "https://other.example/api/audio" }); t.after(() => ui.cleanup());
  ui.$("query-text").value = "근처 식당";
  ui.submit("text-form");
  await until(() => !ui.$("retry-audio").hidden);
  assert.match(ui.$("audio-status").textContent, /잘못된 응답 주소/);
  assert.equal(ui.calls.some((call) => call.url.startsWith("https://other.example")), false);
  assert.equal(ui.$("audio-area").hidden, true);
  assert.equal(ui.$("restaurant-list").children.length, 5);
});
