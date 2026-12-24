const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const path = require("node:path");

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath:
      "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  });
  try {
    const page = await browser.newPage();
    const errors = [];
    const leaflet = path.resolve(__dirname, "../../../apps/web/node_modules/leaflet/dist");
    let offline = false;
    let requests = 0;
    await page.route("https://**/*", (route) => {
      requests++;
      const url = new URL(route.request().url());
      const file = path.basename(url.pathname);
      if (offline || !["leaflet.js", "leaflet.css"].includes(file)) return route.abort();
      return route.fulfill({ path: path.join(leaflet, file) });
    });
    page.on("pageerror", (error) => errors.push(error.message));
    const url = pathToFileURL(
      path.resolve(__dirname, "../validation/ilsan-gps-comparison.html"),
    ).href;
    for (const [name, width, height] of [
      ["desktop", 1440, 1000],
      ["mobile", 390, 844],
    ]) {
      await page.setViewportSize({ width, height });
      const initial = requests;
      await page.goto(url, { waitUntil: "domcontentloaded" });
      await page.waitForFunction(
        () => document.querySelectorAll("#map circle, #map path").length > 90,
      );
      assert.equal(requests, initial);
      assert.equal(
        await page.locator("#summary dd").nth(0).innerText(),
        "90 / 100",
      );
      assert.equal(await page.locator(".gap").count(), 3);
      assert(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      );
      const before = await page.locator("#map circle, #map path").count();
      await page.locator("#raw").uncheck();
      assert((await page.locator("#map circle, #map path").count()) < before);
      await page.locator("#raw").check();
      await page.getByText("All 100", { exact: true }).click();
      assert.equal(
        await page.locator("#summary dd").nth(0).innerText(),
        "100 / 100",
      );
      assert.equal(
        await page.locator("#gap-results").innerText(),
        "No missing readings",
      );
      await page.getByText("320 s outage", { exact: true }).click();
      assert.equal(await page.locator("#summary dd").first().innerText(), "85 / 100");
      assert.equal(await page.locator(".gap").count(), 1);
      assert.match(await page.locator(".gap").innerText(), /gap too long.*320 sec/s);
      assert.equal(await page.locator("#fallback polyline[stroke='#7345b8']").count(), 0);
      await page.getByText("10 missing", { exact: true }).click();
      await page.screenshot({
        path: path.resolve(__dirname, `../validation/comparison-${name}.png`),
        fullPage: true,
      });
      await page.locator("#load-map").click();
      await page.locator(".leaflet-overlay-pane path").first().waitFor({state:"attached"});
      assert.equal(await page.locator(".anchor-label").count(), 10);
      assert.equal(await page.locator("#fallback").count(), 0);
    }
    offline = true;
    await page.goto(url, { waitUntil: "domcontentloaded" });
    await page.locator("#load-map").click();
    await page.getByText("Basemap offline / coordinate plot").waitFor();
    await page.waitForFunction(
      () => document.querySelectorAll("#fallback circle").length === 100,
    );
    await page.locator("#missing").uncheck();
    assert.equal(await page.locator("#fallback circle").count(), 90);
    assert.deepEqual(errors, []);
    console.log(
      "PASS: desktop/mobile map, dataset switch, layers, 100 embedded points, offline fallback, no JS errors or horizontal overflow",
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
