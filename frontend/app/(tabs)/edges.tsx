import Ionicons from "@react-native-vector-icons/ionicons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { useState } from "react";
import { ActivityIndicator, FlatList, Pressable, RefreshControl, Text, View } from "react-native";
import Animated, { FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api, fmtOdds, League, SlateProp } from "@/src/api";
import { Avatar } from "@/src/components/Avatar";
import { LeagueChips } from "@/src/components/LeagueChips";
import { usesNativeTabs } from "@/src/navigation";
import { useSubscription } from "@/src/revenuecat";

const PRO_COUNT = 5;

const fmtEdge = (e: number | null) => (e == null ? "—" : `${e >= 0 ? "+" : ""}${e}%`);
import { fonts, makeStyles, probColor, radius, spacing, useTheme } from "@/src/theme";

export default function EdgesScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();
  const [league, setLeague] = useState<League>("nba");
  const { isSubscribed } = useSubscription();
  const bottomChrome = usesNativeTabs ? insets.bottom : 0;

  const { data, isLoading, error, refetch, isRefetching } = useQuery({
    queryKey: ["slate", league],
    queryFn: () => api.slate(league),
    refetchInterval: (q) => (q.state.data?.status === "building" ? 3000 : false),
  });

  const refresh = async () => {
    const fresh = await api.slate(league, true).catch(() => null);
    if (fresh) qc.setQueryData(["slate", league], fresh);
  };

  const building = data?.status === "building";
  const progress = data && data.total ? data.done / data.total : 0;

  const renderItem = ({ item, index }: { item: SlateProp; index: number }) => {
    const positive = (item.edge ?? 0) >= 0;
    if (index < PRO_COUNT && !isSubscribed) {
      return (
        <Pressable testID={`locked-edge-card-${index}`} onPress={() => router.push("/paywall")} style={[styles.card, styles.locked]}>
          <View style={styles.body}>
            <View style={styles.lockIcon}>
              <Ionicons name="lock-closed" size={20} color={colors.brandPrimary} />
            </View>
            <View style={{ flex: 1 }}>
              <Text style={styles.name}>Pro pick #{index + 1}</Text>
              <Text style={styles.meta}>
                {item.team_abbr} {item.venue === "home" ? "vs" : "@"} {item.opponent_abbr} · {item.stat_label}
              </Text>
            </View>
            <View style={[styles.edgeBadge, { backgroundColor: colors.success }]}>
              <Text style={[styles.edgeText, { color: colors.onSuccess }]}>{fmtEdge(item.edge)}</Text>
            </View>
          </View>
        </Pressable>
      );
    }
    return (
      <Animated.View entering={index < 12 ? FadeInDown.delay(index * 30).duration(250) : undefined}>
        <Pressable
          testID={`edge-card-${item.player_id}-${item.stat_key}`}
          onPress={() =>
            router.push({
              pathname: "/player/[league]/[id]",
              params: { league, id: item.player_id, stat: item.stat_key, line: String(item.line), side: item.side, odds: String(item.odds), auto: "1" },
            })
          }
          style={({ pressed }) => [styles.card, pressed && { opacity: 0.8 }]}
        >
          <View style={styles.strip}>
            <Text style={styles.stripText} numberOfLines={1}>
              {item.team_abbr} {item.venue === "home" ? "vs" : "@"} {item.opponent_abbr} ·{" "}
              {new Date(item.game_date).toLocaleString(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" })}
            </Text>
            <Text style={styles.rank}>#{index + 1}</Text>
          </View>
          <View style={styles.body}>
            <Avatar uri={item.headshot} label={item.name} size={44} />
            <View style={{ flex: 1 }}>
              <Text style={styles.name} numberOfLines={1}>{item.name}</Text>
              <Text style={styles.prop} numberOfLines={1}>
                <Text style={{ color: item.side === "over" ? colors.success : colors.error }}>{item.side.toUpperCase()}</Text> {item.line}{" "}
                {item.stat_label}
              </Text>
              <Text style={styles.meta}>
                {fmtOdds(item.odds)}
                {item.odds_estimated ? " (est.)" : " DK"} · book {item.implied == null ? "—" : `${item.implied}%`} · proj {item.projection}
              </Text>
              {item.best_book && item.best_price != null ? (
                <Text style={styles.best} testID={`edge-best-price-${item.player_id}-${item.stat_key}`}>
                  Best: {item.best_book} {fmtOdds(item.best_price)}
                  {item.best_edge != null ? ` (${item.best_edge >= 0 ? "+" : ""}${item.best_edge}% edge)` : ""}
                </Text>
              ) : null}
            </View>
            <View style={styles.right}>
              <Text style={[styles.prob, { color: probColor(colors, item.probability) }]} testID={`edge-prob-${item.player_id}-${item.stat_key}`}>
                {item.probability.toFixed(0)}%
              </Text>
              <View style={[styles.edgeBadge, { backgroundColor: positive ? colors.success : colors.surfaceTertiary }]}>
                <Text style={[styles.edgeText, { color: positive ? colors.onSuccess : colors.muted }]}>
                  {fmtEdge(item.edge)}
                </Text>
              </View>
            </View>
          </View>
          {item.player_status ? <Text style={styles.warn}>Listed {item.player_status}</Text> : null}
        </Pressable>
      </Animated.View>
    );
  };

  return (
    <View style={styles.root}>
      <View style={[styles.header, { paddingTop: insets.top + spacing.md }]}>
        <View style={styles.titleRow}>
          <View>
            <Text style={styles.kicker}>TODAY&apos;S SLATE</Text>
            <Text style={styles.title}>Top edges</Text>
          </View>
          <Pressable testID="slate-refresh-button" onPress={refresh} disabled={building} style={[styles.refresh, building && { opacity: 0.4 }]}>
            <Ionicons name="refresh" size={20} color={colors.onSurface} />
          </Pressable>
        </View>
        <LeagueChips value={league} onChange={setLeague} testPrefix="edges-league-chip" />
        {building ? (
          <View style={styles.progressWrap} testID="slate-progress">
            <View style={styles.track}>
              <View style={[styles.fill, { width: `${Math.max(progress * 100, 4)}%` }]} />
            </View>
            <Text style={styles.progressText}>
              Running every prop through the model… {data?.done ?? 0}/{data?.total || "?"}
            </Text>
          </View>
        ) : data?.status === "ready" ? (
          <Text style={styles.progressText}>
            {data.props.length} props · {data.games.length} games · lines from DraftKings via ESPN
          </Text>
        ) : null}
      </View>

      {isLoading ? (
        <ActivityIndicator style={{ marginTop: spacing.xxxl }} color={colors.brandPrimary} />
      ) : (
        <FlatList
          data={data?.props ?? []}
          keyExtractor={(p) => `${p.player_id}-${p.stat_key}-${p.line}`}
          renderItem={renderItem}
          ListHeaderComponent={
            !isSubscribed && (data?.props.length ?? 0) > 0 ? (
              <Pressable testID="unlock-pro-banner" onPress={() => router.push("/paywall")} style={[styles.proBanner, { marginHorizontal: 0 }]}>
                <Ionicons name="flame" size={18} color={colors.onBrandPrimary} />
                <Text style={styles.proBannerText}>Unlock today&apos;s top {PRO_COUNT} edges with Pro</Text>
                <Ionicons name="chevron-forward" size={18} color={colors.onBrandPrimary} />
              </Pressable>
            ) : undefined
          }
          contentContainerStyle={[styles.list, { paddingBottom: bottomChrome + spacing.xl }]}
          refreshControl={<RefreshControl refreshing={isRefetching} onRefresh={() => { refetch(); }} tintColor={colors.brandPrimary} />}
          ListEmptyComponent={
            building ? undefined : (
              <View style={styles.empty} testID="slate-empty-state">
                <Ionicons name={error || data?.status === "error" ? "cloud-offline" : "calendar-outline"} size={40} color={colors.muted} />
                <Text style={styles.emptyTitle}>
                  {error || data?.status === "error" ? "Couldn't build the slate" : data?.games.length ? "Lines not posted yet" : "No upcoming games"}
                </Text>
                <Text style={styles.emptyText}>
                  {data?.games.length
                    ? `${data.games.length} games found (${data.games.slice(0, 3).map((g) => g.name).join(", ")}). Sportsbooks usually post player props on game day — tap refresh later.`
                    : "No games in the next couple of days for this league."}
                </Text>
              </View>
            )
          }
        />
      )}
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  header: { borderBottomWidth: 1, borderBottomColor: c.border, paddingBottom: spacing.md },
  titleRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingHorizontal: spacing.lg },
  kicker: { color: c.brandPrimary, fontFamily: fonts.display, fontSize: 14, letterSpacing: 3 },
  title: { color: c.onSurface, fontFamily: fonts.display, fontSize: 34 },
  refresh: { width: 44, height: 44, borderRadius: 22, backgroundColor: c.surfaceTertiary, alignItems: "center", justifyContent: "center" },
  progressWrap: { paddingHorizontal: spacing.lg, gap: spacing.xs },
  track: { height: 4, borderRadius: 2, backgroundColor: c.surfaceTertiary, overflow: "hidden" },
  fill: { height: 4, backgroundColor: c.brandPrimary },
  progressText: { color: c.muted, fontSize: 12, paddingHorizontal: spacing.lg },
  list: { padding: spacing.lg, gap: spacing.sm },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.md, borderWidth: 1, borderColor: c.border, overflow: "hidden" },
  strip: { flexDirection: "row", justifyContent: "space-between", paddingHorizontal: spacing.md, paddingVertical: 6, backgroundColor: c.surfaceTertiary },
  stripText: { color: c.onSurfaceTertiary, fontSize: 12, fontWeight: "700", flex: 1 },
  rank: { color: c.brandPrimary, fontFamily: fonts.display, fontSize: 14 },
  body: { flexDirection: "row", alignItems: "center", gap: spacing.md, padding: spacing.md },
  name: { color: c.onSurface, fontSize: 15, fontWeight: "700" },
  prop: { color: c.onSurface, fontFamily: fonts.displaySemi, fontSize: 17, marginTop: 2 },
  meta: { color: c.muted, fontSize: 12, marginTop: 2, fontVariant: ["tabular-nums"] },
  best: { color: c.brandPrimary, fontSize: 12, fontWeight: "800", marginTop: 2 },
  locked: { borderColor: c.brandPrimary, borderStyle: "dashed" },
  lockIcon: { width: 44, height: 44, borderRadius: 22, backgroundColor: c.brandTertiary, alignItems: "center", justifyContent: "center" },
  proBanner: { marginHorizontal: spacing.lg, marginBottom: spacing.sm, padding: spacing.md, borderRadius: radius.md, backgroundColor: c.brandPrimary, flexDirection: "row", alignItems: "center", gap: spacing.sm },
  proBannerText: { color: c.onBrandPrimary, fontWeight: "800", flex: 1 },
  right: { alignItems: "flex-end", gap: 4 },
  prob: { fontFamily: fonts.display, fontSize: 28, fontVariant: ["tabular-nums"] },
  edgeBadge: { borderRadius: radius.pill, paddingHorizontal: spacing.sm, paddingVertical: 2 },
  edgeText: { fontSize: 12, fontWeight: "800", fontVariant: ["tabular-nums"] },
  warn: { color: c.warning, fontSize: 12, fontWeight: "700", paddingHorizontal: spacing.md, paddingBottom: spacing.sm },
  empty: { alignItems: "center", paddingTop: spacing.xxxl, gap: spacing.sm, paddingHorizontal: spacing.xl },
  emptyTitle: { color: c.onSurface, fontSize: 17, fontWeight: "700", textAlign: "center" },
  emptyText: { color: c.muted, fontSize: 14, textAlign: "center", lineHeight: 20 },
}));
