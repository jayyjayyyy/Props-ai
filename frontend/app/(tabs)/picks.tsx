import Ionicons from "@react-native-vector-icons/ionicons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { useState } from "react";
import { ActivityIndicator, FlatList, Pressable, RefreshControl, ScrollView, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api, lineLabel, Pick } from "@/src/api";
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

  const renderItem = ({ item }: { item: Pick }) => {
    const statusColor = item.status === "hit" ? colors.success : item.status === "miss" ? colors.error : colors.info;
    return (
      <Pressable
        testID={`pick-card-${item.id}`}
        onPress={() => router.push({ pathname: "/player/[league]/[id]", params: { league: item.league, id: item.player_id } })}
        style={({ pressed }) => [styles.card, pressed && { opacity: 0.8 }]}
      >
        <View style={styles.cardTop}>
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
        <Text style={styles.title}>Saved picks</Text>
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
          contentContainerStyle={[styles.list, { paddingBottom: bottomChrome + spacing.xl }]}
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
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  header: { borderBottomWidth: 1, borderBottomColor: c.border },
  title: { color: c.onSurface, fontFamily: fonts.display, fontSize: 34, paddingHorizontal: spacing.lg },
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
