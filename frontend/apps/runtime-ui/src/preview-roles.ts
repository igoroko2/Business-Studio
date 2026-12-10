import type { Role } from "@business-studio/renderer";

export interface PreviewRoleOption {
  value: string;
  label: string;
}

// "Testuj jako" in Live Preview: people pick roles by the name they gave them in the
// Builder; the stable identifier stays the value sent as X-Preview-Role. Identifiers are
// shown only to tell apart roles without a name or with the same name.
export function previewRoleOptions(roles: readonly Role[]): PreviewRoleOption[] {
  const labels = roles.map((role) => role.label?.trim() ?? "");
  return roles.map((role, index) => {
    const label = labels[index] ?? "";
    if (!label) return { value: role.name, label: role.name };
    const shared = labels.filter((candidate) => candidate === label).length > 1;
    return { value: role.name, label: shared ? `${label} (${role.name})` : label };
  });
}
