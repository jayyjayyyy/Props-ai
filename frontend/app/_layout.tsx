import { QueryClientProvider } from "@tanstack/react-query";
import { useFonts } from "expo-font";
import { Stack, useRouter, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, LogBox, StyleSheet, Text, View } from "react-native";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { KeyboardProvider } from "react-native-keyboard-controller";
import Purchases from "react-native-purchases";

import { AuthProvider, useAuth } from "@/src/auth";
import { ErrorBoundary } from "@/src/components/error-boundary";
import { queryClient } from "@/src/query-client";
import { identityError, initializeRevenueCat, rcEnabled, SubscriptionProvider, useSubscription } from "@/src/revenuecat";
import { useTheme } from "@/src/theme";

LogBox.ignoreAllLogs(true);

try {
  initializeRevenueCat();
} catch (err) {
  console.warn("RevenueCat unavailable:", err);
}

function Gate() {
  const { colors } = useTheme();
  const { user, loading } = useAuth();
  const { refreshCustomerInfo, setAppUser } = useSubscription();
  const segments = useSegments();
  const router = useRouter();
  const rcIdentityRef = useRef<string | null>(null);
  const [, setIdentityErr] = useState<string | null>(null);

  useEffect(() => {
    if (loading) return;
    const inLogin = segments[0] === "login";
    if (!user && !inLogin) router.replace("/login");
    else if (user && inLogin) router.replace("/");
  }, [user, loading, segments, router]);

  // Bind RevenueCat purchases to the signed-in user
  useEffect(() => {
    if (!rcEnabled) return;
    (async () => {
      try {
        if (user?.user_id && rcIdentityRef.current !== user.user_id) {
          const { customerInfo } = await Purchases.logIn(user.user_id);
          rcIdentityRef.current = user.user_id;
          setAppUser(user.user_id, customerInfo);
        } else if (!user?.user_id && rcIdentityRef.current) {
          rcIdentityRef.current = null;
          setAppUser(null);
          await Purchases.logOut();
          refreshCustomerInfo();
        }
        identityError.current = null;
      } catch (e) {
        identityError.current = String(e);
        setIdentityErr(String(e));
      }
    })();
  }, [user?.user_id, refreshCustomerInfo, setAppUser]);

  if (loading) {
    return (
      <View style={[styles.splash, { backgroundColor: colors.surface }]}>
        <Text style={[styles.brand, { color: colors.brandPrimary }]}>PROPEDGE</Text>
        <ActivityIndicator color={colors.brandPrimary} />
      </View>
    );
  }
  return (
    <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.surface } }}>
      <Stack.Screen name="paywall" options={{ presentation: "modal" }} />
      <Stack.Screen name="account" options={{ presentation: "modal" }} />
    </Stack>
  );
}

export default function RootLayout() {
  const { colors } = useTheme();
  const [loaded, error] = useFonts({
    "BarlowCondensed-Bold": require("../assets/fonts/BarlowCondensed-Bold.ttf"),
    "BarlowCondensed-SemiBold": require("../assets/fonts/BarlowCondensed-SemiBold.ttf"),
  });
  if (!loaded && !error) return null;

  return (
    <GestureHandlerRootView style={[styles.root, { backgroundColor: colors.surface }]}>
      <ErrorBoundary>
        <QueryClientProvider client={queryClient}>
          <SubscriptionProvider>
            <AuthProvider>
              <KeyboardProvider>
                <StatusBar style="light" />
                <Gate />
              </KeyboardProvider>
            </AuthProvider>
          </SubscriptionProvider>
        </QueryClientProvider>
      </ErrorBoundary>
    </GestureHandlerRootView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  splash: { flex: 1, alignItems: "center", justifyContent: "center", gap: 16 },
  brand: { fontFamily: "BarlowCondensed-Bold", fontSize: 32, letterSpacing: 6 },
});
