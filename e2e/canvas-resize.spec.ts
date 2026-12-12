import { expect, test } from "@playwright/test";

import type { Blueprint } from "@business-studio/renderer";

const SHRINK_BY = 64;

for (const { view, initialHeight, zoom } of [
  { view: "Desktop", initialHeight: 256, zoom: 1 },
  { view: "Telefon", initialHeight: 320, zoom: 0.8 },
  { view: "Tablet", initialHeight: 256, zoom: 1 },
]) {
  test(`Canvas resizes a container before releasing the pointer (${view})`, async ({ page, request }) => {
    const created = await request.post("/api/projects", {
      data: {
        blueprint: {
          format_version: 1,
          meta: { name: `E2E rozmiar kontenera ${view}` },
          roles: [{ name: "admin", label: "Administrator", admin: true }],
          pages: [{
            id: "pulpit",
            title: "Pulpit",
            path: "/pulpit",
            root: {
              id: "page_1",
              type: "page",
              props: { title: "Pulpit", layout: "flex", padding: 8 },
              children: [{
                id: "resize_container",
                type: "container",
                props: { layout: "flex", direction: "row", width_percent: 70, min_height: 256 },
                responsive: { mobile: { width_percent: 80, min_height: 320 } },
                children: [{ id: "inner_button", type: "button", props: { text: "Przycisk testowy" } }],
              }],
            },
          }],
        },
      },
    });
    expect(created.ok()).toBe(true);
    const { project } = await created.json() as { project: { id: string; revision: number } };

    await page.goto("/");
    await page.getByRole("button", { name: view, exact: true }).click();
    if (zoom === 0.8) {
      const zoomOut = page.getByRole("button", { name: "Pomniejsz Canvas" });
      await zoomOut.click();
      await zoomOut.click();
    }

    const canvas = page.getByRole("main", { name: "Canvas" });
    const container = canvas.locator('[data-node-id="resize_container"]');
    await container.click({ position: { x: 4, y: 4 } });
    const handle = canvas.getByRole("button", { name: "Zmień rozmiar: resize_container" });
    const layout = container.locator(":scope > .bs-node-children");
    const undo = page.getByRole("button", { name: "Cofnij", exact: true });
    const redo = page.getByRole("button", { name: "Ponów", exact: true });
    const height = () => container.evaluate((element) => element.getBoundingClientRect().height);

    async function shrinkWhileHoldingPointer() {
      await handle.scrollIntoViewIfNeeded();
      const hit = await handle.boundingBox();
      if (!hit) throw new Error("Brak uchwytu zmiany rozmiaru");
      const x = hit.x + hit.width / 2;
      const y = hit.y + hit.height / 2;
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(x, y - SHRINK_BY * zoom, { steps: 4 });
    }

    const before = await height();
    const shrunk = before - SHRINK_BY * zoom;
    await expect(undo).toBeDisabled();
    await handle.evaluate((element) => element.addEventListener("pointerdown", (event) => {
      element.dataset.resizePointerId = String((event as PointerEvent).pointerId);
    }, { once: true }));

    await shrinkWhileHoldingPointer();
    await expect(container).toHaveClass(/bs-resizing/);
    await expect.poll(height).toBeCloseTo(shrunk, 0);
    await expect(undo).toBeDisabled();

    const pointerId = Number(await handle.getAttribute("data-resize-pointer-id"));
    expect(pointerId).toBeGreaterThan(0);
    await handle.dispatchEvent("pointercancel", { pointerId });
    await page.mouse.up();
    await expect(container).not.toHaveClass(/bs-resizing/);
    await expect.poll(height).toBeCloseTo(before, 0);
    await expect(undo).toBeDisabled();

    await shrinkWhileHoldingPointer();
    await expect.poll(height).toBeCloseTo(shrunk, 0);
    await page.mouse.up();
    await expect(container).not.toHaveClass(/bs-resizing/);
    await expect.poll(height).toBeCloseTo(shrunk, 0);
    await expect(layout).toHaveCSS("flex-wrap", "wrap");

    const finalHeight = initialHeight - SHRINK_BY;
    await expect.poll(async () => {
      const saved = await request.get(`/api/projects/${project.id}`);
      expect(saved.ok()).toBe(true);
      const result = await saved.json() as { project: { revision: number }; blueprint: Blueprint };
      return {
        revision: result.project.revision,
        node: result.blueprint.pages[0]?.root.children?.[0],
      };
    }).toMatchObject({
      revision: project.revision + 1,
      node: {
        props: { width_percent: 70, min_height: view === "Desktop" ? finalHeight : 256 },
        responsive: {
          mobile: { width_percent: 80, min_height: view === "Telefon" ? finalHeight : 320 },
          ...(view === "Tablet" ? { tablet: { min_height: finalHeight } } : {}),
        },
      },
    });

    await undo.click();
    await expect.poll(height).toBeCloseTo(before, 0);
    await expect(undo).toBeDisabled();
    await redo.click();
    await expect.poll(height).toBeCloseTo(shrunk, 0);
    await expect(redo).toBeDisabled();
  });
}
