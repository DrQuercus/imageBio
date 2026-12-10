import { type APIRequestContext, expect, test } from "@playwright/test";
import * as fs from "node:fs";
import * as path from "node:path";
import { openFile, ready, unfolded } from "./helpers";

/** Regressions found by the independent review of the interface (27 November 2026): each test
 *  fails on the code before its fix. */

const DEMO = path.resolve(".e2e-data/demo");
const SESSION = "demo/epu_session";
const LIVE = `/#live=${encodeURIComponent(SESSION)}`;
const link = (name: string) => `/#path=${encodeURIComponent(name)}`;
const answer = (status: number, code: string, message: string) => ({ status, contentType: "application/json", body: JSON.stringify({ error: { code, message } }) });

async function watchOf(request: APIRequestContext, dir: string): Promise<number> {
  const made = await request.post(`/api/live/watches?path=${encodeURIComponent(dir)}`);
  return ((await made.json()) as { id: number }).id;
}

test("a file whose opening failed is opened by clicking it again", async ({ page }) => {
  await page.goto("/");
  const row = page.getByTestId("browser").getByRole("button", { name: "gradient.mrc" });
  await expect(row).toBeVisible();
  await page.route("**/api/datasets/info*", (route) => route.fulfill(answer(503, "http_error", "unavailable")));
  await row.click();
  await expect(page.getByTestId("error")).toContainText("momentanément indisponible");
  await page.unroute("**/api/datasets/info*");
  // not the button of the message: the file itself, as anybody would
  await row.click();
  await ready(page, "demo/gradient.mrc");
  await expect(page.getByTestId("error")).toHaveCount(0);
  await expect(page.getByTestId("busy")).not.toHaveClass(/on/);
});

test("Live: a session forgotten elsewhere can be chosen again", async ({ page, request }) => {
  const id = await watchOf(request, "demo/session");
  try {
    await page.goto(`/#live=${encodeURIComponent("demo/session")}`);
    await expect(page.getByTestId("stat-acquired")).toHaveText("1");
    await request.delete(`/api/live/watches/${id}`);
    await request.delete(`/api/live/watches/${id}?forget=true`);
    await expect(page.getByTestId("error")).toContainText("n'est plus suivie");
    // the same folder, asked again where one asks: the address does not change, the watch does
    await page.getByTestId("browser").getByText("session", { exact: true }).click();
    await page.getByTestId("watch-here").click();
    await expect(page.getByTestId("stat-acquired")).toHaveText("1");
    await expect(page.getByTestId("live-session")).toHaveText("demo/session");
    await expect(page.getByTestId("error")).toHaveCount(0);
  } finally {
    const again = await watchOf(request, "demo/session");
    await request.delete(`/api/live/watches/${again}`);
    await request.delete(`/api/live/watches/${again}?forget=true`);
  }
});

test("Live: small pictures that failed while the server was away come back", async ({ page }) => {
  await page.route("**/api/live/thumb*", (route) => route.abort("connectionrefused"));
  await page.goto(LIVE);
  const failed = page.getByTestId("grid").getByText("aperçu indisponible");
  await expect(failed.first()).toBeVisible();
  const broken = await failed.count();
  expect(broken).toBeGreaterThan(5);
  await page.unroute("**/api/live/thumb*");
  await expect(failed).toHaveCount(0, { timeout: 15_000 });
  const drawn = await page.getByTestId("tile").locator("img").evaluateAll((images) => images.filter((i) => (i as HTMLImageElement).naturalWidth > 0).length);
  expect(drawn).toBeGreaterThanOrEqual(broken);
});

test("the black and the white of the window are typed whole, then applied", async ({ page }) => {
  await openFile(page, "demo/gradient.mrc"); // values 0 to 4763
  const black = page.getByTestId("min-input");
  const white = page.getByTestId("max-input");
  const before = await page.getByTestId("max-slider").inputValue();
  await white.click();
  await white.press("ControlOrMeta+a");
  await white.pressSequentially("250");
  await expect(white).toHaveValue("250"); // what was typed, not a value clamped on the way
  expect(await page.getByTestId("max-slider").inputValue()).toBe(before); // nothing applied yet
  await white.press("Enter");
  await expect(white).toHaveValue("250");
  await expect(page.getByTestId("auto")).not.toHaveClass(/on/);
  // a negative value, and a decimal comma
  await black.fill("-5,5");
  await black.press("Enter");
  await expect(black).toHaveValue("-5.5");
  await expect(white).toHaveValue("250");
  // white typed under black takes black with it
  await white.fill("-20");
  await white.press("Enter");
  await expect(white).toHaveValue("-20");
  expect(Number(await black.inputValue())).toBeLessThan(-20);
  // Escape gives the value back, and so does something that is not a number
  await white.fill("999");
  await white.press("Escape");
  await expect(white).toHaveValue("-20");
  await white.fill("abc");
  await white.press("Enter");
  await expect(white).toHaveValue("-20");
  await expect(page.getByTestId("error")).toHaveCount(0);
});

test("Live: what is typed after saving the thresholds is not erased", async ({ page, request }) => {
  await unfolded(page, ["quality"]);
  const id = await watchOf(request, SESSION);
  try {
    // a server slower than the typist: the answer to the save arrives after the next field
    await page.route(`**/api/live/watches/${id}/quality*`, async (route) => {
      if (route.request().method() === "PUT") await new Promise((done) => setTimeout(done, 700));
      await route.continue();
    });
    await page.goto(LIVE);
    await page.getByTestId("quality-fit").fill("6");
    const answered = page.waitForResponse((r) => new URL(r.url()).pathname.endsWith(`/watches/${id}/quality`) && r.request().method() === "PUT");
    await page.getByTestId("quality-save").click();
    await page.getByTestId("quality-ice").pressSequentially("1.2"); // at once, as one fills a form
    await answered;
    await page.waitForTimeout(300); // the answer has been taken
    await expect(page.getByTestId("quality-saved")).toHaveCount(0); // "saved" is not said of what was not
    await page.waitForTimeout(4500); // the session's summary comes back with the saved thresholds
    await expect(page.getByTestId("quality-ice")).toHaveValue("1.2");
    await expect(page.getByTestId("quality-fit")).toHaveValue("6");
    await expect(page.getByTestId("stat-quality")).toBeVisible(); // the first threshold is in force
  } finally {
    await request.put(`/api/live/watches/${id}/quality`); // no threshold
  }
});

test("statistics that failed are asked again by Auto, and a plane that fails stops the player", async ({ page }) => {
  let fail = true;
  await page.route("**/api/datasets/stats*", (route) => (fail ? route.fulfill(answer(500, "internal_error", "internal error")) : route.continue()));
  await page.goto(link("demo/movie.mrc"));
  await ready(page, "demo/movie.mrc");
  await expect(page.getByTestId("error")).toContainText("Le serveur a rencontré une erreur");
  await page.getByTestId("error").getByRole("button", { name: "Fermer" }).click();
  await expect(page.getByTestId("mean-std")).toHaveCount(0);
  fail = false;
  await page.getByTestId("auto").click(); // the window is asked for: so are the statistics it comes from
  await expect(page.getByTestId("mean-std")).toBeVisible();
  expect(Number(await page.getByTestId("max-input").inputValue())).toBeGreaterThan(50);
  await page.unroute("**/api/datasets/stats*");

  // the player waits for each frame to be on screen: one that fails must not leave it "playing"
  await page.getByTestId("play").click();
  await expect(page.getByTestId("play")).toContainText("Pause");
  await page.route("**/api/datasets/plane*", (route) => route.abort("connectionrefused"));
  await expect(page.getByTestId("error")).toContainText("Le serveur ne répond pas");
  await expect(page.getByTestId("play")).toContainText("Lecture");
  await page.unroute("**/api/datasets/plane*");
  await page.getByTestId("error-retry").click();
  await expect(page.getByTestId("error")).toHaveCount(0);
});

test("an answer that is not the application's is said for what it is", async ({ page }) => {
  await page.goto("/");
  const row = page.getByTestId("browser").getByRole("button", { name: "gradient.mrc" });
  await expect(row).toBeVisible();
  // a page of the proxy, with "200 OK"
  await page.route("**/api/datasets/info*", (route) => route.fulfill({ status: 200, contentType: "text/html", body: "<!DOCTYPE html><title>Sign in</title>" }));
  await row.click();
  await expect(page.getByTestId("error")).toContainText("ne vient pas d'imageBio");
  await expect(page.getByTestId("error")).not.toContainText(/token|JSON|DOCTYPE/);
  await expect(page.getByTestId("error-reload")).toBeVisible();
  await page.unroute("**/api/datasets/info*");
  // a redirection to the sign-in page of another site: the session is over
  await page.route("**/api/datasets/info*", (route) => route.fulfill({ status: 302, headers: { location: "https://sso.invalid/login" } }));
  await page.getByTestId("browser").getByRole("button", { name: "lattice.mrc" }).click();
  await expect(page.getByTestId("error")).toContainText("Votre session a expiré");
  await expect(page.getByTestId("error-reload")).toBeVisible();
});

test("the filter of the file list searches the whole folder, not the names already shown", async ({ page }) => {
  const many = path.join(DEMO, "many");
  fs.rmSync(many, { recursive: true, force: true });
  fs.mkdirSync(many);
  try {
    for (let k = 0; k < 1300; k++) fs.writeFileSync(path.join(many, `f${String(k).padStart(4, "0")}.txt`), "");
    fs.copyFileSync(path.join(DEMO, "gradient.mrc"), path.join(many, "zz_last.mrc"));
    await page.goto("/");
    await page.getByTestId("browser").getByText("many", { exact: true }).click();
    await expect(page.getByTestId("browser")).toContainText("801 restants"); // 500 of 1301 are listed
    await page.getByTestId("filter-files").fill("zz_last");
    const found = page.getByTestId("browser").getByRole("button", { name: "zz_last.mrc" });
    await expect(found).toBeVisible();
    await expect(page.getByTestId("browser")).not.toContainText("Aucun nom ne contient");
    await found.click();
    await ready(page, "demo/many/zz_last.mrc");
    await page.getByTestId("filter-files").fill("nothing-like-this");
    await expect(page.getByTestId("browser")).toContainText("Aucun nom ne contient « nothing-like-this »");
  } finally {
    fs.rmSync(many, { recursive: true, force: true });
  }
});

test("the size of the gallery's tiles does not ask the server for every picture again", async ({ page }) => {
  const sizes = new Set<string>();
  let asked = 0;
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname !== "/api/datasets/thumb") return;
    asked += 1;
    sizes.add(url.searchParams.get("size") ?? "");
  });
  await openFile(page, "demo/movie.mrc");
  await page.getByTestId("gallery-toggle").click();
  await expect(page.getByTestId("gallery-tile").first()).toBeVisible();
  // the first pictures are on screen before the slider moves (they are asked for lazily)
  const loaded = () => page.getByTestId("gallery-tile").locator("img").evaluateAll((images) => images.filter((i) => (i as HTMLImageElement).naturalWidth > 0).length);
  await expect.poll(loaded).toBeGreaterThan(5);
  for (const size of [144, 160, 176, 192, 208, 224, 240, 256, 240, 224, 208]) {
    await page.getByTestId("gallery-size").fill(String(size));
    await page.waitForTimeout(60);
  }
  await expect.poll(loaded).toBeGreaterThan(5); // those of the last size
  expect([...sizes].sort()).toEqual(["128", "256"]);
  expect(asked).toBeLessThanOrEqual(60); // 30 frames, twice; it was some 350
});

test("Live: a watch stopped from another tab, and a turn that fails once", async ({ page, request }) => {
  const id = await watchOf(request, "demo/session");
  try {
    await page.goto(`/#live=${encodeURIComponent("demo/session")}`);
    await expect(page.getByTestId("stat-status")).toHaveText("en cours");
    await expect(page.locator("footer.status")).toContainText("surveillance active");

    // one turn answered by an error of the server: said, then taken back when the next goes well
    let failed = 0;
    await page.route(`**/api/live/watches/${id}`, (route) => (failed++ === 0 ? route.fulfill(answer(500, "internal_error", "internal error")) : route.continue()));
    await expect(page.getByTestId("error")).toContainText("Le serveur a rencontré une erreur", { timeout: 10_000 });
    await expect(page.getByTestId("error")).toHaveCount(0, { timeout: 10_000 });
    await page.unroute(`**/api/live/watches/${id}`);

    // stopped elsewhere: the bar under the grid and the list of sessions follow
    await request.delete(`/api/live/watches/${id}`);
    await expect(page.getByTestId("stat-status")).toHaveText("arrêtée", { timeout: 10_000 });
    await expect(page.locator("footer.status")).toContainText("surveillance arrêtée");
    await expect(page.getByRole("button", { name: "Oublier demo/session" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Arrêter demo/session" })).toHaveCount(0);
  } finally {
    await request.delete(`/api/live/watches/${id}`);
    await request.delete(`/api/live/watches/${id}?forget=true`);
  }
});
