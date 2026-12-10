import { rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

export default function globalTeardown(): void {
  const root = process.env.BS_E2E_ROOT;
  // Only ever remove the throwaway directory created by playwright.config.ts.
  if (!root || !path.basename(root).startsWith("bs-e2e-") || path.dirname(root) !== path.resolve(tmpdir())) return;
  rmSync(root, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
}
