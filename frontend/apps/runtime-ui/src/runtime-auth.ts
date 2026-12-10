export interface RuntimeAuthUser {
  id: string;
  email: string;
  display_name: string;
  role: string;
}

export interface RuntimeAuthStatus {
  configured: boolean;
}

export function parseRuntimeAuthHash(hash: string): { legacyToken: string | null; cleanedHash: string } {
  const params = new URLSearchParams(hash.startsWith("#") ? hash.slice(1) : hash);
  const legacyToken = params.get("runtime_token");
  params.delete("runtime_token");
  const remaining = params.toString();
  return { legacyToken, cleanedHash: remaining ? `#${remaining}` : "" };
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
