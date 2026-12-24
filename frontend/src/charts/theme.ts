export interface ChartTokens {
  ink: string;
  inkMuted: string;
  rule: string;
  accent: string;
  accentSoft: string;
  gold: string;
  gain: string;
  loss: string;
  warning: string;
  surfaceRaised: string;
  surfaceSunken: string;
  isDark: boolean;
  palette: string[];
  areaFrom: string;
  areaTo: string;
}

export function readChartTokens(): ChartTokens {
  const styles = getComputedStyle(document.documentElement);
  const get = (name: string, fallback: string) =>
    styles.getPropertyValue(name).trim() || fallback;
  const accent = get("--cv-accent", "#1b2748");
  const accentSoft = get("--cv-accent-soft", "#f0ddd3");
  const gold = get("--cv-gold", "#8a590a");
  const gain = get("--cv-gain", "#1f5d43");
  const warning = get("--cv-warning", "#8a590a");
  const isDark = document.documentElement.getAttribute("data-theme") === "dark";
  const palette = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) =>
    get(`--cv-chart-${n}`, isDark ? "#ece6d8" : "#1b2748")
  );

  return {
    ink: get("--cv-ink", "#1b2748"),
    inkMuted: get("--cv-ink-muted", "#6a6254"),
    rule: get("--cv-rule", "#d3c3a5"),
    accent,
    accentSoft,
    gold,
    gain,
    loss: get("--cv-loss", "#a83424"),
    warning,
    surfaceRaised: get("--cv-surface-raised", "#f8f2e4"),
    surfaceSunken: get("--cv-surface-sunken", "#eadfc8"),
    isDark,
    palette,
    areaFrom: get("--cv-chart-area-from", isDark ? "rgba(56,178,150,0.22)" : "rgba(15,92,77,0.16)"),
    areaTo: get("--cv-chart-area-to", "rgba(15,92,77,0)"),
  };
}
