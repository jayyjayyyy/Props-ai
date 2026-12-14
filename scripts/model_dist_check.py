"""See SIM_REVIEW.md, "Stats model and injuries (Dec 2026)". Needs the sportsdataverse NBA files
(pb_YEAR.csv player box, team_YEAR.csv team box, sched_YEAR.csv schedule) in a folder,
default ./data. Run: python3 scripts/<this file> 2026 <dates or cutoff> [folder]"""
import sys, math, csv
yr, cut = sys.argv[1], sys.argv[2]
DL = sys.argv[3] if len(sys.argv) > 3 else "data"
COL = {"Rebounds": "rebounds", "Assists": "assists", "3PM": "three_point_field_goals_made",
       "Steals": "steals", "Blocks": "blocks", "Turnovers": "turnovers", "Points": "points"}
PRIOR_K = {"Rebounds": 11.5, "Assists": 11.6, "3PM": 8.6, "Steals": 4.3, "Blocks": 4.8, "Turnovers": 7.8}
CONT = {"Points"}
rows = []
with open(f"{DL}/pb_{yr}.csv") as f:
    for r in csv.DictReader(f):
        if r["season_type"] != "2" or r["did_not_play"] == "true":
            continue
        try:
            if float(r["minutes"] or 0) <= 0: continue
        except ValueError: continue
        rows.append(r)
byp = {}
for r in rows:
    byp.setdefault(r["athlete_id"], []).append(r)

def pois_cdf(k, lam):
    if k < 0: return 0.0
    if lam <= 0: return 1.0
    t = math.exp(-lam); s = 0.0
    for i in range(k + 1):
        if i: t *= lam / i
        s += t
    return min(s, 1.0)
def nb_cdf(k, mu, phi):
    if k < 0: return 0.0
    if phi <= 1e-9 or mu <= 0: return pois_cdf(k, mu)
    r = 1 / phi; p = r / (r + mu)
    t = p ** r; s = t
    for x in range(k):
        t *= (x + r) / (x + 1) * (1 - p); s += t
    return min(s, 1.0)
def ncdf(x, m, sd): return 0.5 * (1 + math.erf((x - m) / (sd * math.sqrt(2))))
def wstats(vals):
    w = [0.9 ** i for i in range(len(vals))]
    mu = sum(a * b for a, b in zip(w, vals)) / sum(w)
    var = sum(a * (v - mu) ** 2 for a, v in zip(w, vals)) / sum(w)
    return mu, var
def p_old(vals, line, mk, scale=1.0):
    mu, var = wstats(vals)
    if mk in CONT:
        sd = max(math.sqrt(var), 1.0) * scale
        return 1 - ncdf(line, mu * scale, sd)
    k = int(math.floor(line)) + 1
    return 1 - pois_cdf(k - 1, mu * scale)
def phi_of(vals, mk, n0=20):
    mu, var = wstats(vals)
    prior = 1 / PRIOR_K[mk]
    own = max(0.0, (var - mu) / mu ** 2) if mu > 0 else prior
    n = len(vals)
    return (n * own + n0 * prior) / (n + n0)
def p_new(vals, line, mk, scale=1.0, mode="shrunk"):
    mu, var = wstats(vals)
    if mk in CONT:
        sd = max(math.sqrt(var), 1.0) * scale
        return 1 - ncdf(line, mu * scale, sd)
    phi = 1 / PRIOR_K[mk] if mode == "prior" else phi_of(vals, mk)
    return 1 - nb_cdf(int(math.floor(line)), mu * scale, phi)
def hr(sub, line): return sum(v > line for v in sub) / len(sub)
res = {}
def acc(key, p, y):
    a = res.setdefault(key, [0.0, 0]); a[0] += (p - y) ** 2; a[1] += 1
for pid, g in byp.items():
    g.sort(key=lambda r: r["game_date"])
    for i in range(10, len(g)):
        if g[i]["game_date"] < cut: continue
        prev = g[max(0, i - 82):i][::-1]  # most recent first
        home = g[i]["home_away"] == "home"
        for mk, col in COL.items():
            vals = [float(r[col] or 0) for r in prev]
            v20 = vals[:20]
            mu, _ = wstats(v20)
            if mu < (8 if mk == "Points" else 0.6): continue
            y_v = float(g[i][col] or 0)
            base = math.floor(mu)
            for tag, line in (("mid", base + 0.5), ("high", base + (4.5 if mk == "Points" else 2.5)), ("low", base - (3.5 if mk == "Points" else 1.5))):
                if line < 0.5: continue
                y = 1.0 if y_v > line else 0.0
                if mk not in CONT:
                    acc((mk, tag, "poisson"), p_old(v20, line, mk), y)
                    acc((mk, tag, "nb prior"), p_new(v20, line, mk, mode="prior"), y)
                    acc((mk, tag, "nb shrunk"), p_new(v20, line, mk), y)
                # item 2: hit-rate checks
                subs = [(0.12, 2, vals[:5]), (0.18, 3, vals[:10]), (0.12, 5, vals[:82])]
                ven = [float(r[col] or 0) for r in prev if (r["home_away"] == "home") == home][:20]
                if ven: subs.append((0.16, 4, ven))
                pn = p_new(v20, line, mk) if mk not in CONT else p_old(v20, line, mk)
                old_b = [(p_old(v20, line, mk), 0.30)]; new_b = [(pn, 0.30)]
                for bw, sh, sub in subs:
                    w = bw * len(sub) / (len(sub) + sh)
                    old_b.append((hr(sub, line), w))
                    m_sub = sum(sub) / len(sub)
                    shr = (len(sub) * m_sub + 8 * mu) / (len(sub) + 8)
                    sc = shr / mu if mu else 1.0
                    new_b.append(((p_new(v20, line, mk, sc) if mk not in CONT else p_old(v20, line, mk, sc)), w))
                po = sum(p * w for p, w in old_b) / sum(w for _, w in old_b)
                pnn = sum(p * w for p, w in new_b) / sum(w for _, w in new_b)
                acc((mk, tag, "blend old"), po, y); acc((mk, tag, "blend new"), pnn, y)
                for S in (3, 6):
                    nb2 = [(pn, 0.30)] + [((len(sub) * hr(sub, line) + S * pn) / (len(sub) + S), bw * len(sub) / (len(sub) + sh)) for bw, sh, sub in subs]
                    acc((mk, tag, f"hr->p S{S}"), sum(p * w for p, w in nb2) / sum(w for _, w in nb2), y)
for mk in COL:
    for tag in ("low", "mid", "high"):
        line = "  ".join(f"{m}={res[(mk,tag,m)][0]/res[(mk,tag,m)][1]:.4f}" for m in ("poisson", "nb prior", "blend old", "blend new", "hr->p S3", "hr->p S6") if (mk, tag, m) in res)
        n = res.get((mk, tag, "blend old"), [0, 0])[1]
        print(f"{mk:9s} {tag:4s} n={n:5d}  {line}")
