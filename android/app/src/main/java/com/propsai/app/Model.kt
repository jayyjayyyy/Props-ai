package com.propsai.app

import java.time.LocalDate
import kotlin.math.ceil
import kotlin.math.roundToInt

/**
 * The checks and the math. Plain Kotlin with no Android code, so it's unit tested (see src/test).
 *
 * Two sources of truth are blended, the same way the popular prop tools do it:
 *  - The stats side (PlayerProps.ai style): how often the player or team has cleared this exact line
 *    over the last 5 and 10 games, this season, at home or away (matching tonight), and against tonight's opponent.
 *  - The market side (OddsJam style): the sportsbooks' prices with the bookmaker's cut ("vig") removed,
 *    averaged across books, which is the fair probability the market believes. Then line shopping finds the
 *    best price to bet it at, and expected value (EV) compares our probability to that price.
 */
object Odds {
    /** Chance a price implies, including the book's cut. -110 -> 52.4%, +150 -> 40%. */
    fun implied(american: Int): Double =
        if (american > 0) 100.0 / (american + 100) else -american.toDouble() / (-american + 100)

    /** What $1 returns including the stake. -110 -> 1.909, +150 -> 2.5. */
    fun decimal(american: Int): Double =
        if (american > 0) 1 + american / 100.0 else 1 + 100.0 / -american

    fun american(decimal: Double): Int =
        if (decimal >= 2.0) ((decimal - 1) * 100).roundToInt() else (-100 / (decimal - 1)).roundToInt()

    /**
     * Removes the book's cut from a two-sided market and returns the fair chance of side A.
     * Power method: raise both implied chances to the power k that makes them add up to 1. Books put more of
     * their cut on the longshot, and this takes more of it from there (splitting it evenly overrates longshots).
     */
    fun noVig(priceA: Int, priceB: Int): Double {
        val a = implied(priceA)
        val b = implied(priceB)
        var lo = 0.3
        var hi = 4.0
        repeat(60) {
            val k = (lo + hi) / 2
            if (Math.pow(a, k) + Math.pow(b, k) > 1) lo = k else hi = k
        }
        return Math.pow(a, (lo + hi) / 2)
    }

    fun format(american: Int): String = if (american > 0) "+$american" else "$american"
}

/** One past game for whoever the prop is about. [value] is the stat (points, yards, margin, total...). */
data class Sample(val date: LocalDate, val home: Boolean, val opponentId: String, val value: Double)

data class Check(val label: String, val hits: Int, val n: Int, val pushes: Int = 0, val avg: Double? = null) {
    val rate: Double? get() = if (n > 0) hits.toDouble() / n else null
}

enum class Grade(val label: String) { A("A"), B("B"), C("C"), PASS("PASS") }

data class Analysis(
    val over: Boolean,
    val line: Double,
    val checks: List<Check>,
    val statsProb: Double?,
    val marketProb: Double?,
    val finalProb: Double,
    val bestPrice: Int,
    val bestBook: String,
    val breakEven: Double,
    val ev: Double,
    val checksPassed: Int,
    val checksCounted: Int,
    val grade: Grade,
    val avgLast10: Double?,
    val seasonAvg: Double?,
    val sampleSize: Int,
)

object Model {
    // How much each check counts toward the stats probability. Checks with no games are left out.
    private const val W_SEASON = 0.30
    private const val W_L10 = 0.25
    private const val W_L5 = 0.15
    private const val W_VENUE = 0.15
    private const val W_H2H = 0.15

    // Small samples get pulled toward the market's fair price, worth this many games.
    private const val PRIOR_GAMES = 3.0

    // The sportsbooks' fair (no-vig) price is the anchor: across thousands of bets it predicts results far better
    // than a player's last few games. The stats can nudge it by at most this share of their gap...
    const val STATS_SHARE = 0.2
    // ...scaled down for small samples (full weight needs about this many games)...
    private const val FULL_WEIGHT_GAMES = 20.0
    // ...and never by more than this many percentage points.
    const val MAX_NUDGE = 0.05

    /**
     * Runs every check for one side of a prop.
     * [samples] newest first; values compare against [line]: over wins when value > line, under when value < line, equal is a push.
     */
    fun analyze(
        samples: List<Sample>,
        line: Double,
        over: Boolean,
        seasonStart: LocalDate,
        tonightHome: Boolean?,
        opponentId: String?,
        opponentLabel: String,
        marketProb: Double?,
        bestPrice: Int,
        bestBook: String,
        venueLabel: String? = null,
    ): Analysis {
        val sorted = samples.sortedByDescending { it.date }
        fun check(label: String, list: List<Sample>): Check {
            var hits = 0
            var n = 0
            var pushes = 0
            for (s in list) {
                when {
                    s.value == line -> pushes++
                    (s.value > line) == over -> { hits++; n++ }
                    else -> n++
                }
            }
            return Check(label, hits, n, pushes, list.map { it.value }.average().takeIf { list.isNotEmpty() })
        }

        val season = sorted.filter { !it.date.isBefore(seasonStart) }
        val l5 = check("Last 5", sorted.take(5))
        val l10 = check("Last 10", sorted.take(10))
        val seasonCheck = check("This season", season)
        val venue = tonightHome?.let { h -> check(venueLabel ?: if (h) "At home" else "On the road", sorted.filter { it.home == h }.take(20)) }
        val h2h = opponentId?.let { o -> check("vs $opponentLabel", sorted.filter { it.opponentId == o }) }

        val weighted = listOfNotNull(
            seasonCheck to W_SEASON, l10 to W_L10, l5 to W_L5,
            venue?.let { it to W_VENUE }, h2h?.let { it to W_H2H },
        ).filter { it.first.n > 0 }
        val prior = marketProb ?: 0.5
        val statsProb = if (weighted.isEmpty()) null else
            weighted.sumOf { (c, w) -> w * (c.hits + PRIOR_GAMES * prior) / (c.n + PRIOR_GAMES) } / weighted.sumOf { it.second }

        val games = seasonCheck.n.coerceAtLeast(l10.n).toDouble()
        val final = when {
            statsProb != null && marketProb != null -> {
                val share = STATS_SHARE * (games / (games + FULL_WEIGHT_GAMES)) * 2
                marketProb + (share.coerceAtMost(STATS_SHARE) * (statsProb - marketProb)).coerceIn(-MAX_NUDGE, MAX_NUDGE)
            }
            statsProb != null -> statsProb
            marketProb != null -> marketProb
            else -> 0.5
        }.coerceIn(0.02, 0.98)

        val breakEven = Odds.implied(bestPrice)
        val ev = final * Odds.decimal(bestPrice) - 1
        val checks = listOfNotNull(l5, l10, seasonCheck, venue, h2h)
        val counted = checks.filter { it.n >= 3 }
        val passed = counted.count { (it.rate ?: 0.0) > breakEven }
        val grade = when {
            ev >= 0.04 && counted.isNotEmpty() && passed >= maxOf(2, ceil(counted.size * 0.75).toInt()).coerceAtMost(counted.size) -> Grade.A
            ev >= 0.02 && passed * 2 >= counted.size -> Grade.B
            ev > 0 -> Grade.C
            else -> Grade.PASS
        }
        return Analysis(
            over = over, line = line, checks = checks, statsProb = statsProb, marketProb = marketProb,
            finalProb = final, bestPrice = bestPrice, bestBook = bestBook, breakEven = breakEven, ev = ev,
            checksPassed = passed, checksCounted = counted.size, grade = grade,
            avgLast10 = sorted.take(10).map { it.value }.average().takeIf { sorted.isNotEmpty() },
            seasonAvg = season.map { it.value }.average().takeIf { season.isNotEmpty() },
            sampleSize = sorted.size,
        )
    }
}

data class ParlayResult(
    val legs: Int,
    val probability: Double,
    val decimal: Double,
    val american: Int,
    val ev: Double,
    val sameGameLegs: Int,
)

object Parlay {
    /**
     * Combined chance that every leg hits, treating the legs as independent, and the payout from multiplying prices.
     * Legs from the same game are often linked (a QB's yards and his receiver's yards rise together), so books price
     * same-game parlays differently and the true chance can differ from this product. [gameIds] lets the app warn about that.
     */
    fun combine(probs: List<Double>, prices: List<Int>, gameIds: List<String>): ParlayResult? {
        if (probs.isEmpty() || probs.size != prices.size) return null
        val p = probs.fold(1.0) { acc, x -> acc * x }
        val dec = prices.fold(1.0) { acc, x -> acc * Odds.decimal(x) }
        val sameGame = gameIds.groupingBy { it }.eachCount().values.filter { it > 1 }.sum()
        return ParlayResult(probs.size, p, dec, Odds.american(dec), p * dec - 1, sameGame)
    }
}
