package dev.olympuslabs.tokenusage

import java.io.File
import java.time.ZoneId
import java.time.ZoneOffset
import org.json.JSONException
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

private const val SECOND = 1000L
private const val MINUTE = 60 * SECOND
private const val HOUR = 60 * MINUTE
private const val DAY = 24 * HOUR
private const val NOW = 1_798_344_000L * SECOND
private val NOT_FINITE = listOf("NaN", "Infinity", "-Infinity", "1e999")

class UsageTest {
    private fun limit(windowMinutes: Int, percent: Double, resetsAt: Long? = null) =
        """{"window_minutes": $windowMinutes, "percent": $percent, "resets_at": ${resetsAt?.div(SECOND)}}"""

    private fun reading(vararg limits: String, readAt: Long = NOW) =
        """{"read_at": ${readAt / SECOND}, "limits": [${limits.joinToString()}]}"""

    private fun failed(kind: String, nextTryAt: Long) =
        """{"failure": {"kind": "$kind", "reason": "No answer"}, "next_try_at": ${nextTryAt / SECOND}}"""

    private fun usage(resetsAt: Long? = null, readAt: Long? = null, failure: Failure? = null, nextTryAt: Long? = null) =
        Usage(readAt, listOf(Limit(300, 50, resetsAt)), failure, nextTryAt)

    private fun amount(value: String, unit: String = "USD") = """{"value": "$value", "unit": "$unit"}"""

    private fun withCredits(provider: String, credits: String, limit: String = limit(10080, 100.0)) =
        """{"$provider": {"read_at": ${NOW / SECOND}, "limits": [$limit], "credits": $credits}}"""

    private fun withPercent(value: String) =
        """{"claude": ${reading("""{"window_minutes": 300, "percent": "$value"}""", limit(10080, 7.0))}}"""

    private fun creditLine(message: String) = parse(message).values.single().creditLine

    @Test
    fun barsMatchTheMessage() {
        val message = """{
            "claude": ${reading(limit(10080, 31.4, NOW + DAY), limit(300, 42.5, NOW + HOUR))},
            "codex": ${reading(limit(10080, 7.0))}
        }"""
        val usages = parse(message)
        assertEquals(listOf(Limit(300, 43, NOW + HOUR), Limit(10080, 31, NOW + DAY)), usages.getValue("claude").limits)
        assertEquals(listOf(Limit(10080, 7, null)), usages.getValue("codex").limits)
        assertEquals(NOW, usages.getValue("claude").readAt)
        assertNull(usages.getValue("claude").failure)
    }

    @Test
    fun aPercentStaysBetween0And100() {
        val limits = parse("""{"codex": ${reading(limit(300, -1.0), limit(10080, 104.2))}}""").getValue("codex").limits
        assertEquals(listOf(0, 100), limits.map { it.percent })
    }

    @Test
    fun unknownProvidersFieldsAndWindowsAreIgnored() {
        val message = """{"other": 1, "claude": {"read_at": 1, "new": {}, "limits": [${limit(60, 5.0)}, ${limit(300, 6.0)}]}}"""
        assertEquals(mapOf("claude" to Usage(SECOND, listOf(Limit(300, 6, null)), null, null)), parse(message))
    }

    @Test
    fun aMissingLimitLosesItsBarAndGetsItBack() {
        val both = """{"codex": ${reading(limit(300, 5.0), limit(10080, 7.0))}}"""
        val one = """{"codex": ${reading(limit(10080, 8.0))}}"""
        val without = merge(both, one)
        assertEquals(listOf(10080), parse(without).getValue("codex").limits.map { it.windowMinutes })
        assertEquals(listOf(300, 10080), parse(merge(without, both)).getValue("codex").limits.map { it.windowMinutes })
    }

    @Test
    fun aFailureWithoutNumbersKeepsTheLastOnes() {
        val good = """{"claude": ${reading(limit(300, 42.0, NOW + HOUR), readAt = NOW - MINUTE)}}"""
        val failure = """{"claude": ${failed("rate_limited", NOW + 5 * MINUTE)}}"""
        val usage = parse(merge(good, failure)).getValue("claude")
        assertEquals(NOW - MINUTE, usage.readAt)
        assertEquals(listOf(Limit(300, 42, NOW + HOUR)), usage.limits)
        assertEquals(Failure("rate_limited", "No answer"), usage.failure)
        assertEquals(NOW + 5 * MINUTE, usage.nextTryAt)
    }

    @Test
    fun aGoodReadingEndsAFailure() {
        val failure = """{"claude": ${failed("login", NOW)}}"""
        val usage = parse(merge(failure, """{"claude": ${reading(limit(300, 1.0))}}""")).getValue("claude")
        assertNull(usage.failure)
        assertNull(usage.nextTryAt)
    }

    @Test
    fun aFailureWithNoNumbersAnywhereHasNoBars() {
        val usage = parse(merge(null, """{"codex": ${failed("login", NOW)}}""")).getValue("codex")
        assertNull(usage.readAt)
        assertTrue(usage.limits.isEmpty())
        assertEquals("login", usage.failure?.kind)
    }

    @Test
    fun numbersWithoutATimeAreNotShown() {
        val message = """{"claude": {"limits": [${limit(300, 42.0)}]}}"""
        assertTrue(parse(message).getValue("claude").limits.isEmpty())
    }

    @Test
    fun aFailedProviderDoesNotStopTheOther() {
        val before = """{"claude": ${reading(limit(300, 1.0))}, "codex": ${reading(limit(300, 2.0))}}"""
        val after = """{"claude": ${failed("unavailable", NOW)}, "codex": ${reading(limit(300, 3.0))}}"""
        val usages = parse(merge(before, after))
        assertEquals(1, usages.getValue("claude").limits.single().percent)
        assertEquals(3, usages.getValue("codex").limits.single().percent)
    }

    @Test
    fun aProviderThatIsNotInTheMessageStays() {
        val before = """{"claude": ${reading(limit(300, 1.0))}, "codex": ${reading(limit(300, 2.0))}}"""
        val usages = parse(merge(before, """{"codex": ${reading(limit(300, 3.0))}}"""))
        assertEquals(listOf(1, 3), usages.values.map { it.limits.single().percent })
    }

    @Test
    fun aMessageThatCannotBeReadIsRefused() {
        val unreadable = listOf(
            "",
            "[]",
            """{"claude": 1}""",
            """{"claude": {"read_at": 1}}""",
            """{"claude": {"read_at": "soon", "limits": []}}""",
            """{"claude": {"read_at": 1, "limits": [{"window_minutes": 300}]}}""",
            withCredits("claude", """{"left": ${amount("much")}}"""),
            withCredits("codex", """{"left": {"value": "1250"}}"""),
        )
        for (message in unreadable) {
            assertThrows(message, JSONException::class.java) { merge(null, message) }
        }
    }

    @Test
    fun aCreditAmountThatIsNotAFiniteNumberIsRefusedAtAnyPercent() {
        for (value in NOT_FINITE + "much") {
            for (name in listOf("left", "total", "spent", "cap")) {
                for (percent in listOf(42.0, 100.0)) {
                    val message = withCredits("claude", """{"$name": ${amount(value)}}""", limit(10080, percent))
                    assertThrows("$name $value $percent", JSONException::class.java) { merge(null, message) }
                }
            }
        }
    }

    @Test
    fun aPercentThatIsNotAFiniteNumberIsRefused() {
        for (value in NOT_FINITE) {
            assertThrows(value, JSONException::class.java) { merge(null, withPercent(value)) }
        }
    }

    @Test
    fun aSavedPercentThatIsNotAFiniteNumberLosesOnlyItsBar() {
        for (value in NOT_FINITE) {
            for (message in listOf(withPercent(value), merge(withPercent(value), """{"claude": ${failed("login", NOW)}}"""))) {
                assertEquals(value, listOf(Limit(10080, 7, null)), parse(message).getValue("claude").limits)
            }
        }
    }

    @Test
    fun savedCreditsThatCannotBeReadLoseOnlyTheirLine() {
        val codex = withCredits("codex", """{"left": ${amount("1250", "credits")}}""")
        for (left in listOf("""{"value": "34.94"}""", amount("NaN"), amount("much"))) {
            val saved = withCredits("claude", """{"left": $left}""").dropLast(1) + ", " + codex.drop(1)
            assertThrows(left, JSONException::class.java) { merge(null, saved) }
            for (message in listOf(saved, merge(saved, """{"claude": ${failed("login", NOW)}}"""))) {
                val usages = parse(message)
                assertNull(left, usages.getValue("claude").creditLine)
                assertEquals(left, listOf(Limit(10080, 100, null)), usages.getValue("claude").limits)
                assertEquals(left, "1,250 credits left", usages.getValue("codex").creditLine?.text)
            }
        }
    }

    @Test
    fun aClaudeBalanceWithATotalHasABar() {
        val credits = """{"spent": ${amount("65.06")}, "cap": ${amount("200.00")}, "left": ${amount("34.94")}, "total": ${amount("100.00")}}"""
        assertEquals(CreditLine("65% ($34.94 left of $100.00)", 65, "$34.94 left"), creditLine(withCredits("claude", credits)))
    }

    @Test
    fun aClaudeBalanceWithoutATotalHasNoBar() {
        val credits = """{"spent": ${amount("65.06")}, "cap": ${amount("200.00")}, "left": ${amount("34.94")}}"""
        assertEquals(CreditLine("$34.94 left"), creditLine(withCredits("claude", credits)))
    }

    @Test
    fun aClaudeBalanceThatCouldNotBeReadShowsTheAmountSpent() {
        val credits = """{"spent": ${amount("65.06")}, "cap": ${amount("200.00")}, "failure": {"kind": "login", "reason": "No answer"}}"""
        assertEquals(CreditLine("$65.06 spent"), creditLine(withCredits("claude", credits)))
    }

    @Test
    fun codexCreditsWithoutACapHaveNoBar() {
        val credits = """{"left": ${amount("1250", "credits")}}"""
        assertEquals(CreditLine("1,250 credits left"), creditLine(withCredits("codex", credits)))
    }

    @Test
    fun aCodexSpendingCapAddsABar() {
        val credits = """{"left": ${amount("1250", "credits")}, "spent": ${amount("8000", "credits")}, "cap": ${amount("25000", "credits")}}"""
        assertEquals(CreditLine("1,250 credits left", 32), creditLine(withCredits("codex", credits)))
    }

    @Test
    fun aTotalOrACapOfZeroHasNoBar() {
        for (spent in listOf("0", "12.34")) {
            val credits = """{"left": ${amount("1250", "credits")}, "spent": ${amount(spent)}, "cap": ${amount("0")}}"""
            assertEquals(CreditLine("1,250 credits left"), creditLine(withCredits("codex", credits)))
        }
        for (left in listOf("0.00", "34.94")) {
            val credits = """{"left": ${amount(left)}, "total": ${amount("0.00")}}"""
            assertEquals(CreditLine("$$left left"), creditLine(withCredits("claude", credits)))
        }
    }

    @Test
    fun theLargestAmountsStillGiveTheRightBar() {
        val codex = """{"left": ${amount("1", "credits")}, "spent": ${amount("4e307")}, "cap": ${amount("1.6e308")}}"""
        val claude = """{"left": ${amount("1.2e308")}, "total": ${amount("1.6e308")}}"""
        assertEquals(25, creditLine(withCredits("codex", codex))?.percent)
        assertEquals(25, creditLine(withCredits("claude", claude))?.percent)
    }

    @Test
    fun creditsWithNothingToShowHaveNoLine() {
        val spending = """{"spent": ${amount("12.34")}, "cap": ${amount("50")}}"""
        for (credits in listOf("null", "{}", """{"unlimited": true}""", """{"left": ${amount("0", "credits")}}""", spending)) {
            assertNull(credits, creditLine(withCredits("codex", credits)))
        }
        assertNull(creditLine(withCredits("claude", """{"failure": {"kind": "login", "reason": "No answer"}}""")))
    }

    @Test
    fun aCreditLineNeedsAFullLimit() {
        val credits = """{"left": ${amount("34.94")}}"""
        assertNull(creditLine(withCredits("claude", credits, "${limit(300, 99.0)}, ${limit(10080, 62.0)}")))
        assertNull(creditLine(withCredits("claude", credits, "${limit(60, 100.0)}, ${limit(10080, 62.0)}")))
        assertEquals(CreditLine("$34.94 left"), creditLine(withCredits("claude", credits, "${limit(300, 100.0)}, ${limit(10080, 62.0)}")))
    }

    @Test
    fun amountsAreGroupedAndNameTheirUnit() {
        assertEquals("$1,234.50 left", creditLine(withCredits("claude", """{"left": ${amount("1234.5")}}"""))?.text)
        assertEquals("34.90 EUR left", creditLine(withCredits("claude", """{"left": ${amount("34.90", "EUR")}}"""))?.text)
        assertEquals("1,250.5 credits left", creditLine(withCredits("codex", """{"left": ${amount("1250.5000000000", "credits")}}"""))?.text)
    }

    @Test
    fun aFailureKeepsTheCreditLineAndAReadingWithoutCreditsEndsIt() {
        val good = withCredits("claude", """{"left": ${amount("34.94")}}""")
        val failure = merge(good, """{"claude": ${failed("rate_limited", NOW)}}""")
        assertEquals(CreditLine("$34.94 left"), creditLine(failure))
        assertNull(creditLine(merge(failure, """{"claude": ${reading(limit(10080, 100.0))}}""")))
    }

    @Test
    fun aReadingIsOldAfter12Minutes() {
        assertFalse(isOld(NOW - 12 * MINUTE, NOW))
        assertTrue(isOld(NOW - 12 * MINUTE - 1, NOW))
    }

    @Test
    fun theTimeLeftHasDaysAndHoursOrHoursAndMinutes() {
        val shown = mapOf(
            5 * DAY + 5 * HOUR + 59 * MINUTE to "5d 5h",
            DAY to "1d 0h",
            DAY - 1 to "23h 55m",
            4 * HOUR + 39 * MINUTE to "4h 35m",
            HOUR to "1h 0m",
            HOUR - 1 to "55m",
            5 * MINUTE to "5m",
            5 * MINUTE - 1 to "<5m",
            1L to "<5m",
            0L to null,
            -DAY to null,
        )
        for ((left, text) in shown) assertEquals(text, timeLeft(NOW + left, NOW))
    }

    @Test
    fun aClockTimeNamesTheDayOnlyWhenItIsNotToday() {
        val auckland = ZoneId.of("Pacific/Auckland")
        assertEquals("04:00", clockSeenAt(NOW, NOW, ZoneOffset.UTC, is24Hour = true))
        assertEquals("4:00 AM", clockSeenAt(NOW, NOW, ZoneOffset.UTC, is24Hour = false))
        assertEquals("Sat 11:59 PM", clockSeenAt(NOW, NOW - 4 * HOUR - MINUTE, ZoneOffset.UTC, is24Hour = false))
        assertEquals("12:59 PM", clockSeenAt(NOW, NOW - 4 * HOUR - MINUTE, auckland, is24Hour = false))
    }

    @Test
    fun theNextChangeIsTheEarliestOne() {
        val failure = Failure("login", "No answer")
        fun next(vararg usages: Usage) = nextChangeAt(usages.toList(), NOW, ZoneOffset.UTC)
        assertEquals(NOW + 2 * MINUTE + 1, next(usage(NOW + 3 * HOUR + 2 * MINUTE), usage(NOW + 4 * MINUTE)))
        assertEquals(NOW + 4 * MINUTE, next(usage(NOW + 4 * MINUTE)))
        assertEquals(NOW + 12 * MINUTE + 1, next(usage(NOW + 2 * DAY + 30 * MINUTE, readAt = NOW)))
        assertEquals(NOW + MINUTE, next(usage(NOW + 4 * MINUTE, failure = failure, nextTryAt = NOW + MINUTE)))
        assertEquals(NOW + 20 * HOUR, next(usage(readAt = NOW - HOUR)))
        assertNull(next(usage(NOW - HOUR, nextTryAt = NOW + MINUTE)))
    }

    @Test
    fun everyTimeLeftChangesExactlyAtTheNextChange() {
        for (left in listOf(3 * DAY + 90 * MINUTE, DAY + MINUTE, DAY, HOUR + 7 * MINUTE, 5 * MINUTE, 3 * MINUTE)) {
            val until = NOW + left
            val change = nextChangeAt(listOf(usage(until)), NOW, ZoneOffset.UTC)!!
            assertEquals(timeLeft(until, NOW), timeLeft(until, change - 1))
            assertNotEquals(timeLeft(until, NOW), timeLeft(until, change))
        }
    }

    @Test
    fun theFullestLimitIsTheOneClosestTo100() {
        assertEquals(10080, parse("""{"claude": ${reading(limit(300, 5.0), limit(10080, 7.0))}}""").getValue("claude").fullest?.windowMinutes)
        assertEquals(300, parse("""{"claude": ${reading(limit(300, 7.0), limit(10080, 7.0))}}""").getValue("claude").fullest?.windowMinutes)
        assertNull(parse("""{"claude": ${failed("login", NOW)}}""").getValue("claude").fullest)
    }

    private fun withPlanAndHistory(history: String) =
        """{"codex": {"read_at": 1, "plan": "Plus", "limits": [{"window_minutes": 10080, "percent": 7.0, "history": $history}]}}"""

    @Test
    fun thePlanAndTheHistoryAreRead() {
        val codex = parse(merge(null, withPlanAndHistory("""{"start": 60, "step_minutes": 120, "percents": [0, 1.5, null, 104]}"""))).getValue("codex")
        assertEquals("Plus", codex.plan)
        assertEquals(History(MINUTE, 2 * HOUR, listOf(0f, 1.5f, null, 100f)), codex.limits.single().history)
        val without = parse("""{"codex": ${reading(limit(10080, 7.0))}}""").getValue("codex")
        assertNull(without.plan)
        assertNull(without.limits.single().history)
    }

    @Test
    fun aSavedHistoryThatCannotBeReadLosesOnlyTheGraph() {
        fun history(start: Long = 60, step: Long = 120, percents: String = "[1]") =
            """{"start": $start, "step_minutes": $step, "percents": $percents}"""
        val farthest = Long.MAX_VALUE / SECOND
        val unreadable = listOf("1", """["much"]""", """["NaN"]""").map { history(percents = it) } +
            listOf(-1, -farthest, farthest - 7 * DAY / SECOND, Long.MAX_VALUE).map { history(start = it) } +
            listOf(-120, 0, 10081, Long.MAX_VALUE).map { history(step = it) }
        for (history in unreadable) {
            val message = withPlanAndHistory(history)
            assertThrows(history, JSONException::class.java) { merge(null, message) }
            assertEquals(history, listOf(Limit(10080, 7, null)), parse(message).getValue("codex").limits)
        }
    }

    private fun withFiveHour(fiveHour: String) =
        withPlanAndHistory("""{"start": 36000, "step_minutes": 120, "percents": [1], "five_hour": $fiveHour}""")

    private fun fiveHour(windows: String) = parse(merge(null, withFiveHour(windows))).getValue("codex").limits.single().history?.fiveHour

    @Test
    fun theFiveHourWindowsAreRead() {
        val windows = listOf(
            History(5 * HOUR, HOUR, listOf(null, 40.5f)),
            History(10 * HOUR + 90 * MINUTE, HOUR, listOf(3f, null, null, 7f, 100f)),
        )
        assertEquals(windows, fiveHour("[[-300, 0, 40.5], [90, 3, 0, null, 7, 104]]"))
        assertEquals(emptyList<History>(), fiveHour("[]"))
        assertEquals(emptyList<History>(), fiveHour("null"))
    }

    @Test
    fun unreadableFiveHourWindowsAreRefused() {
        for (windows in listOf("1", "[1]", "[[]]", "[[0]]", "[[-301, 1]]", "[[10081, 1]]", "[[0, 1, 2, 3, 4, 5, 6]]", """[[0, "NaN"]]""", """[["soon", 1]]""")) {
            assertThrows(windows, JSONException::class.java) { fiveHour(windows) }
            assertEquals(windows, listOf(Limit(10080, 7, null)), parse(withFiveHour(windows)).getValue("codex").limits)
        }
    }

    private fun fiveHourLines(start: Long, vararg percents: Float?, now: Long = NOW + 7 * DAY) =
        fiveHourLines(History(NOW, 2 * HOUR, emptyList(), listOf(History(NOW + start, HOUR, percents.toList()))), WEEK_MINUTES, now)
            .map { line -> line.map { Math.round(it.x * 168) to Math.round(it.y * 100) } }

    @Test
    fun aFiveHourWindowRisesFrom0AndDropsTo0AtItsReset() {
        val rise = listOf(10 to 0, 11 to 20, 12 to 40, 13 to 60, 14 to 80, 15 to 97)
        assertEquals(listOf(rise + (15 to 0)), fiveHourLines(10 * HOUR, 20f, 40f, 60f, 80f, 97f, now = NOW + 15 * HOUR))
        assertEquals(listOf(rise), fiveHourLines(10 * HOUR, 20f, 40f, 60f, 80f, 97f, now = NOW + 15 * HOUR - 1))
        assertEquals(listOf(listOf(-2 to 0, -1 to 5)), fiveHourLines(-2 * HOUR, 5f))
    }

    @Test
    fun theGraphIsDrawnAgainWhenAStoredFiveHourWindowEnds() {
        val windows = listOf(-9 * HOUR, -4 * HOUR).map { History(NOW + it, HOUR, listOf(5f)) }
        val week = Limit(10080, 7, null, History(NOW - 4 * DAY, 2 * HOUR, emptyList(), windows))
        assertEquals(NOW + HOUR, nextChangeAt(listOf(Usage(null, listOf(week), null, null)), NOW, ZoneOffset.UTC))
    }

    @Test
    fun aGapInAFiveHourWindowBreaksItsLine() {
        assertEquals(listOf(listOf(0 to 0, 1 to 10), listOf(3 to 30)), fiveHourLines(0, 10f, null, 30f))
        assertEquals(listOf(listOf(5 to 97, 5 to 0)), fiveHourLines(0, null, null, null, null, 97f))
        assertEquals(emptyList<List<Point>>(), fiveHourLines(0, null))
    }

    @Test
    fun aHistoryOfAnotherLimitIsIgnored() {
        for (window in listOf(300, 60)) {
            val other = """{"window_minutes": $window, "percent": 5.0, "history": {"start": "soon"}}"""
            val limits = parse(merge(null, """{"codex": ${reading(other, limit(10080, 7.0))}}""")).getValue("codex").limits
            assertEquals(listOf(5, 7).takeLast(limits.size), limits.map { it.percent })
            assertTrue(limits.all { it.history == null })
        }
    }

    private fun withPace(pace: String, windowMinutes: Int = 10080) =
        """{"codex": {"read_at": 1, "limits": [{"window_minutes": $windowMinutes, "percent": 7.0, "pace": $pace}]}}"""

    private fun recent(perDay: String = "9.6", covers: String = "1440", atReset: String = "130.4") =
        """{"recent": {"percent_per_day": $perDay, "covers_minutes": $covers, "percent_at_reset": $atReset}, "even": {"percent_per_day": 14.4}}"""

    @Test
    fun thePaceOfThe7DayLimitIsRead() {
        fun pace(json: String, windowMinutes: Int = 10080) =
            parse(merge(null, withPace(json, windowMinutes))).getValue("codex").limits.single().pace
        assertEquals(Pace(14, RecentPace(10, DAY, 130)), pace(recent()))
        assertEquals(Pace(14), pace("""{"even": {"percent_per_day": 14.4}, "average": {"percent_per_day": "soon"}}"""))
        assertNull(pace("null"))
        assertNull(pace("""{"even": "soon"}""", windowMinutes = 300))
    }

    @Test
    fun aSavedPaceThatCannotBeReadLosesOnlyThePace() {
        val unreadable = NOT_FINITE.map { recent(perDay = "\"$it\"") } +
            NOT_FINITE.map { recent(atReset = "\"$it\"") } +
            listOf("-1", "10081", "\"long\"").map { recent(covers = it) } +
            listOf("{}", """{"even": {}}""", """{"even": {"percent_per_day": 14.4}, "recent": {}}""")
        for (pace in unreadable) {
            assertThrows(pace, JSONException::class.java) { merge(null, withPace(pace)) }
            assertEquals(pace, listOf(Limit(10080, 7, null)), parse(withPace(pace)).getValue("codex").limits)
        }
    }

    private fun paced(covers: Long = DAY, percentAtReset: Int = 80, percents: List<Float?> = listOf(0f, 30f)) =
        Limit(WEEK_MINUTES, 30, NOW + 7 * DAY, History(NOW, 2 * DAY, percents), Pace(14, RecentPace(10, covers, percentAtReset)))

    @Test
    fun theForecastGoesFromTheNewestPointToTheReset() {
        val newest = Point(2 / 7f, 0.3f)
        assertEquals(listOf(newest, Point(1f, 0.8f)), forecast(paced(), NOW + 2 * DAY))
        assertEquals(listOf(newest, Point(1f, 1.3f)), forecast(paced(percentAtReset = 130, percents = listOf(null, 30f, null)), NOW + 3 * DAY))
    }

    @Test
    fun theForecastStaysInTheLastHoursBeforeTheReset() {
        val limit = paced().copy(history = History(NOW, 42 * HOUR, listOf(0f, 1f, 2f, 3f, 4f)))
        assertEquals(listOf(Point(1 - 1 / 168f, 0.04f), Point(1f, 0.8f)), forecast(limit, NOW + 7 * DAY - HOUR))
        assertEquals(Point(1f, 0.8f), forecast(limit, NOW + 7 * DAY - 1).last())
    }

    @Test
    fun thereIsNoForecastWithoutAFullDayOrAPoint() {
        val none = listOf(
            paced(covers = DAY - MINUTE),
            paced(percents = listOf(null)),
            paced().copy(history = null),
            paced().copy(pace = null),
            paced().copy(pace = Pace(14)),
        )
        for (limit in none) assertEquals(emptyList<Point>(), forecast(limit, NOW + 2 * DAY))
    }

    @Test
    fun thePaceAndTheForecastEndAtTheReset() {
        val limit = paced()
        assertEquals(limit.pace, paceAt(NOW + 7 * DAY - 1, limit))
        assertNull(paceAt(NOW + 7 * DAY, limit))
        assertEquals(emptyList<Point>(), forecast(limit, NOW + 7 * DAY))
        assertNull(paceAt(NOW, limit.copy(resetsAt = null)))
    }

    @Test
    fun aGapInTheHistoryBreaksTheLine() {
        val history = History(NOW, 42 * HOUR, listOf(null, 10f, 20f, null, null, 50f))
        val lines = listOf(listOf(Point(0.25f, 0.1f), Point(0.5f, 0.2f)), listOf(Point(1.25f, 0.5f)))
        assertEquals(lines, lines(history, WEEK_MINUTES))
        assertEquals(emptyList<List<Point>>(), lines(history.copy(percents = listOf(null)), WEEK_MINUTES))
    }

    @Test
    fun evenUseRisesFrom0To100OverTheWindow() {
        assertEquals(listOf(0, 0, 50, 100, 100), listOf(-DAY, 0L, 84 * HOUR, 7 * DAY, 8 * DAY).map { evenPercent(NOW, WEEK_MINUTES, NOW + it) })
    }

    @Test
    fun theDaysOfTheGraphFollowTheTimeZone() {
        val days = days(NOW, WEEK_MINUTES, ZoneOffset.UTC)
        assertEquals(listOf("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"), days.map { it.name })
        assertEquals(20f / 168, days[1].midnight, 0.0001f)
        assertEquals(8f / 168, days[0].noon, 0.0001f)
        assertEquals("Sat", days(NOW, WEEK_MINUTES, ZoneId.of("America/New_York")).first().name)
    }

    @Test
    fun theExamplesInTheFormatPageCanBeRead() {
        val page = File("../docs/push-message.md").readText()
        val examples = Regex("```json\n(.*?)```", RegexOption.DOT_MATCHES_ALL).findAll(page).map { it.groupValues[1] }.toList()
        val messages = examples.filter { example -> PROVIDERS.keys.any(JSONObject(example)::has) }
        assertEquals(5, messages.size)
        assertEquals(1, messages.count { "five_hour" in it })
        val paces = messages.flatMap { parse(it).values }.flatMap { it.limits }.mapNotNull { it.pace }
        assertEquals(listOf(Pace(14, RecentPace(10, DAY, 80))), paces)
        for (message in messages) {
            assertTrue(parse(merge(null, message)).values.all { it.limits.isNotEmpty() || it.failure != null })
            assertTrue(JSONObject(message).toString().toByteArray().size <= 4096)
        }
    }
}
