package com.propsai.app

import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import java.time.LocalDate
import java.time.ZoneId

enum class Kind { PLAYER, TEAM }

/** One sportsbook's prices for both sides of a prop at the main line. */
data class BookPrice(val book: String, val sideA: Int?, val sideB: Int?)

/** A fully checked prop. [pick] is the side with the better expected value; [other] is the opposite side. */
data class PropPick(
    val id: String,
    val game: Game,
    val kind: Kind,
    val subject: String,
    val teamAbbr: String,
    val market: String,
    val pickLabel: String,
    val pick: Analysis,
    val otherLabel: String,
    val other: Analysis,
    val books: List<BookPrice>,
    val sideNames: Pair<String, String>,
    val note: String?,
)

data class GameReport(val game: Game, val players: List<PropPick>, val teams: List<PropPick>, val warnings: List<String>)

object Engine {
    private val Eastern = ZoneId.of("America/New_York")

    suspend fun analyze(game: Game, key: String, progress: (String) -> Unit): GameReport = coroutineScope {
        val league = game.league
        val today = LocalDate.now(Eastern)
        val cur = league.currentSeason(today)
        val seasonStart = league.seasonStart(today)
        val warnings = mutableListOf<String>()

        progress("Matching teams…")
        val teams = runCatching { Espn.teams(league) }.getOrDefault(emptyList())
        val homeT = Names.team(game.home, teams)
        val awayT = Names.team(game.away, teams)
        if (homeT == null || awayT == null) warnings += "Couldn't match a team to ESPN, so some checks are market-only."

        progress("Pulling odds…")
        val propQuotes = OddsApi.odds(game, key, league.props.map { it.key })
        val teamQuotes = OddsApi.odds(game, key, listOf("h2h", "spreads", "totals"))
        val ttQuotes = runCatching { OddsApi.odds(game, key, listOf("team_totals")) }.getOrDefault(emptyList())

        progress("Loading rosters…")
        val rosters = listOfNotNull(homeT?.let { it to true }, awayT?.let { it to false }).map { (t, isHome) ->
            async { Triple(t, isHome, runCatching { Espn.roster(league, t.id) }.getOrDefault(emptyList())) }
        }.awaitAll()

        // ----- Player props -----
        val gate = Semaphore(6)
        val byPlayer = propQuotes.groupBy { it.description }.filterKeys { it.isNotBlank() }
        progress("Checking ${byPlayer.size} players…")
        val logs = byPlayer.keys.map { name ->
            async {
                val match = rosters.firstNotNullOfOrNull { (t, isHome, r) -> Names.player(name, r)?.let { Triple(it, t, isHome) } }
                val games = if (match == null) emptyList() else gate.withPermit {
                    val a = async { Espn.gameLog(league, match.first.id, cur) }
                    val b = async { Espn.gameLog(league, match.first.id, cur - 1) }
                    (a.await() + b.await()).distinctBy { it.eventId }
                }
                name to (match to games)
            }
        }.awaitAll().toMap()

        val players = mutableListOf<PropPick>()
        for ((name, quotes) in byPlayer) {
            val (match, games) = logs[name] ?: continue
            val team = match?.second
            val isHome = match?.third
            val opp = if (isHome == null) null else if (isHome) awayT else homeT
            for ((marketKey, mq) in quotes.groupBy { it.market }) {
                val pm = league.props.firstOrNull { it.key == marketKey } ?: continue
                val line = mainLine(mq.filter { it.name == "Over" || it.name == "Under" }) ?: continue
                val samples = games.mapNotNull { g -> Espn.statValue(g, pm.stat)?.let { Sample(g.date, g.home, g.opponentId, it) } }
                val note = when {
                    match == null -> "Couldn't find this player on ESPN, so this is the market price only."
                    samples.isEmpty() -> "No games with this stat on ESPN yet, so this is the market price only."
                    else -> null
                }
                buildOverUnder(
                    id = "${game.id}|$name|$marketKey", game = game, kind = Kind.PLAYER, subject = name,
                    teamAbbr = team?.abbreviation.orEmpty(), market = pm.label, quotes = mq, line = line,
                    samples = samples, seasonStart = seasonStart, tonightHome = isHome, opp = opp, note = note,
                )?.let { players += it }
            }
        }

        // ----- Team props -----
        progress("Checking team results…")
        val results = listOfNotNull(homeT, awayT).map { t ->
            async { t.id to (Espn.results(league, t.id, cur) + Espn.results(league, t.id, cur - 1)) }
        }.awaitAll().toMap()
        val homeGames = homeT?.let { results[it.id] }.orEmpty()
        val awayGames = awayT?.let { results[it.id] }.orEmpty()
        val teamsOut = mutableListOf<PropPick>()

        moneyline(game, teamQuotes.filter { it.market == "h2h" }, homeT, awayT, homeGames, awayGames, seasonStart)?.let { teamsOut += it }
        spread(game, teamQuotes.filter { it.market == "spreads" }, homeT, awayT, homeGames, awayGames, seasonStart)?.let { teamsOut += it }
        gameTotal(game, teamQuotes.filter { it.market == "totals" }, homeT, awayT, homeGames, awayGames, seasonStart)?.let { teamsOut += it }
        for ((teamName, q) in ttQuotes.filter { it.market == "team_totals" }.groupBy { it.description }) {
            val isHome = teamName == game.home
            val t = if (isHome) homeT else awayT
            val opp = if (isHome) awayT else homeT
            val line = mainLine(q) ?: continue
            val g = if (isHome) homeGames else awayGames
            buildOverUnder(
                id = "${game.id}|tt|$teamName", game = game, kind = Kind.TEAM, subject = teamName,
                teamAbbr = t?.abbreviation.orEmpty(), market = "Team total", quotes = q, line = line,
                samples = g.map { Sample(it.date, it.home, it.opponentId, it.score.toDouble()) },
                seasonStart = seasonStart, tonightHome = isHome, opp = opp, note = null,
            )?.let { teamsOut += it }
        }

        val order = compareBy<PropPick> { it.pick.grade.ordinal }.thenByDescending { it.pick.ev }
        GameReport(game, players.sortedWith(order), teamsOut.sortedWith(order), warnings)
    }

    /** The line most books are using. */
    private fun mainLine(q: List<Quote>): Double? =
        q.mapNotNull { it.point }.groupingBy { it }.eachCount().maxWithOrNull(compareBy<Map.Entry<Double, Int>> { it.value }.thenBy { -it.key })?.key

    private fun bestOf(q: List<Quote>): Quote? = q.maxByOrNull { Odds.decimal(it.price) }

    /** How much each book counts toward the fair price: sharp books set the most accurate lines. */
    private fun weight(book: String): Double {
        val b = book.lowercase()
        return when {
            "pinnacle" in b -> 3.0
            "lowvig" in b || "betonline" in b -> 1.5
            else -> 1.0
        }
    }

    /**
     * Fair chance of side A: each book that prices both sides, with its cut removed, weighted toward sharp books.
     * [exclude] leaves one book out, so the book offering the best price is judged against the others
     * (otherwise an off-market book helps vouch for its own price).
     */
    private fun consensus(a: List<Quote>, b: List<Quote>, exclude: String? = null): Double? {
        val fair = a.filter { it.book != exclude }.mapNotNull { qa ->
            b.firstOrNull { it.book == qa.book }?.let { Odds.noVig(qa.price, it.price) to weight(qa.book) }
        }
        if (fair.isEmpty() || (exclude != null && fair.size < 2)) return if (exclude != null) consensus(a, b) else null
        return fair.sumOf { it.first * it.second } / fair.sumOf { it.second }
    }

    private fun books(a: List<Quote>, b: List<Quote>): List<BookPrice> =
        (a.map { it.book } + b.map { it.book }).distinct().map { bk ->
            BookPrice(bk, a.firstOrNull { it.book == bk }?.price, b.firstOrNull { it.book == bk }?.price)
        }

    private fun fmt(x: Double) = if (x % 1.0 == 0.0) x.toInt().toString() else x.toString()

    private fun buildOverUnder(
        id: String, game: Game, kind: Kind, subject: String, teamAbbr: String, market: String,
        quotes: List<Quote>, line: Double, samples: List<Sample>, seasonStart: LocalDate,
        tonightHome: Boolean?, opp: Team?, note: String?, venueLabel: String? = null, oppIdOverride: String? = null,
    ): PropPick? {
        val overs = quotes.filter { it.name == "Over" && it.point == line }
        val unders = quotes.filter { it.name == "Under" && it.point == line }
        val bo = bestOf(overs)
        val bu = bestOf(unders)
        if (bo == null && bu == null) return null
        val oppId = oppIdOverride ?: opp?.id
        val oppLabel = opp?.abbreviation?.ifBlank { null } ?: "opponent"
        fun run(over: Boolean, best: Quote): Analysis {
            val pOver = consensus(overs, unders, exclude = best.book)
            return Model.analyze(
                samples, line, over, seasonStart, tonightHome, oppId, oppLabel,
                pOver?.let { if (over) it else 1 - it }, best.price, best.book, venueLabel,
            )
        }
        val o = bo?.let { run(true, it) }
        val u = bu?.let { run(false, it) }
        val overFirst = u == null || (o != null && o.ev >= u.ev)
        val pick = (if (overFirst) o else u)!!
        val other = (if (overFirst) u else o) ?: pick
        val oLabel = "Over ${fmt(line)}"
        val uLabel = "Under ${fmt(line)}"
        return PropPick(
            id, game, kind, subject, teamAbbr, market,
            if (overFirst) oLabel else uLabel, pick, if (overFirst) uLabel else oLabel, other,
            books(overs, unders), "Over" to "Under", note,
        )
    }

    private fun teamSamples(g: List<TeamGame>, value: (TeamGame) -> Double) = g.map { Sample(it.date, it.home, it.opponentId, value(it)) }

    private fun moneyline(
        game: Game, q: List<Quote>, homeT: Team?, awayT: Team?, homeGames: List<TeamGame>, awayGames: List<TeamGame>, seasonStart: LocalDate,
    ): PropPick? {
        val hq = q.filter { it.name == game.home }
        val aq = q.filter { it.name == game.away }
        val bh = bestOf(hq) ?: return null
        val ba = bestOf(aq) ?: return null
        // A win means the margin is above 0.
        val h = Model.analyze(teamSamples(homeGames) { (it.score - it.oppScore).toDouble() }, 0.0, true, seasonStart, true, awayT?.id, awayT?.abbreviation ?: "opp", consensus(hq, aq, bh.book), bh.price, bh.book)
        val a = Model.analyze(teamSamples(awayGames) { (it.score - it.oppScore).toDouble() }, 0.0, true, seasonStart, false, homeT?.id, homeT?.abbreviation ?: "opp", consensus(hq, aq, ba.book)?.let { 1 - it }, ba.price, ba.book)
        val homeFirst = h.ev >= a.ev
        return PropPick(
            "${game.id}|ml", game, Kind.TEAM, "${game.away} @ ${game.home}", "", "Moneyline",
            (if (homeFirst) game.home else game.away) + " to win", if (homeFirst) h else a,
            (if (homeFirst) game.away else game.home) + " to win", if (homeFirst) a else h,
            books(hq, aq), game.home to game.away, "Win rate checks use each team's own results.",
        )
    }

    private fun spread(
        game: Game, q: List<Quote>, homeT: Team?, awayT: Team?, homeGames: List<TeamGame>, awayGames: List<TeamGame>, seasonStart: LocalDate,
    ): PropPick? {
        val homePoint = mainLine(q.filter { it.name == game.home }) ?: return null
        val hq = q.filter { it.name == game.home && it.point == homePoint }
        val aq = q.filter { it.name == game.away && it.point == -homePoint }
        val bh = bestOf(hq) ?: return null
        val ba = bestOf(aq) ?: return null
        // Covering means margin + spread > 0, so compare the margin against minus the spread.
        val h = Model.analyze(teamSamples(homeGames) { (it.score - it.oppScore).toDouble() }, -homePoint, true, seasonStart, true, awayT?.id, awayT?.abbreviation ?: "opp", consensus(hq, aq, bh.book), bh.price, bh.book)
        val a = Model.analyze(teamSamples(awayGames) { (it.score - it.oppScore).toDouble() }, homePoint, true, seasonStart, false, homeT?.id, homeT?.abbreviation ?: "opp", consensus(hq, aq, ba.book)?.let { 1 - it }, ba.price, ba.book)
        fun sp(p: Double) = (if (p > 0) "+" else "") + fmt(p)
        val homeFirst = h.ev >= a.ev
        return PropPick(
            "${game.id}|spread", game, Kind.TEAM, "${game.away} @ ${game.home}", "", "Spread",
            if (homeFirst) "${game.home} ${sp(homePoint)}" else "${game.away} ${sp(-homePoint)}", if (homeFirst) h else a,
            if (homeFirst) "${game.away} ${sp(-homePoint)}" else "${game.home} ${sp(homePoint)}", if (homeFirst) a else h,
            books(hq, aq), game.home to game.away,
            "Cover checks use final margins against tonight's spread, not the spread each past game had.",
        )
    }

    private fun gameTotal(
        game: Game, q: List<Quote>, homeT: Team?, awayT: Team?, homeGames: List<TeamGame>, awayGames: List<TeamGame>, seasonStart: LocalDate,
    ): PropPick? {
        val line = mainLine(q) ?: return null
        // Both teams' games count. For the venue check, "home" means the home team at home or the away team on the road,
        // and head-to-head games are counted once.
        val h2h = "h2h"
        val samples = homeGames.map { Sample(it.date, it.home, if (it.opponentId == awayT?.id) h2h else it.opponentId, (it.score + it.oppScore).toDouble()) } +
            awayGames.filter { it.opponentId != homeT?.id }.map { Sample(it.date, !it.home, it.opponentId, (it.score + it.oppScore).toDouble()) }
        val label = listOf(homeT?.abbreviation, awayT?.abbreviation).all { !it.isNullOrBlank() }
        return buildOverUnder(
            "${game.id}|total", game, Kind.TEAM, "${game.away} @ ${game.home}", "", "Game total", q, line,
            samples, seasonStart, true, awayT, "Checks combine both teams' recent games.",
            venueLabel = if (label) "${homeT!!.abbreviation} home / ${awayT!!.abbreviation} road" else "Tonight's venues",
            oppIdOverride = h2h,
        )
    }
}
