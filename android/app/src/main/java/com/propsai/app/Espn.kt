package com.propsai.app

import org.json.JSONArray
import org.json.JSONObject
import java.text.Normalizer
import java.time.Instant
import java.time.LocalDate
import java.time.OffsetDateTime
import java.time.ZoneId

data class Team(val id: String, val displayName: String, val location: String, val name: String, val abbreviation: String)

data class Athlete(val id: String, val name: String)

/** One game from a player's ESPN game log: every stat column by ESPN name and label. */
data class LogGame(val eventId: String, val date: LocalDate, val home: Boolean, val opponentId: String, val stats: Map<String, String>)

/** One finished game from a team's schedule, from that team's point of view. */
data class TeamGame(val date: LocalDate, val home: Boolean, val opponentId: String, val score: Int, val oppScore: Int)

/** ESPN's free public data: teams, rosters, player game logs and team results. No key needed. */
object Espn {
    private const val SITE = "https://site.api.espn.com/apis/site/v2/sports"
    private const val WEB = "https://site.web.api.espn.com/apis/common/v3/sports"
    private val Eastern = ZoneId.of("America/New_York")

    suspend fun teams(league: League): List<Team> {
        val j = JSONObject(Net.get("$SITE/${league.espnPath}/teams?limit=1000", cacheMinutes = 24 * 60).body)
        val leagues = j.optJSONArray("sports")?.optJSONObject(0)?.optJSONArray("leagues") ?: return emptyList()
        val arr = leagues.optJSONObject(0)?.optJSONArray("teams") ?: return emptyList()
        return (0 until arr.length()).mapNotNull { arr.getJSONObject(it).optJSONObject("team") }.map {
            Team(it.getString("id"), it.optString("displayName"), it.optString("location"), it.optString("name"), it.optString("abbreviation"))
        }
    }

    suspend fun roster(league: League, teamId: String): List<Athlete> {
        val j = JSONObject(Net.get("$SITE/${league.espnPath}/teams/$teamId/roster", cacheMinutes = 6 * 60).body)
        val out = mutableListOf<Athlete>()
        val arr = j.optJSONArray("athletes") ?: return out
        for (i in 0 until arr.length()) {
            val a = arr.getJSONObject(i)
            // Football rosters come grouped (offense, defense...) with the players under "items".
            val items = a.optJSONArray("items")
            if (items != null) {
                for (k in 0 until items.length()) items.getJSONObject(k).toAthlete()?.let { out += it }
            } else {
                a.toAthlete()?.let { out += it }
            }
        }
        return out
    }

    private fun JSONObject.toAthlete(): Athlete? {
        val id = optString("id").ifBlank { return null }
        val name = optString("displayName").ifBlank { optString("fullName") }.ifBlank { return null }
        return Athlete(id, name)
    }

    /** A player's game log for one season (null = the season in progress). Preseason games are left out. */
    suspend fun gameLog(league: League, athleteId: String, season: Int?): List<LogGame> {
        val url = "$WEB/${league.espnPath}/athletes/$athleteId/gamelog" + (season?.let { "?season=$it" } ?: "")
        val j = try {
            JSONObject(Net.get(url, cacheMinutes = 60).body)
        } catch (e: HttpException) {
            return emptyList()
        }
        val names = j.optJSONArray("names").strings()
        val labels = j.optJSONArray("labels").strings()
        val meta = j.optJSONObject("events") ?: JSONObject()
        val out = LinkedHashMap<String, LogGame>()
        val types = j.optJSONArray("seasonTypes") ?: JSONArray()
        for (t in 0 until types.length()) {
            val type = types.getJSONObject(t)
            if (type.optString("displayName").contains("Preseason", ignoreCase = true)) continue
            val cats = type.optJSONArray("categories") ?: continue
            for (c in 0 until cats.length()) {
                val evs = cats.getJSONObject(c).optJSONArray("events") ?: continue
                for (e in 0 until evs.length()) {
                    val ev = evs.getJSONObject(e)
                    val id = ev.optString("eventId")
                    if (id.isBlank() || id in out) continue
                    val m = meta.optJSONObject(id) ?: continue
                    val stats = ev.optJSONArray("stats").strings()
                    val map = HashMap<String, String>()
                    stats.forEachIndexed { idx, v ->
                        names.getOrNull(idx)?.let { map.putIfAbsent(it.lowercase(), v) }
                        labels.getOrNull(idx)?.let { map.putIfAbsent(it.lowercase(), v) }
                    }
                    val date = parseDate(m.optString("gameDate")) ?: continue
                    val home = when {
                        m.optString("atVs").trim() == "@" -> false
                        m.optString("atVs").isNotBlank() -> true
                        else -> m.optString("homeTeamId") == m.optJSONObject("team")?.optString("id")
                    }
                    out[id] = LogGame(id, date, home, m.optJSONObject("opponent")?.optString("id").orEmpty(), map)
                }
            }
        }
        return out.values.sortedByDescending { it.date }
    }

    /** A team's finished games for one season. */
    suspend fun results(league: League, teamId: String, season: Int): List<TeamGame> {
        val j = try {
            JSONObject(Net.get("$SITE/${league.espnPath}/teams/$teamId/schedule?season=$season", cacheMinutes = 60).body)
        } catch (e: HttpException) {
            return emptyList()
        }
        val evs = j.optJSONArray("events") ?: return emptyList()
        val out = mutableListOf<TeamGame>()
        for (i in 0 until evs.length()) {
            val ev = evs.getJSONObject(i)
            val comp = ev.optJSONArray("competitions")?.optJSONObject(0) ?: continue
            val done = comp.optJSONObject("status")?.optJSONObject("type")?.optBoolean("completed")
                ?: ev.optJSONObject("status")?.optJSONObject("type")?.optBoolean("completed") ?: false
            if (!done) continue
            val cs = comp.optJSONArray("competitors") ?: continue
            if (cs.length() != 2) continue
            val a = cs.getJSONObject(0)
            val b = cs.getJSONObject(1)
            val (us, them) = if (a.teamId() == teamId) a to b else if (b.teamId() == teamId) b to a else continue
            val s1 = us.scoreValue() ?: continue
            val s2 = them.scoreValue() ?: continue
            val date = parseDate(ev.optString("date")) ?: continue
            out += TeamGame(date, us.optString("homeAway") == "home", them.teamId(), s1, s2)
        }
        return out.sortedByDescending { it.date }
    }

    private fun JSONObject.teamId(): String = optString("id").ifBlank { optJSONObject("team")?.optString("id").orEmpty() }

    // Scores come as a plain string on some endpoints and as {"value": 112.0, "displayValue": "112"} on others.
    private fun JSONObject.scoreValue(): Int? {
        val s = opt("score") ?: return null
        return when (s) {
            is JSONObject -> s.optDouble("value", Double.NaN).takeIf { !it.isNaN() }?.toInt() ?: s.optString("displayValue").toIntOrNull()
            is Number -> s.toInt()
            else -> s.toString().toDoubleOrNull()?.toInt()
        }
    }

    private fun parseDate(s: String): LocalDate? = runCatching {
        OffsetDateTime.parse(s).atZoneSameInstant(Eastern).toLocalDate()
    }.recoverCatching {
        Instant.parse(s).atZone(Eastern).toLocalDate()
    }.recoverCatching {
        // ESPN sometimes leaves out seconds: 2026-12-09T00:30Z
        Instant.parse(s.replace("Z", ":00Z")).atZone(Eastern).toLocalDate()
    }.getOrNull()

    private fun JSONArray?.strings(): List<String> = if (this == null) emptyList() else (0 until length()).map { optString(it) }

    /** Reads a prop's stat from one game. Null when the player didn't play or the column isn't there. */
    fun statValue(game: LogGame, spec: StatSpec): Double? {
        // Skip games the player sat out (basketball logs show 0 minutes).
        game.stats["minutes"]?.let { if (it.toDoubleOrNull() == 0.0) return null }
        var total = 0.0
        for (part in spec.parts) {
            val raw = part.firstNotNullOfOrNull { game.stats[it.lowercase()] } ?: return null
            total += parseStat(raw) ?: return null
        }
        return total
    }

    private val madeAttempted = Regex("""^(\d+)-(\d+)$""")

    fun parseStat(raw: String): Double? {
        madeAttempted.find(raw.trim())?.let { return it.groupValues[1].toDouble() }
        return raw.trim().replace(",", "").toDoubleOrNull()
    }
}

/** Matches The Odds API's team and player names to ESPN's. */
object Names {
    fun norm(s: String): String =
        Normalizer.normalize(s, Normalizer.Form.NFD).replace(Regex("\\p{M}"), "")
            .lowercase().replace("&", "and").replace(Regex("[^a-z0-9 ]"), " ")
            .split(' ').filter { it.isNotBlank() && it !in setOf("jr", "sr", "ii", "iii", "iv", "v") }
            .joinToString(" ")

    fun team(oddsName: String, teams: List<Team>): Team? {
        val n = norm(oddsName)
        teams.firstOrNull { norm(it.displayName) == n }?.let { return it }
        // "Los Angeles Clippers" vs ESPN "LA Clippers": match the nickname, then the most location words in common.
        val tokens = n.split(' ').toSet()
        return teams.filter { it.name.isNotBlank() && n.endsWith(norm(it.name)) }
            .maxByOrNull { t -> norm(t.location).split(' ').count { it in tokens } * 10 + if (n.startsWith(norm(t.location))) 5 else 0 }
            ?: teams.maxByOrNull { t -> norm(t.displayName).split(' ').count { it in tokens } }
                ?.takeIf { t -> norm(t.displayName).split(' ').count { it in tokens } >= 2 }
    }

    fun player(oddsName: String, roster: List<Athlete>): Athlete? {
        val n = norm(oddsName)
        roster.firstOrNull { norm(it.name) == n }?.let { return it }
        val parts = n.split(' ')
        if (parts.size < 2) return null
        val last = parts.last()
        val firstInitial = parts.first().first()
        val sameLast = roster.filter { norm(it.name).split(' ').lastOrNull() == last }
        return sameLast.singleOrNull() ?: sameLast.firstOrNull { norm(it.name).firstOrNull() == firstInitial }
    }
}
