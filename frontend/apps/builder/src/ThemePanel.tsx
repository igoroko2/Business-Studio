import {
  applicationThemeStyle,
  contrastRatio,
  DEFAULT_APPLICATION_THEME,
  resolveApplicationTheme,
  type ApplicationTheme,
} from "@business-studio/renderer";

export function ThemePanel({
  theme,
  onChange,
}: {
  theme?: ApplicationTheme;
  onChange: (theme: ApplicationTheme) => void;
}) {
  const current = resolveApplicationTheme(theme);
  const update = <Key extends keyof ApplicationTheme>(key: Key, value: ApplicationTheme[Key]) =>
    onChange({ ...current, [key]: value });
  const contrast = Math.max(contrastRatio(current.primary_color, "#ffffff"), contrastRatio(current.primary_color, "#000000"));

  return (
    <section className="bs-theme-editor" aria-labelledby="bs-theme-title">
      <header>
        <div>
          <h2 id="bs-theme-title">Wygląd aplikacji</h2>
          <p>Ustawienia zapisują się w wersji Blueprintu i są stosowane przez Runtime.</p>
        </div>
        <button type="button" onClick={() => onChange({ ...DEFAULT_APPLICATION_THEME })}>Przywróć domyślne</button>
      </header>
      <div className="bs-theme-controls">
        <label>
          Kolor główny
          <span className="bs-theme-color-control">
            <input
              type="color"
              value={current.primary_color}
              onChange={(event) => update("primary_color", event.target.value.toUpperCase())}
              aria-label="Kolor główny aplikacji"
            />
            <code>{current.primary_color}</code>
          </span>
        </label>
        <label>
          Motyw aplikacji
          <select value={current.appearance} onChange={(event) => update("appearance", event.target.value as ApplicationTheme["appearance"])}>
            <option value="light">Jasny</option>
            <option value="dark">Ciemny</option>
            <option value="system">Według urządzenia</option>
          </select>
        </label>
        <label>
          Nawigacja
          <select value={current.navigation} onChange={(event) => update("navigation", event.target.value as ApplicationTheme["navigation"])}>
            <option value="sidebar">Panel boczny</option>
            <option value="top">Pasek górny</option>
          </select>
        </label>
        <label>
          Czcionka
          <select value={current.font_family} onChange={(event) => update("font_family", event.target.value as ApplicationTheme["font_family"])}>
            <option value="system">Systemowa</option>
            <option value="serif">Szeryfowa</option>
            <option value="monospace">Monospace</option>
          </select>
        </label>
        <label>
          Zaokrąglenie elementów
          <select value={current.border_radius} onChange={(event) => update("border_radius", event.target.value as ApplicationTheme["border_radius"])}>
            <option value="compact">Kompaktowe</option>
            <option value="comfortable">Standardowe</option>
            <option value="rounded">Zaokrąglone</option>
          </select>
        </label>
        <label>
          Nazwa marki w nagłówku
          <input maxLength={80} value={current.logo_text} onChange={(event) => update("logo_text", event.target.value)} placeholder="Domyślnie: nazwa aplikacji" />
        </label>
      </div>
      {contrast < 4.5 && <p className="bs-feature-note" role="status">Wybrany kolor ma kontrast poniżej 4.5:1 na białym tle. Podgląd dobiera kontrastowy kolor tekstu, ale sprawdź kontrast w całej aplikacji.</p>}
      <div className="bs-theme-preview" data-appearance={current.appearance} style={applicationThemeStyle(current)}>
        <div className="bs-theme-preview-header">
          <strong>{current.logo_text || "Twoja aplikacja"}</strong>
          <span>Podgląd motywu</span>
        </div>
        <article>
          <h3>Przykładowa karta</h3>
          <p>Widok aplikacji klienta korzysta z osobnych ustawień wyglądu.</p>
          <button type="button">Akcja główna</button>
        </article>
      </div>
    </section>
  );
}
