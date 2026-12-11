import { readFile, stat } from "node:fs/promises";
import type { AddressInfo } from "node:net";
import { resolve } from "node:path";

import { expect, test, type Page, type Route } from "@playwright/test";
import { preview } from "vite";

// Playwright loads spec files through its CommonJS transform in repositories without
// package.json `type: module`; resolve paths from the npm script's repository cwd.
const repositoryRoot = process.cwd();
const runtimeRoot = resolve(repositoryRoot, "frontend/apps/runtime-ui");
const runtimeDist = resolve(runtimeRoot, "dist");
let blueprint: Record<string, unknown> = {};
const testUser = {
  id: "2a2ebd90-333e-47a5-b319-6373355e8e1c",
  email: "admin@example.test",
  display_name: "Administrator E2E",
  role: "admin",
};

let runtimeUi: { origin: string; close: () => Promise<void> } = { origin: "", close: async () => undefined };

test.beforeAll(async () => {
  blueprint = JSON.parse(
    await readFile(resolve(repositoryRoot, "blueprint/examples/mini-crm.json"), "utf-8"),
  ) as Record<string, unknown>;
  runtimeUi = await serveRuntimeUi();
});

test.afterAll(async () => {
  await runtimeUi.close();
});

// Serve the production Vite build of the actual Runtime UI on a separate origin. The
// API is controlled by each test below; backend auth, cookies, CSRF, token lifecycle,
// authorization and persistence are covered by the companion FastAPI/PostgreSQL tests.
async function serveRuntimeUi(): Promise<{ origin: string; close: () => Promise<void> }> {
  await stat(resolve(runtimeDist, "index.html"));
  const server = await preview({
    root: runtimeRoot,
    configFile: resolve(runtimeRoot, "vite.config.ts"),
    preview: { host: "127.0.0.1", port: 0, strictPort: false },
  });
  const address = server.httpServer.address();
  if (!address || typeof address === "string") {
    await server.close();
    throw new Error("Runtime UI test server did not bind a TCP port.");
  }
  return {
    origin: `http://127.0.0.1:${(address as AddressInfo).port}`,
    close: () => server.close(),
  };
}
interface AuthMockState {
  configured: boolean;
  authenticated: boolean;
  requests: Array<{ method: string; path: string; authorization?: string; csrf?: string; body?: unknown }>;
  onBootstrap?: (route: Route) => Promise<void>;
  onInvite?: (route: Route) => Promise<void>;
  onPasswordReset?: (route: Route) => Promise<void>;
  onLogin?: (route: Route) => Promise<void>;
}

async function installRuntimeApi(page: Page, state: AuthMockState): Promise<void> {
  await page.route("**/api/runtime/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const headers = await request.allHeaders();
    let body: unknown;
    try {
      body = request.postDataJSON();
    } catch {
      body = undefined;
    }
    state.requests.push({
      method: request.method(),
      path,
      authorization: headers.authorization,
      csrf: headers["x-csrf-token"],
      body,
    });

    if (path === "/api/runtime/auth/status") {
      await reply(route, 200, { configured: state.configured });
      return;
    }
    if (path === "/api/runtime/auth/me") {
      if (state.authenticated) await reply(route, 200, testUser);
      else await reply(route, 401, { detail: "Wymagane logowanie." });
      return;
    }
    if (path === "/api/runtime/auth/bootstrap" && request.method() === "POST") {
      if (state.onBootstrap) await state.onBootstrap(route);
      else await authenticate(route, page, state);
      return;
    }
    if (path === "/api/runtime/auth/accept-invite" && request.method() === "POST") {
      if (state.onInvite) await state.onInvite(route);
      else await reply(route, 400, { detail: "Zaproszenie wygasło." });
      return;
    }
    if (path === "/api/runtime/auth/password-reset" && request.method() === "POST") {
      if (state.onPasswordReset) await state.onPasswordReset(route);
      else await reply(route, 400, { detail: "Link resetujący wygasł." });
      return;
    }
    if (path === "/api/runtime/auth/login" && request.method() === "POST") {
      if (state.onLogin) await state.onLogin(route);
      else await reply(route, 401, { detail: "Nieprawidłowy adres e-mail lub hasło." });
      return;
    }
    if (path === "/api/runtime/auth/logout" && request.method() === "POST") {
      state.authenticated = false;
      await route.fulfill({ status: 204, body: "" });
      return;
    }
    if (path === "/api/runtime/blueprint") {
      await reply(route, 200, blueprint);
      return;
    }
    if (path === "/api/runtime/license") {
      await reply(route, 200, { status: "active", read_only: false, message: null });
      return;
    }

    // Empty synthetic record sets let the actual Runtime UI render the sample Blueprint.
    await reply(route, request.method() === "GET" ? 200 : 404, request.method() === "GET" ? [] : { detail: "Not found." });
  });
}

async function authenticate(route: Route, page: Page, state: AuthMockState, status = 201): Promise<void> {
  state.configured = true;
  state.authenticated = true;
  await page.context().addCookies([
    { name: "business_studio_session", value: "synthetic-session", url: runtimeUi.origin, httpOnly: true, sameSite: "Lax" },
    { name: "business_studio_csrf", value: "synthetic-csrf", url: runtimeUi.origin, sameSite: "Lax" },
  ]);
  await reply(route, status, { user: testUser });
}

async function reply(route: Route, status: number, body: unknown): Promise<void> {
  await route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
}

test("bootstrap, login and logout run through the built Runtime UI without leaking the one-time token", async ({ page }) => {
  const state: AuthMockState = { configured: false, authenticated: false, requests: [] };
  state.onLogin = async (route) => {
    const body = route.request().postDataJSON() as { password?: string };
    if (body.password === "Strong-password-2026") await authenticate(route, page, state, 200);
    else await reply(route, 401, { detail: "Nieprawidłowy adres e-mail lub hasło." });
  };
  await installRuntimeApi(page, state);
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));

  await page.goto(`${runtimeUi.origin}/#runtime_token=synthetic-bootstrap-secret&source=install`);
  await expect(page.getByRole("heading", { name: "Utwórz konto administratora" })).toBeVisible();
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("#source=install");
  await expect(page.getByLabel("Adres e-mail")).toBeVisible();

  await page.getByLabel("Imię i nazwisko").fill(testUser.display_name);
  await page.getByLabel("Adres e-mail").fill(testUser.email);
  await page.getByLabel("Hasło (minimum 12 znaków)").fill("Strong-password-2026");
  await page.getByLabel("Powtórz hasło").fill("Different-password-2026");
  await page.getByRole("button", { name: "Utwórz konto" }).click();
  await expect(page.getByRole("alert")).toHaveText("Wpisane hasła nie są takie same.");
  expect(state.requests.some((request) => request.path === "/api/runtime/auth/bootstrap")).toBe(false);

  await page.getByLabel("Powtórz hasło").fill("Strong-password-2026");
  await page.getByRole("button", { name: "Utwórz konto" }).click();
  await expect(page.locator(".runtime-session-user")).toHaveText(`${testUser.display_name} · ${testUser.role}`);
  await expect(page.getByRole("button", { name: "Wyloguj" })).toBeVisible();

  const bootstrap = state.requests.find((request) => request.path === "/api/runtime/auth/bootstrap");
  expect(bootstrap?.authorization).toBe("Bearer synthetic-bootstrap-secret");
  expect(bootstrap?.body).toEqual({ email: testUser.email, display_name: testUser.display_name, password: "Strong-password-2026" });
  expect(JSON.stringify(bootstrap?.body)).not.toContain("synthetic-bootstrap-secret");
  await expect.poll(() => page.evaluate(() => `${window.location.href}${window.localStorage.length}${window.sessionStorage.length}`))
    .not.toContain("synthetic-bootstrap-secret");

  await page.getByRole("button", { name: "Wyloguj" }).click();
  await expect(page.getByRole("heading", { name: "Zaloguj się" })).toBeVisible();
  const logout = state.requests.find((request) => request.path === "/api/runtime/auth/logout");
  expect(logout?.csrf).toBe("synthetic-csrf");

  await page.getByLabel("Adres e-mail").fill(testUser.email);
  await page.getByLabel("Hasło").fill("Strong-password-2026");
  await page.getByRole("button", { name: "Zaloguj się" }).click();
  await expect(page.locator(".runtime-session-user")).toHaveText(`${testUser.display_name} · ${testUser.role}`);

  await page.getByRole("button", { name: "Wyloguj" }).click();
  await expect(page.getByRole("heading", { name: "Zaloguj się" })).toBeVisible();
  await page.getByLabel("Adres e-mail").fill(testUser.email);
  await page.getByLabel("Hasło").fill("incorrect-password");
  await page.getByRole("button", { name: "Zaloguj się" }).click();
  await expect(page.getByRole("alert")).toHaveText("Nieprawidłowy adres e-mail lub hasło.");
  const logins = state.requests.filter((request) => request.path === "/api/runtime/auth/login");
  expect(logins).toHaveLength(2);
  expect(logins.every((login) => login.authorization === undefined)).toBe(true);
  expect(logins[0]?.body).toEqual({ email: testUser.email, password: "Strong-password-2026" });
  expect(logins[1]?.body).toEqual({ email: testUser.email, password: "incorrect-password" });
  expect(pageErrors).toEqual([]);
});

test("invitation and password-reset links scrub URL fragments and reject expired secrets clearly", async ({ page }) => {
  const state: AuthMockState = { configured: true, authenticated: false, requests: [] };
  await installRuntimeApi(page, state);

  await page.goto(`${runtimeUi.origin}/#invite_token=synthetic-invite-secret&source=mail`);
  await expect(page.getByRole("heading", { name: "Utwórz konto z zaproszenia" })).toBeVisible();
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("#source=mail");
  await page.getByLabel("Nowe hasło (minimum 12 znaków)").fill("Invite-password-2026");
  await page.getByLabel("Powtórz hasło").fill("Different-password-2026");
  await page.getByRole("button", { name: "Aktywuj konto" }).click();
  await expect(page.getByRole("alert")).toHaveText("Wpisane hasła nie są takie same.");
  expect(state.requests.some((request) => request.path === "/api/runtime/auth/accept-invite")).toBe(false);

  await page.getByLabel("Powtórz hasło").fill("Invite-password-2026");
  await page.getByRole("button", { name: "Aktywuj konto" }).click();
  await expect(page.getByRole("alert")).toHaveText("Zaproszenie wygasło.");
  const invitation = state.requests.find((request) => request.path === "/api/runtime/auth/accept-invite");
  expect(invitation?.body).toEqual({ token: "synthetic-invite-secret", password: "Invite-password-2026" });
  await expect.poll(() => page.evaluate(() => `${window.location.href}${window.localStorage.length}${window.sessionStorage.length}`))
    .not.toContain("synthetic-invite-secret");

  // A reset link is opened from a fresh email/browser navigation, not by changing
  // the hash in an already-mounted Runtime UI (which only parses tokens at startup).
  const resetPage = await page.context().newPage();
  await installRuntimeApi(resetPage, state);
  await resetPage.goto(`${runtimeUi.origin}/#password_reset_token=synthetic-reset-secret&source=mail`);
  await expect(resetPage.getByRole("heading", { name: "Ustaw nowe hasło" })).toBeVisible();
  await expect.poll(() => resetPage.evaluate(() => window.location.hash)).toBe("#source=mail");
  await resetPage.getByLabel("Nowe hasło (minimum 12 znaków)").fill("Reset-password-2026");
  await resetPage.getByLabel("Powtórz hasło").fill("Reset-password-2026");
  await resetPage.getByRole("button", { name: "Zmień hasło" }).click();
  await expect(resetPage.getByRole("alert")).toHaveText("Link resetujący wygasł.");
  const reset = state.requests.find((request) => request.path === "/api/runtime/auth/password-reset");
  expect(reset?.body).toEqual({ token: "synthetic-reset-secret", password: "Reset-password-2026" });
  await expect.poll(() => resetPage.evaluate(() => `${window.location.href}${window.localStorage.length}${window.sessionStorage.length}`))
    .not.toContain("synthetic-reset-secret");
});

