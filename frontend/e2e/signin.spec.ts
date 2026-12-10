import { type Browser, chromium, expect, type Page, request, test } from "@playwright/test";

/** The sign-in page and the passwords (ADR 017), against the third test server: built-in
 *  accounts, its own files (e2e/accounts_fixtures.py). Each test uses an account of its own. */

const PORT = 8768; // ACCOUNTS_PORT of playwright.config.ts
const BASE = `http://127.0.0.1:${PORT}`;
const PASSWORD = "correct horse battery";
const GIVEN = "given by an administrator";
const OTHER = "another long password";

async function open(browser: Browser, hash = "") {
  const context = await browser.newContext({ baseURL: BASE });
  const page = await context.newPage();
  await page.goto(`/${hash}`);
  return { context, page };
}

async function signIn(page: Page, name: string, password = PASSWORD) {
  await expect(page.getByTestId("signin-form")).toBeVisible();
  await page.getByTestId("signin-name").fill(name);
  await page.getByTestId("signin-password").fill(password);
  await page.getByTestId("signin-submit").click();
}

/** Where a control is on the page: nothing may move it when a message appears. */
async function place(page: Page, testId: string) {
  const box = await page.getByTestId(testId).boundingBox();
  return box && { x: Math.round(box.x), y: Math.round(box.y), width: Math.round(box.width), height: Math.round(box.height) };
}

test("nothing of the application is shown before signing in, and a wrong password moves nothing", async ({ browser }) => {
  const { context, page } = await open(browser);
  await expect(page.getByTestId("signin")).toBeVisible();
  await expect(page.locator(".topbar")).toHaveCount(0);
  await expect(page.getByTestId("signin-submit")).toBeDisabled();
  await expect(page.getByTestId("signin-foot")).toContainText("Mot de passe oublié"); // this computer: nothing travels
  expect((await page.request.get("/api/me")).status()).toBe(401);
  expect((await page.request.get("/api/fs/roots")).status()).toBe(401);

  const before = { submit: await place(page, "signin-submit"), name: await place(page, "signin-name"), foot: await place(page, "signin-foot") };
  await signIn(page, "alice", "not her password");
  await expect(page.getByTestId("signin-problem")).toHaveText("Nom ou mot de passe incorrect.");
  expect({ submit: await place(page, "signin-submit"), name: await place(page, "signin-name"), foot: await place(page, "signin-foot") }).toEqual(before);
  await expect(page.locator(".topbar")).toHaveCount(0);
  await expect(page.getByTestId("signin-password")).toHaveValue("not her password"); // what was typed stays

  await signIn(page, "  Alice ");
  await expect(page.getByTestId("user-name")).toHaveText("alice");
  await expect(page.getByTestId("signin")).toHaveCount(0);
  const [cookie] = (await context.cookies()).filter((c) => c.name === "imagebio_session");
  expect(cookie).toMatchObject({ httpOnly: true, sameSite: "Strict", secure: false, path: "/" });
  expect(await page.evaluate(() => document.cookie)).not.toContain("imagebio_session"); // no script reads it
  // her group opens the cryo root; the viewer works as ever
  await page.goto("/#settings");
  await expect(page.getByTestId("me-auth")).toContainText("compte d'imageBio");
  await expect(page.getByTestId("me-groups")).toContainText("cryoem");
  await expect(page.getByTestId("me-roots")).toContainText("cryo");
  await page.reload();
  await expect(page.getByTestId("me-name")).toHaveText("alice"); // still signed in
  await context.close();
});

test("signing out brings the form back, and the cookie that was kept opens nothing", async ({ browser }) => {
  const { context, page } = await open(browser);
  await signIn(page, "bob");
  await expect(page.getByTestId("user-name")).toHaveText("bob");
  const kept = (await context.cookies()).find((c) => c.name === "imagebio_session")!.value;
  await page.getByTestId("sign-out").click();
  await expect(page.getByTestId("signin-form")).toBeVisible();
  await expect(page.locator(".topbar")).toHaveCount(0);
  const replay = await request.newContext({ baseURL: BASE, extraHTTPHeaders: { Cookie: `imagebio_session=${kept}` } });
  expect((await replay.get("/api/me")).status()).toBe(401);
  await replay.dispose();
  await context.close();
});

test("a password given by an administrator only opens the choice of one's own", async ({ browser }) => {
  const { context, page } = await open(browser);
  await signIn(page, "dora", GIVEN);
  await expect(page.getByTestId("signin-choose")).toBeVisible();
  await expect(page.locator(".topbar")).toHaveCount(0);
  expect((await page.request.get("/api/me")).status()).toBe(403);
  // reloaded half-way: still the choice, and the temporary password is asked again
  await page.reload();
  await expect(page.getByTestId("signin-choose")).toBeVisible();
  await page.getByTestId("signin-current").fill(GIVEN);
  await page.getByTestId("signin-new").fill("too short");
  await page.getByTestId("signin-again").fill("too short");
  const before = await place(page, "signin-choose-submit");
  await page.getByTestId("signin-choose-submit").click();
  await expect(page.getByTestId("signin-problem")).toContainText("au moins 10 caractères");
  expect(await place(page, "signin-choose-submit")).toEqual(before);
  await page.getByTestId("signin-new").fill(OTHER);
  await page.getByTestId("signin-again").fill(`${OTHER}!`);
  await page.getByTestId("signin-choose-submit").click();
  await expect(page.getByTestId("signin-problem")).toContainText("diffèrent");
  await page.getByTestId("signin-again").fill(OTHER);
  await page.getByTestId("signin-choose-submit").click();
  await expect(page.getByTestId("user-name")).toHaveText("dora");
  // the given password is over; her own opens
  await page.getByTestId("sign-out").click();
  await signIn(page, "dora", GIVEN);
  await expect(page.getByTestId("signin-problem")).toHaveText("Nom ou mot de passe incorrect.");
  await signIn(page, "dora", OTHER);
  await expect(page.getByTestId("user-name")).toHaveText("dora");
  await context.close();
});

test("somebody given a password can step back and sign in as somebody else", async ({ browser }) => {
  const { context, page } = await open(browser);
  await signIn(page, "gaby", GIVEN);
  await expect(page.getByTestId("signin-choose")).toBeVisible();
  await page.getByTestId("signin-other").click();
  await signIn(page, "bob");
  await expect(page.getByTestId("user-name")).toHaveText("bob");
  await context.close();
});

test("an administrator makes an account, gives another password, removes an account", async ({ browser }) => {
  const { context, page } = await open(browser, "#settings=accounts");
  await signIn(page, "root");
  await expect(page.getByTestId("accounts-built-in")).toBeVisible();
  const row = (name: string) => page.locator(`[data-testid="account-row"][data-name="${name}"]`);
  // an administrator named in the file is out of reach of the page
  await expect(row("root").getByTestId("account-set-password")).toHaveCount(0);
  await expect(row("root").getByTestId("account-delete")).toHaveCount(0);
  await expect(row("alice").getByTestId("account-password")).toContainText("choisi");

  await page.getByTestId("account-new-name").fill("Jules");
  await expect(page.getByTestId("account-add")).toBeDisabled(); // no password yet
  await page.getByTestId("account-new-password").fill(GIVEN);
  await page.getByTestId("account-new-groups").fill("cryoem");
  await page.getByTestId("account-add").click();
  await expect(page.getByTestId("settings-note")).toContainText("jules : compte créé");
  await expect(row("jules").getByTestId("account-password")).toContainText("provisoire");
  await expect(row("jules").getByTestId("account-groups")).toHaveValue("cryoem");

  const other = await open(browser);
  await signIn(other.page, "jules", GIVEN);
  await expect(other.page.getByTestId("signin-choose")).toBeVisible();
  await other.page.getByTestId("signin-new").fill(OTHER);
  await other.page.getByTestId("signin-again").fill(OTHER);
  await other.page.getByTestId("signin-choose-submit").click();
  await expect(other.page.getByTestId("user-name")).toHaveText("jules");

  // another password: his session ends, without a reload on his side
  await row("jules").getByTestId("account-set-password").click();
  await expect(page.getByTestId("account-give")).toBeDisabled();
  await page.getByTestId("account-given").fill("a second given password");
  await page.getByTestId("account-give").click();
  await expect(page.getByTestId("settings-note")).toContainText("jules : mot de passe provisoire donné");
  await expect(row("jules").getByTestId("account-password")).toContainText("provisoire");
  await other.page.getByTestId("mode-settings").click();
  await expect(other.page.getByTestId("signin-form")).toBeVisible();
  await other.context.close();

  // removed, after being asked once more
  await row("hugo").getByTestId("account-delete").click();
  await expect(page.getByTestId("account-sub")).toContainText("Supprimer hugo");
  await page.getByTestId("account-delete-confirm").click();
  await expect(page.getByTestId("settings-note")).toContainText("hugo : compte supprimé");
  await expect(row("hugo")).toHaveCount(0);
  const gone = await open(browser);
  await signIn(gone.page, "hugo");
  await expect(gone.page.getByTestId("signin-problem")).toHaveText("Nom ou mot de passe incorrect.");
  await gone.context.close();

  // what was done is in the log, without any password
  await page.getByTestId("settings-tab-log").click();
  await expect(page.getByTestId("log-table")).toContainText("compte jules : compte créé");
  await expect(page.getByTestId("log-table")).toContainText("compte hugo : supprimé");
  await expect(page.getByTestId("log-table")).not.toContainText(GIVEN);
  await context.close();
});

test("changing one's password in the settings ends the other sessions", async ({ browser }) => {
  const here = await open(browser, "#settings");
  await signIn(here.page, "erin");
  const elsewhere = await open(browser, "#settings");
  await signIn(elsewhere.page, "erin");
  await expect(elsewhere.page.getByTestId("me-name")).toHaveText("erin");

  const { page } = here;
  await page.getByTestId("own-current").fill("not the current one");
  await page.getByTestId("own-new").fill(OTHER);
  await page.getByTestId("own-again").fill(OTHER);
  const before = await place(page, "own-change");
  await page.getByTestId("own-change").click();
  await expect(page.getByTestId("own-said")).toHaveText("Mot de passe actuel incorrect.");
  expect(await place(page, "own-change")).toEqual(before);
  await page.getByTestId("own-current").fill(PASSWORD);
  await page.getByTestId("own-change").click();
  await expect(page.getByTestId("own-said")).toContainText("Mot de passe changé");
  await expect(page.getByTestId("own-current")).toHaveValue("");
  await page.getByTestId("settings-tab-ai").click();
  await expect(page.getByTestId("settings-ai")).toBeVisible(); // this session goes on

  // the other browser is asked to sign in again at its next step, without a reload
  await elsewhere.page.getByTestId("settings-tab-ai").click();
  await expect(elsewhere.page.getByTestId("signin-form")).toBeVisible();
  await signIn(elsewhere.page, "erin");
  await expect(elsewhere.page.getByTestId("signin-problem")).toHaveText("Nom ou mot de passe incorrect.");
  await signIn(elsewhere.page, "erin", OTHER);
  await expect(elsewhere.page.getByTestId("settings-ai")).toBeVisible(); // back where it was
  await here.context.close();
  await elsewhere.context.close();
});

test("a session that ends while the page is open brings the form back, and signing in finds the page again", async ({ browser }) => {
  const { context, page } = await open(browser, "#settings=ai");
  await signIn(page, "frank");
  await expect(page.getByTestId("settings-ai")).toBeVisible();
  expect((await page.request.delete("/api/session")).status()).toBe(200); // closed on the server
  await page.getByTestId("settings-tab-me").click();
  await page.getByTestId("mode-viewer").click();
  await expect(page.getByTestId("signin-form")).toBeVisible();
  await page.goto("/#settings=ai");
  await signIn(page, "frank");
  await expect(page.getByTestId("settings-ai")).toBeVisible();
  await context.close();
});

test("a server that is away is said, and the form comes when it is back, without a reload", async ({ browser }) => {
  const context = await browser.newContext({ baseURL: BASE });
  const page = await context.newPage();
  await page.route("**/api/session", (route) => route.abort("connectionrefused"));
  await page.goto("/");
  await expect(page.getByTestId("signin-wait")).toContainText("Le serveur ne répond pas");
  await page.unroute("**/api/session");
  await expect(page.getByTestId("signin-form")).toBeVisible({ timeout: 10_000 });
  await context.close();
});

test("over plain http from another computer, the page says what travels in clear", async () => {
  // "imagebio.test" is this computer for this browser only: the server as the laboratory reaches it
  const browser = await chromium.launch({ args: ["--host-resolver-rules=MAP imagebio.test 127.0.0.1"] });
  try {
    const context = await browser.newContext({ baseURL: `http://imagebio.test:${PORT}` });
    const page = await context.newPage();
    await page.goto("/");
    await expect(page.getByTestId("signin-foot")).toContainText("Connexion non chiffrée (http)");
    await expect(page.getByTestId("signin-foot")).toContainText("en clair");
    await signIn(page, "ines");
    await expect(page.getByTestId("user-name")).toHaveText("ines");
    await page.goto("/#settings=ai");
    await expect(page.getByTestId("ai-http")).toContainText("en clair");
    await page.getByTestId("settings-tab-me").click();
    await expect(page.getByTestId("own-password")).toBeVisible();
    await expect(page.getByTestId("settings-me")).toContainText("Ce serveur est en http");
  } finally {
    await browser.close();
  }
});
