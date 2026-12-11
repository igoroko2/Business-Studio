/** Biblioteka z aktywnego katalogu; opisy nie deklarują niezaimplementowanych komponentów. */

import { useMemo, useState } from "react";
import type { ComponentRegistry } from "@business-studio/components";

interface Props {
  registry: ComponentRegistry;
  onAdd: (componentType: string) => void;
  disabled?: boolean;
  disabledComponents?: readonly string[];
}

const componentInfo: Record<string, { category: string; icon: string; description: string }> = {
  container: { category: "Układ", icon: "▱", description: "Grupuje elementy w pionie lub poziomie." },
  card: { category: "Treść", icon: "▣", description: "Karta z nagłówkiem i zagnieżdżoną zawartością." },
  text: { category: "Treść", icon: "T", description: "Tekst nagłówka, treści lub podpisu." },
  button: { category: "Akcje", icon: "↗", description: "Uruchamia aktywny workflow ręczny przypisany w Inspectorze." },
  table: { category: "Dane", icon: "▦", description: "Tabela rekordów wybranej encji." },
  form: { category: "Dane", icon: "☷", description: "Formularz pól wybranej encji." },
  chart: { category: "Dane", icon: "▥", description: "Wykres danych z wybranej encji." },
  report: { category: "Dane", icon: "▤", description: "Tabela z grupami i agregatami z wybranej encji." },
  stat: { category: "Dane", icon: "↗", description: "Pojedynczy wskaźnik lub agregat." },
  date_filter: { category: "Dane", icon: "▦", description: "Jedno pole wyboru zakresu dat dla wskaźników i wykresów na stronie." },
  global_select_filter: { category: "Dane", icon: "☷", description: "Wspólny filtr wartości wyboru, Tak/Nie lub relacji dla powiązanych tabel, wskaźników i wykresów na stronie." },
};

const categories = ["Wszystkie", "Układ", "Treść", "Dane", "Akcje"];

export function Palette({ registry, onAdd, disabled, disabledComponents = [] }: Props) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("Wszystkie");
  const items = useMemo(() => registry.list().filter((component) => component.type !== "page"), [registry]);
  const filtered = items.filter((component) => {
    const info = componentInfo[component.type] ?? { category: "Inne", icon: "◇", description: "Komponent z katalogu." };
    const searchText = `${component.label} ${component.type} ${info.description}`.toLocaleLowerCase("pl");
    return (category === "Wszystkie" || info.category === category) && searchText.includes(query.trim().toLocaleLowerCase("pl"));
  });

  return (
    <section className="bs-component-library" aria-label="Biblioteka komponentów">
      <label className="bs-library-search">
        <span className="bs-library-search-icon" aria-hidden="true">⌕</span>
        <input
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Szukaj komponentu…"
          aria-label="Szukaj komponentu"
        />
      </label>
      <label className="bs-library-category">
        <span>Kategoria</span>
        <select value={category} onChange={(event) => setCategory(event.target.value)} aria-label="Filtruj kategorię komponentów">
          {categories.map((item) => <option key={item}>{item}</option>)}
        </select>
      </label>
      {filtered.length === 0 ? (
        <p className="bs-library-empty">Brak komponentów pasujących do wyszukiwania.</p>
      ) : (
        <div className="bs-palette">
          {filtered.map((component) => {
            const info = componentInfo[component.type] ?? { category: "Inne", icon: "◇", description: "Komponent z katalogu." };
            return (
              <button
                key={component.type}
                type="button"
                disabled={disabled || disabledComponents.includes(component.type)}
                draggable={!disabled && !disabledComponents.includes(component.type)}
                onDragStart={(event) => {
                  event.dataTransfer.effectAllowed = "copy";
                  event.dataTransfer.setData("application/x-business-studio-component", component.type);
                }}
                onClick={() => onAdd(component.type)}
                title={disabledComponents.includes(component.type)
                  ? `${info.description} Na stronie może być tylko jeden taki element.`
                  : info.description}
                aria-label={`Dodaj ${component.label}`}
              >
                <span className="bs-palette-icon" aria-hidden="true">{info.icon}</span>
                <span>{component.label}</span>
              </button>
            );
          })}
        </div>
      )}
      <p className="bs-library-count" aria-live="polite">{filtered.length} z {items.length} komponentów</p>
    </section>
  );
}
