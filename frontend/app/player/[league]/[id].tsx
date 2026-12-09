import Ionicons from "@react-native-vector-icons/ionicons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { KeyboardAwareScrollView } from "react-native-keyboard-controller";
import Animated, { FadeIn, FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Analysis, api, lineLabel } from "@/src/api";
import { Avatar } from "@/src/components/Avatar";
import { BooksPanel } from "@/src/components/BooksPanel";
import { CheckRow } from "@/src/components/CheckRow";
import { Gauge } from "@/src/components/Gauge";
import { OpponentPicker } from "@/src/components/OpponentPicker";
import { ShareCard } from "@/src/components/ShareCard";
import { fonts, makeStyles, radius, spacing, useTheme } from "@/src/theme";

export default function PlayerScreen() {
  const { league, id, stat: pStat, line: pLine, side: pSide, odds: pOdds, auto } = useLocalSearchParams<{
    league: string; id: string; stat?: string; line?: string; side?: "over" | "under"; odds?: string; auto?: string;
  }>();
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const qc = useQueryClient();

  const { data: p, isLoading, error, refetch } = useQuery({
    queryKey: ["profile", league, id],
    queryFn: () => api.profile(league, id),
  });

  const [stat, setStat] = useState<string>(pStat ?? "");
  const [line, setLine] = useState(pLine ?? "1.5");
  const [side, setSide] = useState<"over" | "under">(pSide ?? "over");
  const [venue, setVenue] = useState<"home" | "away" | null>(null);
  const [opp, setOpp] = useState<{ id: string; abbr: string } | null>(null);
  const [odds, setOdds] = useState(pOdds ?? "");
  const [pickerOpen, setPickerOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const autoRan = useRef(false);
  const [result, setResult] = useState<Analysis | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  useEffect(() => {
    if (!p) return;
    setStat((s) => s || p.markets[0]?.key || "");
    if (p.next_game) {
      setVenue(p.next_game.venue);
      setOpp({ id: p.next_game.opponent_id, abbr: p.next_game.opponent_abbr });
    }
  }, [p]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 2200);
    return () => clearTimeout(t);
  }, [toast]);

  const lineNum = parseFloat(line);
  const lineValid = !Number.isNaN(lineNum) && lineNum >= 0;
  const oddsNum = odds.trim() ? parseInt(odds, 10) : null;

  const analyze = useMutation({
    mutationFn: () =>
      api.analyze({
        league,
        player_id: id,
        stat_key: stat,
        line: lineNum,
        side,
        venue,
        opponent_id: opp?.id ?? null,
        odds: oddsNum && Math.abs(oddsNum) >= 100 ? oddsNum : null,
      }),
    onSuccess: setResult,
  });

  // Coming from the Edges slate: run the model as soon as the profile + venue are in place
  const [lineSource, setLineSource] = useState<string | null>(null);
  useEffect(() => {
    if (!stat || (pLine && stat === pStat)) return;
    let alive = true;
    api.suggestedLine(league, id, stat).then((s) => {
      if (!alive) return;
      setLine(String(s.line));
      setLineSource(s.source);
      setResult(null);
      const price = side === "over" ? s.over : s.under;
      if (price != null && !s.source.includes("est.")) setOdds(String(price));
    }).catch(() => {});
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stat]);
  useEffect(() => {
    if (auto === "1" && p && stat && venue && !autoRan.current) {
      autoRan.current = true;
      analyze.mutate();
    }
  }, [auto, p, stat, venue, analyze]);

  const save = useMutation({
    mutationFn: () => {
      const r = result!;
      const sameGame = p?.next_game && opp?.id === p.next_game.opponent_id;
      return api.savePick({
        league,
        player_id: id,
        player_name: p!.name,
        team_abbr: p!.team_abbr,
        headshot: p!.headshot,
        stat_key: stat,
        stat_label: r.stat_label,
        line: r.line,
        side: r.side,
        probability: r.probability,
        opponent_abbr: opp?.abbr ?? "",
        venue: venue ?? "",
        game_date: sameGame ? p!.next_game!.date : "",
        event_id: sameGame ? p!.next_game!.event_id : "",
        odds: oddsNum && Math.abs(oddsNum) >= 100 ? oddsNum : null,
      });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["picks"] });
      setToast("Pick saved to your watchlist");
    },
    onError: (e: Error) => setToast(e.message),
  });

  const step = (d: number) => {
    const v = Math.max(0, (lineValid ? lineNum : 0) + d);
    setLine(String(v));
    setResult(null);
  };

  const reset = () => setResult(null);
  const statLabel = p?.markets.find((m) => m.key === stat)?.label ?? "";

  if (isLoading || !p) {
    return (
      <View style={[styles.root, styles.center]}>
        {error ? (
          <View style={styles.center} testID="profile-error">
            <Text style={styles.errText}>{(error as Error).message}</Text>
            <Pressable testID="profile-retry-button" style={styles.smallBtn} onPress={() => refetch()}>
              <Text style={styles.smallBtnText}>Retry</Text>
            </Pressable>
            <Pressable testID="profile-back-button" onPress={() => router.back()} style={{ marginTop: spacing.md }}>
              <Text style={styles.muted}>Go back</Text>
            </Pressable>
          </View>
        ) : (
          <>
            <ActivityIndicator color={colors.brandPrimary} size="large" />
            <Text style={[styles.muted, { marginTop: spacing.md }]}>Pulling game logs & injury report…</Text>
          </>
        )}
      </View>
    );
  }

  return (
    <View style={styles.root}>
      <View style={[styles.topBar, { paddingTop: insets.top + spacing.sm }]}>
        <Pressable testID="back-button" onPress={() => router.back()} style={styles.iconBtn} hitSlop={8}>
          <Ionicons name="chevron-back" size={24} color={colors.onSurface} />
        </Pressable>
        <Text style={styles.topTitle} numberOfLines={1}>{p.name}</Text>
        <View style={styles.iconBtn} />
      </View>

      <KeyboardAwareScrollView
        bottomOffset={96}
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + 120 }]}
      >
        <Animated.View entering={FadeIn.duration(300)} style={styles.hero}>
          <Avatar uri={p.headshot} label={p.name} size={72} />
          <View style={{ flex: 1 }}>
            <Text style={styles.heroName} testID="player-name">{p.name}</Text>
            <Text style={styles.muted}>
              {[p.position, p.team_name, p.jersey ? `#${p.jersey}` : ""].filter(Boolean).join(" · ")}
            </Text>
            <Text style={styles.mutedSm}>{p.games_found} games analyzed (2 seasons)</Text>
          </View>
        </Animated.View>

        {p.injury ? (
          <View style={styles.injury} testID="player-injury-banner">
            <Ionicons name="medkit" size={16} color={colors.warning} />
            <View style={{ flex: 1 }}>
              <Text style={styles.injuryTitle}>{p.injury.status}</Text>
              {p.injury.comment ? <Text style={styles.injuryText} numberOfLines={3}>{p.injury.comment}</Text> : null}
            </View>
          </View>
        ) : null}

        <View style={styles.gameCard} testID="next-game-card">
          <Text style={styles.sectionLbl}>NEXT GAME</Text>
          {p.next_game ? (
            <Text style={styles.gameText}>
              {p.team_abbr} {p.next_game.venue === "home" ? "vs" : "@"} {p.next_game.opponent_abbr} ·{" "}
              {new Date(p.next_game.date).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}
            </Text>
          ) : (
            <Text style={styles.muted}>No scheduled game found — set venue & opponent manually.</Text>
          )}
        </View>

        <Text style={styles.sectionLbl}>MARKET</Text>
        {p.markets.length === 0 ? (
          <Text style={styles.muted}>No supported prop markets for this player.</Text>
        ) : (
          <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.chipRow} contentContainerStyle={styles.chipContent}>
            {p.markets.map((m) => (
              <Pressable
                key={m.key}
                testID={`market-chip-${m.key}`}
                onPress={() => { setStat(m.key); reset(); }}
                style={[styles.chip, stat === m.key && styles.chipActive]}
              >
                <Text style={[styles.chipText, stat === m.key && styles.chipTextActive]}>{m.label}</Text>
              </Pressable>
            ))}
          </ScrollView>
        )}

        <View style={styles.builder}>
          <Text style={styles.sectionLbl}>LINE</Text>
          <View style={styles.lineRow}>
            <Pressable testID="line-decrement" onPress={() => step(-0.5)} style={styles.stepBtn}>
              <Ionicons name="remove" size={22} color={colors.onSurface} />
            </Pressable>
            <TextInput
              testID="line-input"
              value={line}
              onChangeText={(t) => { setLine(t.replace(",", ".")); reset(); }}
              keyboardType="decimal-pad"
              style={styles.lineInput}
              selectTextOnFocus
            />
            <Pressable testID="line-increment" onPress={() => step(0.5)} style={styles.stepBtn}>
              <Ionicons name="add" size={22} color={colors.onSurface} />
            </Pressable>
          </View>
          <Text style={styles.hint}>
            {lineValid ? `${lineLabel(lineNum, side)} ${statLabel}` : "Enter a number"}
            {lineValid && Number.isInteger(lineNum) && side === "over" ? ` (needs ${lineNum} or more)` : ""}
          </Text>
          {lineSource ? <Text style={styles.lineSource} testID="line-source">Suggested: {lineSource}</Text> : null}

          <View style={styles.toggle}>
            {(["over", "under"] as const).map((s) => (
              <Pressable
                key={s}
                testID={`side-${s}`}
                onPress={() => { setSide(s); reset(); }}
                style={[styles.toggleBtn, side === s && { backgroundColor: s === "over" ? colors.success : colors.error }]}
              >
                <Text style={[styles.toggleText, side === s && { color: s === "over" ? colors.onSuccess : colors.onError }]}>
                  {s === "over" ? "OVER" : "UNDER"}
                </Text>
              </Pressable>
            ))}
          </View>

          <Text style={[styles.sectionLbl, { marginTop: spacing.lg }]}>VENUE</Text>
          <View style={styles.toggle}>
            {(["home", "away"] as const).map((v) => (
              <Pressable
                key={v}
                testID={`venue-${v}`}
                onPress={() => { setVenue(v); reset(); }}
                style={[styles.toggleBtn, venue === v && styles.toggleActive]}
              >
                <Text style={[styles.toggleText, venue === v && styles.toggleTextActive]}>{v.toUpperCase()}</Text>
              </Pressable>
            ))}
          </View>

          <View style={styles.twoCol}>
            <View style={{ flex: 1 }}>
              <Text style={[styles.sectionLbl, { marginTop: spacing.lg }]}>OPPONENT</Text>
              <Pressable testID="opponent-select-button" onPress={() => setPickerOpen(true)} style={styles.field}>
                <Text style={styles.fieldText}>{opp?.abbr || "Any"}</Text>
                <Ionicons name="chevron-down" size={16} color={colors.muted} />
              </Pressable>
            </View>
            <View style={{ flex: 1 }}>
              <Text style={[styles.sectionLbl, { marginTop: spacing.lg }]}>ODDS (OPTIONAL)</Text>
              <TextInput
                testID="odds-input"
                value={odds}
                onChangeText={(t) => { setOdds(t.replace(/[^0-9+-]/g, "")); reset(); }}
                placeholder="-110"
                placeholderTextColor={colors.muted}
                keyboardType="numbers-and-punctuation"
                style={[styles.field, styles.fieldText]}
              />
            </View>
          </View>
        </View>

        {stat ? (
          <BooksPanel
            league={league}
            playerId={id}
            stat={stat}
            side={side}
            onPick={(ln, price) => { setLine(String(ln)); setOdds(String(price)); reset(); }}
          />
        ) : null}

        {analyze.isError ? (
          <Text style={styles.errText} testID="analyze-error">{(analyze.error as Error).message}</Text>
        ) : null}

        {result ? (
          <ResultView result={result} onSave={() => save.mutate()} saving={save.isPending} onShare={() => setShareOpen(true)} />
        ) : null}
      </KeyboardAwareScrollView>

      <View style={[styles.bottomBar, { paddingBottom: insets.bottom + spacing.md }]}>
        <Pressable
          testID="calculate-button"
          disabled={!lineValid || !stat || analyze.isPending}
          onPress={() => analyze.mutate()}
          style={({ pressed }) => [styles.cta, (!lineValid || !stat) && { opacity: 0.4 }, pressed && { opacity: 0.85 }]}
        >
          {analyze.isPending ? (
            <ActivityIndicator color={colors.onBrandPrimary} />
          ) : (
            <>
              <Ionicons name="flash" size={18} color={colors.onBrandPrimary} />
              <Text style={styles.ctaText}>Calculate hit %</Text>
            </>
          )}
        </Pressable>
      </View>

      {toast ? (
        <Animated.View entering={FadeInDown} style={[styles.toast, { top: insets.top + 56 }]} testID="toast">
          <Text style={styles.toastText}>{toast}</Text>
        </Animated.View>
      ) : null}

      <OpponentPicker
        visible={pickerOpen}
        league={league}
        excludeId={p.team_id}
        onClose={() => setPickerOpen(false)}
        onPick={(t) => { setOpp(t); setPickerOpen(false); reset(); }}
      />
      {result ? (
        <ShareCard
          visible={shareOpen}
          onClose={() => setShareOpen(false)}
          result={result}
          player={p}
          opponentAbbr={opp?.abbr}
          odds={oddsNum && Math.abs(oddsNum) >= 100 ? oddsNum : null}
          onMessage={(m) => { setShareOpen(false); setToast(m); }}
        />
      ) : null}
    </View>
  );
}

function ResultView({ result, onSave, saving, onShare }: { result: Analysis; onSave: () => void; saving: boolean; onShare: () => void }) {
  const styles = useStyles();
  const { colors } = useTheme();
  return (
    <Animated.View entering={FadeInDown.duration(350)} style={styles.result} testID="analysis-result">
      <View style={styles.gaugeWrap}>
        <Gauge value={result.probability} caption={`${lineLabel(result.line, result.side)} ${result.stat_label}`} />
      </View>
      {result.player_status ? (
        <View style={[styles.edge, { borderColor: colors.warning }]} testID="player-status-banner">
          <Text style={[styles.edgeText, { color: colors.warning }]}>
            Listed {result.player_status}
            {result.player_status.toLowerCase() === "out" ? " — prop likely voided. % assumes he plays." : " — risk already priced in."}
          </Text>
        </View>
      ) : null}
      <View style={[styles.metrics, { marginTop: spacing.md }]}>
        <Metric label="Projection" value={String(result.projection)} testID="metric-projection" />
        <Metric label="Fair odds" value={result.fair_odds == null ? "—" : result.fair_odds > 0 ? `+${result.fair_odds}` : String(result.fair_odds)} testID="metric-fair-odds" />
        <Metric label="Confidence" value={result.confidence} testID="metric-confidence" />
      </View>
      {result.edge != null ? (
        <View style={[styles.edge, { borderColor: result.edge >= 0 ? colors.success : colors.error }]} testID="edge-banner">
          <Text style={[styles.edgeText, { color: result.edge >= 0 ? colors.success : colors.error }]}>
            {result.edge >= 0 ? "+" : ""}{result.edge}% edge vs book ({result.implied}% implied)
          </Text>
        </View>
      ) : null}

      <Text style={[styles.sectionLbl, { marginTop: spacing.lg }]}>CHECKS</Text>
      <View style={styles.panel}>
        {result.checks.map((c) => <CheckRow key={c.key} check={c} />)}
      </View>

      {result.injury_notes.length > 0 ? (
        <>
          <Text style={[styles.sectionLbl, { marginTop: spacing.lg }]}>INJURY ADJUSTMENTS</Text>
          <View style={styles.panel}>
            {result.injury_notes.map((n, i) => (
              <View key={i} style={styles.noteRow} testID={`injury-note-${i}`}>
                <Text style={styles.noteText}>{n.text}</Text>
                <Text style={styles.noteImpact}>{n.impact}</Text>
              </View>
            ))}
          </View>
        </>
      ) : null}

      <Text style={[styles.sectionLbl, { marginTop: spacing.lg }]}>GAME LOG</Text>
      <View style={styles.panel}>
        {result.game_log.map((g) => (
          <View key={g.event_id} style={styles.logRow} testID={`game-log-${g.event_id}`}>
            <Text style={styles.logDate}>{new Date(g.date).toLocaleDateString(undefined, { month: "short", day: "numeric" })}</Text>
            <Text style={styles.logOpp}>{g.home ? "vs" : "@"} {g.opponent}</Text>
            <Text style={styles.logRes}>{g.result}</Text>
            <Text style={[styles.logVal, { color: g.hit ? colors.success : colors.error }]}>{g.value}</Text>
            <Ionicons name={g.hit ? "checkmark-circle" : "close-circle"} size={16} color={g.hit ? colors.success : colors.error} />
          </View>
        ))}
      </View>

      <View style={styles.actionRow}>
        <Pressable testID="save-pick-button" onPress={onSave} disabled={saving} style={[styles.saveBtn, { flex: 1 }]}>
          {saving ? <ActivityIndicator color={colors.brandPrimary} /> : (
            <>
              <Ionicons name="bookmark-outline" size={18} color={colors.brandPrimary} />
              <Text style={styles.saveText}>Save pick</Text>
            </>
          )}
        </Pressable>
        <Pressable testID="share-pick-button" onPress={onShare} style={[styles.saveBtn, { flex: 1 }]}>
          <Ionicons name="share-social-outline" size={18} color={colors.brandPrimary} />
          <Text style={styles.saveText}>Share card</Text>
        </Pressable>
      </View>
      <Text style={styles.disclaimer}>
        Model estimate from public ESPN data. Not financial advice — bet responsibly.
      </Text>
    </Animated.View>
  );
}

function Metric({ label, value, testID }: { label: string; value: string; testID: string }) {
  const styles = useStyles();
  return (
    <View style={styles.metric}>
      <Text style={styles.metricVal} testID={testID}>{value}</Text>
      <Text style={styles.metricLbl}>{label}</Text>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  center: { alignItems: "center", justifyContent: "center", padding: spacing.xl },
  topBar: { flexDirection: "row", alignItems: "center", paddingHorizontal: spacing.sm, paddingBottom: spacing.sm, borderBottomWidth: 1, borderBottomColor: c.border, backgroundColor: c.surface },
  iconBtn: { width: 44, height: 44, alignItems: "center", justifyContent: "center" },
  topTitle: { flex: 1, textAlign: "center", color: c.onSurface, fontFamily: fonts.displaySemi, fontSize: 20 },
  scroll: { padding: spacing.lg },
  hero: { flexDirection: "row", gap: spacing.lg, alignItems: "center", marginBottom: spacing.lg },
  heroName: { color: c.onSurface, fontFamily: fonts.display, fontSize: 30 },
  muted: { color: c.muted, fontSize: 14 },
  mutedSm: { color: c.muted, fontSize: 12, marginTop: 2 },
  injury: { flexDirection: "row", gap: spacing.sm, padding: spacing.md, borderRadius: radius.md, borderWidth: 1, borderColor: c.warning, backgroundColor: c.surfaceSecondary, marginBottom: spacing.md },
  injuryTitle: { color: c.warning, fontWeight: "800", fontSize: 13 },
  injuryText: { color: c.onSurfaceSecondary, fontSize: 12, marginTop: 2 },
  gameCard: { padding: spacing.md, borderRadius: radius.md, backgroundColor: c.surfaceSecondary, borderWidth: 1, borderColor: c.border, marginBottom: spacing.lg, gap: 4 },
  gameText: { color: c.onSurface, fontSize: 15, fontWeight: "700" },
  sectionLbl: { color: c.muted, fontSize: 11, fontWeight: "800", letterSpacing: 1.4, marginBottom: spacing.sm },
  chipRow: { flexGrow: 0, height: 56, marginHorizontal: -spacing.lg },
  chipContent: { gap: spacing.sm, paddingHorizontal: spacing.lg, alignItems: "center" },
  chip: { height: 36, flexShrink: 0, paddingHorizontal: spacing.lg, borderRadius: radius.pill, borderWidth: 1, borderColor: c.borderStrong, backgroundColor: c.surfaceSecondary, justifyContent: "center" },
  chipActive: { borderColor: c.brandPrimary, backgroundColor: c.brandTertiary },
  chipText: { color: c.muted, fontWeight: "700", fontSize: 13 },
  chipTextActive: { color: c.brandPrimary },
  builder: { marginTop: spacing.sm, padding: spacing.lg, borderRadius: radius.md, backgroundColor: c.surfaceSecondary, borderWidth: 1, borderColor: c.border },
  lineRow: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  stepBtn: { width: 48, height: 48, borderRadius: radius.md, backgroundColor: c.surfaceTertiary, alignItems: "center", justifyContent: "center", borderWidth: 1, borderColor: c.borderStrong },
  lineInput: { flex: 1, minWidth: 0, height: 56, textAlign: "center", color: c.onSurface, fontFamily: fonts.display, fontSize: 36, backgroundColor: c.surface, borderRadius: radius.md, borderWidth: 1, borderColor: c.borderStrong },
  hint: { color: c.onSurfaceTertiary, fontSize: 13, textAlign: "center", marginVertical: spacing.md },
  lineSource: { color: c.brandPrimary, fontSize: 12, textAlign: "center", marginTop: -spacing.sm, marginBottom: spacing.md },
  toggle: { flexDirection: "row", backgroundColor: c.surface, borderRadius: radius.md, padding: 4, borderWidth: 1, borderColor: c.border },
  toggleBtn: { flex: 1, height: 44, borderRadius: radius.sm, alignItems: "center", justifyContent: "center" },
  toggleActive: { backgroundColor: c.brandPrimary },
  toggleText: { color: c.muted, fontFamily: fonts.display, fontSize: 18, letterSpacing: 1 },
  toggleTextActive: { color: c.onBrandPrimary },
  twoCol: { flexDirection: "row", gap: spacing.md },
  field: { height: 48, borderRadius: radius.md, backgroundColor: c.surface, borderWidth: 1, borderColor: c.borderStrong, paddingHorizontal: spacing.md, flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  fieldText: { color: c.onSurface, fontSize: 16, fontWeight: "700" },
  errText: { color: c.error, fontSize: 14, textAlign: "center", marginTop: spacing.md },
  smallBtn: { marginTop: spacing.md, paddingHorizontal: spacing.xl, height: 44, borderRadius: radius.pill, backgroundColor: c.brandPrimary, justifyContent: "center" },
  smallBtnText: { color: c.onBrandPrimary, fontWeight: "800" },
  result: { marginTop: spacing.xl },
  gaugeWrap: { alignItems: "center", marginBottom: spacing.lg },
  metrics: { flexDirection: "row", gap: spacing.sm },
  metric: { flex: 1, padding: spacing.md, borderRadius: radius.md, backgroundColor: c.surfaceSecondary, borderWidth: 1, borderColor: c.border },
  metricVal: { color: c.onSurface, fontFamily: fonts.display, fontSize: 22, fontVariant: ["tabular-nums"] },
  metricLbl: { color: c.muted, fontSize: 11, fontWeight: "700", letterSpacing: 1, textTransform: "uppercase" },
  edge: { marginTop: spacing.md, padding: spacing.md, borderRadius: radius.md, borderWidth: 1, backgroundColor: c.surfaceSecondary },
  edgeText: { fontWeight: "800", textAlign: "center" },
  panel: { paddingHorizontal: spacing.md, borderRadius: radius.md, backgroundColor: c.surfaceSecondary, borderWidth: 1, borderColor: c.border },
  noteRow: { paddingVertical: spacing.md, borderBottomWidth: 1, borderBottomColor: c.divider, gap: 2 },
  noteText: { color: c.onSurface, fontSize: 13 },
  noteImpact: { color: c.warning, fontSize: 12, fontWeight: "700" },
  logRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm, height: 40, borderBottomWidth: 1, borderBottomColor: c.divider },
  logDate: { color: c.muted, fontSize: 12, width: 52, fontVariant: ["tabular-nums"] },
  logOpp: { color: c.onSurface, fontSize: 13, fontWeight: "700", flex: 1 },
  logRes: { color: c.muted, fontSize: 12, width: 20 },
  logVal: { fontFamily: fonts.display, fontSize: 18, width: 44, textAlign: "right", fontVariant: ["tabular-nums"] },
  actionRow: { flexDirection: "row", gap: spacing.md },
  saveBtn: { marginTop: spacing.lg, height: 48, borderRadius: radius.pill, borderWidth: 1, borderColor: c.brandPrimary, flexDirection: "row", gap: spacing.sm, alignItems: "center", justifyContent: "center" },
  saveText: { color: c.brandPrimary, fontWeight: "800", fontSize: 15 },
  disclaimer: { color: c.muted, fontSize: 11, textAlign: "center", marginTop: spacing.md },
  bottomBar: { position: "absolute", left: 0, right: 0, bottom: 0, paddingHorizontal: spacing.lg, paddingTop: spacing.md, backgroundColor: c.surface, borderTopWidth: 1, borderTopColor: c.border },
  cta: { height: 52, borderRadius: radius.pill, backgroundColor: c.brandPrimary, flexDirection: "row", gap: spacing.sm, alignItems: "center", justifyContent: "center" },
  ctaText: { color: c.onBrandPrimary, fontFamily: fonts.display, fontSize: 20, letterSpacing: 0.5 },
  toast: { position: "absolute", left: spacing.lg, right: spacing.lg, padding: spacing.md, borderRadius: radius.md, backgroundColor: c.surfaceInverse },
  toastText: { color: c.onSurfaceInverse, fontWeight: "700", textAlign: "center" },
}));
