import { useEffect, useMemo, useState, type FormEvent } from "react";
import type { Entity, Page, Role } from "@business-studio/renderer";

import {
  createRuntimeAuthApi,
  type RuntimeAuthSession,
  type RuntimeAuthUser,
  type RuntimeLegacyToken,
  type RuntimeManagedUser,
  type RuntimeUserPermissionOverride,
  type RuntimeRecordAuditEvent,
  type RuntimeSecurityEvent,
} from "./runtime-auth";

type AccountTab = "account" | "sessions" | "users" | "legacy" | "audit" | "record-audit";
type RoleOption = Pick<Role, "name" | "admin">;
type PermissionAction = RuntimeUserPermissionOverride["action"];

const ENTITY_PERMISSION_ACTIONS: { id: Exclude<PermissionAction, "access">; label: string }[] = [
  { id: "read", label: "Odczyt" },
  { id: "create", label: "Tworzenie" },
  { id: "update", label: "Edycja" },
  { id: "delete", label: "Usuwanie" },
];

const PERMISSION_EFFECT_LABELS = [
  { value: "inherit", label: "Z roli" },
  { value: "allow", label: "Dozwól" },
  { value: "deny", label: "Zablokuj" },
] as const;

function displayDate(value: string | null): string {
  if (!value) return "Bez terminu";
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "Nieznana data" : date.toLocaleString("pl-PL");
}

function tokenLink(token: string, field: "invite_token" | "password_reset_token"): string {
  const url = new URL(window.location.href);
  url.hash = new URLSearchParams({ [field]: token }).toString();
  return url.toString();
}

export function RuntimeAccountPanel({
  user,
  roles,
  entities,
  pages,
  onClose,
  onSessionRevoked,
}: {
  user: RuntimeAuthUser;
  roles: RoleOption[];
  entities: Pick<Entity, "name" | "label">[];
  pages: Pick<Page, "id" | "title">[];
  onClose: () => void;
  onSessionRevoked: () => void;
}) {
  const api = useMemo(() => createRuntimeAuthApi(), []);
  const isAdmin = Boolean(roles.find((role) => role.name === user.role)?.admin);
  const defaultInviteRole = roles.find((role) => !role.admin)?.name ?? roles[0]?.name ?? "";
  const [tab, setTab] = useState<AccountTab>("account");
  const [sessions, setSessions] = useState<RuntimeAuthSession[]>([]);
  const [users, setUsers] = useState<RuntimeManagedUser[]>([]);
  const [drafts, setDrafts] = useState<Record<string, { role: string; active: boolean }>>({});
  const [permissionTargetId, setPermissionTargetId] = useState<string | null>(null);
  const [permissionDrafts, setPermissionDrafts] = useState<Record<string, RuntimeUserPermissionOverride[]>>({});
  const [legacyTokens, setLegacyTokens] = useState<RuntimeLegacyToken[]>([]);
  const [events, setEvents] = useState<RuntimeSecurityEvent[]>([]);
  const [recordAudit, setRecordAudit] = useState<RuntimeRecordAuditEvent[]>([]);
  const [recordAuditHasMore, setRecordAuditHasMore] = useState(false);
  const [recordAuditOffset, setRecordAuditOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [oneTimeLink, setOneTimeLink] = useState<string | null>(null);
  const [oneTimeToken, setOneTimeToken] = useState<string | null>(null);

  async function reload() {
    setLoading(true);
    setError(null);
    try {
      const sessionRows = await api.listSessions();
      setSessions(sessionRows);
      if (isAdmin) {
        const [userRows, tokenRows, eventRows, auditPage] = await Promise.all([
          api.listUsers(),
          api.listLegacyTokens(),
          api.listSecurityEvents(),
          api.listRecordAudit(recordAuditOffset),
        ]);
        setUsers(userRows);
        setDrafts(Object.fromEntries(userRows.map((row) => [row.id, { role: row.role, active: row.active }])));
        setLegacyTokens(tokenRows);
        setEvents(eventRows);
        setRecordAudit(auditPage.events);
        setRecordAuditHasMore(auditPage.has_more);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void reload(); }, [api, isAdmin, recordAuditOffset]);

  async function changePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    const newPassword = String(form.get("newPassword") ?? "");
    if (newPassword !== String(form.get("confirmPassword") ?? "")) {
      setError("Nowe hasła nie są takie same.");
      return;
    }
    setBusy(true); setError(null); setNotice(null);
    try {
      await api.changePassword(String(form.get("currentPassword") ?? ""), newPassword);
      formElement.reset();
      setNotice("Hasło zmieniono. Pozostałe sesje zostały unieważnione.");
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  async function inviteUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    setBusy(true); setError(null); setNotice(null); setOneTimeLink(null); setOneTimeToken(null);
    try {
      const invite = await api.inviteUser(
        String(form.get("email") ?? ""),
        String(form.get("displayName") ?? ""),
        String(form.get("role") ?? ""),
      );
      setOneTimeLink(tokenLink(invite.token, "invite_token"));
      setNotice(`Zaproszenie dla ${invite.email} wygasa ${displayDate(invite.expires_at)}. Przekaż link bezpiecznym kanałem.`);
      formElement.reset();
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  async function saveUser(userId: string) {
    const draft = drafts[userId];
    if (!draft) return;
    setBusy(true); setError(null); setNotice(null); setOneTimeLink(null); setOneTimeToken(null);
    try {
      await api.updateUser(userId, draft);
      setNotice("Konto zaktualizowano. Zmiana roli lub statusu unieważnia sesje i czyści wyjątki uprawnień.");
      if (draft.role !== users.find((target) => target.id === userId)?.role) {
        setPermissionDrafts((existing) => {
          const next = { ...existing };
          delete next[userId];
          return next;
        });
        if (permissionTargetId === userId) setPermissionTargetId(null);
      }
      if (userId === user.id && (draft.role !== user.role || !draft.active)) {
        onClose();
        onSessionRevoked();
        return;
      }
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  async function editUserPermissions(target: RuntimeManagedUser) {
    if (permissionTargetId === target.id) {
      setPermissionTargetId(null);
      return;
    }
    setBusy(true); setError(null); setNotice(null);
    try {
      const current = await api.getUserPermissionOverrides(target.id);
      setPermissionDrafts((existing) => ({ ...existing, [target.id]: current.overrides }));
      setPermissionTargetId(target.id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  function setPermissionEffect(
    userId: string,
    resourceType: "entity" | "page",
    resourceName: string,
    action: PermissionAction,
    effect: "allow" | "deny" | "inherit",
  ) {
    const keyMatches = (item: RuntimeUserPermissionOverride) =>
      item.resource_type === resourceType && item.resource_name === resourceName && item.action === action;
    setPermissionDrafts((current) => {
      const existing = current[userId] ?? [];
      const kept = existing.filter((item) => !keyMatches(item));
      if (effect === "inherit") return { ...current, [userId]: kept };
      const previous = existing.find(keyMatches);
      return {
        ...current,
        [userId]: [...kept, {
          resource_type: resourceType,
          resource_name: resourceName,
          action,
          effect,
          scope: resourceType === "entity" && effect === "allow" ? previous?.scope ?? "own" : null,
        }],
      };
    });
  }

  function setPermissionScope(userId: string, resourceName: string, action: Exclude<PermissionAction, "access">, scope: "own" | "all") {
    setPermissionDrafts((current) => ({
      ...current,
      [userId]: (current[userId] ?? []).map((item) =>
        item.resource_type === "entity" && item.resource_name === resourceName && item.action === action && item.effect === "allow"
          ? { ...item, scope }
          : item,
      ),
    }));
  }

  async function saveUserPermissions(target: RuntimeManagedUser) {
    setBusy(true); setError(null); setNotice(null);
    try {
      const result = await api.replaceUserPermissionOverrides(target.id, permissionDrafts[target.id] ?? []);
      setPermissionDrafts((current) => ({ ...current, [target.id]: result.overrides }));
      setPermissionTargetId(null);
      setNotice(`Wyjątki uprawnień zapisano dla ${target.email}. Unieważniono ${result.sessions_revoked ?? 0} sesji; użytkownik zaloguje się ponownie.`);
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  async function createResetLink(target: RuntimeManagedUser) {
    setBusy(true); setError(null); setNotice(null); setOneTimeLink(null); setOneTimeToken(null);
    try {
      const reset = await api.issuePasswordReset(target.id);
      setOneTimeLink(tokenLink(reset.token, "password_reset_token"));
      setNotice(`Link resetujący dla ${target.email} jest ważny do ${displayDate(reset.expires_at)}. Przekaż go temu użytkownikowi bezpiecznym kanałem.`);
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  async function revokeSession(session: RuntimeAuthSession) {
    if (!window.confirm("Unieważnić tę sesję? Urządzenie korzystające z niej będzie musiało zalogować się ponownie.")) return;
    setBusy(true); setError(null); setNotice(null);
    try {
      await api.revokeSession(session.id);
      setNotice("Sesję unieważniono.");
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  async function rotateCurrentSession() {
    setBusy(true); setError(null); setNotice(null);
    try {
      await api.rotateSession();
      setNotice("Bieżąca sesja została bezpiecznie obrócona. Poprzedni token sesji jest już nieważny.");
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  async function revokeLegacyToken(token: RuntimeLegacyToken) {
    const ok = window.confirm(`Unieważnić token roli „${token.role}”? Starsze klienty lub integracje używające tego tokenu stracą dostęp.`);
    if (!ok) return;
    setBusy(true); setError(null); setNotice(null); setOneTimeToken(null);
    try {
      await api.revokeLegacyToken(token.id);
      setNotice(`Token roli „${token.role}” został unieważniony.`);
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  async function rotateLegacyToken(token: RuntimeLegacyToken) {
    const ok = window.confirm(
      `Obrócić token roli „${token.role}”? Stary token przestanie działać natychmiast. ` +
        "Zaktualizuj wszystkie integracje nowym tokenem; zostanie pokazany tylko raz i wygaśnie za 90 dni.",
    );
    if (!ok) return;
    setBusy(true); setError(null); setNotice(null); setOneTimeLink(null); setOneTimeToken(null);
    try {
      const replacement = await api.rotateLegacyToken(token.id);
      setOneTimeToken(replacement.token);
      setNotice(
        `Nowy token roli „${replacement.role}” wygaśnie ${displayDate(replacement.expires_at)}. ` +
          "Zapisz go w menedżerze haseł i zaktualizuj integracje.",
      );
      await reload();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally { setBusy(false); }
  }

  const tabs: { id: AccountTab; label: string }[] = [
    { id: "account", label: "Moje konto" },
    { id: "sessions", label: "Sesje" },
    ...(isAdmin ? [
      { id: "users" as const, label: "Użytkownicy" },
      { id: "legacy" as const, label: "Tokeny zgodności" },
      { id: "audit" as const, label: "Zdarzenia bezpieczeństwa" },
      { id: "record-audit" as const, label: "Historia operacji" },
    ] : []),
  ];

  return (
    <div className="runtime-dialog-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section className="runtime-dialog runtime-account-dialog" role="dialog" aria-modal="true" aria-labelledby="runtime-account-title">
        <header className="bs-transfer-header">
          <div>
            <h2 id="runtime-account-title">Konto i dostęp</h2>
            <p>{user.display_name} · {user.email} · rola: {user.role}</p>
          </div>
          <button type="button" onClick={onClose} aria-label="Zamknij konto i dostęp">Zamknij</button>
        </header>
        <div className="runtime-account-tabs" role="tablist" aria-label="Ustawienia konta">
          {tabs.map((item) => (
            <button
              key={item.id}
              id={`account-tab-${item.id}`}
              type="button"
              role="tab"
              aria-selected={tab === item.id}
              aria-controls="runtime-account-content"
              onClick={() => { setTab(item.id); setError(null); setNotice(null); setOneTimeLink(null); setOneTimeToken(null); }}
            >{item.label}</button>
          ))}
        </div>
        <div id="runtime-account-content" role="tabpanel" aria-labelledby={`account-tab-${tab}`}>
          {error && <p className="runtime-error" role="alert">{error}</p>}
          {notice && <p className="runtime-notice" role="status">{notice}</p>}
          {oneTimeLink && (
            <div className="runtime-account-one-time">
              <label htmlFor="runtime-one-time-link">Link jednorazowy — skopiuj teraz</label>
              <input id="runtime-one-time-link" readOnly value={oneTimeLink} onFocus={(event) => event.currentTarget.select()} />
              <p>Link zawiera sekret. Przekaż go odbiorcy bezpiecznym kanałem i nie umieszczaj go w publicznych wiadomościach ani logach.</p>
            </div>
          )}
          {oneTimeToken && (
            <div className="runtime-account-one-time">
              <label htmlFor="runtime-one-time-token">Token legacy — skopiuj teraz</label>
              <input id="runtime-one-time-token" readOnly value={oneTimeToken} onFocus={(event) => event.currentTarget.select()} />
              <p>Token jest wyświetlany tylko raz. Zapisz go w menedżerze haseł, przekaż wyłącznie zaufanej integracji i nie umieszczaj w logach ani zgłoszeniach.</p>
            </div>
          )}
          {loading && <p aria-live="polite">Ładowanie ustawień…</p>}
          {!loading && tab === "account" && (
            <section className="runtime-account-section">
              <h3>Zmień hasło</h3>
              <p>Hasło ma mieć od 12 do 128 znaków. Po zmianie wszystkie pozostałe sesje zostaną unieważnione.</p>
              <form className="runtime-account-form" onSubmit={(event) => void changePassword(event)}>
                <label>Obecne hasło<input name="currentPassword" type="password" autoComplete="current-password" maxLength={128} required disabled={busy} /></label>
                <label>Nowe hasło<input name="newPassword" type="password" autoComplete="new-password" minLength={12} maxLength={128} required disabled={busy} /></label>
                <label>Powtórz nowe hasło<input name="confirmPassword" type="password" autoComplete="new-password" minLength={12} maxLength={128} required disabled={busy} /></label>
                <button type="submit" disabled={busy}>{busy ? "Zapisuję…" : "Zmień hasło"}</button>
              </form>
            </section>
          )}
          {!loading && tab === "sessions" && (
            <section className="runtime-account-section">
              <h3>Aktywne i wcześniejsze sesje</h3>
              <p>Sesje wygasają po 12 godzinach lub 30 minutach bezczynności. Możesz natychmiast odświeżyć token bieżącej sesji.</p>
              <button type="button" className="runtime-account-action" disabled={busy} onClick={() => void rotateCurrentSession()}>
                {busy ? "Przetwarzam…" : "Obróć bieżącą sesję"}
              </button>
              {sessions.length === 0 ? <p>Brak zapisanych sesji.</p> : (
                <ul className="runtime-account-list">
                  {sessions.map((session) => (
                    <li key={session.id}>
                      <div><strong>{session.current ? "Ta sesja" : "Inna sesja"}{session.revoked ? " · unieważniona" : ""}</strong>
                        <span>Utworzono: {displayDate(session.created_at)} · Ostatnia aktywność: {displayDate(session.last_seen_at)} · Wygasa: {displayDate(session.expires_at)}</span></div>
                      {!session.current && !session.revoked && <button type="button" disabled={busy} onClick={() => void revokeSession(session)}>Unieważnij</button>}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
          {!loading && tab === "users" && isAdmin && (
            <section className="runtime-account-section">
              <h3>Zaproś użytkownika</h3>
              <p>Wybierz rolę z Blueprintu. Zaproszenie jest ważne 48 godzin. Business Studio nie wysyła e-maili — przekaż pokazany link ręcznie bezpiecznym kanałem.</p>
              <form className="runtime-account-form runtime-account-invite" onSubmit={(event) => void inviteUser(event)}>
                <label>Imię i nazwisko<input name="displayName" maxLength={100} required disabled={busy} /></label>
                <label>Adres e-mail<input name="email" type="email" maxLength={254} required disabled={busy} /></label>
                <label>Rola<select name="role" required disabled={busy || roles.length === 0} defaultValue={defaultInviteRole}>{roles.map((role) => <option key={role.name} value={role.name}>{role.name}{role.admin ? " (administrator)" : ""}</option>)}</select></label>
                <button type="submit" disabled={busy || roles.length === 0}>{busy ? "Tworzę…" : "Utwórz zaproszenie"}</button>
              </form>
              <h3>Istniejące konta</h3>
              <ul className="runtime-account-list">
                {users.map((target) => {
                  const draft = drafts[target.id] ?? { role: target.role, active: target.active };
                  const targetIsAdmin = roles.some((role) => role.name === target.role && role.admin);
                  const targetOverrides = permissionDrafts[target.id] ?? [];
                  const permissionFor = (
                    resourceType: "entity" | "page",
                    resourceName: string,
                    action: PermissionAction,
                  ) => targetOverrides.find((item) =>
                    item.resource_type === resourceType && item.resource_name === resourceName && item.action === action,
                  );
                  return (
                    <li key={target.id} className="runtime-account-user-item">
                      <div className="runtime-account-user">
                        <strong>{target.display_name} · {target.email}</strong>
                        <span>Utworzono: {displayDate(target.created_at)}{target.active ? " · aktywne" : " · wyłączone"}</span>
                        <label>Rola<select value={draft.role} disabled={busy} onChange={(event) => setDrafts((current) => ({ ...current, [target.id]: { ...draft, role: event.target.value } }))}>{roles.map((role) => <option key={role.name} value={role.name}>{role.name}</option>)}</select></label>
                        <label><input type="checkbox" checked={draft.active} disabled={busy} onChange={(event) => setDrafts((current) => ({ ...current, [target.id]: { ...draft, active: event.target.checked } }))} /> Konto aktywne</label>
                      </div>
                      <div className="runtime-account-row-actions">
                        <button type="button" disabled={busy || (draft.role === target.role && draft.active === target.active)} onClick={() => void saveUser(target.id)}>Zapisz</button>
                        <button type="button" disabled={busy || !target.active} onClick={() => void createResetLink(target)}>Utwórz link resetu hasła</button>
                        <button type="button" disabled={busy || targetIsAdmin} onClick={() => void editUserPermissions(target)}>
                          {permissionTargetId === target.id ? "Zamknij uprawnienia" : "Dostosuj uprawnienia"}
                        </button>
                      </div>
                      {targetIsAdmin && <p className="runtime-account-muted">Administratorzy mają pełny dostęp; nie można ustawiać dla nich wyjątków.</p>}
                      {permissionTargetId === target.id && !targetIsAdmin && (
                        <div className="runtime-user-permissions">
                          <p>Każda reguła zastępuje uprawnienie tej osoby dla wskazanej encji lub strony. „Z roli” zachowuje uprawnienia Blueprintu. Zmiana unieważni wszystkie sesje tego konta.</p>
                          <h4>Dostęp do encji</h4>
                          {entities.length === 0 ? <p>Blueprint nie zawiera encji.</p> : (
                            <div className="runtime-permission-table-wrap">
                              <table className="runtime-permission-table">
                                <thead><tr><th>Encja</th>{ENTITY_PERMISSION_ACTIONS.map((action) => <th key={action.id}>{action.label}</th>)}</tr></thead>
                                <tbody>{entities.map((entity) => (
                                  <tr key={entity.name}>
                                    <th scope="row">{entity.label}</th>
                                    {ENTITY_PERMISSION_ACTIONS.map((action) => {
                                      const rule = permissionFor("entity", entity.name, action.id);
                                      return (
                                        <td key={action.id}>
                                          <label className="runtime-permission-cell">
                                            <span className="runtime-visually-hidden">{entity.label}: {action.label}</span>
                                            <select
                                              aria-label={`${entity.label}: ${action.label}`}
                                              disabled={busy}
                                              value={rule?.effect ?? "inherit"}
                                              onChange={(event) => setPermissionEffect(target.id, "entity", entity.name, action.id, event.target.value as "allow" | "deny" | "inherit")}
                                            >{PERMISSION_EFFECT_LABELS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
                                            {rule?.effect === "allow" && (
                                              <select
                                                aria-label={`${entity.label}: zakres ${action.label}`}
                                                disabled={busy}
                                                value={rule.scope ?? "own"}
                                                onChange={(event) => setPermissionScope(target.id, entity.name, action.id, event.target.value as "own" | "all")}
                                              >
                                                <option value="own">Własne</option>
                                                <option value="all">Wszystkie</option>
                                              </select>
                                            )}
                                          </label>
                                        </td>
                                      );
                                    })}
                                  </tr>
                                ))}</tbody>
                              </table>
                            </div>
                          )}
                          <h4>Dostęp do stron</h4>
                          {pages.length === 0 ? <p>Blueprint nie zawiera stron.</p> : (
                            <div className="runtime-permission-table-wrap">
                              <table className="runtime-permission-table runtime-page-permission-table">
                                <thead><tr><th>Strona</th><th>Dostęp</th></tr></thead>
                                <tbody>{pages.map((page) => {
                                  const rule = permissionFor("page", page.id, "access");
                                  return (
                                    <tr key={page.id}>
                                      <th scope="row">{page.title}</th>
                                      <td>
                                        <select
                                          aria-label={`${page.title}: dostęp`}
                                          disabled={busy}
                                          value={rule?.effect ?? "inherit"}
                                          onChange={(event) => setPermissionEffect(target.id, "page", page.id, "access", event.target.value as "allow" | "deny" | "inherit")}
                                        >{PERMISSION_EFFECT_LABELS.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
                                      </td>
                                    </tr>
                                  );
                                })}</tbody>
                              </table>
                            </div>
                          )}
                          <div className="runtime-account-row-actions">
                            <button type="button" disabled={busy} onClick={() => void saveUserPermissions(target)}>{busy ? "Zapisuję…" : "Zapisz wyjątki"}</button>
                            <button type="button" disabled={busy} onClick={() => setPermissionTargetId(null)}>Anuluj</button>
                          </div>
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
          {!loading && tab === "legacy" && isAdmin && (
            <section className="runtime-account-section">
              <h3>Stare tokeny ról</h3>
              <p>To zgodnościowe poświadczenia współdzielone przez rolę. Nie identyfikują osoby, a zakres <code>own</code> obejmuje całą rolę. Obrót unieważnia stary token natychmiast i wyświetla zamiennik tylko raz; sprawdź integracje przed operacją.</p>
              {legacyTokens.length === 0 ? <p>Nie znaleziono zapisanych tokenów.</p> : (
                <ul className="runtime-account-list">
                  {legacyTokens.map((token) => <li key={token.id}>
                    <div><strong>Rola: {token.role}{token.revoked ? " · unieważniony" : " · aktywny"}</strong><span>Utworzono: {displayDate(token.created_at)} · Wygasa: {displayDate(token.expires_at)}</span></div>
                    {!token.revoked && (
                      <div className="runtime-account-row-actions">
                        <button type="button" disabled={busy} onClick={() => void rotateLegacyToken(token)}>Obróć token</button>
                        <button type="button" disabled={busy} onClick={() => void revokeLegacyToken(token)}>Unieważnij token</button>
                      </div>
                    )}
                  </li>)}
                </ul>
              )}
            </section>
          )}
          {!loading && tab === "audit" && isAdmin && (
            <section className="runtime-account-section">
              <h3>Ostatnie zdarzenia bezpieczeństwa</h3>
              <p>Widok tylko do odczytu. Dziennik audytu jest zapisywany przez Runtime.</p>
              {events.length === 0 ? <p>Brak zapisanych zdarzeń.</p> : (
                <ul className="runtime-account-list">
                  {events.map((item) => <li key={item.id}><div><strong>{item.event}</strong><span>{displayDate(item.occurred_at)} · aktor: {item.actor_user_id ?? "system/legacy"}{item.target_id ? ` · cel: ${item.target_id}` : ""}</span></div></li>)}
                </ul>
              )}
            </section>
          )}
          {!loading && tab === "record-audit" && isAdmin && (
            <section className="runtime-account-section">
              <h3>Historia operacji na rekordach</h3>
              <p>Widok tylko do odczytu. Pokazuje aktora, rodzaj operacji i zmienione pola; nie ujawnia wartości zapisanych w rekordach.</p>
              {recordAudit.length === 0 ? <p>Brak zarejestrowanych operacji.</p> : (
                <ul className="runtime-account-list">
                  {recordAudit.map((item) => (
                    <li key={item.id}>
                      <div>
                        <strong>{({ created: "Utworzenie", updated: "Zmiana", deleted: "Usunięcie" })[item.event]} · {item.entity_name} #{item.record_id}</strong>
                        <span>{displayDate(item.occurred_at)} · {item.actor_display_name ?? (item.actor_user_id ? `ID ${item.actor_user_id}` : "System / legacy")}{item.actor_email ? ` (${item.actor_email})` : ""} · rola: {item.actor_role}</span>
                        <span>Zmienione pola: {item.changed_fields.join(", ") || "brak"}{item.snapshot_complete ? "" : " · migawka częściowa"}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              <div className="runtime-account-row-actions">
                <button type="button" disabled={busy || recordAuditOffset === 0} onClick={() => setRecordAuditOffset((offset) => Math.max(0, offset - 50))}>Poprzednie</button>
                <span>{recordAudit.length === 0 ? "Brak wpisów na tej stronie" : `Pozycje ${recordAuditOffset + 1}–${recordAuditOffset + recordAudit.length}`}</span>
                <button type="button" disabled={busy || !recordAuditHasMore || recordAuditOffset + 50 > 5000} onClick={() => setRecordAuditOffset((offset) => offset + 50)}>Następne</button>
              </div>
            </section>
          )}
        </div>
      </section>
    </div>
  );
}
