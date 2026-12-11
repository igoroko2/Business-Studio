import type { Entity } from "@business-studio/renderer";

/** Convert browser-local datetime-local values to UTC before sending them to Runtime. */
export function runtimeFormPayload(
  entity: Entity | undefined,
  values: Record<string, unknown>,
): Record<string, unknown> {
  const fields = new Map((entity?.fields ?? []).map((field) => [field.name, field]));
  return Object.fromEntries(
    Object.entries(values)
      .filter(([, value]) => value !== "")
      .map(([name, value]) => {
        const field = fields.get(name);
        if (field?.type === "datetime" && typeof value === "string") {
          const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(value);
          const [year, month, day, hour, minute, second] = match
            ? [Number(match[1]), Number(match[2]), Number(match[3]), Number(match[4]), Number(match[5]), Number(match[6] ?? "0")]
            : [];
          const parsed = new Date(value);
          if (!match || year === undefined || month === undefined || day === undefined ||
              hour === undefined || minute === undefined || second === undefined ||
              parsed.getFullYear() !== year || parsed.getMonth() + 1 !== month ||
              parsed.getDate() !== day || parsed.getHours() !== hour ||
              parsed.getMinutes() !== minute || parsed.getSeconds() !== second ||
              year < 1 || hour > 23 || minute > 59 || second > 59) {
            throw new Error("Pole „" + field.label + "” ma niepoprawną datę i godzinę.");
          }
          return [name, parsed.toISOString()];
        }
        return [name, value];
      }),
  );
}
