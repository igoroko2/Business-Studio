import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { RuntimeAuthForm } from "./RuntimeAuthGate";
import { createRuntimeAuthApi, csrfHeaders, parseRuntimeAuthHash } from "./runtime-auth";

const user = {
  id: "2a2ebd90-333e-47a5-b319-6373355e8e1c",
  email: "admin@example.test",
  display_name: "Administrator Testowy",
  role: "admin",
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Runtime authentication client", () => {
  it("removes a legacy credential from the fragment while preserving unrelated values", () => {
    expect(parseRuntimeAuthHash("#runtime_token=secret&source=deployment")).toEqual({
      legacyToken: "secret",
      cleanedHash: "#source=deployment",
    });
    expect(parseRuntimeAuthHash("")).toEqual({ legacyToken: null, cleanedHash: "" });
  });

  it("reads only the CSRF cookie and safely handles a missing or malformed cookie", () => {
    expect(csrfHeaders("theme=dark; business_studio_csrf=csrf%2Btoken; other=value")).toEqual({
      "X-CSRF-Token": "csrf+token",
    });
    expect(csrfHeaders("theme=dark")).toEqual({});
    expect(csrfHeaders("business_studio_csrf=%E0%A4%A")).toEqual({
      "X-CSRF-Token": "%E0%A4%A",
    });
  });

  it("stops at bootstrap when the installation has no account", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({ configured: false }));
    const session = await createRuntimeAuthApi(fetcher).inspect();
    expect(session).toEqual({ configured: false, user: null });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher).toHaveBeenCalledWith("/api/runtime/auth/status", expect.objectContaining({ cache: "no-store" }));
  });

  it("uses an existing cookie session without adding a bearer token", async () => {
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse({ configured: true }))
      .mockResolvedValueOnce(jsonResponse(user));
    const session = await createRuntimeAuthApi(fetcher).inspect();
    expect(session).toEqual({ configured: true, user });
    expect(fetcher).toHaveBeenNthCalledWith(2, "/api/runtime/auth/me", expect.objectContaining({
      credentials: "same-origin",
      cache: "no-store",
    }));
  });

  it("shows login instead of bootstrap when configured accounts have no current session", async () => {
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse({ configured: true }))
      .mockResolvedValueOnce(jsonResponse({ detail: "Wymagane logowanie." }, 401));
    expect(await createRuntimeAuthApi(fetcher).inspect()).toEqual({ configured: true, user: null });
  });

  it("logs in with same-origin cookies and never stores or sends a bearer token", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({ user }));
    const loggedIn = await createRuntimeAuthApi(fetcher).login(user.email, "correct horse battery staple");
    expect(loggedIn).toEqual(user);
    const [, options] = fetcher.mock.calls[0]!;
    expect(options).toMatchObject({ method: "POST", credentials: "same-origin", cache: "no-store" });
    expect(options?.headers).toEqual({ "Content-Type": "application/json" });
    expect(options?.body).toBe(JSON.stringify({ email: user.email, password: "correct horse battery staple" }));
  });

  it("uses the bootstrap token only for the one-time administrator setup request", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({ user }));
    await createRuntimeAuthApi(fetcher).bootstrap(user.email, user.display_name, "correct horse battery staple", "one-time-token");
    const [, options] = fetcher.mock.calls[0]!;
    expect(fetcher).toHaveBeenCalledWith("/api/runtime/auth/bootstrap", expect.any(Object));
    expect(options?.headers).toEqual({
      "Content-Type": "application/json",
      Authorization: "Bearer one-time-token",
    });
    expect(options?.body).toBe(JSON.stringify({
      email: user.email,
      display_name: user.display_name,
      password: "correct horse battery staple",
    }));
  });

  it("sends the readable CSRF cookie with logout and surfaces API errors", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValueOnce(new Response(null, { status: 204 }));
    await createRuntimeAuthApi(fetcher, () => "business_studio_csrf=csrf-value").logout();
    expect(fetcher).toHaveBeenCalledWith("/api/runtime/auth/logout", expect.objectContaining({
      credentials: "same-origin",
      headers: { "X-CSRF-Token": "csrf-value" },
    }));

    const failing = createRuntimeAuthApi(vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({ detail: "Logowanie czasowo zablokowane." }, 429),
    ));
    await expect(failing.login(user.email, "password")).rejects.toThrow("Logowanie czasowo zablokowane.");
  });
});

describe("Runtime auth forms", () => {
  it("renders accessible password login fields", () => {
    const markup = renderToStaticMarkup(<RuntimeAuthForm mode="login" />).toLowerCase();
    expect(markup).toContain("zaloguj się");
    expect(markup).toContain('autocomplete="username"');
    expect(markup).toContain('autocomplete="current-password"');
    expect(markup).toContain('type="email"');
  });

  it("requires the one-time admin link before enabling first-account setup", () => {
    const blocked = renderToStaticMarkup(<RuntimeAuthForm mode="bootstrap" hasBootstrapToken={false} />).toLowerCase();
    expect(blocked).toContain("otwórz link startowy z tokenem administratora");
    expect(blocked).toContain('disabled=""');
    const enabled = renderToStaticMarkup(<RuntimeAuthForm mode="bootstrap" hasBootstrapToken />).toLowerCase();
    expect(enabled).toContain("utwórz konto administratora");
    expect(enabled).toContain("może nadal dawać dostęp po utworzeniu konta");
    expect(enabled).toContain('autocomplete="new-password"');
  });
});
