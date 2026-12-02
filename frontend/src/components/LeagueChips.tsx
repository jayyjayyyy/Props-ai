import { Pressable, ScrollView, Text } from "react-native";

import { LEAGUES, League } from "@/src/api";
import { fonts, makeStyles, radius, spacing } from "@/src/theme";

export function LeagueChips({ value, onChange, testPrefix = "league-chip" }: { value: League; onChange: (l: League) => void; testPrefix?: string }) {
  const styles = useStyles();
  return (
    <ScrollView
      horizontal
      showsHorizontalScrollIndicator={false}
      style={styles.row}
      contentContainerStyle={styles.content}
    >
      {LEAGUES.map((l) => {
        const active = l.key === value;
        return (
          <Pressable
            key={l.key}
            testID={`${testPrefix}-${l.key}`}
            onPress={() => onChange(l.key)}
            style={[styles.chip, active && styles.chipActive]}
          >
            <Text style={[styles.text, active && styles.textActive]}>{l.label}</Text>
          </Pressable>
        );
      })}
    </ScrollView>
  );
}

const useStyles = makeStyles((c) => ({
  row: { flexGrow: 0, height: 56 },
  content: { gap: spacing.sm, paddingHorizontal: spacing.lg, alignItems: "center" },
  chip: {
    height: 36,
    flexShrink: 0,
    paddingHorizontal: spacing.lg,
    borderRadius: radius.pill,
    borderWidth: 1,
    borderColor: c.borderStrong,
    backgroundColor: c.surfaceSecondary,
    justifyContent: "center",
  },
  chipActive: { backgroundColor: c.brandTertiary, borderColor: c.brandPrimary },
  text: { color: c.muted, fontFamily: fonts.displaySemi, fontSize: 16, letterSpacing: 0.8 },
  textActive: { color: c.brandPrimary },
}));
