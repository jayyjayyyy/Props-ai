import Ionicons from "@react-native-vector-icons/ionicons";
import { useRouter } from "expo-router";
import { Pressable, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { useAuth } from "@/src/auth";
import { Avatar } from "@/src/components/Avatar";
import { useSubscription } from "@/src/revenuecat";
import { fonts, makeStyles, radius, spacing, useTheme } from "@/src/theme";

export default function Account() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { user, signOut } = useAuth();
  const { isSubscribed } = useSubscription();

  return (
    <View style={[styles.root, { paddingTop: insets.top + spacing.md, paddingBottom: insets.bottom + spacing.xl }]}>
      <View style={styles.head}>
        <Text style={styles.title}>Account</Text>
        <Pressable testID="account-close" onPress={() => router.back()} hitSlop={12} style={styles.close}>
          <Ionicons name="close" size={26} color={colors.onSurface} />
        </Pressable>
      </View>
      <View style={styles.card}>
        <Avatar uri={user?.picture} label={user?.name ?? "?"} size={56} />
        <View style={{ flex: 1 }}>
          <Text style={styles.name} testID="account-name">{user?.name}</Text>
          <Text style={styles.email}>{user?.email}</Text>
        </View>
      </View>
      <Pressable testID="account-plan-button" onPress={() => router.push("/paywall")} style={styles.row}>
        <Ionicons name="flame" size={20} color={colors.brandPrimary} />
        <Text style={styles.rowText}>Plan</Text>
        <Text style={[styles.plan, { color: isSubscribed ? colors.success : colors.muted }]} testID="account-plan-status">
          {isSubscribed ? "PRO" : "FREE"}
        </Text>
        <Ionicons name="chevron-forward" size={18} color={colors.muted} />
      </Pressable>
      <Pressable testID="sign-out-button" onPress={signOut} style={styles.row}>
        <Ionicons name="log-out-outline" size={20} color={colors.error} />
        <Text style={[styles.rowText, { color: colors.error }]}>Sign out</Text>
      </Pressable>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface, paddingHorizontal: spacing.lg, gap: spacing.md },
  head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  title: { color: c.onSurface, fontFamily: fonts.display, fontSize: 34 },
  close: { width: 44, height: 44, alignItems: "center", justifyContent: "center" },
  card: { flexDirection: "row", gap: spacing.md, alignItems: "center", padding: spacing.lg, borderRadius: radius.md, backgroundColor: c.surfaceSecondary, borderWidth: 1, borderColor: c.border },
  name: { color: c.onSurface, fontSize: 17, fontWeight: "800" },
  email: { color: c.muted, fontSize: 13 },
  row: { flexDirection: "row", alignItems: "center", gap: spacing.md, height: 56, paddingHorizontal: spacing.lg, borderRadius: radius.md, backgroundColor: c.surfaceSecondary, borderWidth: 1, borderColor: c.border },
  rowText: { color: c.onSurface, fontSize: 15, fontWeight: "700", flex: 1 },
  plan: { fontFamily: fonts.display, fontSize: 16, letterSpacing: 1 },
}));
