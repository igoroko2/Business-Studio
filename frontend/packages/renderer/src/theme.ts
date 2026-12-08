import type { CSSProperties } from "react";

import { DEFAULT_APPLICATION_THEME, type ApplicationTheme } from "./blueprint";

export type ApplicationThemeStyles = CSSProperties & { [name: `--app-${string}`]: string };

const FONT_STACKS: Record<ApplicationTheme["font_family"], string> = {
  system: 'system-ui, -apple-system, "Segoe UI", sans-serif',
  serif: 'Georgia, "Times New Roman", serif',
  monospace: 'ui-monospace, "Cascadia Code", monospace',
};

export function resolveApplicationTheme(theme?: Partial<ApplicationTheme> | null): ApplicationTheme {
  return {
    ...DEFAULT_APPLICATION_THEME,
    ...theme,
    primary_color: typeof theme?.primary_color === "string" && /^#[0-9a-f]{6}$/i.test(theme.primary_color)
      ? theme.primary_color
      : DEFAULT_APPLICATION_THEME.primary_color,
    appearance: theme?.appearance === "dark" || theme?.appearance === "system" ? theme.appearance : "light",
    navigation: theme?.navigation === "top" ? "top" : "sidebar",
    font_family: theme?.font_family === "serif" || theme?.font_family === "monospace" ? theme.font_family : "system",
    border_radius: theme?.border_radius === "compact" || theme?.border_radius === "rounded" ? theme.border_radius : "comfortable",
    logo_text: typeof theme?.logo_text === "string" ? theme.logo_text.slice(0, 80) : "",
  };
}

function colorLuminance(color: string): number {
  const channels = color.slice(1).match(/.{2}/g)?.map((channel) => parseInt(channel, 16) / 255) ?? [0, 0, 0];
  const linear = channels.map((channel) => channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4);
  return 0.2126 * linear[0]! + 0.7152 * linear[1]! + 0.0722 * linear[2]!;
}

export function contrastRatio(first: string, second: string): number {
  const values = [colorLuminance(first), colorLuminance(second)].sort((a, b) => b - a);
  return (values[0]! + 0.05) / (values[1]! + 0.05);
}

export function applicationThemeStyle(theme?: Partial<ApplicationTheme> | null): ApplicationThemeStyles {
  const resolved = resolveApplicationTheme(theme);
  const radius = resolved.border_radius === "compact" ? "4px" : resolved.border_radius === "rounded" ? "14px" : "8px";
  const palette = resolved.appearance === "system" ? {} : {
    "--app-bg": resolved.appearance === "dark" ? "#111827" : "#f7f8fb",
    "--app-surface": resolved.appearance === "dark" ? "#1f2937" : "#ffffff",
    "--app-text": resolved.appearance === "dark" ? "#f3f4f6" : "#172033",
    "--app-muted": resolved.appearance === "dark" ? "#a8b2c2" : "#637083",
  };
  return {
    "--app-primary": resolved.primary_color,
    "--app-primary-foreground": contrastRatio(resolved.primary_color, "#000000") >= contrastRatio(resolved.primary_color, "#ffffff") ? "#000000" : "#ffffff",
    "--app-radius": radius,
    "--app-font": FONT_STACKS[resolved.font_family],
    ...palette,
  } as unknown as ApplicationThemeStyles;
}
