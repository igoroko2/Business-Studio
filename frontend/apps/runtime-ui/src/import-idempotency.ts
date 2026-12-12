export type ImportIdempotencyStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

type WorkflowChoice = "without-workflows" | "with-workflows";

interface StoredImportRequest {
  version: 1;
  triggerWorkflows: boolean;
  keys: Partial<Record<WorkflowChoice, string>>;
}

export interface ImportIdempotencyRequest {
  key: string;
  triggerWorkflows: boolean;
  recovered: boolean;
}

function choiceKey(triggerWorkflows: boolean): WorkflowChoice {
  return triggerWorkflows ? "with-workflows" : "without-workflows";
}

function defaultStorage(): ImportIdempotencyStorage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

function validKey(value: unknown): value is string {
  return typeof value === "string" && /^[0-9a-f]{32}$/.test(value);
}

function readStoredRequest(
  storageKey: string,
  storage: ImportIdempotencyStorage | null,
): StoredImportRequest | null {
  if (!storage) return null;
  try {
    const value: unknown = JSON.parse(storage.getItem(storageKey) ?? "null");
    if (value === null || typeof value !== "object") return null;
    const candidate = value as Partial<StoredImportRequest>;
    if (candidate.version !== 1 || typeof candidate.triggerWorkflows !== "boolean") return null;
    const rawKeys = candidate.keys;
    if (rawKeys === null || typeof rawKeys !== "object") return null;
    const keys: StoredImportRequest["keys"] = {};
    if (validKey(rawKeys["without-workflows"])) keys["without-workflows"] = rawKeys["without-workflows"];
    if (validKey(rawKeys["with-workflows"])) keys["with-workflows"] = rawKeys["with-workflows"];
    return { version: 1, triggerWorkflows: candidate.triggerWorkflows, keys };
  } catch {
    return null;
  }
}

function newIdempotencyKey(): string {
  const bytes = new Uint8Array(16);
  globalThis.crypto.getRandomValues(bytes);
  return Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
}

function chooseImportRequest(
  storageKey: string,
  triggerWorkflows: boolean,
  storage: ImportIdempotencyStorage | null,
): ImportIdempotencyRequest {
  const state = readStoredRequest(storageKey, storage);
  const option = choiceKey(triggerWorkflows);
  const existing = state?.keys[option];
  const key = existing ?? newIdempotencyKey();
  const next: StoredImportRequest = {
    version: 1,
    triggerWorkflows,
    keys: { ...state?.keys, [option]: key },
  };
  try {
    storage?.setItem(storageKey, JSON.stringify(next));
  } catch {
    // Import remains usable; only cross-reload idempotency depends on session storage.
  }
  return { key, triggerWorkflows, recovered: Boolean(existing) };
}

function resolveStorage(storage?: ImportIdempotencyStorage | null): ImportIdempotencyStorage | null {
  return storage === undefined ? defaultStorage() : storage;
}

export function importIdempotencyStorageKey(
  pathname: string,
  entity: string,
  role: string,
  digest: string,
  mapping: Record<string, string>,
): string {
  const selectedMapping = Object.entries(mapping)
    .filter(([, target]) => Boolean(target))
    .sort(([left], [right]) => left < right ? -1 : left > right ? 1 : 0);
  return `business-studio:import:${encodeURIComponent(pathname)}:${encodeURIComponent(entity)}:${encodeURIComponent(role)}:${digest}:${encodeURIComponent(JSON.stringify(selectedMapping))}`;
}

export function loadImportIdempotencyRequest(
  storageKey: string,
  storage?: ImportIdempotencyStorage | null,
): ImportIdempotencyRequest {
  const resolved = resolveStorage(storage);
  const previous = readStoredRequest(storageKey, resolved);
  return chooseImportRequest(storageKey, previous?.triggerWorkflows ?? false, resolved);
}

export function selectImportIdempotencyWorkflow(
  storageKey: string,
  triggerWorkflows: boolean,
  storage?: ImportIdempotencyStorage | null,
): ImportIdempotencyRequest {
  return chooseImportRequest(storageKey, triggerWorkflows, resolveStorage(storage));
}

export function clearImportIdempotencyRequest(
  storageKey: string,
  storage?: ImportIdempotencyStorage | null,
): void {
  try {
    resolveStorage(storage)?.removeItem(storageKey);
  } catch {
    // Storage is optional; the operation has already completed successfully.
  }
}

export function canSubmitImport(invalidRows: number, recoveredRequest: boolean): boolean {
  return invalidRows === 0 || (invalidRows > 0 && recoveredRequest);
}
