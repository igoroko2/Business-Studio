import { describe, expect, it } from "vitest";

import {
  canSubmitImport,
  clearImportIdempotencyRequest,
  importIdempotencyStorageKey,
  loadImportIdempotencyRequest,
  selectImportIdempotencyWorkflow,
  type ImportIdempotencyStorage,
} from "./import-idempotency";

class MemoryStorage implements ImportIdempotencyStorage {
  private readonly values = new Map<string, string>();

  getItem(key: string): string | null {
    return this.values.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.values.set(key, value);
  }

  removeItem(key: string): void {
    this.values.delete(key);
  }
}

const mapping = { name: "name", email: "email", ignored: "" };

describe("Runtime import idempotency storage", () => {
  it("only bypasses duplicate-preview blocking for a recovered request key", () => {
    expect(canSubmitImport(0, false)).toBe(true);
    expect(canSubmitImport(2, false)).toBe(false);
    expect(canSubmitImport(2, true)).toBe(true);
  });

  it("recovers the same request key and workflow choice after reopening", () => {
    const storage = new MemoryStorage();
    const storageKey = importIdempotencyStorageKey("/runtime", "customer", "admin", "digest", mapping);

    const initial = loadImportIdempotencyRequest(storageKey, storage);
    expect(initial.recovered).toBe(false);
    expect(initial.triggerWorkflows).toBe(false);

    const withWorkflows = selectImportIdempotencyWorkflow(storageKey, true, storage);
    expect(withWorkflows.recovered).toBe(false);
    expect(withWorkflows.key).not.toBe(initial.key);

    const recovered = loadImportIdempotencyRequest(storageKey, storage);
    expect(recovered).toEqual({ ...withWorkflows, recovered: true });
  });

  it("retains a distinct key for each workflow choice when the selection changes", () => {
    const storage = new MemoryStorage();
    const storageKey = importIdempotencyStorageKey("/runtime", "customer", "admin", "digest", mapping);
    const withoutWorkflows = loadImportIdempotencyRequest(storageKey, storage);
    const withWorkflows = selectImportIdempotencyWorkflow(storageKey, true, storage);
    const restoredWithoutWorkflows = selectImportIdempotencyWorkflow(storageKey, false, storage);

    expect(restoredWithoutWorkflows.key).toBe(withoutWorkflows.key);
    expect(restoredWithoutWorkflows.recovered).toBe(true);
    expect(withWorkflows.key).not.toBe(withoutWorkflows.key);
  });

  it("scopes stored keys to the normalized field mapping", () => {
    const reordered = { ignored: "", email: "email", name: "name" };
    const changed = { name: "email", email: "name", ignored: "" };

    expect(importIdempotencyStorageKey("/runtime", "customer", "admin", "digest", mapping))
      .toBe(importIdempotencyStorageKey("/runtime", "customer", "admin", "digest", reordered));
    expect(importIdempotencyStorageKey("/runtime", "customer", "admin", "digest", mapping))
      .not.toBe(importIdempotencyStorageKey("/runtime", "customer", "admin", "digest", changed));
  });

  it("starts a fresh request after a successful import clears the receipt key", () => {
    const storage = new MemoryStorage();
    const storageKey = importIdempotencyStorageKey("/runtime", "customer", "admin", "digest", mapping);
    const initial = loadImportIdempotencyRequest(storageKey, storage);

    clearImportIdempotencyRequest(storageKey, storage);
    const next = loadImportIdempotencyRequest(storageKey, storage);

    expect(next.recovered).toBe(false);
    expect(next.key).not.toBe(initial.key);
  });
});
