import Ionicons from "@react-native-vector-icons/ionicons";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { ActivityIndicator, FlatList, Pressable, Text, TextInput, View } from "react-native";
import Animated, { FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api, League, PlayerHit } from "@/src/api";
import { Avatar } from "@/src/components/Avatar";
import { LeagueChips } from "@/src/components/LeagueChips";
import { usesNativeTabs } from "@/src/navigation";
import { fonts, makeStyles, radius, spacing, useTheme } from "@/src/theme";

const EXAMPLES: Record<League, string> = {
  nba: "e.g. Stephen Curry — 3+ threes",
  nhl: "e.g. Connor McDavid — 3+ shots on goal",
  nfl: "e.g. Josh Allen — passing yards",
  mlb: "e.g. Aaron Judge — total bases",
};

export default function PropsScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const [league, setLeague] = useState<League>("nba");
  const [text, setText] = useState("");
  const [q, setQ] = useState("");

  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 350);
    return () => clearTimeout(t);
  }, [text]);

  const { data, isFetching, error, refetch } = useQuery({
    queryKey: ["search", league, q],
    queryFn: () => api.search(league, q),
    enabled: q.length >= 2,
  });

  const bottomChrome = usesNativeTabs ? insets.bottom : 0;

  const renderItem = ({ item, index }: { item: PlayerHit; index: number }) => (
    <Animated.View entering={FadeInDown.delay(index * 30).duration(250)}>
      <Pressable
        testID={`player-result-${item.id}`}
        onPress={() => router.push({ pathname: "/player/[league]/[id]", params: { league, id: item.id } })}
        style={({ pressed }) => [styles.card, pressed && styles.pressed]}
      >
        <Avatar uri={item.headshot} label={item.name} />
        <View style={styles.cardBody}>
          <Text style={styles.name} numberOfLines={1}>{item.name}</Text>
          <Text style={styles.meta} numberOfLines={1}>
            {[item.position, item.team_name].filter(Boolean).join(" · ") || "Free agent"}
          </Text>
        </View>
        <View style={styles.teamTag}>
          <Text style={styles.teamTagText}>{item.team_abbr || "FA"}</Text>
        </View>
        <Ionicons name="chevron-forward" size={18} color={colors.muted} />
      </Pressable>
    </Animated.View>
  );

  return (
    <View style={styles.root}>
      <View style={[styles.header, { paddingTop: insets.top + spacing.md }]}>
        <View style={styles.kickerRow}>
          <Text style={styles.kicker}>PROPEDGE</Text>
          <Pressable testID="account-button" onPress={() => router.push("/account")} style={styles.accountBtn} hitSlop={8}>
            <Ionicons name="person-circle-outline" size={28} color={colors.onSurface} />
          </Pressable>
        </View>
        <Text style={styles.title}>Find your edge</Text>
        <LeagueChips value={league} onChange={setLeague} />
        <View style={styles.searchWrap}>
          <Ionicons name="search" size={18} color={colors.muted} />
          <TextInput
            testID="player-search-input"
            value={text}
            onChangeText={setText}
            placeholder={EXAMPLES[league]}
            placeholderTextColor={colors.muted}
            style={styles.input}
            autoCorrect={false}
            returnKeyType="search"
          />
          {isFetching ? <ActivityIndicator color={colors.brandPrimary} /> : null}
          {text.length > 0 && !isFetching ? (
            <Pressable testID="clear-search-button" onPress={() => setText("")} hitSlop={12}>
              <Ionicons name="close-circle" size={18} color={colors.muted} />
            </Pressable>
          ) : null}
        </View>
      </View>

      <FlatList
        data={q.length >= 2 ? data ?? [] : []}
        keyExtractor={(p) => p.id}
        renderItem={renderItem}
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode="on-drag"
        contentContainerStyle={[styles.list, { paddingBottom: bottomChrome + spacing.xl }]}
        ListEmptyComponent={
          error ? (
            <View style={styles.empty} testID="search-error">
              <Ionicons name="cloud-offline" size={40} color={colors.error} />
              <Text style={styles.emptyTitle}>Couldn&apos;t reach the data feed</Text>
              <Pressable testID="search-retry-button" onPress={() => refetch()} style={styles.retry}>
                <Text style={styles.retryText}>Retry</Text>
              </Pressable>
            </View>
          ) : q.length >= 2 && !isFetching ? (
            <View style={styles.empty} testID="search-no-results">
              <Ionicons name="person-outline" size={40} color={colors.muted} />
              <Text style={styles.emptyTitle}>No {league.toUpperCase()} players found</Text>
              <Text style={styles.emptyText}>Check the spelling or switch league.</Text>
            </View>
          ) : q.length < 2 ? (
            <View style={styles.empty} testID="search-empty-state">
              <View style={styles.emptyIcon}>
                <Ionicons name="analytics" size={32} color={colors.brandPrimary} />
              </View>
              <Text style={styles.emptyTitle}>Search a player to build a prop</Text>
              <Text style={styles.emptyText}>
                We check recent form, home/away split, history vs the opponent and the injury report, then give you a hit %.
              </Text>
            </View>
          ) : undefined
        }
      />
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  header: { backgroundColor: c.surface, borderBottomWidth: 1, borderBottomColor: c.border, paddingBottom: spacing.md },
  kickerRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingRight: spacing.sm },
  accountBtn: { width: 44, height: 44, alignItems: "center", justifyContent: "center" },
  kicker: { color: c.brandPrimary, fontFamily: fonts.display, fontSize: 14, letterSpacing: 3, paddingHorizontal: spacing.lg },
  title: { color: c.onSurface, fontFamily: fonts.display, fontSize: 34, paddingHorizontal: spacing.lg, marginBottom: spacing.xs },
  searchWrap: {
    marginHorizontal: spacing.lg,
    height: 48,
    borderRadius: radius.md,
    backgroundColor: c.surfaceTertiary,
    borderWidth: 1,
    borderColor: c.borderStrong,
    flexDirection: "row",
    alignItems: "center",
    paddingHorizontal: spacing.md,
    gap: spacing.sm,
  },
  input: { flex: 1, color: c.onSurface, fontSize: 15, height: 48 },
  list: { padding: spacing.lg, gap: spacing.sm },
  card: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    padding: spacing.md,
    borderRadius: radius.md,
    backgroundColor: c.surfaceSecondary,
    borderWidth: 1,
    borderColor: c.border,
  },
  pressed: { opacity: 0.7, transform: [{ scale: 0.99 }] },
  cardBody: { flex: 1 },
  name: { color: c.onSurface, fontSize: 16, fontWeight: "700" },
  meta: { color: c.muted, fontSize: 13, marginTop: 2 },
  teamTag: { paddingHorizontal: spacing.sm, paddingVertical: 2, borderRadius: radius.sm, backgroundColor: c.surfaceTertiary },
  teamTagText: { color: c.onSurfaceTertiary, fontFamily: fonts.displaySemi, fontSize: 14 },
  empty: { alignItems: "center", paddingTop: spacing.xxxl, paddingHorizontal: spacing.xl, gap: spacing.sm },
  emptyIcon: { width: 64, height: 64, borderRadius: 32, backgroundColor: c.brandTertiary, alignItems: "center", justifyContent: "center", marginBottom: spacing.sm },
  emptyTitle: { color: c.onSurface, fontSize: 17, fontWeight: "700", textAlign: "center" },
  emptyText: { color: c.muted, fontSize: 14, textAlign: "center", lineHeight: 20 },
  retry: { marginTop: spacing.sm, paddingHorizontal: spacing.xl, height: 44, borderRadius: radius.pill, backgroundColor: c.brandPrimary, justifyContent: "center" },
  retryText: { color: c.onBrandPrimary, fontWeight: "800" },
}));
