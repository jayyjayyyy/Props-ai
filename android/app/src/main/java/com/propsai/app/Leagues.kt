package com.propsai.app

import java.time.LocalDate

/**
 * Which ESPN stat column(s) make up a prop. Each part lists names to look for (ESPN's camelCase "names" first,
 * then its short "labels"); parts are added together, so points + rebounds + assists is three parts.
 */
data class StatSpec(val parts: List<List<String>>)

data class PropMarket(val key: String, val label: String, val short: String, val stat: StatSpec)

private fun one(vararg keys: String) = StatSpec(listOf(keys.toList()))

private val PTS = listOf("points", "PTS")
private val REB = listOf("totalRebounds", "rebounds", "REB")
private val AST = listOf("assists", "AST", "A")

private val BASKETBALL = listOf(
    PropMarket("player_points", "Points", "PTS", StatSpec(listOf(PTS))),
    PropMarket("player_rebounds", "Rebounds", "REB", StatSpec(listOf(REB))),
    PropMarket("player_assists", "Assists", "AST", StatSpec(listOf(AST))),
    PropMarket("player_threes", "3-pointers made", "3PM", one("threePointFieldGoalsMade-threePointFieldGoalsAttempted", "threePointFieldGoalsMade", "3PT")),
    PropMarket("player_points_rebounds_assists", "Pts + Reb + Ast", "PRA", StatSpec(listOf(PTS, REB, AST))),
)

private val HOCKEY = listOf(
    PropMarket("player_points", "Points", "PTS", StatSpec(listOf(PTS))),
    PropMarket("player_goals", "Goals", "G", one("goals", "G")),
    PropMarket("player_assists", "Assists", "A", StatSpec(listOf(AST))),
    PropMarket("player_shots_on_goal", "Shots on goal", "SOG", one("shotsTotal", "shots", "shotsOnGoal", "S")),
)

private val FOOTBALL = listOf(
    PropMarket("player_pass_yds", "Passing yards", "PASS YDS", one("passingYards")),
    PropMarket("player_pass_tds", "Passing TDs", "PASS TD", one("passingTouchdowns")),
    PropMarket("player_rush_yds", "Rushing yards", "RUSH YDS", one("rushingYards")),
    PropMarket("player_receptions", "Receptions", "REC", one("receptions", "REC")),
    PropMarket("player_reception_yds", "Receiving yards", "REC YDS", one("receivingYards")),
)

enum class League(
    val label: String,
    val oddsKey: String,
    val espnPath: String,
    val props: List<PropMarket>,
    /** Basketball and hockey seasons run across New Year; football seasons are named for the fall they start in. */
    val seasonSpansYears: Boolean,
    val lookaheadDays: Long,
) {
    NBA("NBA", "basketball_nba", "basketball/nba", BASKETBALL, true, 2),
    NHL("NHL", "icehockey_nhl", "hockey/nhl", HOCKEY, true, 2),
    NFL("NFL", "americanfootball_nfl", "football/nfl", FOOTBALL, false, 7),
    NCAAF("CFB", "americanfootball_ncaaf", "football/college-football", FOOTBALL, false, 7),
    NCAAB("CBB", "basketball_ncaab", "basketball/mens-college-basketball", BASKETBALL, true, 2);

    /** ESPN's season number for the season in progress (2026-27 NBA is 2027; the 2026 NFL season is 2026). */
    fun currentSeason(today: LocalDate): Int =
        if (seasonSpansYears) (if (today.monthValue >= 8) today.year + 1 else today.year)
        else (if (today.monthValue >= 3) today.year else today.year - 1)

    /** First day counted as "this season" for the season check. */
    fun seasonStart(today: LocalDate): LocalDate {
        val s = currentSeason(today)
        return if (seasonSpansYears) LocalDate.of(s - 1, 9, 1) else LocalDate.of(s, 8, 1)
    }
}
