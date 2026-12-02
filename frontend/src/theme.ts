// Design tokens for this app. Dark-first sportsbook theme (from /app/design_guidelines.json).
// Components import `useTheme()` / `makeStyles` from here; never write color literals in components.

import { useMemo } from "react";
import { Appearance, StyleSheet } from "react-native";

export type ColorScheme = "light" | "dark";

const dark = {
  surface: "#07090C",
  onSurface: "#F1F3F5",
  surfaceSecondary: "#11151B",
  onSurfaceSecondary: "#E5E7EB",
  surfaceTertiary: "#1A212A",
  onSurfaceTertiary: "#D1D5DB",
  surfaceInverse: "#F1F3F5",
  onSurfaceInverse: "#07090C",
  muted: "#8B95A1",

  brand: "#FF8A00",
  onBrand: "#FFFFFF",
  brandPrimary: "#FF8A00",
  onBrandPrimary: "#07090C",
  brandSecondary: "#FF5722",
  onBrandSecondary: "#FFFFFF",
  brandTertiary: "#2C1A10",
  onBrandTertiary: "#FF8A00",

  success: "#00E676",
  onSuccess: "#000000",
  warning: "#FFC400",
  onWarning: "#000000",
  error: "#FF3D00",
  onError: "#FFFFFF",
  info: "#34D8FF",
  onInfo: "#000000",

  border: "#1F2633",
  borderStrong: "#2A323D",
  divider: "#1F2633",
};

export type ThemeColors = typeof dark;

export const defaultScheme = "dark" satisfies ColorScheme;

export const themes: { light?: ThemeColors; dark: ThemeColors } = { dark };

export const spacing = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32, xxxl: 48 };
export const radius = { sm: 6, md: 12, lg: 20, pill: 999 };
export const fonts = {
  display: "BarlowCondensed-Bold",
  displaySemi: "BarlowCondensed-SemiBold",
};

export function setColorScheme(scheme: ColorScheme | null) {
  Appearance.setColorScheme?.(scheme ?? "unspecified");
}

// Dark-only app: keep native chrome dark.
setColorScheme?.(defaultScheme);

export function useTheme(): { scheme: ColorScheme; colors: ThemeColors } {
  return { scheme: "dark", colors: themes.dark };
}

export function makeStyles<T extends StyleSheet.NamedStyles<T> | StyleSheet.NamedStyles<any>>(
  factory: (colors: ThemeColors) => T & StyleSheet.NamedStyles<any>,
): () => T {
  return function useStyles(): T {
    const { colors } = useTheme();
    return useMemo(() => StyleSheet.create(factory(colors)), [colors]);
  };
}

export function probColor(colors: ThemeColors, p: number | null | undefined) {
  if (p == null) return colors.muted;
  if (p >= 60) return colors.success;
  if (p >= 45) return colors.warning;
  return colors.error;
}
