import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { createRuntimeAuthApi, type RuntimeAuthUser } from "./runtime-auth";

type AuthMode = "checking" | "login" | "bootstrap" | "error";

interface RuntimeAuthFormProps {
  mode: AuthMode;
  busy?: boolean;
  error?: string | null;
  hasBootstrapToken?: boolean;
  onLogin?: (event: FormEvent<HTMLFormElement>) => void;
  onBootstrap?: (event: FormEvent<HTMLFormElement>) => void;
  onRetry?: () => void;
}

export function RuntimeAuthForm({
  mode,
  busy = false,
  error = null,
  hasBootstrapToken = false,
  onLogin,
  onBootstrap,
  onRetry,
}: RuntimeAuthFormProps) {
  const message = error && <p className="runtime-auth-error" role="alert">{error}</p>;
  if (mode === "checking") {
    return <main className="runtime-auth-shell"><section className="runtime-auth-card" aria-live="polite">Sprawdzam sesję…</section></main>;
  }
  if (mode === "error") {
    return (
      <main className="runtime-auth-shell">
        <section className="runtime-auth-card" aria-labelledby="runtime-auth-title">
          <h1 id="runtime-auth-title">Nie można sprawdzić logowania</h1>
          {message}
          <button type="button" onClick={onRetry}>Spróbuj ponownie</button>
        </section>
      </main>
    );
  }
  if (mode === "bootstrap") {
    return (
      <main className="runtime-auth-shell">
        <section className="runtime-auth-card" aria-labelledby="runtime-auth-title">
          <p className="runtime-auth-eyebrow">Pierwsze uruchomienie</p>
          <h1 id="runtime-auth-title">Utwórz konto administratora</h1>
          <p className="runtime-auth-help">To konto będzie przypisane do roli administratora z konfiguracji aplikacji.</p>
          {!hasBootstrapToken && (
            <p className="runtime-auth-error" role="alert">
              Aby rozpocząć konfigurację, otwórz link startowy z tokenem administratora przekazany przez administratora wdrożenia.
            </p>
          )}
          {hasBootstrapToken && (
            <p className="runtime-auth-help">
              Link startowy może nadal dawać dostęp po utworzeniu konta. Po konfiguracji poproś administratora wdrożenia o jego unieważnienie.
            </p>
          )}
          {message}
          <form onSubmit={onBootstrap}>
            <label>
              Imię i nazwisko
              <input name="displayName" autoComplete="name" maxLength={100} required disabled={busy || !hasBootstrapToken} />
            </label>
            <label>
              Adres e-mail
              <input name="email" type="email" autoComplete="email" maxLength={254} required disabled={busy || !hasBootstrapToken} />
            </label>
            <label>
              Hasło (minimum 12 znaków)
              <input name="password" type="password" autoComplete="new-password" minLength={12} maxLength={128} required disabled={busy || !hasBootstrapToken} />
            </label>
            <label>
              Powtórz hasło
              <input name="confirmPassword" type="password" autoComplete="new-password" minLength={12} maxLength={128} required disabled={busy || !hasBootstrapToken} />
            </label>
            <button type="submit" disabled={busy || !hasBootstrapToken}>
              {busy ? "Tworzę konto…" : "Utwórz konto"}
            </button>
          </form>
        </section>
      </main>
    );
  }
  return (
    <main className="runtime-auth-shell">
      <section className="runtime-auth-card" aria-labelledby="runtime-auth-title">
        <p className="runtime-auth-eyebrow">Business Studio Runtime</p>
        <h1 id="runtime-auth-title">Zaloguj się</h1>
        {message}
        <form onSubmit={onLogin}>
          <label>
            Adres e-mail
            <input name="email" type="email" autoComplete="username" maxLength={254} required disabled={busy} />
          </label>
          <label>
            Hasło
            <input name="password" type="password" autoComplete="current-password" maxLength={128} required disabled={busy} />
          </label>
          <button type="submit" disabled={busy}>{busy ? "Loguję…" : "Zaloguj się"}</button>
        </form>
      </section>
    </main>
  );
}

export function RuntimeAuthGate({
  legacyToken,
  onAuthenticated,
}: {
  legacyToken: string | null;
  onAuthenticated: (user: RuntimeAuthUser) => void;
}) {
  const api = useMemo(() => createRuntimeAuthApi(), []);
  const [mode, setMode] = useState<AuthMode>("checking");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inspectGeneration = useRef(0);

  const inspect = useCallback(async () => {
    const generation = ++inspectGeneration.current;
    setMode("checking");
    setError(null);
    try {
      const session = await api.inspect();
      if (generation !== inspectGeneration.current) return;
      if (session.user) {
        onAuthenticated(session.user);
        return;
      }
      setMode(session.configured ? "login" : "bootstrap");
    } catch (reason) {
      if (generation !== inspectGeneration.current) return;
      setError(reason instanceof Error ? reason.message : String(reason));
      setMode("error");
    }
  }, [api, onAuthenticated]);

  useEffect(() => {
    void inspect();
    return () => { inspectGeneration.current += 1; };
  }, [inspect]);

  async function handleLogin(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const form = new FormData(event.currentTarget);
    try {
      const user = await api.login(String(form.get("email") ?? ""), String(form.get("password") ?? ""));
      onAuthenticated(user);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  async function handleBootstrap(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!legacyToken) return;
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") ?? "");
    if (password !== String(form.get("confirmPassword") ?? "")) {
      setError("Wpisane hasła nie są takie same.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const user = await api.bootstrap(
        String(form.get("email") ?? ""),
        String(form.get("displayName") ?? ""),
        password,
        legacyToken,
      );
      onAuthenticated(user);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <RuntimeAuthForm
      mode={mode}
      busy={busy}
      error={error}
      hasBootstrapToken={Boolean(legacyToken)}
      onLogin={(event) => void handleLogin(event)}
      onBootstrap={(event) => void handleBootstrap(event)}
      onRetry={() => void inspect()}
    />
  );
}
