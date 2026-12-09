const BASE = `${process.env.EXPO_PUBLIC_BACKEND_URL}/api`;

export type League = "nba" | "nhl" | "nfl" | "mlb";
export const LEAGUES: { key: League; label: string }[] = [
  { key: "nba", label: "NBA" },
  { key: "nhl", label: "NHL" },
  { key: "nfl", label: "NFL" },
  { key: "mlb", label: "MLB" },
];

export type PlayerHit = {
  id: string;
  name: string;
  team_abbr: string;
  team_name: string;
  position: string;
  headshot: string;
};

export type NextGame = {
  event_id: string;
  date: string;
  name: string;
  venue: "home" | "away";
  opponent_id: string;
  opponent_abbr: string;
  opponent_name: string;
};

export type Profile = {
  id: string;
  name: string;
  team_id: string;
  team_abbr: string;
  team_name: string;
  position: string;
  headshot: string;
  jersey: string;
  injury: { status: string; comment: string } | null;
  next_game: NextGame | null;
  markets: { key: string; label: string }[];
  games_found: number;
};

export type Check = {
  key: string;
  label: string;
  probability: number | null;
  sample: number;
  weight: number;
  detail: string;
  average: number | null;
};

export type Analysis = {
  probability: number;
  fair_odds: number | null;
  projection: number;
  stat_label: string;
  line: number;
  side: "over" | "under";
  venue: "home" | "away" | null;
  opponent_id: string | null;
  next_game: NextGame | null;
  confidence: string;
  player_status: string | null;
  implied: number | null;
  edge: number | null;
  checks: Check[];
  injury_notes: { type: string; text: string; impact: string }[];
  game_log: { event_id: string; date: string; opponent: string; home: boolean; value: number; hit: boolean; result: string }[];
};

export type Pick = {
  id: string;
  league: League;
  player_id: string;
  player_name: string;
  team_abbr: string;
  headshot: string;
  stat_key: string;
  stat_label: string;
  line: number;
  side: "over" | "under";
  probability: number;
  opponent_abbr: string;
  venue: string;
  game_date: string;
  event_id: string;
  odds: number | null;
  status: "upcoming" | "hit" | "miss";
  actual: number | null;
  created_at: string;
};

export type SlateProp = {
  player_id: string;
  name: string;
  team_abbr: string;
  headshot: string;
  position: string;
  stat_key: string;
  stat_label: string;
  line: number;
  side: "over" | "under";
  odds: number;
  implied: number | null;
  probability: number;
  edge: number | null;
  projection: number;
  confidence: string;
  event_id: string;
  game_date: string;
  venue: "home" | "away";
  opponent_abbr: string;
  opponent_id: string;
  player_status: string | null;
  odds_estimated: boolean;
  best_book?: string;
  best_price?: number;
  best_edge?: number;
};

export type Slate = {
  status: "building" | "ready" | "error";
  done: number;
  total: number;
  props: SlateProp[];
  games: { event_id: string; name: string; date: string }[];
  updated_at: string | null;
  error?: string;
};

let authToken: string | null = null;
let onUnauthorized: (() => void) | null = null;
export const setAuthToken = (t: string | null) => { authToken = t; };
export const setUnauthorizedHandler = (fn: () => void) => { onUnauthorized = fn; };

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {};
  if (init?.body) headers["Content-Type"] = "application/json";
  if (authToken) headers.Authorization = `Bearer ${authToken}`;
  const res = await fetch(`${BASE}${path}`, { ...init, headers });
  if (res.status === 401 && authToken) onUnauthorized?.();
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : `Request failed (${res.status})`);
  }
  return res.json();
}

export const api = {
  search: (league: League, q: string) => req<PlayerHit[]>(`/players/search?league=${league}&q=${encodeURIComponent(q)}`),
  profile: (league: string, id: string) => req<Profile>(`/players/${league}/${id}`),
  teams: (league: string) => req<{ id: string; abbr: string; name: string }[]>(`/teams/${league}`),
  analyze: (body: Record<string, unknown>) => req<Analysis>(`/analyze`, { method: "POST", body: JSON.stringify(body) }),
  picks: () => req<Pick[]>(`/picks`),
  savePick: (body: Record<string, unknown>) => req<Pick>(`/picks`, { method: "POST", body: JSON.stringify(body) }),
  deletePick: (id: string) => req<{ ok: boolean }>(`/picks/${id}`, { method: "DELETE" }),
  slate: (league: League, refresh = false) => req<Slate>(`/slate/${league}${refresh ? "?refresh=true" : ""}`),
  books: (league: string, id: string, stat: string) =>
    req<Books>(`/books?league=${league}&player_id=${id}&stat_key=${stat}`),
  suggestedLine: (league: string, id: string, stat: string) =>
    req<{ line: number; source: string; over: number | null; under: number | null }>(
      `/suggested-line?league=${league}&player_id=${id}&stat_key=${stat}`,
    ),
};

export type Books = {
  connected: boolean;
  books: { book: string; line: number; over: number | null; under: number | null }[];
  message: string | null;
  credits_remaining?: string | null;
};

export const fmtOdds = (o: number | null | undefined) => (o == null ? "—" : o > 0 ? `+${o}` : String(o));

export const toDecimal = (o: number) => (o > 0 ? 1 + o / 100 : 1 + 100 / -o);

export const fromDecimal = (d: number) => (d >= 2 ? Math.round((d - 1) * 100) : Math.round(-100 / (d - 1)));

export const lineLabel = (line: number, side: string) => {
  const whole = Number.isInteger(line);
  if (side === "over") return whole ? `${line}+` : `Over ${line}`;
  return whole ? `Under ${line}` : `Under ${line}`;
};
