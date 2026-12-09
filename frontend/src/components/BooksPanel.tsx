import Ionicons from "@react-native-vector-icons/ionicons";
import { useQuery } from "@tanstack/react-query";
import { ActivityIndicator, Pressable, Text, View } from "react-native";

import { api, fmtOdds } from "@/src/api";
import { fonts, makeStyles, radius, spacing, useTheme } from "@/src/theme";

type Props = {
  league: string;
  playerId: string;
  stat: string;
  side: "over" | "under";
  onPick: (line: number, odds: number) => void;
};

export function BooksPanel({ league, playerId, stat, side, onPick }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const { data, isLoading, error } = useQuery({
    queryKey: ["books", league, playerId, stat],
    queryFn: () => api.books(league, playerId, stat),
    enabled: !!stat,
    staleTime: 10 * 60 * 1000,
  });

  const priced = (data?.books ?? []).filter((b) => b[side] != null);
  const best = priced.reduce<(typeof priced)[number] | null>((acc, b) => {
    if (!acc) return b;
    // best = easiest line for the side, then best price
    const better = side === "over" ? b.line < acc.line : b.line > acc.line;
    if (better) return b;
    if (b.line === acc.line && (b[side] ?? -9999) > (acc[side] ?? -9999)) return b;
    return acc;
  }, null);

  return (
    <View style={styles.panel} testID="books-panel">
      <View style={styles.head}>
        <Text style={styles.title}>SPORTSBOOKS</Text>
        {data?.credits_remaining ? <Text style={styles.credits}>{data.credits_remaining} credits left</Text> : null}
      </View>
      {isLoading ? (
        <ActivityIndicator color={colors.brandPrimary} style={{ marginVertical: spacing.md }} />
      ) : error ? (
        <Text style={styles.msg} testID="books-error">{(error as Error).message}</Text>
      ) : !data?.books.length ? (
        <Text style={styles.msg} testID="books-message">{data?.message ?? "No lines yet"}</Text>
      ) : (
        <>
          <View style={styles.row}>
            <Text style={[styles.col, styles.hdr, { flex: 2 }]}>Book</Text>
            <Text style={[styles.col, styles.hdr]}>Line</Text>
            <Text style={[styles.col, styles.hdr]}>Over</Text>
            <Text style={[styles.col, styles.hdr]}>Under</Text>
          </View>
          {data.books.map((b) => {
            const isBest = best === b;
            const price = b[side];
            return (
              <Pressable
                key={`${b.book}-${b.line}`}
                testID={`book-row-${b.book.replace(/\s+/g, "-").toLowerCase()}-${b.line}`}
                disabled={price == null}
                onPress={() => price != null && onPick(b.line, price)}
                style={[styles.row, isBest && styles.bestRow]}
              >
                <View style={{ flex: 2, flexDirection: "row", alignItems: "center", gap: 4 }}>
                  {isBest ? <Ionicons name="star" size={12} color={colors.brandPrimary} /> : null}
                  <Text style={styles.book} numberOfLines={1}>{b.book}</Text>
                </View>
                <Text style={styles.col}>{b.line}</Text>
                <Text style={[styles.col, side === "over" && styles.active]}>{fmtOdds(b.over)}</Text>
                <Text style={[styles.col, side === "under" && styles.active]}>{fmtOdds(b.under)}</Text>
              </Pressable>
            );
          })}
          <Text style={styles.hint}>★ best line for {side.toUpperCase()} · tap a row to use it</Text>
        </>
      )}
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  panel: { marginTop: spacing.lg, padding: spacing.md, borderRadius: radius.md, backgroundColor: c.surfaceSecondary, borderWidth: 1, borderColor: c.border },
  head: { flexDirection: "row", justifyContent: "space-between", marginBottom: spacing.sm },
  title: { color: c.muted, fontSize: 11, fontWeight: "800", letterSpacing: 1.4 },
  credits: { color: c.muted, fontSize: 11 },
  msg: { color: c.onSurfaceTertiary, fontSize: 13 },
  row: { flexDirection: "row", alignItems: "center", minHeight: 40, borderBottomWidth: 1, borderBottomColor: c.divider, paddingHorizontal: spacing.xs },
  bestRow: { backgroundColor: c.brandTertiary, borderRadius: radius.sm },
  hdr: { color: c.muted, fontSize: 11, fontWeight: "800" },
  col: { flex: 1, color: c.onSurface, fontSize: 13, textAlign: "right", fontVariant: ["tabular-nums"] },
  active: { color: c.brandPrimary, fontFamily: fonts.displaySemi, fontSize: 15 },
  book: { color: c.onSurface, fontSize: 13, fontWeight: "700", flexShrink: 1 },
  hint: { color: c.muted, fontSize: 11, marginTop: spacing.sm },
}));
