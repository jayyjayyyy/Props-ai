import Ionicons from "@react-native-vector-icons/ionicons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { useState } from "react";
import { ActivityIndicator, FlatList, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api, fmtOdds, fromDecimal, lineLabel, Pick, toDecimal } from "@/src/api";
import { Avatar } from "@/src/components/Avatar";
import { usesNativeTabs } from "@/src/navigation";
import { fonts, makeStyles, probColor, radius, spacing, useTheme } from "@/src/theme";

const FILTERS = [
  { key: "all", label: "All" },
  { key: "upcoming", label: "Upcoming" },
  { key: "settled", label: "Settled" },
] as const;

export default function PicksScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["key"]>("all");
  const [parlay, setParlay] = useState(false);
  const [legs, setLegs] = useState<string[]>([]);
  const { data, isLoading, isRefetching, refetch, error } = useQuery({ queryKey: ["picks"], queryFn: api.picks });
  const del = useMutation({
    mutationFn: api.deletePick,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["picks"] }),
  });
  const bottomChrome = usesNativeTabs ? insets.bottom : 0;

  const picks = (data ?? []).filter((p) =>
    filter === "all" ? true : filter === "upcoming" ? p.status === "upcoming" : p.status !== "upcoming",
  );
  const settled = (data ?? []).filter((p) => p.status !== "upcoming");
  const hits = settled.filter((p) => p.status === "hit").length;

  const legPicks = (data ?? []).filter((p) => legs.includes(p.id));
  const combined = legPicks.reduce((acc, p) => acc * (p.probability / 100), 1);
  const allPriced = legPicks.length > 0 && legPicks.every((p) => p.odds);
  const bookDecimal = allPriced ? legPicks.reduce((acc, p) => acc * toDecimal(p.odds!), 1) : null;
  const bookImplied = bookDecimal ? 1 / bookDecimal : null;
  const parlayEdge = bookImplied ? (combined - bookImplied) * 100 : null;
  const eventIds = legPicks.map((p) => p.event_id).filter(Boolean);
  const sameGame = new Set(eventIds).size < eventIds.length;

  const toggleLeg = (id: string) => setLegs((l) => (l.includes(id) ? l.filter((x) => x !== id) : [...l, id]));
  const exitParlay = () => { setParlay(false); setLegs([]); };

  const renderItem = ({ item }: { item: Pick }) => {
    const statusColor = item.status === "hit" ? colors.success : item.status === "miss" ? colors.error : colors.info;
    const selectable = parlay && item.status === "upcoming";
    const selected = legs.includes(item.id);
    return (
      <Pressable
        testID={`pick-card-${item.id}`}
        onPress={() =>
          parlay
            ? selectable && toggleLeg(item.id)
            : router.push({ pathname: "/player/[league]/[id]", params: { league: item.league, id: item.player_id } })
        }
        style={({ pressed }) => [
          styles.card,
          selected && styles.cardSelected,
          parlay && !selectable && { opacity: 0.4 },
          pressed && { opacity: 0.8 },
        ]}
      >
        <View style={styles.cardTop}>
          {parlay ? (
            <Ionicons
              testID={`parlay-check-${item.id}`}
              name={selected ? "checkmark-circle" : "ellipse-outline"}
              size={24}
              color={selected ? colors.brandPrimary : colors.muted}
            />
          ) : null}
          <Avatar uri={item.headshot} label={item.player_name} size={40} />
          <View style={{ flex: 1 }}>
            <Text style={styles.name} numberOfLines={1}>{item.player_name}</Text>
            <Text style={styles.meta} numberOfLines={1}>
              {item.league.toUpperCase()} · {item.team_abbr}
              {item.opponent_abbr ? ` ${item.venue === "away" ? "@" : "vs"} ${item.opponent_abbr}` : ""}
              {item.game_date ? ` · ${new Date(item.game_date).toLocaleDateString(undefined, { month: "short", day: "numeric" })}` : ""}
            </Text>
          </View>
          <View style={[styles.status, { borderColor: statusColor }]} testID={`pick-status-${item.id}`}>
            <Text style={[styles.statusText, { color: statusColor }]}>{item.status.toUpperCase()}</Text>
          </View>
        </View>
        <View style={styles.cardBottom}>
          <View>
            <Text style={styles.line}>
              {lineLabel(item.line, item.side)} {item.stat_label}
            </Text>
            {item.actual != null ? <Text style={styles.meta}>Actual: {item.actual}</Text> : null}
            {item.odds ? <Text style={styles.meta}>Odds {item.odds > 0 ? `+${item.odds}` : item.odds}</Text> : null}
          </View>
          <View style={styles.right}>
            <Text style={[styles.prob, { color: probColor(colors, item.probability) }]}>{item.probability.toFixed(1)}%</Text>
            <Pressable testID={`delete-pick-${item.id}`} onPress={() => del.mutate(item.id)} hitSlop={10} style={styles.delete}>
              <Ionicons name="trash-outline" size={18} color={colors.muted} />
            </Pressable>
          </View>
        </View>
      </Pressable>
    );
  };

  return (
    <View style={styles.root}>
      <View style={[styles.header, { paddingTop: insets.top + spacing.md }]}>
        <View style={styles.titleRow}>
          <Text style={styles.title}>Saved picks</Text>
          <Pressable
            testID="parlay-toggle-button"
            onPress={() => (parlay ? exitParlay() : setParlay(true))}
            style={[styles.parlayBtn, parlay && styles.parlayBtnActive]}
          >
            <Ionicons name="layers" size={16} color={parlay ? colors.onBrandPrimary : colors.brandPrimary} />
            <Text style={[styles.parlayBtnText, parlay && { color: colors.onBrandPrimary }]}>{parlay ? "Done" : "Parlay"}</Text>
          </Pressable>
        </View>
        <View style={styles.statsRow}>
          <View style={styles.stat}>
            <Text style={styles.statVal} testID="picks-total">{data?.length ?? 0}</Text>
            <Text style={styles.statLbl}>Saved</Text>
          </View>
          <View style={styles.stat}>
            <Text style={styles.statVal} testID="picks-record">{hits}-{settled.length - hits}</Text>
            <Text style={styles.statLbl}>Record</Text>
          </View>
          <View style={styles.stat}>
            <Text style={styles.statVal}>{settled.length ? `${Math.round((hits / settled.length) * 100)}%` : "—"}</Text>
            <Text style={styles.statLbl}>Hit rate</Text>
          </View>
        </View>
        <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.chipRow} contentContainerStyle={styles.chipContent}>
          {FILTERS.map((f) => (
            <Pressable
              key={f.key}
              testID={`picks-filter-${f.key}`}
              onPress={() => setFilter(f.key)}
              style={[styles.chip, filter === f.key && styles.chipActive]}
            >
              <Text style={[styles.chipText, filter === f.key && styles.chipTextActive]}>{f.label}</Text>
            </Pressable>
          ))}
        </ScrollView>
      </View>
      {isLoading ? (
        <ActivityIndicator style={{ marginTop: spacing.xxxl }} color={colors.brandPrimary} />
      ) : (
        <FlatList
          data={picks}
          keyExtractor={(p) => p.id}
          renderItem={renderItem}
          contentContainerStyle={[styles.list, { paddingBottom: bottomChrome + spacing.xl + (parlay ? 200 : 0) }]}
          refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={() => { refetch(); }} tintColor={colors.brandPrimary} />}
          ListEmptyComponent={
            <View style={styles.empty} testID="picks-empty-state">
              <Ionicons name={error ? "cloud-offline" : "clipboard-outline"} size={40} color={colors.muted} />
              <Text style={styles.emptyTitle}>{error ? "Unable to load picks" : "Your watchlist is empty"}</Text>
              <Text style={styles.emptyText}>
                {error ? "Pull to retry." : "Analyze a prop and tap Save to track whether it hits."}
              </Text>
            </View>
          }
        />
      )}
      {parlay ? (
        <View style={[styles.slip, { bottom: bottomChrome + spacing.lg }]} testID="parlay-slip">
          {legPicks.length === 0 ? (
            <Text style={styles.slipHint}>Tap upcoming picks to add legs to your parlay</Text>
          ) : (
            <>
              <View style={styles.slipRow}>
                <View>
                  <Text style={styles.slipLbl}>{legPicks.length}-LEG PARLAY</Text>
                  <Text style={[styles.slipBig, { color: probColor(colors, combined * 100) }]} testID="parlay-combined-prob">
                    {(combined * 100).toFixed(1)}%
                  </Text>
                </View>
                <View style={{ alignItems: "flex-end", gap: 2 }}>
                  <Text style={styles.slipMeta} testID="parlay-fair-odds">
                    Fair {combined > 0 && combined < 1 ? fmtOdds(fromDecimal(1 / combined)) : "—"}
                  </Text>
                  <Text style={styles.slipMeta} testID="parlay-book-odds">
                    Book {bookDecimal ? fmtOdds(fromDecimal(bookDecimal)) : "add odds to every leg"}
                  </Text>
                  {parlayEdge != null ? (
                    <Text style={[styles.slipEdge, { color: parlayEdge >= 0 ? colors.success : colors.error }]} testID="parlay-edge">
                      {parlayEdge >= 0 ? "+" : ""}
                      {parlayEdge.toFixed(1)}% edge
                    </Text>
                  ) : null}
                </View>
              </View>
              {sameGame ? (
                <Text style={styles.slipWarn} testID="parlay-same-game-warning">
                  Same-game legs are correlated — the true chance may differ from the simple product.
                </Text>
              ) : null}
              <Pressable testID="parlay-clear-button" onPress={() => setLegs([])} style={styles.slipClear}>
                <Text style={styles.slipClearText}>Clear legs</Text>
              </Pressable>
            </>
          )}
        </View>
      ) : null}
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  header: { borderBottomWidth: 1, borderBottomColor: c.border },
  title: { color: c.onSurface, fontFamily: fonts.display, fontSize: 34 },
  titleRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingHorizontal: spacing.lg },
  parlayBtn: { flexDirection: "row", gap: 6, alignItems: "center", height: 40, paddingHorizontal: spacing.lg, borderRadius: radius.pill, borderWidth: 1, borderColor: c.brandPrimary },
  parlayBtnActive: { backgroundColor: c.brandPrimary },
  parlayBtnText: { color: c.brandPrimary, fontWeight: "800" },
  cardSelected: { borderColor: c.brandPrimary, backgroundColor: c.brandTertiary },
  slip: { position: "absolute", left: spacing.lg, right: spacing.lg, padding: spacing.lg, borderRadius: radius.lg, backgroundColor: c.surfaceTertiary, borderWidth: 1, borderColor: c.brandPrimary, gap: spacing.sm },
  slipHint: { color: c.onSurfaceTertiary, textAlign: "center", fontWeight: "700" },
  slipRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "flex-end" },
  slipLbl: { color: c.muted, fontSize: 11, fontWeight: "800", letterSpacing: 1.2 },
  slipBig: { fontFamily: fonts.display, fontSize: 40, fontVariant: ["tabular-nums"] },
  slipMeta: { color: c.onSurface, fontSize: 13, fontWeight: "700", fontVariant: ["tabular-nums"] },
  slipEdge: { fontSize: 13, fontWeight: "800" },
  slipWarn: { color: c.warning, fontSize: 12 },
  slipClear: { alignSelf: "flex-start", height: 32, justifyContent: "center" },
  slipClearText: { color: c.muted, fontWeight: "700", fontSize: 12 },
  statsRow: { flexDirection: "row", gap: spacing.sm, paddingHorizontal: spacing.lg, marginTop: spacing.sm },
  stat: { flex: 1, backgroundColor: c.surfaceSecondary, borderRadius: radius.md, padding: spacing.md, borderWidth: 1, borderColor: c.border },
  statVal: { color: c.onSurface, fontFamily: fonts.display, fontSize: 24, fontVariant: ["tabular-nums"] },
  statLbl: { color: c.muted, fontSize: 11, fontWeight: "700", letterSpacing: 1, textTransform: "uppercase" },
  chipRow: { flexGrow: 0, height: 56 },
  chipContent: { gap: spacing.sm, paddingHorizontal: spacing.lg, alignItems: "center" },
  chip: { height: 36, flexShrink: 0, paddingHorizontal: spacing.lg, borderRadius: radius.pill, borderWidth: 1, borderColor: c.borderStrong, justifyContent: "center", backgroundColor: c.surfaceSecondary },
  chipActive: { borderColor: c.brandPrimary, backgroundColor: c.brandTertiary },
  chipText: { color: c.muted, fontWeight: "700", fontSize: 13 },
  chipTextActive: { color: c.brandPrimary },
  list: { padding: spacing.lg, gap: spacing.sm },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, padding: spacing.md, gap: spacing.md },
  cardTop: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  name: { color: c.onSurface, fontSize: 15, fontWeight: "700" },
  meta: { color: c.muted, fontSize: 12, marginTop: 2 },
  status: { borderWidth: 1, borderRadius: radius.pill, paddingHorizontal: spacing.sm, paddingVertical: 2 },
  statusText: { fontSize: 11, fontWeight: "800", letterSpacing: 0.8 },
  cardBottom: { flexDirection: "row", justifyContent: "space-between", alignItems: "flex-end", borderTopWidth: 1, borderTopColor: c.divider, paddingTop: spacing.md },
  line: { color: c.onSurface, fontFamily: fonts.displaySemi, fontSize: 18 },
  right: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  prob: { fontFamily: fonts.display, fontSize: 26, fontVariant: ["tabular-nums"] },
  delete: { width: 36, height: 36, alignItems: "center", justifyContent: "center" },
  empty: { alignItems: "center", paddingTop: spacing.xxxl, gap: spacing.sm, paddingHorizontal: spacing.xl },
  emptyTitle: { color: c.onSurface, fontSize: 17, fontWeight: "700" },
  emptyText: { color: c.muted, fontSize: 14, textAlign: "center" },
}));
