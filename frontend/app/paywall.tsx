import Ionicons from "@react-native-vector-icons/ionicons";
import { useRouter } from "expo-router";
import { useState } from "react";
import { ActivityIndicator, Modal, Pressable, ScrollView, Text, View } from "react-native";
import type { PurchasesPackage } from "react-native-purchases";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { identityError, isTestStore, useSubscription } from "@/src/revenuecat";
import { fonts, makeStyles, radius, spacing, useTheme } from "@/src/theme";

const PERKS = [
  "Unlock the top 5 edges on every daily slate",
  "Best sportsbook price on each pick",
  "All checks: form, H2H, defense, role, weather, starters",
];

export default function Paywall() {
  const styles = useStyles();
  const { colors } = useTheme();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const { offerings, isSubscribed, identityReady, isLoading, purchase, restore, isPurchasing, isRestoring } = useSubscription();
  const [confirm, setConfirm] = useState<PurchasesPackage | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const packages = offerings?.current?.availablePackages ?? [];

  const buy = async (pkg: PurchasesPackage) => {
    setConfirm(null);
    setMsg(null);
    try {
      await purchase(pkg);
      setMsg("Welcome to Pro!");
    } catch (e: any) {
      if (e?.userCancelled) return;
      setMsg(e?.message === "identity_not_ready" ? "Still linking your account — try again in a moment." : e?.message ?? "Purchase failed");
    }
  };

  const doRestore = async () => {
    setMsg(null);
    try {
      const info = await restore();
      setMsg(info.entitlements.active.pro ? "Pro restored!" : "No previous purchases found");
    } catch (e: any) {
      setMsg(e?.message ?? "Restore failed");
    }
  };

  return (
    <View style={[styles.root, { paddingTop: insets.top + spacing.md }]}>
      <View style={styles.top}>
        <Pressable testID="paywall-close" onPress={() => router.back()} hitSlop={12} style={styles.close}>
          <Ionicons name="close" size={26} color={colors.onSurface} />
        </Pressable>
      </View>
      <ScrollView contentContainerStyle={[styles.scroll, { paddingBottom: insets.bottom + spacing.xl }]}>
        <View style={styles.badge}>
          <Ionicons name="flame" size={28} color={colors.onBrandPrimary} />
        </View>
        <Text style={styles.title}>PropEdge Pro</Text>
        <Text style={styles.sub}>Daily picks with the biggest edge over the books.</Text>
        <View style={styles.perks}>
          {PERKS.map((p) => (
            <View key={p} style={styles.perk}>
              <Ionicons name="checkmark-circle" size={20} color={colors.success} />
              <Text style={styles.perkText}>{p}</Text>
            </View>
          ))}
        </View>

        {isSubscribed ? (
          <View style={styles.active} testID="paywall-active">
            <Text style={styles.activeText}>You&apos;re Pro — all edges unlocked.</Text>
          </View>
        ) : isLoading ? (
          <ActivityIndicator color={colors.brandPrimary} style={{ marginVertical: spacing.xl }} />
        ) : packages.length === 0 ? (
          <Text style={styles.msg} testID="paywall-unavailable">
            Subscription options are unavailable right now. Please try again later.
          </Text>
        ) : (
          <View style={{ gap: spacing.md }}>
            {packages.map((pkg) => (
              <Pressable
                key={pkg.identifier}
                testID={`paywall-package-${pkg.identifier}`}
                disabled={!identityReady || isPurchasing}
                onPress={() => (isTestStore ? setConfirm(pkg) : buy(pkg))}
                style={({ pressed }) => [styles.pkg, (!identityReady || isPurchasing) && { opacity: 0.5 }, pressed && { opacity: 0.8 }]}
              >
                <View style={{ flex: 1 }}>
                  <Text style={styles.pkgTitle}>{pkg.packageType === "ANNUAL" ? "Yearly" : pkg.packageType === "MONTHLY" ? "Monthly" : pkg.product.title}</Text>
                  <Text style={styles.pkgSub} numberOfLines={1}>{pkg.product.title}</Text>
                </View>
                <Text style={styles.pkgPrice}>{pkg.product.priceString}</Text>
              </Pressable>
            ))}
            {isTestStore ? <Text style={styles.note}>Preview mode: purchases are simulated.</Text> : null}
          </View>
        )}
        {identityError.current ? <Text style={styles.err}>{identityError.current}</Text> : null}
        {msg ? <Text style={styles.msg} testID="paywall-message">{msg}</Text> : null}
        <Pressable testID="paywall-restore-button" onPress={doRestore} disabled={isRestoring} style={styles.restore}>
          <Text style={styles.restoreText}>{isRestoring ? "Restoring…" : "Restore purchases"}</Text>
        </Pressable>
        <Text style={styles.legal}>Subscriptions renew automatically until cancelled in your store settings.</Text>
      </ScrollView>

      <Modal visible={!!confirm} transparent animationType="fade" onRequestClose={() => setConfirm(null)}>
        <View style={styles.backdrop}>
          <View style={styles.dialog} testID="purchase-confirm-dialog">
            <Text style={styles.dialogTitle}>Confirm simulated purchase</Text>
            <Text style={styles.sub}>
              {confirm?.product.title} · {confirm?.product.priceString}. This is a test purchase — no money is charged.
            </Text>
            <View style={styles.dialogRow}>
              <Pressable testID="purchase-confirm-cancel" onPress={() => setConfirm(null)} style={styles.secondary}>
                <Text style={styles.secondaryText}>Cancel</Text>
              </Pressable>
              <Pressable testID="purchase-confirm-ok" onPress={() => confirm && buy(confirm)} style={styles.primary}>
                {isPurchasing ? <ActivityIndicator color={colors.onBrandPrimary} /> : <Text style={styles.primaryText}>Subscribe</Text>}
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const useStyles = makeStyles((c) => ({
  root: { flex: 1, backgroundColor: c.surface },
  top: { flexDirection: "row", justifyContent: "flex-end", paddingHorizontal: spacing.md },
  close: { width: 44, height: 44, alignItems: "center", justifyContent: "center" },
  scroll: { paddingHorizontal: spacing.xl, gap: spacing.lg },
  badge: { width: 56, height: 56, borderRadius: 28, backgroundColor: c.brandPrimary, alignItems: "center", justifyContent: "center" },
  title: { color: c.onSurface, fontFamily: fonts.display, fontSize: 44 },
  sub: { color: c.onSurfaceTertiary, fontSize: 15, lineHeight: 21 },
  perks: { gap: spacing.md },
  perk: { flexDirection: "row", gap: spacing.sm, alignItems: "center" },
  perkText: { color: c.onSurface, fontSize: 15, flex: 1 },
  pkg: { flexDirection: "row", alignItems: "center", padding: spacing.lg, borderRadius: radius.md, borderWidth: 1, borderColor: c.brandPrimary, backgroundColor: c.surfaceSecondary },
  pkgTitle: { color: c.onSurface, fontFamily: fonts.display, fontSize: 22 },
  pkgSub: { color: c.muted, fontSize: 12 },
  pkgPrice: { color: c.brandPrimary, fontFamily: fonts.display, fontSize: 24 },
  note: { color: c.muted, fontSize: 12, textAlign: "center" },
  active: { padding: spacing.lg, borderRadius: radius.md, backgroundColor: c.surfaceSecondary, borderWidth: 1, borderColor: c.success },
  activeText: { color: c.success, fontWeight: "800", textAlign: "center" },
  msg: { color: c.onSurface, textAlign: "center" },
  err: { color: c.error, textAlign: "center", fontSize: 12 },
  restore: { alignSelf: "center", height: 44, justifyContent: "center" },
  restoreText: { color: c.brandPrimary, fontWeight: "800" },
  legal: { color: c.muted, fontSize: 11, textAlign: "center" },
  backdrop: { flex: 1, backgroundColor: "rgba(0,0,0,0.7)", justifyContent: "center", padding: spacing.xl },
  dialog: { backgroundColor: c.surfaceSecondary, borderRadius: radius.lg, padding: spacing.xl, gap: spacing.md, borderWidth: 1, borderColor: c.border },
  dialogTitle: { color: c.onSurface, fontFamily: fonts.display, fontSize: 24 },
  dialogRow: { flexDirection: "row", gap: spacing.md, marginTop: spacing.sm },
  secondary: { flex: 1, height: 48, borderRadius: radius.pill, borderWidth: 1, borderColor: c.borderStrong, alignItems: "center", justifyContent: "center" },
  secondaryText: { color: c.onSurface, fontWeight: "800" },
  primary: { flex: 1, height: 48, borderRadius: radius.pill, backgroundColor: c.brandPrimary, alignItems: "center", justifyContent: "center" },
  primaryText: { color: c.onBrandPrimary, fontWeight: "800" },
}));
