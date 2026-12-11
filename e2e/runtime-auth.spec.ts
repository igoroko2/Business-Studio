import { createServer, type Server } from "node:http";
import { readFile, stat } from "node:fs/promises";
import type { AddressInfo } from "node:net";
import { dirname, extname, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test, type Page, type Route } from "@playwright/test";

const here = dirname(fileURLToPath(import.meta.url));
const runtimeDist = resolve(here, "../frontend/apps/runtime-ui/dist");
const blueprint = JSON.parse(
  await readFile(resolve(here, "../blueprint/examples/mini-crm.json"), "utf-8"),
) as Record<string, unknown>;
const testUser = {
  id: "2a2ebd90-333e-47a5-b319-6373355e8e1c",
  email: "admin@example.test",
  display_name: "Administrator E2E",
  role: "admin",
};

let runtimeUi: { origin: string; close: () => Promise<void> } = { origin: "", close: async () => undefined };

test.beforeAll(async () => {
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
  const root = resolve(runtimeDist);
  const rootPrefix = `${root}${sep}`;
  const server: Server = createServer(async (request, response) => {
    let pathname: string;
    try {
      pathname = decodeURIComponent(new URL(request.url ?? "/", "http://127.0.0.1").pathname);
    } catch {
      response.writeHead(400).end();
      return;
    }

    const candidate = resolve(root, `.${pathname}`);
    if (candidate !== root && !candidate.startsWith(rootPrefix)) {
      response.writeHead(404).end();
      return;
    }

    let file = candidate;
    try {
      if (!(await stat(file)).isFile()) file = resolve(root, "index.html");
    } catch {
      if (extname(pathname)) {
        response.writeHead(404).end();
        return;
      }
      file = resolve(root, "index.html");
    }

    try {
      const content = await readFile(file);
      const contentType = new Map([
        [".html", "text/html; charset=utf-8"],
        [".js", "text/javascript; charset=utf-8"],
        [".css", "text/css; charset=utf-8"],
        [".svg", "image/svg+xml"],
        [".woff2", "font/woff2"],
      ]).get(extname(file)) ?? "application/octet-stream";
      response.writeHead(200, {
        "Cache-Control": "no-store",
        "Content-Type": contentType,
        "X-Content-Type-Options": "nosniff",
      }).end(content);
    } catch {
      response.writeHead(500).end();
    }
  });

  await new Promise<void>((resolvePromise, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolvePromise);
  });
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("Runtime UI test server did not bind a TCP port.");
  const origin = `http://127.0.0.1:${(address as AddressInfo).port}`;

  return {
    origin,
    close: () => new Promise<void>((resolvePromise, reject) => {
      server.close((error) => error ? reject(error) : resolvePromise());
      server.closeAllConnections();
    }),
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

async function authenticate(route: Route, page: Page, state: AuthMockState): Promise<void> {
  state.configured = true;
  state.authenticated = true;
  await page.context().addCookies([
    { name: "business_studio_session", value: "synthetic-session", url: runtimeUi.origin, httpOnly: true, sameSite: "Lax" },
    { name: "business_studio_csrf", value: "synthetic-csrf", url: runtimeUi.origin, sameSite: "Lax" },
  ]);
  await reply(route, 201, { user: testUser });
}

async function reply(route: Route, status: number, body: unknown): Promise<void> {
  await route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
}

test("bootstrap, login and logout run through the built Runtime UI without leaking the one-time token", async ({ page }) => {
  const state: AuthMockState = { configured: false, authenticated: false, requests: [] };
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
  await page.getByLabel("Hasło").fill("incorrect-password");
  await page.getByRole("button", { name: "Zaloguj się" }).click();
  await expect(page.getByRole("alert")).toHaveText("Nieprawidłowy adres e-mail lub hasło.");
  const login = state.requests.find((request) => request.path === "/api/runtime/auth/login");
  expect(login?.authorization).toBeUndefined();
  expect(login?.body).toEqual({ email: testUser.email, password: "incorrect-password" });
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

  await page.goto(`${runtimeUi.origin}/#password_reset_token=synthetic-reset-secret&source=mail`);
  await expect(page.getByRole("heading", { name: "Ustaw nowe hasło" })).toBeVisible();
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("#source=mail");
  await page.getByLabel("Nowe hasło (minimum 12 znaków)").fill("Reset-password-2026");
  await page.getByLabel("Powtórz hasło").fill("Reset-password-2026");
  await page.getByRole("button", { name: "Zmień hasło" }).click();
  await expect(page.getByRole("alert")).toHaveText("Link resetujący wygasł.");
  const reset = state.requests.find((request) => request.path === "/api/runtime/auth/password-reset");
  expect(reset?.body).toEqual({ token: "synthetic-reset-secret", password: "Reset-password-2026" });
  await expect.poll(() => page.evaluate(() => `${window.location.href}${window.localStorage.length}${window.sessionStorage.length}`))
    .not.toContain("synthetic-reset-secret");
});

