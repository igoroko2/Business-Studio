import {
  AppIcon,
  applicationThemeStyle,
  PAGE_MENU_ICONS,
  RenderView,
  type Blueprint,
  type DataRecord,
  type GroupedReportActionData,
  type Page,
  type RecordTimelineDefinition,
  type Role,
  type WorkflowOutputValue,
} from "@business-studio/renderer";
import { StrictMode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

import { buildNavigationTree, findPageForPath, type NavigationNode } from "./navigation";
import { previewRoleOptions } from "./preview-roles";
import { roleCanWriteRecords } from "./record-access";
import { RuntimeDataSource } from "./runtime-data";
import { DataTransferDialog } from "./DataTransferDialog";
import { RuntimeAuthGate } from "./RuntimeAuthGate";
import { RuntimeAccountPanel } from "./RuntimeAccountPanel";
import { RuntimeWorkflowMonitor } from "./RuntimeWorkflowMonitor";
import { transferCapabilities } from "./data-transfer";
import { createRuntimeAuthApi, csrfHeaders, parseRuntimeAuthHash, type RuntimeAuthUser } from "./runtime-auth";
import {
  buildGroupedReportCsv,
  buildGroupedReportPrintHtml,
  groupedReportFilename,
  groupedReportPdfFilename,
  groupedReportXlsxFilename,
  type GroupedReportCsv,
  type ReportPrintContext,
} from "./report-export";
import { createReportScheduleApi } from "./report-schedules";
import { parseWorkflowOutputs } from "./workflow-outputs";
import { runtimeFormPayload } from "./form-payload";
import "../../../packages/renderer/src/responsive.css";
import "./runtime.css";

interface RuntimeState {
  blueprint: Blueprint;
  records: Record<string, DataRecord[]>;
}

interface RuntimeLicenseStatus {
  status?: string;
  read_only?: boolean;
  message?: string | null;
}

const CRM_CONTACT_TIMELINE: RecordTimelineDefinition = {
  entity: "crm_contact",
  relatedEntity: "crm_activity",
  relationField: "contact_id",
  label: "Oś czasu kontaktu",
  relatedLabel: "Aktywność",
};

const previewToken = new URLSearchParams(window.location.hash.slice(1)).get("token");
const runtimeAuthHash = parseRuntimeAuthHash(window.location.hash);
let runtimeBootstrapToken = runtimeAuthHash.legacyToken;
let runtimeInviteToken = runtimeAuthHash.inviteToken;
let runtimePasswordResetToken = runtimeAuthHash.passwordResetToken;
if ((runtimeBootstrapToken || runtimeInviteToken || runtimePasswordResetToken) && !previewToken) {
  const cleanUrl = new URL(window.location.href);
  cleanUrl.hash = runtimeAuthHash.cleanedHash;
  window.history.replaceState(window.history.state, "", `${cleanUrl.pathname}${cleanUrl.search}${cleanUrl.hash}`);
}
const requestedPreviewRole = new URLSearchParams(window.location.search).get("role");

function requestHeaders(role?: string): Record<string, string> {
  return {
    ...(previewToken ? { "X-Preview-Token": previewToken } : {}),
    ...(previewToken && role ? { "X-Preview-Role": role } : {}),
    ...csrfHeaders(typeof document === "undefined" ? "" : document.cookie),
  };
}

function downloadGroupedReport(report: GroupedReportCsv): void {
  const blob = new Blob([buildGroupedReportCsv(report)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = groupedReportFilename(report.title);
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

function openGroupedReportPrintView(report: GroupedReportCsv, context: ReportPrintContext, onBlocked: () => void): void {
  const printWindow = window.open("", "_blank", "popup,width=900,height=700");
  if (!printWindow) {
    onBlocked();
    return;
  }
  printWindow.document.open();
  printWindow.document.write(buildGroupedReportPrintHtml(report, {
    ...context,
    printedAt: new Date().toLocaleString("pl-PL", { dateStyle: "medium", timeStyle: "short" }),
  }));
  printWindow.document.close();
  printWindow.document.getElementById("print-action")?.addEventListener("click", () => printWindow.print());
  printWindow.opener = null;
}

async function responseError(response: Response): Promise<Error> {
  let detail = `Runtime API odpowiedziało ${response.status}.`;
  try {
    const body = await response.json() as { detail?: unknown };
    if (typeof body.detail === "string") detail = body.detail;
  } catch {
    // Keep the HTTP status message when the server does not return JSON.
  }
  return new Error(detail);
}

function NavigationItems({
  nodes,
  pageId,
  onNavigate,
}: {
  nodes: NavigationNode[];
  pageId: string | null;
  onNavigate: (page: Page) => void;
}) {
  return (
    <ul>
      {nodes.map(({ page, children }) => {
        const icon = PAGE_MENU_ICONS.find((item) => item.id === page.menu_icon);
        return (
          <li key={page.id}>
            <button
              type="button"
              className={page.id === pageId ? "runtime-nav-active" : ""}
              aria-current={page.id === pageId ? "page" : undefined}
              onClick={() => onNavigate(page)}
            >
              {icon && <span className="runtime-nav-icon"><AppIcon name={icon.id} /></span>}
              {page.title}
            </button>
            {children.length > 0 && <NavigationItems nodes={children} pageId={pageId} onNavigate={onNavigate} />}
          </li>
        );
      })}
    </ul>
  );
}

function RuntimeApp({
  user,
  onLogout,
  onSessionRevoked,
}: {
  user?: RuntimeAuthUser;
  onLogout?: () => Promise<void>;
  onSessionRevoked?: () => void;
}) {
  const [runtime, setRuntime] = useState<RuntimeState | null>(null);
  const [pageId, setPageId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [previewRole, setPreviewRole] = useState(previewToken
    ? requestedPreviewRole ?? ""
    : user?.role ?? "");
  const [workflowOutputs, setWorkflowOutputs] = useState<Record<string, Record<string, WorkflowOutputValue>>>({});
  const activeRoleRef = useRef(previewRole);
  const [license, setLicense] = useState<RuntimeLicenseStatus | null>(null);
  const [dataTransferOpen, setDataTransferOpen] = useState(false);
  const [accountPanelOpen, setAccountPanelOpen] = useState(false);
  const [workflowMonitorOpen, setWorkflowMonitorOpen] = useState(false);

  const load = useCallback(async (requestedRole = previewRole) => {
    setLoading(true);
    try {
      const blueprintResponse = await fetch("/api/runtime/blueprint", {
        credentials: "same-origin",
        headers: requestHeaders(requestedRole),
      });
      if (!blueprintResponse.ok) throw await responseError(blueprintResponse);
      const blueprint = await blueprintResponse.json() as Blueprint;
      const activeRole = requestedRole || blueprint.roles[0]?.name || "";
      if (!requestedRole && activeRole) {
        activeRoleRef.current = activeRole;
        setPreviewRole(activeRole);
      }
      // Runtime loads table and relation data on demand; analytics are queried
      // as bounded server-side aggregates instead of preloading the first 100
      // rows of every entity into the browser.
      setRuntime({ blueprint, records: {} });
      const licenseResponse = await fetch("/api/runtime/license", {
        credentials: "same-origin",
        headers: requestHeaders(activeRole),
      });
      setLicense(licenseResponse.ok ? await licenseResponse.json() as RuntimeLicenseStatus : null);
      const activePage = findPageForPath(blueprint.pages, window.location.pathname)
        ?? blueprint.pages[0];
      setPageId(activePage?.id ?? null);
      if (activePage && window.location.pathname !== activePage.path) {
        const fallbackUrl = new URL(window.location.href);
        fallbackUrl.pathname = activePage.path;
        window.history.replaceState({ pageId: activePage.id }, "", `${fallbackUrl.pathname}${fallbackUrl.search}${fallbackUrl.hash}`);
      }
      setError(null);
      return true;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      return false;
    } finally {
      setLoading(false);
    }
  }, [previewRole]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!runtime) return;
    const syncRoute = () => {
      const nextPage = findPageForPath(runtime.blueprint.pages, window.location.pathname)
        ?? runtime.blueprint.pages[0];
      setPageId(nextPage?.id ?? null);
      if (nextPage && window.location.pathname !== nextPage.path) {
        const fallbackUrl = new URL(window.location.href);
        fallbackUrl.pathname = nextPage.path;
        window.history.replaceState({ pageId: nextPage.id }, "", `${fallbackUrl.pathname}${fallbackUrl.search}${fallbackUrl.hash}`);
      }
    };
    window.addEventListener("popstate", syncRoute);
    return () => window.removeEventListener("popstate", syncRoute);
  }, [runtime]);

  const data = useMemo(
    () => new RuntimeDataSource(runtime?.records ?? {}, () => requestHeaders(previewRole)),
    [runtime?.records, previewRole],
  );
  const reportScheduleApi = useMemo(
    () => createReportScheduleApi(fetch, () => requestHeaders(previewRole)),
    [previewRole],
  );
  const page = runtime?.blueprint.pages.find((item) => item.id === pageId);
  const navigationTree = useMemo(() => buildNavigationTree(runtime?.blueprint.pages ?? []), [runtime?.blueprint.pages]);
  const activeRole: Role | undefined = runtime?.blueprint.roles.find((item) => item.name === previewRole);
  const canViewWorkflowJobs = Boolean(user && !previewToken
    && runtime?.blueprint.roles.some((role) => role.name === user.role && role.admin));
  const canTransferData = activeRole && runtime?.blueprint.entities.some((entity) => {
    const access = transferCapabilities(activeRole, entity);
    return access.canExport || access.canImport;
  });

  function navigateToPage(nextPage: Page) {
    const nextUrl = new URL(window.location.href);
    nextUrl.pathname = nextPage.path;
    const url = `${nextUrl.pathname}${nextUrl.search}${nextUrl.hash}`;
    const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (url !== currentUrl) window.history.pushState({ pageId: nextPage.id }, "", url);
    setPageId(nextPage.id);
    setNotice(null);
  }

  async function submit(entity: string, values: Record<string, unknown>) {
    const definition = runtime?.blueprint.entities.find((item) => item.name === entity);
    const payload = runtimeFormPayload(definition, values);
    const response = await fetch(`/api/runtime/${encodeURIComponent(entity)}`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...requestHeaders(previewRole) },
      body: JSON.stringify(payload),
    });
    if (!response.ok) throw await responseError(response);
    setNotice("Rekord został zapisany.");
    await load();
  }

  async function updateRecord(entity: string, recordId: number | string, values: Record<string, unknown>) {
    const response = await fetch(`/api/runtime/${encodeURIComponent(entity)}/${encodeURIComponent(String(recordId))}`, {
      method: "PATCH",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...requestHeaders(previewRole) },
      body: JSON.stringify(values),
    });
    if (!response.ok) throw await responseError(response);
    if (await load(previewRole)) setNotice("Zmiany rekordu zostały zapisane.");
  }

  async function deleteRecord(entity: string, recordId: number | string) {
    const response = await fetch(`/api/runtime/${encodeURIComponent(entity)}/${encodeURIComponent(String(recordId))}`, {
      method: "DELETE",
      credentials: "same-origin",
      headers: requestHeaders(previewRole),
    });
    if (!response.ok) throw await responseError(response);
    if (await load(previewRole)) setNotice("Rekord został usunięty.");
  }

  async function runManualWorkflow(workflowId: string, parameters?: Record<string, unknown>) {
    const requestedRole = previewRole;
    setNotice(null);
    setWorkflowOutputs((current) => {
      const next = { ...current };
      delete next[workflowId];
      return next;
    });
    const response = await fetch(`/api/runtime/workflows/${encodeURIComponent(workflowId)}/run`, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        ...requestHeaders(previewRole),
        ...(parameters === undefined ? {} : { "Content-Type": "application/json" }),
      },
      ...(parameters === undefined ? {} : { body: JSON.stringify({ parameters }) }),
    });
    if (!response.ok) throw await responseError(response);
    const body = await response.json() as { outputs?: unknown; status?: unknown; error?: unknown };
    if (body.status === "failed") {
      throw new Error(
        typeof body.error === "string" && body.error
          ? body.error
          : "Workflow nie powiódł się.",
      );
    }
    if (activeRoleRef.current !== requestedRole) return;
    const workflow = runtime?.blueprint.workflows?.find((item) => item.id === workflowId);
    setWorkflowOutputs((current) => ({
      ...current,
      [workflowId]: workflow ? parseWorkflowOutputs(body.outputs, workflow) : {},
    }));
    if (await load(requestedRole)) setNotice("Workflow został uruchomiony.");
  }

  async function signOut() {
    if (!onLogout) return;
    try {
      await onLogout();
    } catch (reason) {
      setNotice(reason instanceof Error ? reason.message : "Nie udało się zakończyć sesji.");
    }
  }

  if (loading && !runtime) return <main className="runtime-message">Ładowanie aplikacji…</main>;
  if (error && !runtime) {
    return (
      <main className="runtime-message runtime-error" role="alert">
        <h1>Nie można uruchomić aplikacji</h1>
        <p>{error}</p>
        <button type="button" onClick={() => void load()}>Spróbuj ponownie</button>
      </main>
    );
  }
  if (!runtime) return null;
  const theme = runtime.blueprint.theme;
  const crmEnabled = runtime.blueprint.modules?.some((module) => module.id === "business.crm" && module.enabled !== false);
  const crmActivity = runtime.blueprint.entities.find((entity) => entity.name === CRM_CONTACT_TIMELINE.relatedEntity);
  const contactRelation = crmActivity?.fields.some((field) => field.name === CRM_CONTACT_TIMELINE.relationField
    && field.type === "relation" && field.target === CRM_CONTACT_TIMELINE.entity);
  const printContext: ReportPrintContext = { appName: runtime.blueprint.meta.name, logoText: theme?.logo_text };

  return (
    <div
      className="runtime-app"
      data-appearance={theme?.appearance ?? "light"}
      style={applicationThemeStyle(theme)}
    >
      <header className="runtime-header">
        <strong>{theme?.logo_text || runtime.blueprint.meta.name}</strong>
        {previewToken && (
          <label>
            Testuj jako{" "}
            <select
              value={previewRole}
              onChange={(event) => {
                const nextRole = event.target.value;
                activeRoleRef.current = nextRole;
                setWorkflowOutputs({});
                setPreviewRole(nextRole);
              }}
            >
              {previewRoleOptions(runtime.blueprint.roles).map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          </label>
        )}
        {user && <span className="runtime-session-user">{user.display_name} · {user.role}</span>}
        <div className="runtime-header-actions">
          {user && !previewToken && <button type="button" onClick={() => setAccountPanelOpen(true)}>Konto i dostęp</button>}
          {canViewWorkflowJobs && (
            <button type="button" onClick={() => setWorkflowMonitorOpen(true)}>Kolejka workflow</button>
          )}
          {canTransferData && (
            <button type="button" onClick={() => setDataTransferOpen(true)}>
              Import / eksport
            </button>
          )}
          <button type="button" onClick={() => void load()} disabled={loading}>
            {loading ? "Odświeżam…" : "Odśwież dane"}
          </button>
          {user && onLogout && <button type="button" onClick={() => void signOut()}>Wyloguj</button>}
        </div>
      </header>
      {previewToken && <p className="runtime-notice" role="status">Podgląd używa odizolowanych danych testowych.</p>}
      {license?.message && (
        <p className={license.read_only ? "runtime-error" : "runtime-notice"} role="status">
          {license.message}
        </p>
      )}
      <div className="runtime-layout" data-navigation={theme?.navigation ?? "sidebar"}>
        <nav className="runtime-nav" aria-label="Nawigacja aplikacji">
          <NavigationItems nodes={navigationTree} pageId={pageId} onNavigate={navigateToPage} />
        </nav>
        <main className="runtime-content">
          {error && <p className="runtime-error" role="alert">{error}</p>}
          {notice && <p className="runtime-notice" role="status">{notice}</p>}
          {page ? (
            <RenderView
              root={page.root}
              scopeKey={`${page.id}:${previewRole}`}
              ctx={{
                data,
                entities: runtime.blueprint.entities,
                workflows: runtime.blueprint.workflows ?? [],
                workflowOutputs,
                mode: "runtime",
                reportSchedulePageId: page.id,
                onListReportSchedules: reportScheduleApi.list,
                onCreateReportSchedule: reportScheduleApi.create,
                onListReportScheduleRuns: reportScheduleApi.runs,
                onDisableReportSchedule: reportScheduleApi.disable,
                onExportReportScheduleRun: downloadGroupedReport,
                onExportReportScheduleRunXlsx: async (scheduleId, runId) => {
                  const blob = await reportScheduleApi.exportRunXlsx(scheduleId, runId);
                  downloadBlob(blob, `migawka-raportu-${runId}.xlsx`);
                },
                onExportReportScheduleRunPdf: async (scheduleId, runId) => {
                  const blob = await reportScheduleApi.exportRunPdf(scheduleId, runId);
                  downloadBlob(blob, `migawka-raportu-${runId}.pdf`);
                },
                onSubmit: submit,
                // Preview uses the selected test role; deployed Runtime uses the authenticated account role.
                // The Runtime API remains authoritative for every operation.
                canWriteRecords: activeRole
                  ? (entityName, action) => roleCanWriteRecords(activeRole, entityName, action)
                  : undefined,
                onUpdate: updateRecord,
                onDelete: deleteRecord,
                onHistory: data.history,
                recordTimeline: crmEnabled && contactRelation ? CRM_CONTACT_TIMELINE : undefined,
                onAction: runManualWorkflow,
                canExportGroupedReport: (entityName) => {
                  const entity = runtime.blueprint.entities.find((item) => item.name === entityName);
                  return Boolean(activeRole && entity && transferCapabilities(activeRole, entity).canExport);
                },
                onExportGroupedReport: downloadGroupedReport,
                onExportGroupedReportXlsx: async (report: GroupedReportActionData) => {
                  try {
                    const blob = await data.exportAggregateXlsx(report.entity, report.query);
                    const url = URL.createObjectURL(blob);
                    const link = document.createElement("a");
                    link.href = url;
                    link.download = groupedReportXlsxFilename(report.title);
                    link.hidden = true;
                    document.body.append(link);
                    link.click();
                    link.remove();
                    window.setTimeout(() => URL.revokeObjectURL(url), 0);
                  } catch (reason) {
                    setNotice(reason instanceof Error ? reason.message : "Nie udało się pobrać raportu XLSX.");
                  }
                },
                onExportGroupedReportPdf: async (report: GroupedReportActionData) => {
                  try {
                    const blob = await data.exportAggregatePdf(report.entity, report.query);
                    downloadBlob(blob, groupedReportPdfFilename(report.title));
                  } catch (reason) {
                    setNotice(reason instanceof Error ? reason.message : "Nie udało się pobrać raportu PDF.");
                  }
                },
                onPrintGroupedReport: (report) => openGroupedReportPrintView(report, printContext, () => {
                  setNotice("Przeglądarka zablokowała wyskakujące okno. Zezwól na nie, aby otworzyć widok do druku.");
                }),
                onPrintReportScheduleRun: (report) => openGroupedReportPrintView(report, printContext, () => {
                  setNotice("Przeglądarka zablokowała wyskakujące okno. Zezwól na nie, aby otworzyć widok do druku.");
                }),
              }}
            />
          ) : (
            <p className="runtime-message">Ta rola nie ma dostępnych stron.</p>
          )}
        </main>
      </div>
      {dataTransferOpen && activeRole && (
        <DataTransferDialog
          entities={runtime.blueprint.entities}
          role={activeRole}
          workflows={runtime.blueprint.workflows ?? []}
          readOnly={license?.read_only ?? false}
          getHeaders={() => requestHeaders(previewRole)}
          onClose={() => setDataTransferOpen(false)}
          onImported={(created, workflowStatus, workflowJobs) => {
            const failedJobs = workflowJobs?.failed ?? 0;
            const pendingJobs = (workflowJobs?.pending ?? 0) + (workflowJobs?.running ?? 0);
            setNotice(
              workflowStatus === "pending"
                ? `Import zapisany (${created} rekordów); ${pendingJobs} zadań workflow oczekuje lub jest w trakcie.`
                : workflowStatus === "failed"
                  ? `Import zapisany (${created} rekordów); ${failedJobs} zadań workflow zakończyło się błędem. Sprawdź historię przed ręcznym ponowieniem.`
                  : workflowStatus === "recovered"
                    ? `Import zapisany (${created} rekordów); workflow zakończyły się poprawnie po odzyskaniu z kolejki.`
                    : workflowStatus === "completed" && (workflowJobs?.completed ?? 0) > 0
                      ? `Import zapisany (${created} rekordów); workflow zakończyły się poprawnie.`
                      : `Dodano ${created} rekordów.`,
            );
            void load(previewRole);
          }}
        />
      )}
      {accountPanelOpen && user && !previewToken && (
        <RuntimeAccountPanel
          user={user}
          roles={runtime.blueprint.roles}
          entities={runtime.blueprint.entities.map(({ name, label }) => ({ name, label }))}
          pages={runtime.blueprint.pages.map(({ id, title }) => ({ id, title }))}
          onClose={() => setAccountPanelOpen(false)}
          onSessionRevoked={onSessionRevoked ?? (() => undefined)}
        />
      )}
      {workflowMonitorOpen && canViewWorkflowJobs && (
        <RuntimeWorkflowMonitor onClose={() => setWorkflowMonitorOpen(false)} />
      )}
    </div>
  );
}

function RuntimeRoot() {
  const [user, setUser] = useState<RuntimeAuthUser | null>(null);
  const [bootstrapToken, setBootstrapToken] = useState<string | null>(runtimeBootstrapToken);
  const [inviteToken, setInviteToken] = useState<string | null>(runtimeInviteToken);
  const [passwordResetToken, setPasswordResetToken] = useState<string | null>(runtimePasswordResetToken);
  const onAuthenticated = useCallback((nextUser: RuntimeAuthUser) => {
    runtimeBootstrapToken = null;
    runtimeInviteToken = null;
    runtimePasswordResetToken = null;
    setBootstrapToken(null);
    setInviteToken(null);
    setPasswordResetToken(null);
    setUser(nextUser);
  }, []);
  const onLogout = useCallback(async () => {
    await createRuntimeAuthApi().logout();
    setUser(null);
  }, []);
  const onSessionRevoked = useCallback(() => setUser(null), []);

  if (previewToken) return <RuntimeApp />;
  if (user) return <RuntimeApp user={user} onLogout={onLogout} onSessionRevoked={onSessionRevoked} />;
  return (
    <RuntimeAuthGate
      legacyToken={bootstrapToken}
      inviteToken={inviteToken}
      passwordResetToken={passwordResetToken}
      onAuthenticated={onAuthenticated}
    />
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<StrictMode><RuntimeRoot /></StrictMode>);
