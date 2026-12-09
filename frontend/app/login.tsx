import Ionicons from "@react-native-vector-icons/ionicons";
import { useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import Animated, { FadeInDown } from "react-native-reanimated";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { useAuth } from "@/src/auth";
import { fonts, makeStyles, radius, spacing, useTheme } from "@/src/theme";

const POINTS = [
  { icon: "analytics", text: "Hit % from form, home/away, head-to-head & defense" },
  { icon: "medkit", text: "Injury, lineup, starter & weather adjustments" },
  { icon: "flame", text: "Today's top edges vs the sportsbooks" },
];

export default function LoginScreen() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const { signIn, error } = useAuth();
  const [busy, setBusy] = useState(false);

  const go = async () => {
    setBusy(true);
    try {
      await signIn();
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={[styles.root, { paddingTop: insets.top + spacing.xxxl, paddingBottom: insets.bottom + spacing.xl }]}>
      <Animated.View entering={FadeInDown.duration(400)} style={styles.top}>
        <Text style={styles.kicker}>PROPEDGE</Text>
        <Text style={styles.title}>Know the odds{"\n"}before you bet.</Text>
        <View style={styles.points}>
          {POINTS.map((p) => (
            <View key={p.text} style={styles.point}>
              <View style={styles.iconWrap}>
                <Ionicons name={p.icon as never} size={18} color={colors.brandPrimary} />
              </View>
              <Text style={styles.pointText}>{p.text}</Text>
            </View>
          ))}
        </View>
      </Animated.View>
      <View style={styles.bottom}>
        {error ? <Text style={styles.error} testID="login-error">{error}</Text> : null}
        <Pressable testID="google-sign-in-button" onPress={go} disabled={busy} style={({ pressed }) => [styles.btn, pressed && { opacity: 0.85 }]}>
          {busy ? (
            <ActivityIndicator color={colors.onSurfaceInverse} />
          ) : (
            <>
              <Ionicons name="logo-google" size={20} color={colors.onSurfaceInverse} />
              <Text style={styles.btnText}>Continue with Google</Text>
            </>
          )}
        </Pressable>
        <Text style={styles.legal}>For entertainment & research. Bet responsibly, 21+.</Text>
      </View>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface, paddingHorizontal: spacing.xl, justifyContent: "space-between" },
  top: { gap: spacing.lg },
  kicker: { color: c.brandPrimary, fontFamily: fonts.display, fontSize: 16, letterSpacing: 4 },
  title: { color: c.onSurface, fontFamily: fonts.display, fontSize: 48, lineHeight: 50 },
  points: { gap: spacing.md, marginTop: spacing.lg },
  point: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  iconWrap: { width: 36, height: 36, borderRadius: radius.sm, backgroundColor: c.brandTertiary, alignItems: "center", justifyContent: "center" },
  pointText: { color: c.onSurfaceSecondary, fontSize: 15, flex: 1 },
  bottom: { gap: spacing.md },
  error: { color: c.error, textAlign: "center" },
  btn: { height: 56, borderRadius: radius.pill, backgroundColor: c.surfaceInverse, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: spacing.sm },
  btnText: { color: c.onSurfaceInverse, fontSize: 16, fontWeight: "800" },
  legal: { color: c.muted, fontSize: 12, textAlign: "center" },
}));
