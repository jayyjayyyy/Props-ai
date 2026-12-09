import Ionicons from "@react-native-vector-icons/ionicons";
import { Text, View } from "react-native";

import { Check } from "@/src/api";
import { fonts, makeStyles, probColor, radius, spacing, useTheme } from "@/src/theme";

const ICONS: Record<string, string> = {
  projection: "analytics",
  last5: "flash",
  last10: "trending-up",
  season: "calendar",
  venue: "home",
  opponent: "people",
  defense: "shield-half",
  role: "time",
  weather: "cloudy",
  starter: "person-circle",
  injuries: "medkit",
};

export function CheckRow({ check }: { check: Check }) {
  const styles = useStyles();
  const { colors } = useTheme();
  const color = probColor(colors, check.probability);
  const pct = check.probability ?? 0;
  return (
    <View style={styles.row} testID={`check-row-${check.key}`}>
      <View style={styles.iconWrap}>
        <Ionicons name={(ICONS[check.key] ?? "checkmark") as never} size={16} color={colors.brandPrimary} />
      </View>
      <View style={styles.body}>
        <View style={styles.top}>
          <Text style={styles.label} numberOfLines={1}>{check.label}</Text>
          <Text style={[styles.pct, { color }]} testID={`check-pct-${check.key}`}>
            {check.probability == null ? "—" : `${check.probability.toFixed(0)}%`}
          </Text>
        </View>
        {check.probability != null && (
          <View style={styles.track}>
            <View style={[styles.fill, { width: `${pct}%`, backgroundColor: color }]} />
          </View>
        )}
        <Text style={styles.detail} numberOfLines={3}>
          {check.detail}
          {check.average != null ? `  ·  avg ${check.average}` : ""}
          {check.sample && check.key !== "injuries" ? `  ·  ${check.sample} gms` : ""}
        </Text>
      </View>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  row: { flexDirection: "row", gap: spacing.md, paddingVertical: spacing.md, borderBottomWidth: 1, borderBottomColor: c.divider },
  iconWrap: { width: 32, height: 32, borderRadius: radius.sm, backgroundColor: c.brandTertiary, alignItems: "center", justifyContent: "center" },
  body: { flex: 1, gap: 6 },
  top: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  label: { color: c.onSurface, fontSize: 14, fontWeight: "700", flex: 1 },
  pct: { fontFamily: fonts.display, fontSize: 20, fontVariant: ["tabular-nums"] },
  track: { height: 4, borderRadius: 2, backgroundColor: c.surfaceTertiary, overflow: "hidden" },
  fill: { height: 4, borderRadius: 2 },
  detail: { color: c.muted, fontSize: 12 },
}));
