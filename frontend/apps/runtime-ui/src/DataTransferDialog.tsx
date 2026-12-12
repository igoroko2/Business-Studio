import { useMemo, useState } from "react";
import type { Entity, Role, Workflow } from "@business-studio/renderer";

import {
  defaultImportMapping,
  importFileFormat,
  importColumns,
  importMappingIsUsable,
  transferCapabilities,
} from "./data-transfer";
import {
  canSubmitImport,
  clearImportIdempotencyRequest,
  importIdempotencyStorageKey,
  loadImportIdempotencyRequest,
  selectImportIdempotencyWorkflow,
} from "./import-idempotency";

interface PreviewError {
  row: number;
  message: string;
}

interface ImportPreview {
  columns: string[];
  total_rows: number;
  valid_rows: number;
  invalid_rows: number;
  errors: PreviewError[];
  errors_truncated: boolean;
  sample: Array<Record<string, unknown>>;
  digest: string;
}

type DataTransferFormat = "csv" | "json" | "xlsx";

const XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

function contentTypeForFormat(format: DataTransferFormat): string {
  if (format === "xlsx") return XLSX_CONTENT_TYPE;
  return format === "json" ? "application/json" : "text/csv";
}

interface DataTransferDialogProps {
  entities: Entity[];
  role: Role;
  workflows: Workflow[];
  readOnly: boolean;
  getHeaders: () => Record<string, string>;
  onClose: () => void;
  onImported: (created: number, failedWorkflows: number, workflowPending: boolean) => void;
}

async function responseError(response: Response): Promise<Error> {
  let detail = `Runtime API odpowiedziało ${response.status}.`;
  try {
    const body = await response.json() as { detail?: unknown };
    if (typeof body.detail === "string") detail = body.detail;
    else if (
      body.detail !== null &&
      typeof body.detail === "object" &&
      "message" in body.detail &&
      typeof body.detail.message === "string"
    ) detail = body.detail.message;
  } catch {
    // Keep the HTTP status when the server does not return JSON.
  }
  return new Error(detail);
}

export function DataTransferDialog({
  entities,
  role,
  workflows,
  readOnly,
  getHeaders,
  onClose,
  onImported,
}: DataTransferDialogProps) {
  const allowedEntities = useMemo(
    () => entities.filter((entity) => {
      const access = transferCapabilities(role, entity);
      return access.canExport || access.canImport;
    }),
    [entities, role],
  );
  const [entityName, setEntityName] = useState(allowedEntities[0]?.name ?? "");
  const entity = allowedEntities.find((item) => item.name === entityName);
  const capabilities = entity ? transferCapabilities(role, entity) : { canExport: false, canImport: false };
  const [format, setFormat] = useState<DataTransferFormat>("csv");
  const [filename, setFilename] = useState("");
  const [fileContent, setFileContent] = useState<string | ArrayBuffer>("");
  const [columns, setColumns] = useState<string[]>([]);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [idempotencyKey, setIdempotencyKey] = useState<string | null>(null);
  const [idempotencyRecovered, setIdempotencyRecovered] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [triggerWorkflows, setTriggerWorkflows] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const matchingWorkflows = entity
    ? workflows.filter((workflow) =>
      workflow.enabled &&
      workflow.trigger.event === "record.created" &&
      (!workflow.trigger.entity || workflow.trigger.entity === entity.name),
    )
    : [];

  function resetImport() {
    setFilename("");
    setFileContent("");
    setColumns([]);
    setMapping({});
    setPreview(null);
    setIdempotencyKey(null);
    setIdempotencyRecovered(false);
    setConfirmed(false);
    setTriggerWorkflows(false);
    setError(null);
    setSuccess(null);
  }

  async function selectFile(file?: File) {
    resetImport();
    if (!file) return;
    setBusy(true);
    try {
      const nextFormat = importFileFormat(file.name, file.size);
      let content: string | ArrayBuffer;
      let sourceColumns: string[];
      if (nextFormat === "xlsx") {
        content = await file.arrayBuffer();
        const response = await fetch(
          `/api/runtime/${encodeURIComponent(entity?.name ?? "")}/import/columns?format=xlsx`,
          {
            method: "POST",
            credentials: "same-origin",
            headers: { ...getHeaders(), "Content-Type": XLSX_CONTENT_TYPE },
            body: content,
          },
        );
        if (!response.ok) throw await responseError(response);
        const inspected = await response.json() as { columns: string[] };
        sourceColumns = inspected.columns;
      } else {
        content = await file.text();
        sourceColumns = importColumns(content, nextFormat);
      }
      setFilename(file.name);
      setFormat(nextFormat);
      setFileContent(content);
      setColumns(sourceColumns);
      if (entity) setMapping(defaultImportMapping(sourceColumns, entity));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  async function download(formatToDownload: DataTransferFormat) {
    if (!entity) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      const response = await fetch(
        `/api/runtime/${encodeURIComponent(entity.name)}/export?format=${formatToDownload}`,
        { credentials: "same-origin", headers: getHeaders() },
      );
      if (!response.ok) throw await responseError(response);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${entity.name}.${formatToDownload}`;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setSuccess(`Eksport ${entity.label_plural || entity.label} został pobrany.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  function mappingQuery(): URLSearchParams {
    const selected = Object.fromEntries(Object.entries(mapping).filter(([, target]) => target));
    return new URLSearchParams({ format, mapping: JSON.stringify(selected) });
  }

  async function requestPreview() {
    if (!entity || !fileContent || !importMappingIsUsable(mapping)) return;
    setBusy(true);
    setError(null);
    setSuccess(null);
    setPreview(null);
    setConfirmed(false);
    try {
      const query = mappingQuery();
      const response = await fetch(
        `/api/runtime/${encodeURIComponent(entity.name)}/import/preview?${query.toString()}`,
        {
          method: "POST",
          credentials: "same-origin",
          headers: { ...getHeaders(), "Content-Type": contentTypeForFormat(format) },
          body: fileContent,
        },
      );
      if (!response.ok) throw await responseError(response);
      const nextPreview = await response.json() as ImportPreview;
      const storageKey = importIdempotencyStorageKey(
        window.location.pathname,
        entity.name,
        role.name,
        nextPreview.digest,
        mapping,
      );
      const request = loadImportIdempotencyRequest(storageKey);
      setPreview(nextPreview);
      setIdempotencyKey(request.key);
      setIdempotencyRecovered(request.recovered);
      setTriggerWorkflows(request.triggerWorkflows);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  async function commitImport() {
    if (
      !entity ||
      !preview ||
      !idempotencyKey ||
      !confirmed ||
      !canSubmitImport(preview.invalid_rows, idempotencyRecovered)
    ) return;
    setBusy(true);
    setError(null);
    try {
      const query = mappingQuery();
      query.set("expected_digest", preview.digest);
      query.set("trigger_workflows", String(triggerWorkflows));
      const response = await fetch(
        `/api/runtime/${encodeURIComponent(entity.name)}/import/commit?${query.toString()}`,
        {
          method: "POST",
          credentials: "same-origin",
          headers: {
            ...getHeaders(),
            "Content-Type": contentTypeForFormat(format),
            "Idempotency-Key": idempotencyKey,
          },
          body: fileContent,
        },
      );
      if (!response.ok) throw await responseError(response);
      const result = await response.json() as {
        created: number;
        workflow_runs: { failed: number };
        workflow_status?: "pending" | "completed";
      };
      try {
        clearImportIdempotencyRequest(importIdempotencyStorageKey(
          window.location.pathname,
          entity.name,
          role.name,
          preview.digest,
          mapping,
        ));
      } catch {
        // Storage is optional; the operation has already completed successfully.
      }
      setIdempotencyKey(null);
      setIdempotencyRecovered(false);
      onImported(
        result.created,
        result.workflow_runs.failed,
        result.workflow_status === "pending",
      );
      onClose();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="runtime-dialog-backdrop" role="presentation">
      <section className="runtime-dialog bs-transfer-dialog" role="dialog" aria-modal="true" aria-labelledby="bs-transfer-title">
        <header className="bs-transfer-header">
          <div>
            <h2 id="bs-transfer-title">Import i eksport danych</h2>
            <p>Pracuj na danych bieżącej aplikacji zgodnie z uprawnieniami swojej roli.</p>
          </div>
          <button type="button" onClick={onClose} aria-label="Zamknij okno">Zamknij</button>
        </header>

        {allowedEntities.length === 0 ? (
          <p>Ta rola nie ma uprawnień do importu ani eksportu encji.</p>
        ) : (
          <>
            <label className="bs-transfer-field">
              Encja
              <select
                value={entityName}
                onChange={(event) => {
                  const nextEntity = allowedEntities.find((item) => item.name === event.target.value);
                  setEntityName(event.target.value);
                  setPreview(null);
                  setIdempotencyKey(null);
                  setIdempotencyRecovered(false);
                  setConfirmed(false);
                  if (nextEntity && columns.length) setMapping(defaultImportMapping(columns, nextEntity));
                }}
              >
                {allowedEntities.map((item) => <option key={item.name} value={item.name}>{item.label_plural || item.label}</option>)}
              </select>
            </label>

            {success && <p className="runtime-notice" role="status">{success}</p>}
            {error && <p className="runtime-error" role="alert">{error}</p>}

            {capabilities.canExport && (
              <section className="bs-transfer-section" aria-labelledby="bs-transfer-export-heading">
                <h3 id="bs-transfer-export-heading">Eksport</h3>
                <p>Plik zawiera tylko rekordy widoczne dla Twojej roli. Dane techniczne właściciela nie są eksportowane.</p>
                <div className="bs-transfer-actions">
                  <button type="button" onClick={() => void download("csv")} disabled={busy}>Pobierz CSV</button>
                  <button type="button" onClick={() => void download("json")} disabled={busy}>Pobierz JSON</button>
                  <button type="button" onClick={() => void download("xlsx")} disabled={busy}>Pobierz XLSX</button>
                </div>
              </section>
            )}

            {capabilities.canImport && (
              <section className="bs-transfer-section" aria-labelledby="bs-transfer-import-heading">
                <h3 id="bs-transfer-import-heading">Import</h3>
                {readOnly ? (
                  <p>Import jest wyłączony, ponieważ licencja ustawiła aplikację w trybie tylko do odczytu.</p>
                ) : (
                  <>
                    <p>Obsługiwane pliki: CSV, XLSX i JSON. XLSX importuje pierwszy arkusz, gdzie wiersz 1 zawiera nagłówki.</p>
                    <label className="bs-transfer-field">
                      Plik CSV, XLSX lub JSON
                      <input
                        type="file"
                        accept=".csv,.json,.xlsx,text/csv,application/json,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                        disabled={busy}
                        onChange={(event) => {
                          const input = event.currentTarget;
                          const file = input.files?.[0];
                          input.value = "";
                          void selectFile(file);
                        }}
                      />
                    </label>
                  </>
                )}
                {filename && columns.length > 0 && (
                  <>
                    <p className="bs-transfer-filename">{filename} · {columns.length} kolumn</p>
                    <div className="bs-transfer-mapping">
                      {columns.map((column) => (
                        <label className="bs-transfer-map-row" key={column}>
                          <span title={column}>{column}</span>
                          <select
                            value={mapping[column] ?? ""}
                            disabled={busy}
                            onChange={(event) => {
                              setMapping((current) => ({ ...current, [column]: event.target.value }));
                              setPreview(null);
                              setIdempotencyKey(null);
                              setIdempotencyRecovered(false);
                              setConfirmed(false);
                            }}
                          >
                            <option value="">Pomiń kolumnę</option>
                            {entity?.fields.map((field) => (
                              <option
                                key={field.name}
                                value={field.name}
                                disabled={Object.entries(mapping).some(([source, target]) => source !== column && target === field.name)}
                              >
                                {field.label} · {field.name}
                              </option>
                            ))}
                          </select>
                        </label>
                      ))}
                    </div>
                    <button
                      type="button"
                      onClick={() => void requestPreview()}
                      disabled={busy || !importMappingIsUsable(mapping)}
                    >
                      {busy ? "Sprawdzam…" : "Sprawdź dane"}
                    </button>
                  </>
                )}

                {preview && (
                  <div className="bs-transfer-preview" aria-live="polite">
                    <h4>Podgląd importu</h4>
                    <p>{preview.valid_rows} poprawnych · {preview.invalid_rows} do poprawy · {preview.total_rows} łącznie</p>
                    {preview.sample.length > 0 && (
                      <pre>{JSON.stringify(preview.sample.slice(0, 5), null, 2)}</pre>
                    )}
                    {preview.errors.length > 0 && (
                      <ul className="bs-transfer-errors">
                        {preview.errors.map((item) => <li key={`${item.row}:${item.message}`}>Wiersz {item.row}: {item.message}</li>)}
                      </ul>
                    )}
                    {preview.errors_truncated && <p>Pokazano pierwsze 100 błędnych wierszy.</p>}
                    {preview.invalid_rows > 0 && idempotencyRecovered && (
                      <p className="runtime-notice" role="status">
                        Podgląd wskazuje wiersze do poprawy. Możesz użyć zachowanego klucza, aby sprawdzić,
                        czy poprzedni import został zapisany. Serwer zwróci zapisany wynik albo odrzuci
                        niepoprawne dane bez ponownego zapisu.
                      </p>
                    )}
                    {preview.invalid_rows === 0 && matchingWorkflows.length > 0 && (
                      <label className="bs-transfer-workflow-option">
                        <input
                          type="checkbox"
                          checked={triggerWorkflows}
                          onChange={(event) => {
                            const nextValue = event.target.checked;
                            const storageKey = importIdempotencyStorageKey(
                              window.location.pathname,
                              entity!.name,
                              role.name,
                              preview.digest,
                              mapping,
                            );
                            const request = selectImportIdempotencyWorkflow(storageKey, nextValue);
                            setIdempotencyKey(request.key);
                            setIdempotencyRecovered(request.recovered);
                            setTriggerWorkflows(nextValue);
                            setConfirmed(false);
                          }}
                        />
                        Uruchom {matchingWorkflows.length} workflow dla dodanych rekordów. Mogą wykonać skonfigurowane akcje zewnętrzne.
                      </label>
                    )}
                    {preview.invalid_rows > 0 && idempotencyRecovered && triggerWorkflows && matchingWorkflows.length > 0 && (
                      <p className="bs-transfer-workflow-option">
                        Przy odzyskiwaniu zostanie użyty zapisany wybór uruchamiania workflow.
                      </p>
                    )}
                    {(preview.invalid_rows === 0 || idempotencyRecovered) && (
                      <label className="bs-transfer-confirm">
                        <input
                          type="checkbox"
                          checked={confirmed}
                          onChange={(event) => setConfirmed(event.target.checked)}
                        />
                        {preview.invalid_rows > 0
                          ? "Potwierdzam sprawdzenie poprzedniego importu tym samym kluczem."
                          : `Potwierdzam dodanie ${preview.valid_rows} rekordów do encji ${entity?.label_plural || entity?.label}.`}
                      </label>
                    )}
                    <button
                      type="button"
                      className="bs-transfer-primary"
                      disabled={busy || !confirmed || !canSubmitImport(preview.invalid_rows, idempotencyRecovered)}
                      onClick={() => void commitImport()}
                    >
                      {busy
                        ? idempotencyRecovered && preview.invalid_rows > 0 ? "Sprawdzam…" : "Importuję…"
                        : idempotencyRecovered && preview.invalid_rows > 0
                          ? "Sprawdź poprzedni import"
                          : `Importuj ${preview.valid_rows} rekordów`}
                    </button>
                  </div>
                )}
              </section>
            )}
          </>
        )}
      </section>
    </div>
  );
}
