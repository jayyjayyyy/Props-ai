package com.propsai.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

class ModelTest {
    private val eps = 1e-3

    @Test fun impliedAndDecimal() {
        assertEquals(0.5238, Odds.implied(-110), eps)
        assertEquals(0.4, Odds.implied(150), eps)
        assertEquals(1.9091, Odds.decimal(-110), eps)
        assertEquals(2.5, Odds.decimal(150), eps)
        assertEquals(150, Odds.american(2.5))
        assertEquals(-110, Odds.american(1.9091))
    }

    @Test fun noVigSplitsEvenMarketInHalf() {
        assertEquals(0.5, Odds.noVig(-110, -110), eps)
        // -150 / +130: 60% vs 43.5% raw. The power method leaves more of the cut on the longshot,
        // so the favorite's fair chance (58.4%) is a bit above the even split (58.0%).
        assertEquals(0.584, Odds.noVig(-150, 130), eps)
    }

    private fun games(vararg v: Double, home: Boolean = true, opp: String = "1"): List<Sample> {
        val today = LocalDate.of(2026, 12, 9)
        return v.mapIndexed { i, x -> Sample(today.minusDays(i.toLong() * 2), home, opp, x) }
    }

    @Test fun hitRatesPushesAndSides() {
        val s = games(30.0, 20.0, 25.5, 26.0, 28.0)
        val over = Model.analyze(s, 25.5, true, LocalDate.of(2026, 10, 1), true, "1", "LAL", 0.5, -110, "fanduel")
        val l5 = over.checks.first { it.label == "Last 5" }
        assertEquals(3, l5.hits)
        assertEquals(4, l5.n)
        assertEquals(1, l5.pushes)
        val under = Model.analyze(s, 25.5, false, LocalDate.of(2026, 10, 1), true, "1", "LAL", 0.5, -110, "fanduel")
        assertEquals(1, under.checks.first { it.label == "Last 5" }.hits)
    }

    @Test fun strongOverGetsGoodGradeAndPositiveEv() {
        val s = games(*DoubleArray(15) { 30.0 })
        val a = Model.analyze(s, 25.5, true, LocalDate.of(2026, 10, 1), true, "1", "LAL", 0.55, -110, "dk")
        assertNotNull(a.statsProb)
        // Perfect recent stats can only nudge the market's 55% up by the cap.
        assertEquals(0.55 + Model.MAX_NUDGE, a.finalProb, eps)
        assertTrue(a.ev > 0.04)
        assertEquals(Grade.A, a.grade)
    }

    @Test fun statsNeverRunAwayFromTheMarket() {
        // 4 straight unders can't turn a 45% market price into a huge edge.
        val s = games(1.0, 2.0, 1.0, 2.0)
        val a = Model.analyze(s, 3.5, false, LocalDate.of(2026, 10, 1), true, "1", "LAL", 0.45, 115, "mgm")
        assertTrue(a.finalProb <= 0.45 + Model.MAX_NUDGE + eps)
        assertTrue(a.ev < 0.10)
    }

    @Test fun weakSideIsPass() {
        val s = games(*DoubleArray(15) { 10.0 })
        val a = Model.analyze(s, 25.5, true, LocalDate.of(2026, 10, 1), true, "1", "LAL", 0.45, -110, "dk")
        assertEquals(Grade.PASS, a.grade)
        assertTrue(a.ev < 0)
    }

    @Test fun noStatsFallsBackToMarket() {
        val a = Model.analyze(emptyList(), 25.5, true, LocalDate.of(2026, 10, 1), null, null, "", 0.52, -110, "dk")
        assertEquals(0.52, a.finalProb, eps)
    }

    @Test fun seasonFilterAndVenue() {
        val old = Sample(LocalDate.of(2026, 3, 1), false, "9", 40.0)
        val s = games(30.0, 30.0) + old
        val a = Model.analyze(s, 25.5, true, LocalDate.of(2026, 10, 1), false, "9", "BOS", null, -110, "dk")
        assertEquals(2, a.checks.first { it.label == "This season" }.n)
        assertEquals(1, a.checks.first { it.label == "On the road" }.n)
        assertEquals(1, a.checks.first { it.label == "vs BOS" }.n)
    }

    @Test fun parlayMath() {
        val r = Parlay.combine(listOf(0.6, 0.5), listOf(-110, 100), listOf("g1", "g1"))!!
        assertEquals(0.30, r.probability, eps)
        assertEquals(1.9091 * 2.0, r.decimal, eps)
        assertEquals(2, r.sameGameLegs)
        assertEquals(0.30 * 3.8182 - 1, r.ev, eps)
    }
}
