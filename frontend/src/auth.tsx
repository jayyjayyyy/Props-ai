import * as Linking from "expo-linking";
import * as WebBrowser from "expo-web-browser";
import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { Platform } from "react-native";

import { setAuthToken, setUnauthorizedHandler } from "@/src/api";
import { queryClient } from "@/src/query-client";
import { storage } from "@/src/utils/storage";

WebBrowser.maybeCompleteAuthSession();

const BASE = `${process.env.EXPO_PUBLIC_BACKEND_URL}/api`;
const TOKEN_KEY = "session_token";

export type User = { user_id: string; email: string; name: string; picture?: string };

type AuthValue = {
  user: User | null;
  loading: boolean;
  error: string | null;
  signIn: () => Promise<void>;
  signOut: () => Promise<void>;
};

const Ctx = createContext<AuthValue | null>(null);

function extractSessionId(url: string | null | undefined) {
  const m = url?.match(/[?#&]session_id=([^&#]+)/);
  return m ? decodeURIComponent(m[1]) : null;
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const sent = useRef(new Set<string>());
  const captured = useRef<string | null>(null);

  const clear = useCallback(async () => {
    await storage.secureRemove(TOKEN_KEY);
    setAuthToken(null);
    queryClient.removeQueries({ queryKey: ["picks"] });
    setUser(null);
  }, []);

  const exchange = useCallback(async (sessionId: string) => {
    if (sent.current.has(sessionId)) return false;
    sent.current.add(sessionId);
    try {
      const res = await fetch(`${BASE}/auth/session`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId }),
      });
      if (!res.ok) throw new Error("Sign-in failed. Please try again.");
      const body = await res.json();
      await storage.secureSet(TOKEN_KEY, body.session_token);
      setAuthToken(body.session_token);
      setUser(body.user);
      setError(null);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => { clear(); });
    let sub: { remove: () => void } | undefined;
    (async () => {
      try {
        // 1. a session_id in the URL wins (web redirect / cold-start deep link)
        let sid: string | null = null;
        if (Platform.OS === "web") {
          sid = extractSessionId(window.location.hash) || extractSessionId(window.location.search);
        } else {
          sid = extractSessionId(await Linking.getInitialURL());
        }
        if (sid) {
          const ok = await exchange(sid);
          if (ok && Platform.OS === "web") {
            const url = new URL(window.location.href);
            url.hash = "";
            url.searchParams.delete("session_id");
            window.history.replaceState(window.history.state, "", url.toString());
          }
          if (ok) return;
        }
        // 2. existing token
        const token = await storage.secureGet<string>(TOKEN_KEY, "");
        if (token) {
          const res = await fetch(`${BASE}/auth/me`, { headers: { Authorization: `Bearer ${token}` } });
          if (res.ok) {
            setAuthToken(token);
            setUser(await res.json());
          } else {
            await clear();
          }
        }
      } catch {
        await clear();
      } finally {
        setLoading(false);
      }
    })();
    if (Platform.OS !== "web") {
      sub = Linking.addEventListener("url", ({ url }) => {
        const sid = extractSessionId(url);
        if (sid) {
          captured.current = sid;
          exchange(sid);
        }
      });
    }
    return () => sub?.remove();
  }, [exchange, clear]);

  const signIn = useCallback(async () => {
    setError(null);
    const redirect = Platform.OS === "web" ? `${window.location.origin}/` : Linking.createURL("");
    const authUrl = `https://auth.emergentagent.com/?redirect=${encodeURIComponent(redirect)}`;
    if (Platform.OS === "web") {
      window.location.href = authUrl;
      return;
    }
    captured.current = null;
    const result = await WebBrowser.openAuthSessionAsync(authUrl, redirect);
    const sid =
      (result.type === "success" ? extractSessionId(result.url) : null) ||
      captured.current ||
      extractSessionId(await Linking.getInitialURL());
    if (sid) await exchange(sid);
  }, [exchange]);

  const signOut = useCallback(async () => {
    const token = await storage.secureGet<string>(TOKEN_KEY, "");
    if (token) {
      fetch(`${BASE}/auth/logout`, { method: "POST", headers: { Authorization: `Bearer ${token}` } }).catch(() => {});
    }
    await clear();
  }, [clear]);

  return <Ctx.Provider value={{ user, loading, error, signIn, signOut }}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
