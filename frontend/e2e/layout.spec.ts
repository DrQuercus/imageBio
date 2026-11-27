import { expect, type Page, test } from "@playwright/test";
import { openFile, ready } from "./helpers";

/** Nothing moves under the pointer. A control that is held, a zoom, a frame that changes: each
 *  changes values on the page, never the place of the controls around it. */

type Boxes = Record<string, [number, number, number, number]>;

/** Where the named elements are (rounded pixels); those that are absent are left out. An
 *  element of a side column is placed in that column, as if it were not scrolled: reaching a
 *  control lower down scrolls the column, which is not a move of the layout. */
async function boxes(page: Page, ids: string[]): Promise<Boxes> {
  return page.evaluate((names) => {
    const out: Record<string, [number, number, number, number]> = {};
    for (const name of names) {
      const el = document.querySelector(`[data-testid="${name}"]`);
      if (!el) continue;
      const r = el.getBoundingClientRect();
      const column = el.closest(".right, .left");
      out[name] = [Math.round(r.x), Math.round(r.y + (column?.scrollTop ?? 0)), Math.round(r.width), Math.round(r.height)];
    }
    return out;
  }, ids);
}

/** The controls of the right column a user aims at, the image and the bars around it. */
const CONTROLS = [
  "user-apix", "circle-toggle", "histogram", "min-slider", "max-slider", "min-input", "gamma-slider", "auto", "lut",
  "lp-slider", "lp-off", "lp-input", "hp-slider", "hp-off", "hp-input", "filters-on", "filter-natural", "filter-gauss", "filter-sharp", "fourier-bin",
  "spectrum-toggle", "viewer-canvas", "status", "fit", "copy-link",
];

test("a filter slider that is held stays under the pointer, and so does everything else", async ({ page }) => {
  await openFile(page, "demo/big.mrc");
  // at full resolution, so that holding the slider also changes the level on screen
  await page.getByTestId("one-to-one").click();
  await expect(page.getByTestId("apix-level")).toContainText("pleine résolution");
  await page.waitForTimeout(400);

  for (const id of ["lp", "hp"]) {
    const slider = page.getByTestId(`${id}-slider`);
    await slider.scrollIntoViewIfNeeded();
    const before = await boxes(page, CONTROLS);
    expect(Object.keys(before)).toEqual(expect.arrayContaining(["lp-slider", "hp-slider", "filters-on", "min-slider"]));
    const box = (await slider.boundingBox())!;
    const y = box.y + box.height / 2;
    await page.mouse.move(box.x + box.width * 0.5, y);
    await page.mouse.down();
    for (let step = 1; step <= 8; step++) {
      await page.mouse.move(box.x + box.width * (0.5 + (id === "lp" ? -0.03 : 0.03) * step), y);
      await page.waitForTimeout(100);
      expect(await boxes(page, CONTROLS), `${id} held, step ${step}`).toEqual(before);
    }
    // the overview's histogram is announced without taking a line of the panel
    await expect(page.getByTestId("stats-level")).toBeVisible();
    await page.mouse.up();
    await expect(page.getByTestId(`${id}-value`)).toHaveClass(/on/);
    await expect(page.getByTestId("stats-level")).toHaveCount(0);
    await page.waitForTimeout(600);
    expect(await boxes(page, CONTROLS), `${id} released`).toEqual(before);
  }
  // the profile of the filters: three buttons in a row, and the line that names the one in use
  const before = await boxes(page, CONTROLS);
  for (const profile of ["gauss", "sharp", "natural"]) {
    await page.getByTestId(`filter-${profile}`).click();
    await expect(page.getByTestId(`filter-${profile}`)).toHaveClass(/on/);
    await page.waitForTimeout(300);
    expect(await boxes(page, CONTROLS), `profile ${profile}`).toEqual(before);
  }
  // all three on the line of the switch, inside the panel
  const row = await boxes(page, ["filters-on", "filter-natural", "filter-gauss", "filter-sharp", "lp-slider"]);
  for (const name of ["filter-natural", "filter-gauss", "filter-sharp"]) {
    expect(row[name]![1], name).toBe(row["filters-on"]![1]);
    expect(row[name]![0] + row[name]![2], name).toBeLessThanOrEqual(row["lp-slider"]![0] + row["lp-slider"]![2]);
  }
  await expect(page.getByTestId("error")).toHaveCount(0);
});

test("zooming through the levels moves nothing in the panels", async ({ page }) => {
  await openFile(page, "demo/big.mrc");
  const before = await boxes(page, CONTROLS);
  const canvas = (await page.getByTestId("viewer-canvas").boundingBox())!;
  await page.mouse.move(canvas.x + canvas.width / 2, canvas.y + canvas.height / 2);
  const levels = new Set<string>();
  for (let notch = 0; notch < 14; notch++) {
    await page.mouse.wheel(0, -240);
    await page.waitForTimeout(120);
    levels.add((await page.getByTestId("level").textContent()) ?? "");
    expect(await boxes(page, CONTROLS), `notch ${notch}`).toEqual(before);
  }
  expect(levels.size).toBeGreaterThan(2); // the test did cross levels: 4×, 2×, full resolution
  await expect(page.getByTestId("apix-level")).toContainText("pleine résolution");
});

test("stepping through the frames of a movie moves nothing", async ({ page }) => {
  await openFile(page, "demo/movie.mrc");
  const ids = [...CONTROLS, "t-slider", "play"];
  const before = await boxes(page, ids);
  await page.getByTestId("viewer-canvas").click({ position: { x: 20, y: 20 } });
  for (let frame = 2; frame <= 6; frame++) {
    await page.keyboard.press("ArrowRight");
    await expect(page.getByTestId("t-label")).toHaveText(`Frame ${frame} / 30`);
    expect(await boxes(page, ids), `frame ${frame}`).toEqual(before);
  }
  // a frame average changes the label of the slider, not its place
  await page.getByTestId("avg-input").fill("4");
  await page.getByTestId("avg-input").press("Enter");
  await expect(page.getByTestId("t-label")).toHaveText("Frames 6–9 / 30");
  const after = await boxes(page, ids);
  for (const id of ["histogram", "min-slider", "t-slider", "play", "lp-slider", "hp-slider", "avg-input"]) expect(after[id], id).toEqual(before[id] ?? after[id]);
});

test("the top bar stays on one line and the page never scrolls sideways", async ({ page }) => {
  for (const [width, height] of [[1280, 800], [1024, 680], [900, 640]] as const) {
    await page.setViewportSize({ width, height });
    await page.goto(`/#path=${encodeURIComponent("demo/movie.mrc")}`);
    await ready(page, "demo/movie.mrc");
    const bar = (await page.locator("header.topbar").boundingBox())!;
    expect(bar.height, `top bar at ${width}px`).toBeLessThanOrEqual(46);
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(sideways, `page at ${width}px`).toBeLessThanOrEqual(0);
    // what a user needs first stays reachable
    for (const id of ["mode-live", "tool-ruler", "fit", "file-next"]) await expect(page.getByTestId(id)).toBeVisible();
    const canvas = (await page.getByTestId("viewer-canvas").boundingBox())!;
    expect(canvas.width, `image at ${width}px`).toBeGreaterThan(280);
  }
});
