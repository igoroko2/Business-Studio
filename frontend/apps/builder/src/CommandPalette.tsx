import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { commandOptionId, filterBuilderCommands, type BuilderCommand } from "./commandPaletteUtils";

export function CommandPalette({ commands, onClose }: {
  commands: readonly BuilderCommand[];
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const matches = useMemo(() => filterBuilderCommands(commands, query), [commands, query]);
  const safeIndex = matches.length > 0 ? activeIndex % matches.length : 0;
  const activeCommand = matches[safeIndex];

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  function close(restoreFocus = true) {
    onClose();
    if (restoreFocus) window.setTimeout(() => document.getElementById("bs-command-trigger")?.focus(), 0);
  }

  function select(command: BuilderCommand) {
    if (command.disabled) return;
    close();
    command.run();
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
    } else if (event.key === "ArrowDown" && matches.length > 0) {
      event.preventDefault();
      setActiveIndex((index) => (index + 1) % matches.length);
    } else if (event.key === "ArrowUp" && matches.length > 0) {
      event.preventDefault();
      setActiveIndex((index) => (index - 1 + matches.length) % matches.length);
    } else if (event.key === "Home" && matches.length > 0) {
      event.preventDefault();
      setActiveIndex(0);
    } else if (event.key === "End" && matches.length > 0) {
      event.preventDefault();
      setActiveIndex(matches.length - 1);
    } else if (event.key === "Enter" && activeCommand && !activeCommand.disabled) {
      event.preventDefault();
      select(activeCommand);
    } else if (event.key === "Tab") {
      const focusable = [...(dialogRef.current?.querySelectorAll<HTMLElement>("input:not([disabled]), button:not([disabled])") ?? [])];
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    }
  }

  return (
    <div
      className="bs-command-backdrop"
      onMouseDown={(event) => { if (event.target === event.currentTarget) close(); }}
    >
      <div
        ref={dialogRef}
        className="bs-command-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="bs-command-title"
        onKeyDown={onKeyDown}
      >
        <h2 id="bs-command-title">Szukaj w Business Studio</h2>
        <label className="bs-command-search">
          <span className="bs-sr-only">Szukaj stron, narzędzi i poleceń</span>
          <input
            ref={inputRef}
            type="search"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded="true"
            aria-controls="bs-command-results"
            aria-activedescendant={activeCommand ? commandOptionId(activeCommand.id) : undefined}
            placeholder="Wpisz nazwę strony lub czynności…"
            value={query}
            onChange={(event) => { setQuery(event.target.value); setActiveIndex(0); }}
          />
        </label>
        <ul id="bs-command-results" className="bs-command-results" role="listbox" aria-label="Wyniki wyszukiwania">
          {matches.map((command, index) => (
            <li key={command.id} role="presentation">
              <button
                id={commandOptionId(command.id)}
                type="button"
                role="option"
                aria-selected={index === safeIndex}
                disabled={command.disabled}
                className={index === safeIndex ? "is-active" : ""}
                onMouseEnter={() => setActiveIndex(index)}
                onClick={() => select(command)}
              >
                <span>{command.label}</span>
                {command.detail && <small>{command.detail}</small>}
              </button>
            </li>
          ))}
          {matches.length === 0 && <li className="bs-command-empty" role="presentation">Brak pasujących poleceń.</li>}
        </ul>
        <footer><span><kbd>↑</kbd><kbd>↓</kbd> wybierz</span><span><kbd>Enter</kbd> otwórz</span><span><kbd>Esc</kbd> zamknij</span></footer>
      </div>
    </div>
  );
}
