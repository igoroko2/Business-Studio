import type { EntityField, FieldType } from "./blueprint";
import type { AnalyticsFilter } from "./data";

// #261: reader filters of a grouped report (#240 contract). The report declares the
// fields in the Blueprint (global_text_field, global_number_field); the reader types a
// value. Values become ordinary typed analytics filters (contains, gte, lte), so Runtime
// validates and parameterises them on the same READ/own path. No SQL is built here.

export const REPORT_TEXT_FILTER_TYPES: ReadonlySet<FieldType> = new Set(["text", "long_text", "email", "phone"]);
export const REPORT_NUMBER_FILTER_TYPES: ReadonlySet<FieldType> = new Set(["integer", "decimal"]);
export const REPORT_TEXT_FILTER_MAX_LENGTH = 200;

export interface ReportReaderValues {
  text: string;
  min: string;
  max: string;
}

export interface ReportReaderFilterResult {
  filters: AnalyticsFilter[];
  /** Values that are applied, in the shape the schedule API pins. */
  applied: { text?: string; min?: string; max?: string };
  error?: string;
}

export const EMPTY_REPORT_READER_VALUES: ReportReaderValues = { text: "", min: "", max: "" };

export function reportReaderField(
  fields: readonly EntityField[] | undefined,
  name: unknown,
  types: ReadonlySet<FieldType>,
): EntityField | undefined {
  if (typeof name !== "string" || !name) return undefined;
  return fields?.find((field) => field.name === name && types.has(field.type));
}

function numberBound(raw: string, field: EntityField): { value?: string; invalid: boolean } {
  const value = raw.trim();
  if (!value) return { invalid: false };
  // Plain notation only, as Runtime expects; type="number" inputs also accept "1e3".
  const pattern = field.type === "integer" ? /^-?\d+$/ : /^-?\d+(?:\.\d+)?$/;
  return pattern.test(value) ? { value, invalid: false } : { invalid: true };
}

/** Exact comparison of plain decimal strings (doubles lose digits past ~15). */
export function compareDecimalStrings(left: string, right: string): number {
  const parse = (value: string) => {
    const negative = value.startsWith("-");
    const [whole = "0", fraction = ""] = (negative ? value.slice(1) : value).split(".");
    const digits = whole.replace(/^0+(?=\d)/, "");
    const isZero = /^0*$/.test(whole) && /^0*$/.test(fraction);
    return { negative: negative && !isZero, whole: digits, fraction };
  };
  const a = parse(left);
  const b = parse(right);
  if (a.negative !== b.negative) return a.negative ? -1 : 1;
  const sign = a.negative ? -1 : 1;
  if (a.whole.length !== b.whole.length) return sign * (a.whole.length - b.whole.length > 0 ? 1 : -1);
  if (a.whole !== b.whole) return sign * (a.whole > b.whole ? 1 : -1);
  const width = Math.max(a.fraction.length, b.fraction.length);
  const fa = a.fraction.padEnd(width, "0");
  const fb = b.fraction.padEnd(width, "0");
  if (fa === fb) return 0;
  return sign * (fa > fb ? 1 : -1);
}

/** Typed filters for the reader values. On an error no reader filter is applied. */
export function reportReaderFilters(
  textField: EntityField | undefined,
  numberField: EntityField | undefined,
  values: ReportReaderValues,
): ReportReaderFilterResult {
  const filters: AnalyticsFilter[] = [];
  const applied: ReportReaderFilterResult["applied"] = {};
  if (textField) {
    const text = values.text.trim();
    if (text) {
      if (text.length > REPORT_TEXT_FILTER_MAX_LENGTH) {
        return { filters: [], applied: {}, error: `Tekst filtra może mieć najwyżej ${REPORT_TEXT_FILTER_MAX_LENGTH} znaków.` };
      }
      filters.push({ field: textField.name, operator: "contains", value: text });
      applied.text = text;
    }
  }
  if (numberField) {
    const low = numberBound(values.min, numberField);
    const high = numberBound(values.max, numberField);
    if (low.invalid || high.invalid) {
      return {
        filters: [],
        applied: {},
        error: numberField.type === "integer"
          ? "Granice zakresu muszą być liczbami całkowitymi."
          : "Granice zakresu muszą być liczbami zapisanymi bez notacji wykładniczej.",
      };
    }
    if (low.value !== undefined && high.value !== undefined && compareDecimalStrings(low.value, high.value) > 0) {
      return { filters: [], applied: {}, error: "Wartość „od” nie może być większa niż „do”." };
    }
    if (low.value !== undefined) {
      filters.push({ field: numberField.name, operator: "gte", value: low.value });
      applied.min = low.value;
    }
    if (high.value !== undefined) {
      filters.push({ field: numberField.name, operator: "lte", value: high.value });
      applied.max = high.value;
    }
  }
  return { filters, applied };
}

/** Reader summary of applied values, e.g. "Nazwa zawiera „abc”; Kwota od 10 do 20". */
export function reportReaderSummary(
  textLabel: string | undefined,
  numberLabel: string | undefined,
  applied: ReportReaderFilterResult["applied"],
): string {
  const parts: string[] = [];
  if (textLabel && applied.text !== undefined) parts.push(`${textLabel} zawiera „${applied.text}”`);
  if (numberLabel && (applied.min !== undefined || applied.max !== undefined)) {
    const range = [
      applied.min !== undefined ? `od ${applied.min}` : "",
      applied.max !== undefined ? `do ${applied.max}` : "",
    ].filter(Boolean).join(" ");
    parts.push(`${numberLabel} ${range}`);
  }
  return parts.join("; ");
}
