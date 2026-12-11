export interface RuntimeAuthUser {
  id: string;
  email: string;
  display_name: string;
  role: string;
}

export interface RuntimeAuthStatus {
  configured: boolean;
}

export function parseRuntimeAuthHash(hash: string): {
  legacyToken: string | null;
  inviteToken: string | null;
  passwordResetToken: string | null;
  cleanedHash: string;
} {
  const params = new URLSearchParams(hash.startsWith("#") ? hash.slice(1) : hash);
  const legacyToken = params.get("runtime_token");
  const inviteToken = params.get("invite_token");
  const passwordResetToken = params.get("password_reset_token");
  params.delete("runtime_token");
  params.delete("invite_token");
  params.delete("password_reset_token");
  const remaining = params.toString();
  return {
    legacyToken,
    inviteToken,
    passwordResetToken,
    cleanedHash: remaining ? `#${remaining}` : "",
  };
}

export function csrfHeaders(cookieHeader: string): Record<string, string> {
  const cookie = cookieHeader
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith("business_studio_csrf="));
  if (!cookie) return {};
  const value = cookie.slice("business_studio_csrf=".length);
  if (!value) return {};
  try {
    return { "X-CSRF-Token": decodeURIComponent(value) };
  } catch {
    return { "X-CSRF-Token": value };
  }
}

async function responseError(response: Response): Promise<Error> {
  let detail = `Runtime API odpowiedziało ${response.status}.`;
  try {
    const body = await response.json() as { detail?: unknown };
    if (typeof body.detail === "string") detail = body.detail;
  } catch {
    // Keep the HTTP status message when the endpoint has no JSON response.
  }
  return new Error(detail);
}

function browserCookieHeader(): string {
  return typeof document === "undefined" ? "" : document.cookie;
}

export function createRuntimeAuthApi(
  fetcher: typeof fetch = fetch,
  readCookieHeader: () => string = browserCookieHeader,
) {
  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const response = await fetcher(path, {
      credentials: "same-origin",
      cache: "no-store",
      ...init,
    });
    if (!response.ok) throw await responseError(response);
    if (response.status === 204) return undefined as T;
    return await response.json() as T;
  }

  async function getStatus(): Promise<RuntimeAuthStatus> {
    const response = await fetcher("/api/runtime/auth/status", {
      credentials: "same-origin",
      cache: "no-store",
    });
    if (!response.ok) throw await responseError(response);
    const body = await response.json() as Partial<RuntimeAuthStatus>;
    if (typeof body.configured !== "boolean") {
      throw new Error("Runtime zwrócił nieprawidłowy status kont.");
    }
    return { configured: body.configured };
  }

  async function getCurrentUser(): Promise<RuntimeAuthUser | null> {
    const response = await fetcher("/api/runtime/auth/me", {
      credentials: "same-origin",
      cache: "no-store",
    });
    if (response.status === 401) return null;
    if (!response.ok) throw await responseError(response);
    return await response.json() as RuntimeAuthUser;
  }

  async function inspect(): Promise<{ configured: boolean; user: RuntimeAuthUser | null }> {
    const status = await getStatus();
    if (!status.configured) return { configured: false, user: null };
    return { configured: true, user: await getCurrentUser() };
  }

  async function authenticate(
    path: "/api/runtime/auth/login" | "/api/runtime/auth/bootstrap",
    payload: Record<string, string>,
    legacyToken?: string,
  ): Promise<RuntimeAuthUser> {
    const response = await fetcher(path, {
      method: "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        ...(legacyToken ? { Authorization: `Bearer ${legacyToken}` } : {}),
      },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw await responseError(response);
    const body = await response.json() as { user?: RuntimeAuthUser };
    if (!body.user?.id || !body.user.role) {
      throw new Error("Runtime nie zwrócił danych zalogowanego użytkownika.");
    }
    return body.user;
  }

  return {
    inspect,
    login: (email: string, password: string) => authenticate(
      "/api/runtime/auth/login",
      { email, password },
    ),
    bootstrap: (email: string, displayName: string, password: string, legacyToken: string) => authenticate(
      "/api/runtime/auth/bootstrap",
      { email, display_name: displayName, password },
      legacyToken,
    ),
    acceptInvite: async (token: string, password: string) => {
      const body = await request<{ user?: RuntimeAuthUser }>("/api/runtime/auth/accept-invite", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token, password }),
      });
      if (!body.user?.id || !body.user.role) throw new Error("Runtime nie zwrócił danych nowego konta.");
      return body.user;
    },
    completePasswordReset: (token: string, password: string) => request<{ user: RuntimeAuthUser }>(
      "/api/runtime/auth/password-reset",
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token, password }) },
    ),
    changePassword: (currentPassword: string, newPassword: string) => request<{ status: string }>(
      "/api/runtime/auth/password",
      {
        method: "POST",
        headers: { "Content-Type": "application/json", ...csrfHeaders(readCookieHeader()) },
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      },
    ),
    rotateSession: () => request<{ user: RuntimeAuthUser }>("/api/runtime/auth/rotate", {
      method: "POST",
      headers: csrfHeaders(readCookieHeader()),
    }),
    listSessions: () => request<RuntimeAuthSession[]>("/api/runtime/auth/sessions"),
    revokeSession: (sessionId: string) => request<void>(
      `/api/runtime/auth/sessions/${encodeURIComponent(sessionId)}`,
      { method: "DELETE", headers: csrfHeaders(readCookieHeader()) },
    ),
    listUsers: () => request<RuntimeManagedUser[]>("/api/runtime/auth/users"),
    getUserPermissionOverrides: (userId: string) => request<RuntimeUserPermissionSet>(
      `/api/runtime/auth/users/${encodeURIComponent(userId)}/permissions`,
    ),
    replaceUserPermissionOverrides: (
      userId: string,
      overrides: RuntimeUserPermissionOverride[],
    ) => request<RuntimeUserPermissionSet & { changed: boolean; sessions_revoked?: number }>(
      `/api/runtime/auth/users/${encodeURIComponent(userId)}/permissions`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...csrfHeaders(readCookieHeader()) },
        body: JSON.stringify({ overrides }),
      },
    ),
    inviteUser: (email: string, displayName: string, role: string) => request<RuntimeInvite>(
      "/api/runtime/auth/invites",
      {
        method: "POST",
        headers: { "Content-Type": "application/json", ...csrfHeaders(readCookieHeader()) },
        body: JSON.stringify({ email, display_name: displayName, role }),
      },
    ),
    updateUser: (userId: string, values: { role?: string; active?: boolean }) => request<RuntimeManagedUser>(
      `/api/runtime/auth/users/${encodeURIComponent(userId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json", ...csrfHeaders(readCookieHeader()) },
        body: JSON.stringify(values),
      },
    ),
    issuePasswordReset: (userId: string) => request<RuntimePasswordReset>(
      `/api/runtime/auth/users/${encodeURIComponent(userId)}/password-reset`,
      { method: "POST", headers: csrfHeaders(readCookieHeader()) },
    ),
    listLegacyTokens: () => request<RuntimeLegacyToken[]>("/api/runtime/auth/legacy-tokens"),
    rotateLegacyToken: (tokenId: string) => request<RuntimeLegacyTokenRotation>(
      `/api/runtime/auth/legacy-tokens/${encodeURIComponent(tokenId)}/rotate`,
      { method: "POST", headers: csrfHeaders(readCookieHeader()) },
    ),
    revokeLegacyToken: (tokenId: string) => request<void>(
      `/api/runtime/auth/legacy-tokens/${encodeURIComponent(tokenId)}`,
      { method: "DELETE", headers: csrfHeaders(readCookieHeader()) },
    ),
    listSecurityEvents: () => request<RuntimeSecurityEvent[]>("/api/runtime/auth/security-events?limit=100"),
    listRecordAudit: (offset = 0) => request<RuntimeRecordAuditPage>(
      `/api/runtime/auth/record-audit?limit=50&offset=${offset}`,
    ),
    async logout(): Promise<void> {
      const response = await fetcher("/api/runtime/auth/logout", {
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        headers: csrfHeaders(readCookieHeader()),
      });
      if (!response.ok) throw await responseError(response);
    },
  };
}

export interface RuntimeAuthSession {
  id: string;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  current: boolean;
  revoked: boolean;
}

export interface RuntimeManagedUser {
  id: string;
  email: string;
  display_name: string;
  role: string;
  active: boolean;
  created_at: string;
}

export interface RuntimeUserPermissionOverride {
  resource_type: "entity" | "page";
  resource_name: string;
  action: "read" | "create" | "update" | "delete" | "access";
  effect: "allow" | "deny";
  scope: "own" | "all" | null;
}

export interface RuntimeUserPermissionSet {
  user_id: string;
  role: string;
  overrides: RuntimeUserPermissionOverride[];
}

export interface RuntimeInvite {
  id: string;
  email: string;
  role: string;
  expires_at: string;
  token: string;
}

export interface RuntimePasswordReset {
  user_id: string;
  expires_at: string;
  token: string;
}

export interface RuntimeLegacyToken {
  id: string;
  role: string;
  created_at: string;
  expires_at: string | null;
  revoked: boolean;
}

export interface RuntimeLegacyTokenRotation {
  id: string;
  role: string;
  created_at: string;
  expires_at: string;
  token: string;
}

export interface RuntimeSecurityEvent {
  id: number;
  actor_user_id: string | null;
  event: string;
  target_id: string | null;
  occurred_at: string;
}

export interface RuntimeRecordAuditEvent {
  id: number;
  entity_name: string;
  record_id: number;
  event: "created" | "updated" | "deleted";
  actor_user_id: string | null;
  actor_display_name: string | null;
  actor_email: string | null;
  actor_role: string;
  occurred_at: string;
  changed_fields: string[];
  snapshot_complete: boolean;
}

export interface RuntimeRecordAuditPage {
  events: RuntimeRecordAuditEvent[];
  has_more: boolean;
}
