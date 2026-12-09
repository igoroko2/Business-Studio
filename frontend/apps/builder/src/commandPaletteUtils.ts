export interface BuilderCommand {
  id: string;
  label: string;
  detail?: string;
  keywords?: string[];
  disabled?: boolean;
  run: () => void;
}

function foldSearchText(value: string): string {
  return value
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLocaleLowerCase("pl-PL")
    .replace(/ł/g, "l");
}

export function filterBuilderCommands(commands: readonly BuilderCommand[], query: string): BuilderCommand[] {
  const terms = foldSearchText(query).trim().split(/\s+/).filter(Boolean);
  if (terms.length === 0) return [...commands];
  return commands.filter((command) => {
    const text = foldSearchText([
      command.label,
      command.detail ?? "",
      ...(command.keywords ?? []),
    ].join(" "));
    return terms.every((term) => text.includes(term));
  });
}

export function commandOptionId(id: string): string {
  return `bs-command-option-${id.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
}
