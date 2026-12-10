import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { createRuntimeAuthApi, type RuntimeAuthUser } from "./runtime-auth";

type AuthMode = "checking" | "login" | "bootstrap" | "invite" | "password-reset" | "error";

interface RuntimeAuthFormProps {
  mode: AuthMode;
  busy?: boolean;
  error?: string | null;
  hasBootstrapToken?: boolean;
  success?: string | null;
  onLogin?: (event: FormEvent<HTMLFormElement>) => void;
  onBootstrap?: (event: FormEvent<HTMLFormElement>) => void;
  onRetry?: () => void;
  onCompleteToken?: (event: FormEvent<HTMLFormElement>) => void;
}

export function RuntimeAuthForm({
  mode,
  busy = false,
  error = null,
  hasBootstrapToken = false,
  success = null,
  onLogin,
  onBootstrap,
  onRetry,
  onCompleteToken,
}: RuntimeAuthFormProps) {
  const message = error && <p className="runtime-auth-error" role="alert">{error}</p>;
  const confirmation = success && <p className="runtime-auth-success" role="status">{success}</p>;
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
  if (mode === "invite" || mode === "password-reset") {
    const acceptingInvite = mode === "invite";
    return (
      <main className="runtime-auth-shell">
        <section className="runtime-auth-card" aria-labelledby="runtime-auth-title">
          <p className="runtime-auth-eyebrow">Business Studio Runtime</p>
          <h1 id="runtime-auth-title">{acceptingInvite ? "Utwórz konto z zaproszenia" : "Ustaw nowe hasło"}</h1>
          <p className="runtime-auth-help">
            {acceptingInvite
              ? "Link jest jednorazowy i wygasa po 48 godzinach. Ustaw hasło, aby aktywować konto."
              : "Link jest jednorazowy i wygasa po godzinie. Po zmianie hasła zaloguj się ponownie."}
          </p>
          {message}
          <form onSubmit={onCompleteToken}>
            <label>
              Nowe hasło (minimum 12 znaków)
              <input name="password" type="password" autoComplete="new-password" minLength={12} maxLength={128} required disabled={busy} />
            </label>
            <label>
              Powtórz hasło
              <input name="confirmPassword" type="password" autoComplete="new-password" minLength={12} maxLength={128} required disabled={busy} />
            </label>
            <button type="submit" disabled={busy}>
              {busy ? "Zapisuję…" : acceptingInvite ? "Aktywuj konto" : "Zmień hasło"}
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
        {confirmation}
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
        <p className="runtime-auth-help">Nie pamiętasz hasła? Poproś administratora systemu o bezpieczny link resetujący.</p>
      </section>
    </main>
  );
}

export function RuntimeAuthGate({
  legacyToken,
  inviteToken,
  passwordResetToken,
  onAuthenticated,
}: {
  legacyToken: string | null;
  inviteToken: string | null;
  passwordResetToken: string | null;
  onAuthenticated: (user: RuntimeAuthUser) => void;
}) {
  const api = useMemo(() => createRuntimeAuthApi(), []);
  const [mode, setMode] = useState<AuthMode>("checking");
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const inspectGeneration = useRef(0);

  const inspect = useCallback(async () => {
    const generation = ++inspectGeneration.current;
    setMode("checking");
    setError(null);
    setSuccess(null);
    try {
      const session = await api.inspect();
      if (generation !== inspectGeneration.current) return;
      const suppliedTokens = [legacyToken, inviteToken, passwordResetToken].filter(Boolean).length;
      if (suppliedTokens > 1) {
        throw new Error("Link zawiera kilka tokenów dostępu. Użyj jednego linku z zaproszeniem, resetem lub startem.");
      }
      if (inviteToken || passwordResetToken) {
        setMode(inviteToken ? "invite" : "password-reset");
        return;
      }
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
  }, [api, inviteToken, legacyToken, onAuthenticated, passwordResetToken]);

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

  async function handleTokenCompletion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("password") ?? "");
    if (password !== String(form.get("confirmPassword") ?? "")) {
      setError("Wpisane hasła nie są takie same.");
      return;
    }
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      if (inviteToken) {
        onAuthenticated(await api.acceptInvite(inviteToken, password));
      } else if (passwordResetToken) {
        await api.completePasswordReset(passwordResetToken, password);
        setSuccess("Hasło zostało zmienione. Zaloguj się nowym hasłem.");
        setMode("login");
      } else {
        setError("Link nie zawiera aktywnego tokenu.");
        setMode("login");
      }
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
      success={success}
      hasBootstrapToken={Boolean(legacyToken)}
      onLogin={(event) => void handleLogin(event)}
      onBootstrap={(event) => void handleBootstrap(event)}
      onCompleteToken={(event) => void handleTokenCompletion(event)}
      onRetry={() => void inspect()}
    />
  );
}
