import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdir } from "node:fs/promises";
import { dirname, resolve } from "node:path";

import { expect, test } from "@playwright/test";

test.use({ timezoneId: "Europe/Warsaw", actionTimeout: 10_000 });

test("Runtime operator can filter and page workflow jobs with a real administrator session", async ({
  browser, page,
}, testInfo) => {
  const root = process.cwd();
  const database = testInfo.outputPath("workflow-jobs.sqlite3");
  await mkdir(dirname(database), { recursive: true });
  const token = randomBytes(32).toString("base64url");
  const password = "Synthetic-queue-monitor-2026!";
  const python = process.env.BS_E2E_PYTHON ?? (process.platform === "win32" ? "python" : "python3");
  const runtime = spawn(python, [
    "-m", "uvicorn", "runtime_workflow_jobs:app", "--app-dir", resolve(root, "e2e/fixtures"),
    "--host", "127.0.0.1", "--port", "0", "--no-access-log", "--no-use-colors",
  ], {
    cwd: root,
    env: {
      ...process.env,
      PYTHONPATH: resolve(root, "backend"),
      BS_E2E_WORKFLOW_QUEUE_DB: database,
      BS_E2E_WORKFLOW_QUEUE_BOOTSTRAP: token,
    },
    windowsHide: true,
    stdio: ["ignore", "ignore", "pipe"],
  });
  const closed = new Promise<void>((done) => runtime.once("close", () => done()));
  let output = "";
  runtime.stderr.on("data", (chunk: Buffer) => { output += chunk.toString(); });
  runtime.on("error", (error) => { output += error.message; });
  const publishedOrigin = () => output.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/)?.[1];

  try {
    await expect.poll(publishedOrigin, { timeout: 20_000 }).toBeTruthy();
    const origin = publishedOrigin()!;
    const bootstrap = await page.request.post(`${origin}/api/runtime/auth/bootstrap`, {
      headers: { Authorization: `Bearer ${token}` },
      data: { email: "admin@example.test", display_name: "Administrator kolejki", password },
    });
    expect(bootstrap.status()).toBe(201);
    await page.goto(origin);

    const open = page.getByRole("button", { name: "Kolejka workflow", exact: true });
    await open.click();
    const panel = page.getByRole("dialog", { name: "Kolejka workflow" });
    const table = panel.getByRole("table", { name: "Zadania workflow" });

    await test.step("show all statuses, redacted errors and unknown effects", async () => {
      await expect(table.getByRole("rowheader")).toHaveCount(20);
      for (const [id, label] of [[20, "Oczekuje"], [21, "W trakcie"], [22, "Zakończono"],
        [23, "Niepowodzenie"], [24, "Niepowodzenie"]] as const) {
        await expect(table.getByRole("row").filter({
          has: page.getByRole("rowheader", { name: `#${id}`, exact: true }),
        })).toContainText(label);
      }
      const risky = table.getByRole("row").filter({
        has: page.getByRole("rowheader", { name: "#24", exact: true }),
      });
      await expect(risky).toContainText("Nieznany skutek integracji (1)");
      await expect(risky).toContainText("Authorization: [ukryto]");
      await expect(risky).toContainText("2/5");
      await expect(risky.locator("time").first()).toHaveAttribute("datetime", "2026-01-24T12:00:00Z");
      await expect(panel.getByText("0 wywołań o nieznanym skutku")).toBeVisible();
      await expect(panel.getByText(/synthetic-queue-body|synthetic-queue-parameters|synthetic-job-token/)).toHaveCount(0);
      await expect(panel.getByRole("button", { name: /Ponów zadanie/ })).toHaveCount(0);
    });

    await test.step("page both ways, then apply status and local date bounds", async () => {
      const pagination = panel.getByRole("navigation", { name: "Stronicowanie kolejki" });
      await pagination.getByRole("button", { name: "Następna" }).click();
      await expect(table.getByRole("rowheader")).toHaveText(["#4", "#3", "#2", "#1"]);
      await expect(pagination.getByRole("button", { name: "Następna" })).toBeDisabled();
      await pagination.getByRole("button", { name: "Poprzednia" }).click();
      await expect(table.getByRole("rowheader").first()).toHaveText("#24");

      await panel.getByRole("combobox", { name: "Status", exact: true }).selectOption("failed");
      await panel.getByLabel("Utworzono od").fill("2026-01-24T13:00");
      await panel.getByLabel("Utworzono do").fill("2026-01-24T13:00");
      await panel.getByRole("button", { name: "Filtruj", exact: true }).click();
      await expect(table.getByRole("rowheader")).toHaveText(["#24"]);
      await expect(pagination).toHaveCount(0);

      await panel.getByLabel("Utworzono od").fill("2026-01-25T13:00");
      await panel.getByRole("button", { name: "Filtruj", exact: true }).click();
      await expect(panel.getByRole("alert")).toContainText("Początek zakresu");
      await expect(table.getByRole("rowheader")).toHaveText(["#24"]);
      await panel.getByLabel("Utworzono do").fill("2026-01-26T13:00");
      await panel.getByRole("button", { name: "Filtruj", exact: true }).click();
      await expect(panel.getByRole("status")).toHaveText("Brak zadań w tym widoku.");
      await panel.getByRole("button", { name: "Wyczyść filtry" }).click();
      await expect(table.getByRole("rowheader")).toHaveCount(20);
    });

    await test.step("recover from a load failure without showing the response body", async () => {
      await page.route("**/api/runtime/workflows/jobs?*", (route) => route.fulfill({
        status: 503,
        json: { detail: "synthetic-private-diagnostic" },
      }), { times: 1 });
      const refresh = panel.getByRole("button", { name: "Odśwież kolejkę" });
      await refresh.click();
      await expect(panel.getByRole("alert")).toHaveText("Nie udało się wczytać kolejki workflow.");
      await expect(table).toHaveCount(0);
      await expect(panel.getByText("synthetic-private-diagnostic")).toHaveCount(0);
      await refresh.click();
      await expect(table.getByRole("rowheader")).toHaveCount(20);
      await page.keyboard.press("Escape");
      await expect(panel).toHaveCount(0);
      await expect(open).toBeFocused();
    });

    await test.step("deny both the monitor and its API to a real reader session", async () => {
      const csrf = (await page.context().cookies(origin)).find((cookie) =>
        cookie.name === "business_studio_csrf",
      );
      expect(csrf).toBeTruthy();
      const invite = await page.request.post(`${origin}/api/runtime/auth/invites`, {
        headers: { "X-CSRF-Token": csrf!.value },
        data: { email: "reader@example.test", display_name: "Czytelnik kolejki", role: "reader" },
      });
      expect(invite.status()).toBe(201);
      const context = await browser.newContext();
      try {
        const accepted = await context.request.post(`${origin}/api/runtime/auth/accept-invite`, {
          data: { token: (await invite.json()).token, password },
        });
        expect(accepted.status()).toBe(201);
        const reader = await context.newPage();
        await reader.goto(origin);
        await expect(reader.getByText("Czytelnik kolejki · reader")).toBeVisible();
        await expect(reader.getByRole("button", { name: "Kolejka workflow" })).toHaveCount(0);
        const denied = await reader.request.get(`${origin}/api/runtime/workflows/jobs`);
        expect(denied.status()).toBe(403);
        expect(await denied.json()).toEqual({ detail: "Kolejka workflow jest dostępna dla administratora." });
      } finally {
        await context.close();
      }
    });
  } catch (error) {
    if (!publishedOrigin()) throw new Error(`Runtime fixture failed to start.\n${output}`, { cause: error });
    throw error;
  } finally {
    runtime.kill();
    await closed;
  }
});
