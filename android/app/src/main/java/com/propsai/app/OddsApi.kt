package com.propsai.app

import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder
import java.time.Instant

data class Game(val id: String, val league: League, val start: Instant, val home: String, val away: String)

/** One price at one sportsbook. [description] is the player (props) or team (team totals); [name] is Over/Under or a team. */
data class Quote(
    val book: String, val market: String, val name: String, val description: String, val price: Int, val point: Double?,
    val updated: Instant? = null,
)

class OddsKeyException(message: String) : Exception(message)

/**
 * The Odds API (the-odds-api.com). Listing games is free; odds for one game cost credits:
 * roughly 1 credit per market per region, so a game's player props (5 markets) cost about 5.
 */
object OddsApi {
    private const val BASE = "https://api.the-odds-api.com/v4/sports"

    // Ten books cost the same credits as one region. Pinnacle is the sharpest book in the world, and LowVig /
    // BetOnline are sharp too; the rest are the big US books you'd actually bet at.
    private const val BOOKS = "pinnacle,draftkings,fanduel,betmgm,betrivers,bovada,betonlineag,lowvig,mybookieag,betus"

    // A book that hasn't updated a market in this long, while others have, is probably stale (e.g. news broke).
    private const val STALE_MINUTES = 30L
    var remaining: String? = null
        private set
    var used: String? = null
        private set

    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8")

    private suspend fun call(url: String, cacheMinutes: Int): String {
        try {
            val r = Net.get(url, cacheMinutes)
            r.headers["x-requests-remaining"]?.let { remaining = it }
            r.headers["x-requests-used"]?.let { used = it }
            return r.body
        } catch (e: HttpException) {
            val msg = runCatching { JSONObject(e.message ?: "").optString("message") }.getOrNull().orEmpty()
            throw when (e.code) {
                401 -> OddsKeyException("Your Odds API key wasn't accepted. Check it in Settings.")
                429 -> OddsKeyException("Out of Odds API credits for this month (or too many requests at once).")
                else -> OddsKeyException(msg.ifBlank { "The Odds API returned an error (${e.code})." })
            }
        }
    }

    suspend fun games(league: League, key: String): List<Game> {
        val body = call("$BASE/${league.oddsKey}/events?apiKey=${enc(key)}&dateFormat=iso", cacheMinutes = 5)
        val arr = JSONArray(body)
        val now = Instant.now()
        val until = now.plusSeconds(league.lookaheadDays * 86400)
        return (0 until arr.length()).map { arr.getJSONObject(it) }.map {
            Game(it.getString("id"), league, Instant.parse(it.getString("commence_time")), it.getString("home_team"), it.getString("away_team"))
        }.filter { it.start.isBefore(until) && it.start.isAfter(now.minusSeconds(3 * 3600)) }.sortedBy { it.start }
    }

    /** Odds for one game. A market a sport doesn't offer is skipped rather than failing the whole request. */
    suspend fun odds(game: Game, key: String, markets: List<String>): List<Quote> {
        if (markets.isEmpty()) return emptyList()
        val url = "$BASE/${game.league.oddsKey}/events/${game.id}/odds?apiKey=${enc(key)}&bookmakers=$BOOKS&oddsFormat=american&markets=" +
            enc(markets.joinToString(","))
        val body = try {
            call(url, cacheMinutes = 5)
        } catch (e: OddsKeyException) {
            // 422 usually means one market isn't offered for this sport: retry one market at a time.
            if (markets.size > 1 && e.message?.contains("market", ignoreCase = true) == true) {
                return markets.flatMap { m -> runCatching { odds(game, key, listOf(m)) }.getOrDefault(emptyList()) }
            }
            throw e
        }
        val out = mutableListOf<Quote>()
        val books = JSONObject(body).optJSONArray("bookmakers") ?: JSONArray()
        for (i in 0 until books.length()) {
            val b = books.getJSONObject(i)
            val bookTitle = b.optString("title", b.optString("key"))
            val bookUpdated = runCatching { Instant.parse(b.optString("last_update")) }.getOrNull()
            val ms = b.optJSONArray("markets") ?: continue
            for (j in 0 until ms.length()) {
                val m = ms.getJSONObject(j)
                val outs = m.optJSONArray("outcomes") ?: continue
                val updated = runCatching { Instant.parse(m.optString("last_update")) }.getOrNull() ?: bookUpdated
                for (k in 0 until outs.length()) {
                    val o = outs.getJSONObject(k)
                    out += Quote(
                        book = bookTitle,
                        market = m.getString("key"),
                        name = o.optString("name"),
                        description = o.optString("description"),
                        price = o.optInt("price"),
                        point = if (o.has("point") && !o.isNull("point")) o.getDouble("point") else null,
                        updated = updated,
                    )
                }
            }
        }
        // Drop stale quotes: anything well behind the freshest update for the same market.
        val freshest = out.groupBy { it.market }.mapValues { (_, q) -> q.mapNotNull { it.updated }.maxOrNull() }
        return out.filter { q ->
            val f = freshest[q.market]
            f == null || q.updated == null || !q.updated.isBefore(f.minusSeconds(STALE_MINUTES * 60))
        }
    }
}
