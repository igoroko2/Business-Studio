/** Klient Studio API. Walidację robi backend — jedno źródło prawdy. */

import type { Blueprint } from "@business-studio/renderer";

export interface ValidationProblem {
  severity: "error" | "warning";
  where: string;
  message: string;
}

export interface ValidationResult {
  valid: boolean;
  publishable: boolean;
  problems: ValidationProblem[];
}

const BASE = import.meta.env?.["VITE_API_BASE"] ?? "";

export async function validateBlueprint(blueprint: Blueprint): Promise<ValidationResult> {
  const response = await fetch(`${BASE}/api/blueprint/validate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(blueprint),
  });
  if (!response.ok) {
    throw new Error(`Studio API odpowiedziało ${response.status}.`);
  }
  return (await response.json()) as ValidationResult;
}
