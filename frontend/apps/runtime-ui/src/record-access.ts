import type { RecordWriteAction, Role } from "@business-studio/renderer";

// Mirrors the role's declared actions so the Runtime UI can hide controls the role
// cannot use. This is a usability hint only: the Runtime API remains the authority,
// including the "own" scope that decides per record.
export function roleCanWriteRecords(role: Role, entity: string, action: RecordWriteAction): boolean {
  if (role.admin) return true;
  return (role.permissions ?? []).some((permission) =>
    permission.entity === entity && permission.actions.includes(action),
  );
}
