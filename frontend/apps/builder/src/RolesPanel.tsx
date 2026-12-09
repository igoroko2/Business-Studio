import type { Entity, Page, Role, Workflow } from "@business-studio/renderer";

const ACTIONS = [
  ["read", "Odczyt"],
  ["create", "Tworzenie"],
  ["update", "Zmiana"],
  ["delete", "Usuwanie"],
] as const;

function uniqueRoleName(roles: Role[]): string {
  let suffix = roles.length + 1;
  while (roles.some((role) => role.name === `rola_${suffix}`)) suffix += 1;
  return `rola_${suffix}`;
}

export function RolesPanel({
  roles,
  entities,
  pages,
  workflows,
  onChange,
}: {
  roles: Role[];
  entities: Entity[];
  pages: Page[];
  workflows: Workflow[];
  onChange: (roles: Role[]) => void;
}) {
  function updateRole(index: number, patch: Partial<Role>) {
    onChange(roles.map((role, roleIndex) => roleIndex === index ? { ...role, ...patch } : role));
  }

  function addRole() {
    onChange([...roles, {
      name: uniqueRoleName(roles),
      label: "Nowa rola",
      admin: false,
      permissions: [],
      pages: null,
    }]);
  }

  function setPermission(index: number, entityName: string, action: (typeof ACTIONS)[number][0], enabled: boolean) {
    const role = roles[index];
    if (!role) return;
    const permissions = [...(role.permissions ?? [])];
    const permissionIndex = permissions.findIndex((permission) => permission.entity === entityName);
    const current = permissionIndex >= 0 ? permissions[permissionIndex]! : { entity: entityName, actions: [], scope: "all" as const };
    const actions = enabled
      ? [...new Set([...current.actions, action])]
      : current.actions.filter((item) => item !== action);
    if (actions.length === 0) {
      if (permissionIndex >= 0) permissions.splice(permissionIndex, 1);
    } else if (permissionIndex >= 0) {
      permissions[permissionIndex] = { ...current, actions };
    } else {
      permissions.push({ ...current, actions });
    }
    updateRole(index, { permissions });
  }

  function setPage(index: number, pageId: string, enabled: boolean) {
    const role = roles[index];
    if (!role) return;
    const allowed = new Set(role.pages ?? pages.map((page) => page.id));
    if (enabled) allowed.add(pageId);
    else allowed.delete(pageId);
    updateRole(index, { pages: [...allowed] });
  }

  function removeRole(index: number) {
    const role = roles[index];
    if (!role) return;
    const isLastAdmin = role.admin && roles.filter((item) => item.admin).length <= 1;
    if (isLastAdmin || workflows.some((workflow) => workflow.run_as_role === role.name)) return;
    if (!window.confirm(`Usunąć rolę „${role.label}”?`)) return;
    onChange(roles.filter((_, roleIndex) => roleIndex !== index));
  }

  return (
    <section className="bs-roles" aria-label="Role i uprawnienia">
      <header className="bs-roles-header">
        <div>
          <h2>Role i uprawnienia</h2>
          <p>Uprawnienia danych są egzekwowane przez Runtime. Ukrycie strony nie daje dostępu do danych.</p>
        </div>
        <button type="button" className="bs-primary" onClick={addRole}>+ Dodaj rolę</button>
      </header>
      {roles.length === 0 && <p className="bs-empty">Dodaj rolę Administratora, a potem role używane przez zespół klienta.</p>}
      {roles.map((role, index) => {
        const isLastAdmin = role.admin && roles.filter((item) => item.admin).length <= 1;
        const usedByWorkflow = workflows.some((workflow) => workflow.run_as_role === role.name);
        return (
          <article className="bs-role-card" key={`${role.name}-${index}`}>
            <header>
              <label>
                Nazwa wyświetlana
                <input value={role.label} maxLength={120} onChange={(event) => updateRole(index, { label: event.target.value })} />
              </label>
              <label>
                Identyfikator
                <input value={role.name} readOnly aria-describedby={`role-help-${index}`} />
              </label>
              <label className="bs-model-check">
                <input
                  type="checkbox"
                  checked={Boolean(role.admin)}
                  disabled={isLastAdmin}
                  onChange={(event) => updateRole(index, { admin: event.target.checked })}
                />
                Administrator — pełne uprawnienia
              </label>
              <button
                type="button"
                className="bs-danger"
                disabled={isLastAdmin || usedByWorkflow}
                title={usedByWorkflow ? "Rola jest używana przez workflow harmonogramu." : isLastAdmin ? "Projekt musi zachować co najmniej jednego administratora." : undefined}
                onClick={() => removeRole(index)}
              >Usuń rolę</button>
              <small id={`role-help-${index}`}>Identyfikator jest stały, aby zachować istniejące powiązania.</small>
            </header>

            <section aria-label={`Dostęp do stron: ${role.label}`}>
              <h3>Widoczne strony</h3>
              {pages.length === 0 ? <p className="bs-empty">Najpierw dodaj strony aplikacji.</p> : (
                <div className="bs-role-pages">
                  {pages.map((page) => (
                    <label className="bs-model-check" key={page.id}>
                      <input
                        type="checkbox"
                        checked={role.pages === null || role.pages === undefined || role.pages.includes(page.id)}
                        onChange={(event) => setPage(index, page.id, event.target.checked)}
                      />
                      {page.title}
                    </label>
                  ))}
                </div>
              )}
            </section>

            <section aria-label={`Uprawnienia danych: ${role.label}`}>
              <h3>Dostęp do danych</h3>
              {role.admin ? (
                <p className="bs-feature-note">Administrator ma pełny dostęp do encji i rekordów.</p>
              ) : entities.length === 0 ? (
                <p className="bs-empty">Dodaj encje, aby ustawić uprawnienia do danych.</p>
              ) : (
                <div className="bs-role-permissions">
                  {entities.map((entity) => {
                    const permission = role.permissions?.find((item) => item.entity === entity.name);
                    return (
                      <fieldset key={entity.name}>
                        <legend>{entity.label}</legend>
                        <div className="bs-role-actions">
                          {ACTIONS.map(([action, label]) => (
                            <label className="bs-model-check" key={action}>
                              <input
                                type="checkbox"
                                checked={permission?.actions.includes(action) ?? false}
                                onChange={(event) => setPermission(index, entity.name, action, event.target.checked)}
                              />
                              {label}
                            </label>
                          ))}
                        </div>
                        {permission && permission.actions.length > 0 && (
                          <>
                            <label>
                              Zakres rekordów
                              <select
                                value={permission.scope ?? "all"}
                                onChange={(event) => updateRole(index, {
                                  permissions: role.permissions?.map((item) => item.entity === entity.name
                                    ? { ...item, scope: event.target.value as "all" | "own" }
                                    : item),
                                })}
                              >
                                <option value="all">Wszystkie rekordy</option>
                                <option value="own">Tylko własne rekordy</option>
                              </select>
                            </label>
                            {permission.scope === "own" && (
                              <p className="bs-feature-note" role="note">
                                Zakres filtruje rekordy po polu <code>created_by</code>. Obecne wdrożenia
                                przypisują <code>user_id</code> do tokenu, a nie do indywidualnego konta;
                                nie zapewnia to identyfikacji poszczególnych osób.
                              </p>
                            )}
                          </>
                        )}
                      </fieldset>
                    );
                  })}
                </div>
              )}
            </section>
          </article>
        );
      })}
    </section>
  );
}
