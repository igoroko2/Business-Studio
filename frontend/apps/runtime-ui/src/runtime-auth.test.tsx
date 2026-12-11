import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { RuntimeAuthForm } from "./RuntimeAuthGate";
import { RuntimeAccountPanel } from "./RuntimeAccountPanel";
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
      inviteToken: null,
      passwordResetToken: null,
      cleanedHash: "#source=deployment",
    });
    expect(parseRuntimeAuthHash("#invite_token=invite-secret&password_reset_token=reset-secret&source=mail")).toEqual({
      legacyToken: null,
      inviteToken: "invite-secret",
      passwordResetToken: "reset-secret",
      cleanedHash: "#source=mail",
    });
    expect(parseRuntimeAuthHash("")).toEqual({ legacyToken: null, inviteToken: null, passwordResetToken: null, cleanedHash: "" });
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

  it("loads bounded record-audit pages without caching", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(jsonResponse({ events: [], has_more: true }));
    const page = await createRuntimeAuthApi(fetcher).listRecordAudit(50);
    expect(page).toEqual({ events: [], has_more: true });
    expect(fetcher).toHaveBeenCalledWith(
      "/api/runtime/auth/record-audit?limit=50&offset=50",
      expect.objectContaining({ credentials: "same-origin", cache: "no-store" }),
    );
  });

  it("loads and replaces per-user permission overrides with CSRF protection", async () => {
    const overrides = [{
      resource_type: "entity" as const,
      resource_name: "customer",
      action: "read" as const,
      effect: "deny" as const,
      scope: null,
    }];
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse({ user_id: "user-1", role: "sales", overrides }))
      .mockResolvedValueOnce(jsonResponse({ user_id: "user-1", role: "sales", overrides, changed: true, sessions_revoked: 2 }));
    const api = createRuntimeAuthApi(fetcher, () => "business_studio_csrf=csrf-value");

    expect(await api.getUserPermissionOverrides("user/1")).toEqual({ user_id: "user-1", role: "sales", overrides });
    expect(await api.replaceUserPermissionOverrides("user/1", overrides)).toMatchObject({ changed: true, sessions_revoked: 2 });
    expect(fetcher).toHaveBeenNthCalledWith(1, "/api/runtime/auth/users/user%2F1/permissions", expect.objectContaining({ cache: "no-store" }));
    expect(fetcher).toHaveBeenNthCalledWith(2, "/api/runtime/auth/users/user%2F1/permissions", expect.objectContaining({
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": "csrf-value" },
      body: JSON.stringify({ overrides }),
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

  it("completes account setup, password changes, session rotation and admin actions with CSRF", async () => {
    const invite = { id: "invite-1", email: "new@example.test", role: "handlowiec", expires_at: "2026-12-10T12:00:00Z", token: "one-time" };
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(jsonResponse({ user }))
      .mockResolvedValueOnce(jsonResponse({ user }))
      .mockResolvedValueOnce(jsonResponse({ status: "changed" }))
      .mockResolvedValueOnce(jsonResponse(invite))
      .mockResolvedValueOnce(jsonResponse({
        id: "legacy-new", role: "admin", created_at: "2026-12-10T12:00:00Z",
        expires_at: "2027-03-10T12:00:00Z", revoked: false, token: "replacement-secret",
      }, 201))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(jsonResponse({ user_id: user.id, expires_at: "2026-12-10T12:00:00Z", token: "reset" }));
    const api = createRuntimeAuthApi(fetcher, () => "business_studio_csrf=csrf-token");
    await expect(api.acceptInvite("invite", "a sufficiently long password")).resolves.toEqual(user);
    await api.rotateSession();
    await api.changePassword("current password", "new sufficiently long password");
    await api.inviteUser("new@example.test", "New user", "handlowiec");
    await api.rotateLegacyToken("legacy-token-id");
    await api.revokeLegacyToken("legacy-token-id");
    await api.issuePasswordReset(user.id);

    expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
      "/api/runtime/auth/accept-invite",
      "/api/runtime/auth/rotate",
      "/api/runtime/auth/password",
      "/api/runtime/auth/invites",
      "/api/runtime/auth/legacy-tokens/legacy-token-id/rotate",
      "/api/runtime/auth/legacy-tokens/legacy-token-id",
      `/api/runtime/auth/users/${user.id}/password-reset`,
    ]);
    expect(fetcher.mock.calls[2]?.[1]?.headers).toMatchObject({ "X-CSRF-Token": "csrf-token" });
    expect(fetcher.mock.calls[3]?.[1]?.headers).toMatchObject({ "X-CSRF-Token": "csrf-token" });
    expect(fetcher.mock.calls[4]?.[1]?.headers).toMatchObject({ "X-CSRF-Token": "csrf-token" });
    expect(fetcher.mock.calls[5]?.[1]?.headers).toMatchObject({ "X-CSRF-Token": "csrf-token" });
    expect(fetcher.mock.calls[4]?.[1]).toMatchObject({ method: "POST" });
    expect(fetcher.mock.calls[6]?.[1]?.headers).toMatchObject({ "X-CSRF-Token": "csrf-token" });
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

  it("renders password setup for a one-time invitation link", () => {
    const markup = renderToStaticMarkup(<RuntimeAuthForm mode="invite" />).toLowerCase();
    expect(markup).toContain("utwórz konto z zaproszenia");
    expect(markup).toContain("48 godzinach");
    expect(markup).toContain('autocomplete="new-password"');
  });

  it("shows account administration only to a Blueprint administrator", () => {
    const adminMarkup = renderToStaticMarkup(
      <RuntimeAccountPanel user={user} roles={[{ name: "admin", admin: true }]} entities={[]} pages={[]} onClose={() => undefined} onSessionRevoked={() => undefined} />,
    ).toLowerCase();
    expect(adminMarkup).toContain("użytkownicy");
    expect(adminMarkup).toContain("tokeny zgodności");
    expect(adminMarkup).toContain("zdarzenia bezpieczeństwa");
    expect(adminMarkup).toContain("historia operacji");

    const userMarkup = renderToStaticMarkup(
      <RuntimeAccountPanel
        user={{ ...user, role: "handlowiec" }}
        roles={[{ name: "handlowiec", admin: false }]}
        entities={[]}
        pages={[]}
        onClose={() => undefined}
        onSessionRevoked={() => undefined}
      />,
    ).toLowerCase();
    expect(userMarkup).not.toContain("tokeny zgodności");
    expect(userMarkup).not.toContain("zdarzenia bezpieczeństwa");
    expect(userMarkup).not.toContain("historia operacji");
    expect(userMarkup).toContain("dostosuj uprawnienia");
  });
});
