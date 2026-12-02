import Ionicons from "@react-native-vector-icons/ionicons";
import * as Sharing from "expo-sharing";
import { useRef, useState } from "react";
import { ActivityIndicator, Modal, Platform, Pressable, Text, View } from "react-native";
import { captureRef } from "react-native-view-shot";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { Analysis, fmtOdds, lineLabel } from "@/src/api";
import { Avatar } from "@/src/components/Avatar";
import { fonts, makeStyles, probColor, radius, spacing, useTheme } from "@/src/theme";

type Props = {
  visible: boolean;
  onClose: () => void;
  result: Analysis;
  player: { name: string; team_abbr: string; headshot: string };
  opponentAbbr?: string;
  odds: number | null;
  onMessage: (m: string) => void;
};

export function ShareCard({ visible, onClose, result, player, opponentAbbr, odds, onMessage }: Props) {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const ref = useRef<any>(null);
  const [busy, setBusy] = useState(false);
  const top = result.checks.filter((c) => c.probability != null).slice(0, 5);
  const color = probColor(colors, result.probability);

  const share = async () => {
    if (Platform.OS === "web") {
      onMessage("Image sharing works in the phone app");
      return;
    }
    setBusy(true);
    try {
      const uri = await captureRef(ref, { format: "png", quality: 1, result: "tmpfile" });
      if (await Sharing.isAvailableAsync()) {
        await Sharing.shareAsync(uri, { mimeType: "image/png", dialogTitle: "Share pick" });
      } else {
        onMessage("Sharing isn't available on this device");
      }
    } catch {
      onMessage("Couldn't create the image");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal visible={visible} animationType="fade" transparent onRequestClose={onClose}>
      <View style={[styles.backdrop, { paddingTop: insets.top + spacing.lg, paddingBottom: insets.bottom + spacing.lg }]}>
        <View ref={ref} collapsable={false} style={styles.card} testID="share-card">
          <View style={styles.head}>
            <Text style={styles.brand}>PROPEDGE</Text>
            <Text style={styles.date}>{new Date().toLocaleDateString(undefined, { month: "short", day: "numeric" })}</Text>
          </View>
          <View style={styles.playerRow}>
            <Avatar uri={player.headshot} label={player.name} size={56} />
            <View style={{ flex: 1 }}>
              <Text style={styles.name} numberOfLines={1}>{player.name}</Text>
              <Text style={styles.meta}>
                {player.team_abbr}
                {opponentAbbr ? ` ${result.venue === "away" ? "@" : "vs"} ${opponentAbbr}` : ""}
              </Text>
            </View>
          </View>
          <Text style={styles.line}>
            {lineLabel(result.line, result.side)} {result.stat_label}
          </Text>
          <View style={styles.bigRow}>
            <Text style={[styles.big, { color }]} testID="share-card-probability">
              {result.probability.toFixed(1)}%
            </Text>
            <View style={{ alignItems: "flex-end" }}>
              <Text style={styles.metaStrong}>Proj {result.projection}</Text>
              {odds ? <Text style={styles.meta}>Odds {fmtOdds(odds)}</Text> : null}
              {result.edge != null ? (
                <Text style={[styles.metaStrong, { color: result.edge >= 0 ? colors.success : colors.error }]}>
                  {result.edge >= 0 ? "+" : ""}
                  {result.edge}% edge
                </Text>
              ) : null}
            </View>
          </View>
          <View style={styles.checks}>
            {top.map((c) => (
              <View key={c.key} style={styles.checkRow}>
                <Text style={styles.checkLabel} numberOfLines={1}>{c.label}</Text>
                <View style={styles.track}>
                  <View style={[styles.fill, { width: `${c.probability}%`, backgroundColor: probColor(colors, c.probability) }]} />
                </View>
                <Text style={styles.checkPct}>{c.probability?.toFixed(0)}%</Text>
              </View>
            ))}
          </View>
          <Text style={styles.foot}>Hit chance after form, home/away, matchup, defense & injury checks</Text>
        </View>

        <View style={styles.actions}>
          <Pressable testID="share-card-close" onPress={onClose} style={styles.secondary}>
            <Text style={styles.secondaryText}>Close</Text>
          </Pressable>
          <Pressable testID="share-card-share-button" onPress={share} disabled={busy} style={styles.primary}>
            {busy ? (
              <ActivityIndicator color={colors.onBrandPrimary} />
            ) : (
              <>
                <Ionicons name="share-outline" size={18} color={colors.onBrandPrimary} />
                <Text style={styles.primaryText}>Share image</Text>
              </>
            )}
          </Pressable>
        </View>
      </View>
    </Modal>
  );
}

const useStyles = makeStyles((c) => ({
  backdrop: { flex: 1, backgroundColor: "rgba(0,0,0,0.85)", justifyContent: "center", paddingHorizontal: spacing.lg, gap: spacing.lg },
  card: { backgroundColor: c.surfaceSecondary, borderRadius: radius.lg, borderWidth: 1, borderColor: c.brandPrimary, padding: spacing.xl, gap: spacing.md },
  head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  brand: { color: c.brandPrimary, fontFamily: fonts.display, fontSize: 18, letterSpacing: 4 },
  date: { color: c.muted, fontSize: 12, fontWeight: "700" },
  playerRow: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  name: { color: c.onSurface, fontFamily: fonts.display, fontSize: 26 },
  meta: { color: c.muted, fontSize: 13 },
  metaStrong: { color: c.onSurface, fontSize: 13, fontWeight: "800" },
  line: { color: c.onSurface, fontFamily: fonts.displaySemi, fontSize: 22 },
  bigRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "flex-end" },
  big: { fontFamily: fonts.display, fontSize: 72, lineHeight: 76, fontVariant: ["tabular-nums"] },
  checks: { gap: spacing.sm, borderTopWidth: 1, borderTopColor: c.divider, paddingTop: spacing.md },
  checkRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm },
  checkLabel: { color: c.onSurfaceSecondary, fontSize: 12, width: 120 },
  track: { flex: 1, height: 6, borderRadius: 3, backgroundColor: c.surfaceTertiary, overflow: "hidden" },
  fill: { height: 6, borderRadius: 3 },
  checkPct: { color: c.onSurface, fontSize: 12, fontWeight: "800", width: 36, textAlign: "right" },
  foot: { color: c.muted, fontSize: 10, textAlign: "center" },
  actions: { flexDirection: "row", gap: spacing.md },
  secondary: { flex: 1, height: 52, borderRadius: radius.pill, borderWidth: 1, borderColor: c.borderStrong, alignItems: "center", justifyContent: "center" },
  secondaryText: { color: c.onSurface, fontWeight: "800" },
  primary: { flex: 2, height: 52, borderRadius: radius.pill, backgroundColor: c.brandPrimary, flexDirection: "row", gap: spacing.sm, alignItems: "center", justifyContent: "center" },
  primaryText: { color: c.onBrandPrimary, fontFamily: fonts.display, fontSize: 20 },
}));
