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

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  });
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
};

export const lineLabel = (line: number, side: string) => {
  const whole = Number.isInteger(line);
  if (side === "over") return whole ? `${line}+` : `Over ${line}`;
  return whole ? `Under ${line}` : `Under ${line}`;
};
