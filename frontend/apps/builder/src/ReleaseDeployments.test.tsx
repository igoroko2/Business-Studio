import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { activeHealthIsStale, deploymentHealthLabel, ReleaseDeployments, rollbackCandidates, type ReleaseDeploymentsProps } from "./ReleaseDeployments";
import type { ReleaseDeployment, ReleaseVersion } from "./releases";

function version(number: number, status: ReleaseVersion["status"]): ReleaseVersion {
  return {
    app_id: "crm",
    version: number,
    blueprint_version: number,
    app_version: `0.${number}.0`,
    status,
    change_type: "minor",
    change_note: `Zmiana ${number}`,
    component_versions: [],
    sha256: "a".repeat(64),
    created_at: "2026-12-10T10:00:00Z",
    published_at: status === "published" ? "2026-12-10T11:00:00Z" : null,
  };
}

function deployment(id: string, number: number, status: string, health = "healthy"): ReleaseDeployment {
  return { deployment_id: id, version: number, status, health, license_state: "active", url: `http://127.0.0.1:1808${number}`, last_update: "2026-12-10T12:00:00Z" };
}

const versions = [version(1, "published"), version(2, "published"), version(3, "draft")];

function render(props: Partial<ReleaseDeploymentsProps>) {
  return renderToStaticMarkup(
    <ReleaseDeployments
      status={null}
      versions={versions}
      busy={false}
      error={null}
      message={null}
      onRefresh={() => undefined}
      onCheckHealth={() => undefined}
      onDeploy={() => undefined}
      onRollback={() => undefined}
      {...props}
    />,
  );
}

describe("release deployments", () => {
  const status = {
    app_id: "crm",
    installation_id: "inst-1",
    simulated: false,
    active_deployment: deployment("d3", 2, "active"),
    deployments: [deployment("d3", 2, "active"), deployment("d2", 1, "inactive"), deployment("d1", 1, "inactive"), deployment("d0", 3, "failed", "failed")],
  };

  it("offers rollback once per inactive version that is not active", () => {
    expect(rollbackCandidates(status).map((item) => item.deployment_id)).toEqual(["d2"]);
  });

  it("shows the active deployment, its health and only published versions to deploy", () => {
    const markup = render({ status });
    expect(markup).toContain("Wdrożenia testowe");
    expect(markup).toContain("<dd>v0.2.0</dd>");
    expect(markup).toContain('class="bs-deployment-health is-healthy">Zdrowe</dd>');
    expect(markup).toContain('href="http://127.0.0.1:18082"');
    expect(markup).toContain('<option value="1">v0.1.0 · Zmiana 1</option>');
    expect(markup).toContain('<option value="2" selected="">v0.2.0 · Zmiana 2</option>');
    expect(markup).not.toContain("v0.3.0 · Zmiana 3");
    expect(markup.match(/Przywróć tę wersję/g)).toHaveLength(1);
    expect(markup).toContain("Kontrola nieudana");
  });

  it("explains empty states instead of showing dead controls", () => {
    const markup = render({ versions: [version(1, "draft")] });
    expect(markup).toContain("Stan wdrożeń nie został jeszcze wczytany.");
    expect(markup).toContain("Opublikuj wydanie, aby można je było wdrożyć testowo.");
    expect(markup).not.toContain("Wdróż testowo</button>");
    expect(render({ status: { app_id: "crm", installation_id: "inst-1", simulated: false, active_deployment: null, deployments: [] } })).toContain("Brak aktywnego wdrożenia.");
  });

  it("announces errors and blocks actions while busy", () => {
    const markup = render({ status, busy: true, error: "Wdrożenie nie powiodło się." });
    expect(markup).toContain('role="alert">Wdrożenie nie powiodło się.</p>');
    expect(markup).toContain("Wczytuję…");
    expect(markup).toMatch(/<button type="button" class="bs-primary" disabled="">Wdróż testowo<\/button>/);
  });
});

describe("simulated deployments and licenses", () => {
  it("marks simulation, shows the installation id and offers a health check for the active deployment", () => {
    const markup = render({
      status: { app_id: "crm", installation_id: "inst-42", simulated: true, active_deployment: deployment("d1", 1, "active"), deployments: [deployment("d1", 1, "active")] },
    });
    expect(markup).toContain("Tryb symulacji: Deployment Manager nie uruchamia Dockera");
    expect(markup).toContain("<code>inst-42</code>");
    expect(markup).toContain(">Sprawdź zdrowie</button>");
    expect(markup).toContain('for="bs-deployment-license">Licencja (JSON)</label>');
  });

  it("shows no simulation banner for a real Deployment Manager", () => {
    expect(render({ status: { app_id: "crm", installation_id: "i", simulated: false, active_deployment: null, deployments: [] } })).not.toContain("Tryb symulacji");
  });
});

describe("health after a failed operation", () => {
  const active = { ...deployment("d2", 2, "active"), health_checked_at: "2026-12-10T12:00:00Z" };
  const statusWith = (failedAt: string) => ({
    app_id: "crm",
    installation_id: "inst-1",
    simulated: true,
    active_deployment: active,
    deployments: [active, { ...deployment("d3", 1, "failed", "failed"), last_update: failedAt }],
  });

  it("marks the active health as unconfirmed when a deployment failed after the last check", () => {
    const status = statusWith("2026-12-10T12:00:05Z");
    expect(activeHealthIsStale(status)).toBe(true);
    const markup = render({ status });
    // The primary state is no longer "Zdrowe": the old check is shown only as history.
    expect(markup).toContain('class="bs-deployment-health is-unconfirmed">Niepotwierdzone');
    expect(markup).not.toContain("is-healthy");
    expect(markup).toContain("ostatnia kontrola przed nieudaną operacją: zdrowe");
    expect(markup).toContain('role="note">Ostatnia operacja nie powiodła się po tej kontroli zdrowia.');
  });

  it("trusts a health check that came after the failure", () => {
    const status = statusWith("2026-12-10T11:59:00Z");
    expect(activeHealthIsStale(status)).toBe(false);
    const markup = render({ status });
    expect(markup).not.toContain("Niepotwierdzone");
    expect(markup).toContain('class="bs-deployment-health is-healthy">Zdrowe');
    expect(activeHealthIsStale(null)).toBe(false);
  });

  it("shows the backend's own unconfirmed health as Niepotwierdzone, not as an unknown value", () => {
    const unconfirmed = { ...active, health: "unconfirmed" };
    const status = { ...statusWith("2026-12-10T12:00:05Z"), active_deployment: unconfirmed, deployments: [unconfirmed] };
    expect(deploymentHealthLabel("unconfirmed")).toBe("Niepotwierdzone");
    const markup = render({ status });
    expect(markup).toContain('class="bs-deployment-health is-unconfirmed">Niepotwierdzone');
    expect(markup).not.toContain("Stan: unconfirmed");
    expect(markup).not.toContain("ostatnia kontrola przed nieudaną operacją");
  });
});
