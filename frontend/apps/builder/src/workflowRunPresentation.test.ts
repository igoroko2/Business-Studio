import { describe, expect, it } from "vitest";

import {
  formatWorkflowRunDate,
  workflowRunDuration,
  workflowRunEventLabel,
  workflowRunStatusLabel,
  workflowStepLabel,
  workflowStepStatusLabel,
} from "./workflowRunPresentation";

describe("workflow run presentation", () => {
  it("uses human-readable Polish labels for common run and step states", () => {
    expect(workflowRunStatusLabel("success")).toBe("Zakończono pomyślnie");
    expect(workflowRunStatusLabel("failed")).toBe("Zakończono błędem");
    expect(workflowRunStatusLabel("pending")).toBe("Oczekuje");
    expect(workflowRunEventLabel("record.created")).toBe("Utworzenie rekordu");
    expect(workflowRunEventLabel("report.completed")).toBe("Zakończenie harmonogramu raportu");
    expect(workflowStepLabel("update_record")).toBe("Zmień rekord");
    expect(workflowStepStatusLabel("success")).toBe("zakończono");
  });

  it("formats elapsed workflow execution time without producing invalid durations", () => {
    expect(workflowRunDuration("2026-01-01T10:00:00.000Z", "2026-01-01T10:00:00.083Z")).toBe("83 ms");
    expect(workflowRunDuration("2026-01-01T10:00:00.000Z", "2026-01-01T10:00:01.500Z")).toBe("1.5 s");
    expect(workflowRunDuration("2026-01-01T10:00:00.000Z", "2026-01-01T10:01:05.000Z")).toBe("1 min 5 s");
    expect(workflowRunDuration("2026-01-01T10:00:01.000Z", "2026-01-01T10:00:00.000Z")).toBeNull();
    expect(workflowRunDuration("not a date", "2026-01-01T10:00:00.000Z")).toBeNull();
    expect(workflowRunDuration(undefined, undefined)).toBeNull();
  });

  it("formats valid timestamps in Polish and skips malformed values", () => {
    expect(formatWorkflowRunDate("2026-06-15T12:30:00.000Z")).toContain("2026");
    expect(formatWorkflowRunDate("not a date")).toBeNull();
  });
});
