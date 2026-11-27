import { expect, type Page, test } from "@playwright/test";
import * as fs from "node:fs";
import * as path from "node:path";
import { type Debug, openFile, ready } from "./helpers";

/** What happens when things go wrong, and what makes the page easier to live with: errors said
 *  in French with a way out, a server that stops answering, panels that fold, the help, a list
 *  of files read again. */

const DEMO = path.resolve(".e2e-data/demo");
const SESSION = "demo/epu_session";

const link = (file: string) => `/#path=${encodeURIComponent(file)}`;

test("what goes wrong is said in French, and forgotten once a file opens", async ({ page }) => {
  await page.goto(link("demo/missing.mrc"));
  await expect(page.getByTestId("error")).toContainText("Introuvable : « demo/missing.mrc » n'existe plus");
  await expect(page.getByTestId("error-retry")).toHaveCount(0); // asking again would change nothing

  // a link to a file that is not an image, then to one that is: the first message is over
  await page.goto(link("demo/notes.txt"));
  await expect(page.getByTestId("error")).toContainText("« notes.txt » n'est pas une image qu'imageBio sait lire");
  await page.goto(link("demo/gradient.mrc"));
  await ready(page, "demo/gradient.mrc");
  await expect(page.getByTestId("error")).toHaveCount(0);

  // the same from the list of files
  await page.goto(link("demo/missing.mrc"));
  await expect(page.getByTestId("error")).toBeVisible();
  await page.getByTestId("browser").getByRole("button", { name: "lattice.mrc" }).click();
  await ready(page, "demo/lattice.mrc");
  await expect(page.getByTestId("error")).toHaveCount(0);
});

test("a server that does not answer: said plainly, and the same click opens the file once it is back", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("browser").getByRole("button", { name: "gradient.mrc" })).toBeVisible();
  await page.route("**/api/datasets/info*", (route) => route.abort("connectionrefused"));
  await page.getByTestId("browser").getByRole("button", { name: "gradient.mrc" }).click();
  await expect(page.getByTestId("error")).toContainText("Le serveur ne répond pas");
  await expect(page.getByTestId("error")).not.toContainText(/fetch/i);
  await page.unroute("**/api/datasets/info*");
  await page.getByTestId("error-retry").click();
  await ready(page, "demo/gradient.mrc");
  await expect(page.getByTestId("error")).toHaveCount(0);

  // an answer that is not the application's (a proxy's error page) is not shown as it comes
  await page.route("**/api/datasets/stats*", (route) => route.fulfill({ status: 502, contentType: "text/html", body: "<html><h1>Bad Gateway</h1></html>" }));
  await page.getByTestId("browser").getByRole("button", { name: "lattice.mrc" }).click();
  await expect(page.getByTestId("error")).toContainText("momentanément indisponible");
  await expect(page.getByTestId("error")).not.toContainText("Bad Gateway");
  await page.unroute("**/api/datasets/stats*");
  await page.getByTestId("error-retry").click();
  await expect(page.getByTestId("error")).toHaveCount(0);
  await expect(page.getByTestId("mean-std")).toBeVisible();
});

test("a session that ended offers to reload the page", async ({ page }) => {
  await openFile(page, "demo/gradient.mrc");
  const expired = { status: 401, contentType: "application/json", body: JSON.stringify({ error: { code: "authentication_required", message: "authentication required" } }) };
  await page.route("**/api/datasets/**", (route) => route.fulfill(expired));
  await page.getByTestId("browser").getByRole("button", { name: "lattice.mrc" }).click();
  await expect(page.getByTestId("error")).toContainText("Votre session a expiré");
  await page.unroute("**/api/datasets/**");
  await expect(page).toHaveURL(/lattice\.mrc/); // the address holds the file that was asked for
  await page.getByTestId("error-reload").click();
  await ready(page, "demo/lattice.mrc");
  await expect(page.getByTestId("error")).toHaveCount(0);
});

test("pixels on their way are announced, without a flash for those that come at once", async ({ page }) => {
  await openFile(page, "demo/gradient.mrc");
  await expect(page.getByTestId("busy")).not.toHaveClass(/on/);
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/datasets/plane*", async (route) => {
    await held;
    await route.continue();
  });
  await page.getByTestId("browser").getByRole("button", { name: "lattice.mrc" }).click();
  await expect(page.getByTestId("busy")).toHaveClass(/on/);
  release();
  await ready(page, "demo/lattice.mrc");
  await expect(page.getByTestId("busy")).not.toHaveClass(/on/);
  await page.unroute("**/api/datasets/plane*");
});

test("the graphics card takes the drawing surface back: the image comes back by itself", async ({ page }) => {
  await openFile(page, "demo/gradient.mrc");
  // the brightest of a few points of the image, as drawn (0: nothing is drawn)
  const lit = () =>
    page.evaluate(() => {
      const d = (window as unknown as { __imagebio?: Debug }).__imagebio;
      if (!d) return -1;
      let most = 0;
      for (const [x, y] of [[4, 4], [60, 4], [4, 44], [60, 44], [32, 24]] as const) {
        const at = d.toScreen(x, y);
        if (at) most = Math.max(most, d.readPixel(at[0], at[1])[0]);
      }
      return most;
    });
  expect(await lit()).toBeGreaterThan(0);
  await page.evaluate(() => {
    const canvas = document.querySelector<HTMLCanvasElement>('[data-testid="viewer-canvas"]')!;
    canvas.getContext("webgl2")!.getExtension("WEBGL_lose_context")!.loseContext();
  });
  // another canvas, the same image, nothing to do for the user
  await expect.poll(lit, { timeout: 10_000 }).toBeGreaterThan(0);
  await ready(page, "demo/gradient.mrc");
  await expect(page.getByTestId("error")).toHaveCount(0);
});

test("a page that fails to draw says so and offers a way out", async ({ page }) => {
  // an answer that has the right status and none of what the page expects in it
  await page.route("**/api/me", (route) => route.fulfill({ status: 200, contentType: "application/json", body: "{}" }));
  await page.goto("/#settings");
  await expect(page.getByTestId("crash")).toContainText("erreur d'affichage");
  await page.unroute("**/api/me");
  await page.getByTestId("crash-reload").click();
  await expect(page.getByTestId("me-name")).toHaveText("local");
});

test("panels fold under their title, and stay as they were left", async ({ page }) => {
  await openFile(page, "demo/movie.mrc");
  await expect(page.getByTestId("min-slider")).toBeVisible();
  await page.getByTestId("contrast-fold").click();
  await expect(page.getByTestId("min-slider")).toHaveCount(0);
  await expect(page.getByTestId("contrast-fold")).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByTestId("contrast-fold")).toContainText("automatique"); // what it holds, in a word
  await page.getByTestId("lp-20").click();
  await page.getByTestId("cryo-fold").click();
  await expect(page.getByTestId("cryo-fold")).toContainText("passe-bas 20 Å");
  await page.reload();
  await ready(page, "demo/movie.mrc");
  await expect(page.getByTestId("min-slider")).toHaveCount(0);
  await expect(page.getByTestId("lp-slider")).toHaveCount(0);
  await expect(page.getByTestId("t-slider")).toBeVisible(); // the others are as they were
  await page.getByTestId("contrast-fold").click();
  await expect(page.getByTestId("min-slider")).toBeVisible();

  // in Live, the settings of a session are folded until one needs them: the list of folders
  // stays within reach
  await page.goto(`/#live=${encodeURIComponent(SESSION)}`);
  await expect(page.getByTestId("grid-count")).toContainText("images");
  for (const id of ["report", "alerts", "ice", "quality", "microscope"]) {
    await expect(page.getByTestId(`${id}-fold`)).toHaveAttribute("aria-expanded", "false");
  }
  await expect(page.getByTestId("quality-save")).toHaveCount(0);
  await expect(page.getByTestId("quality-fold")).toContainText("aucun");
  await expect(page.getByTestId("microscope-fold")).toContainText("300 kV");
  await expect(page.getByTestId("watch-here")).toBeInViewport();
  await page.getByTestId("quality-fold").click();
  await expect(page.getByTestId("quality-save")).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("quality-save")).toBeVisible();
  await expect(page.getByTestId("alerts-save")).toHaveCount(0);
});

test("the keys of the viewer are one key away", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("empty")).toContainText("Choisissez un fichier");
  await page.getByTestId("empty").getByRole("button", { name: "Tous les raccourcis" }).click();
  await expect(page.getByTestId("help")).toContainText("image suivante du dossier");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("help")).toHaveCount(0);
  await openFile(page, "demo/gradient.mrc");
  await page.getByTestId("viewer-canvas").click({ position: { x: 20, y: 20 } });
  await page.keyboard.press("?");
  await expect(page.getByTestId("help")).toBeVisible();
  await page.getByTestId("help-close").click();
  await expect(page.getByTestId("help")).toHaveCount(0);
  await page.getByTestId("help-open").click();
  await expect(page.getByTestId("help")).toBeVisible();
});

test("the list of files: where one is, a file that arrives, a server that is away", async ({ page }) => {
  const arrived = path.join(DEMO, "session", "arrived.mrc");
  fs.rmSync(arrived, { force: true });
  try {
    await page.goto("/");
    await page.getByTestId("browser").getByText("session", { exact: true }).click();
    await expect(page.getByTestId("crumbs")).toContainText("Données›demo›session");
    await expect(page.getByTestId("browser").getByRole("button", { name: "inside.mrc" })).toBeVisible();

    // a file written since the folder was listed: one click reads the folder again
    fs.copyFileSync(path.join(DEMO, "gradient.mrc"), arrived);
    await expect(page.getByTestId("browser").getByRole("button", { name: "arrived.mrc" })).toHaveCount(0);
    await page.getByTestId("browser-refresh").click();
    await expect(page.getByTestId("browser").getByRole("button", { name: "arrived.mrc" })).toBeVisible();

    // the server stops answering: the list stays, and says so
    await page.route("**/api/fs/list*", (route) => route.abort("connectionrefused"));
    await page.getByTestId("browser-refresh").click();
    await expect(page.getByTestId("browser-failure")).toContainText("Le serveur ne répond pas");
    await expect(page.getByTestId("browser").getByRole("button", { name: "inside.mrc" })).toBeVisible();
    await expect(page.getByTestId("error")).toHaveCount(0);
    await page.unroute("**/api/fs/list*");
    await page.getByTestId("browser-retry").click();
    await expect(page.getByTestId("browser-failure")).toHaveCount(0);

    // the folders above are one click away
    await page.getByTestId("crumbs").getByRole("button", { name: "demo" }).click();
    await expect(page.getByTestId("browser").getByRole("button", { name: "movie.mrc" })).toBeVisible();
    await page.getByTestId("filter-files").fill("zzz");
    await expect(page.getByTestId("browser")).toContainText("Aucun nom ne contient « zzz »");
  } finally {
    fs.rmSync(arrived, { force: true });
  }
});

/** The requests of the page that follows a session (its summary), counted. */
function countSummaries(page: Page): { count: () => number } {
  let n = 0;
  page.on("request", (request) => {
    if (/\/api\/live\/watches\/\d+$/.test(new URL(request.url()).pathname) && request.method() === "GET") n += 1;
  });
  return { count: () => n };
}

test("Live: a server that stops answering is said in the status bar, and the page catches up by itself", async ({ page }) => {
  await page.goto(`/#live=${encodeURIComponent(SESSION)}`);
  await expect(page.getByTestId("grid-count")).toContainText("images");
  const shown = await page.getByTestId("grid-count").textContent();
  await page.route("**/api/live/watches/**", (route) => route.abort("connectionrefused"));
  await expect(page.getByTestId("live-lost")).toBeVisible({ timeout: 10_000 });
  // what was on screen stays, and no message covers it
  await expect(page.getByTestId("grid-count")).toHaveText(shown ?? "");
  await expect(page.getByTestId("tile").first()).toBeVisible();
  await expect(page.getByTestId("error")).toHaveCount(0);
  await page.unroute("**/api/live/watches/**");
  await expect(page.getByTestId("live-lost")).toHaveCount(0, { timeout: 40_000 });
  await expect(page.getByTestId("stat-status")).toHaveText("en cours");
});

test("Live: a session forgotten elsewhere is said once, and no longer asked for", async ({ page, request }) => {
  const made = await request.post(`/api/live/watches?path=${encodeURIComponent("demo/session")}`);
  const id = ((await made.json()) as { id: number }).id;
  const asked = countSummaries(page);
  await page.goto(`/#live=${encodeURIComponent("demo/session")}`);
  await expect(page.getByTestId("stat-acquired")).toHaveText("1");
  // another tab of the same user stops the watch and forgets it
  expect((await request.delete(`/api/live/watches/${id}`)).ok()).toBe(true);
  expect((await request.delete(`/api/live/watches/${id}?forget=true`)).ok()).toBe(true);
  await expect(page.getByTestId("error")).toContainText("n'est plus suivie");
  await expect(page.getByTestId("live-empty")).toBeVisible();
  const before = asked.count();
  await page.waitForTimeout(7000); // two turns of the loop it had
  expect(asked.count()).toBe(before);
});

test("a link is copied where the browser has no clipboard (plain http on the lab network)", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true }));
  let prompted = "";
  page.on("dialog", (dialog) => {
    prompted = dialog.defaultValue();
    void dialog.accept();
  });
  await openFile(page, "demo/gradient.mrc");
  await page.getByTestId("copy-link").click();
  // copied the old way, or shown to be copied by hand: never a button that does nothing
  await expect
    .poll(async () => (await page.getByTestId("copy-link").textContent()) === "Lien copié" || prompted.includes("path=demo%2Fgradient.mrc"))
    .toBe(true);
});
