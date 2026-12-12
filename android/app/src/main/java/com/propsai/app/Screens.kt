package com.propsai.app

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.math.abs
import kotlin.math.roundToInt

val Ink = Color(0xFF070A12)
val Panel = Color(0xFF111729)
val Panel2 = Color(0xFF19213A)
val Line = Color(0xFF273257)
val Blue = Color(0xFF2F6BFF)
val Sky = Color(0xFF4FB3FF)
val Violet = Color(0xFF8B5CF6)
val Gold = Color(0xFFF5B82E)
val Green = Color(0xFF22D47E)
val Red = Color(0xFFFF5A5F)
val Text1 = Color(0xFFF3F6FD)
val Muted = Color(0xFF8E9BBE)

private val Eastern = ZoneId.of("America/New_York")
private val WhenFmt = DateTimeFormatter.ofPattern("EEE h:mm a")

fun pct(p: Double) = "${(p * 100).roundToInt()}%"
fun evText(ev: Double) = (if (ev >= 0) "+" else "") + "%.1f".format(ev * 100) + "%"
fun gradeColor(g: Grade) = when (g) { Grade.A -> Green; Grade.B -> Sky; Grade.C -> Gold; Grade.PASS -> Muted }

// ---------------- Slate ----------------

@Composable
fun SlateScreen(vm: PropsViewModel, onSettings: () -> Unit) {
    Column(Modifier.fillMaxSize()) {
        Hero("PROPS AI", "Tonight's slate", vm.credits?.let { "$it Odds API credits left" }, leagueIcon(vm.league))
        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp, vertical = 14.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(League.entries) { l -> LeaguePill(l, vm.league == l) { vm.pickLeague(l) } }
        }
        // Read the list once here. The list below draws its rows later, after a league switch may have cleared vm.games.
        val games = vm.games
        val error = vm.gamesError
        when {
            vm.apiKey.isBlank() -> Empty(Icons.Filled.Key, "Add your Odds API key", "Props AI needs a key from the-odds-api.com to pull lines.", "Open Settings", onSettings)
            vm.loadingGames -> ScanningLoader("Loading ${vm.league.label} games…")
            error != null -> Empty(Icons.Filled.ErrorOutline, "Couldn't load games", error, "Try again") { vm.loadGames() }
            games.isNullOrEmpty() -> Empty(Icons.Filled.EventBusy, "No ${vm.league.label} games coming up", "Nothing on the board in the next ${vm.league.lookaheadDays} days.", "Refresh") { vm.loadGames() }
            else -> LazyColumn(contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 20.dp)) {
                item {
                    Row(Modifier.padding(bottom = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text("${games.size} games", color = Text1, fontWeight = FontWeight.Black, fontSize = 15.sp, modifier = Modifier.weight(1f))
                        Pill("~9 credits per game checked", Gold, icon = Icons.Filled.Bolt)
                    }
                }
                items(games.orEmpty(), key = { it.id }) { g -> GameRow(g, vm.reports[g.id]) { vm.open(g) } }
            }
        }
    }
}

@Composable
private fun LeaguePill(l: League, selected: Boolean, onClick: () -> Unit) {
    val shape = RoundedCornerShape(50)
    Row(
        Modifier.then(if (selected) Modifier.shadow(10.dp, shape, ambientColor = Gold, spotColor = Gold) else Modifier)
            .clip(shape)
            .background(if (selected) Brush.linearGradient(listOf(Gold, Color(0xFFFF8A00))) else SolidColor(Panel2))
            .border(1.dp, if (selected) Color.Transparent else Line, shape)
            .clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(leagueIcon(l), null, tint = if (selected) Ink else Muted, modifier = Modifier.size(17.dp))
        Spacer(Modifier.width(6.dp))
        Text(l.label, color = if (selected) Ink else Text1, fontWeight = FontWeight.Black, fontSize = 14.sp)
    }
}

@Composable
private fun GameRow(g: Game, report: GameReport?, onClick: () -> Unit) {
    val all = report?.let { it.players + it.teams }.orEmpty()
    val good = all.count { it.pick.grade == Grade.A || it.pick.grade == Grade.B }
    val accent = if (good > 0) Green else Sky
    Column(Modifier.fillMaxWidth().padding(bottom = 12.dp).glowCard(accent, strong = good > 0).clickable(onClick = onClick).padding(16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Pill(WhenFmt.format(g.start.atZone(Eastern)).uppercase(), Gold, icon = Icons.Filled.Schedule)
            Spacer(Modifier.weight(1f))
            if (report != null) Pill("CHECKED", Green, icon = Icons.Filled.Verified) else Pill("TAP TO CHECK", Sky, icon = Icons.Filled.Bolt)
        }
        Row(Modifier.padding(top = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            TeamBadge(g.away, 46.dp)
            Column(Modifier.weight(1f).padding(horizontal = 10.dp)) {
                Text(g.away, color = Text1, fontWeight = FontWeight.Bold, fontSize = 16.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text("at " + g.home, color = Muted, fontWeight = FontWeight.Bold, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            TeamBadge(g.home, 46.dp)
        }
        if (report != null) {
            val best = all.maxByOrNull { it.pick.ev }
            Row(Modifier.padding(top = 14.dp).fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("$good A/B picks", color = if (good > 0) Green else Muted, fontWeight = FontWeight.Black, fontSize = 15.sp)
                    best?.let {
                        Text("Top: ${it.subject.substringBefore(" @ ")} · ${it.pickLabel}", color = Text1, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text("EV " + evText(it.pick.ev) + " at " + it.pick.bestBook, color = if (it.pick.ev > 0) Green else Red, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    }
                }
                best?.let { ProbRing(it.pick.finalProb, 58.dp, 5.dp, textSize = 14f) }
            }
        }
    }
}

// ---------------- Game ----------------

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun GameScreen(vm: PropsViewModel, g: Game) {
    val report = vm.reports[g.id]
    var tab by remember { mutableIntStateOf(0) }
    var onlyGood by remember { mutableStateOf(false) }
    var query by remember { mutableStateOf("") }
    var detail by remember { mutableStateOf<PropPick?>(null) }

    Column(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxWidth().background(animatedHeroBrush()).statusBarsPadding().padding(8.dp, 4.dp, 16.dp, 16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = { vm.open(null) }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back", tint = Text1) }
                Icon(leagueIcon(g.league), null, tint = Gold, modifier = Modifier.size(15.dp))
                Text(" ${g.league.label} · " + WhenFmt.format(g.start.atZone(Eastern)), color = Gold, fontWeight = FontWeight.Black, fontSize = 12.sp, letterSpacing = 1.sp)
            }
            Row(Modifier.padding(start = 12.dp, top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                TeamBadge(g.away, 52.dp)
                Column(Modifier.weight(1f).padding(horizontal = 12.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(g.away, color = Text1, fontSize = 16.sp, fontWeight = FontWeight.Black, textAlign = TextAlign.Center, maxLines = 2)
                    Text("@", color = Gold, fontSize = 14.sp, fontWeight = FontWeight.Black)
                    Text(g.home, color = Text1, fontSize = 16.sp, fontWeight = FontWeight.Black, textAlign = TextAlign.Center, maxLines = 2)
                }
                TeamBadge(g.home, 52.dp)
            }
            if (report != null) {
                val all = report.players + report.teams
                StatStrip(
                    listOf(
                        Triple("A grades", "${all.count { it.pick.grade == Grade.A }}", Green),
                        Triple("B grades", "${all.count { it.pick.grade == Grade.B }}", Sky),
                        Triple("Best EV", all.maxOfOrNull { it.pick.ev }?.let { evText(it) } ?: "–", Gold),
                        Triple("Props", "${all.size}", Text1),
                    ),
                    Modifier.padding(start = 8.dp, top = 14.dp),
                )
            }
        }
        when {
            vm.analyzing == g.id -> ScanningLoader(vm.progress)
            report == null -> Column(Modifier.fillMaxWidth().padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Box(Modifier.size(84.dp).shadow(18.dp, CircleShape, ambientColor = Gold, spotColor = Gold).clip(CircleShape)
                    .background(Brush.linearGradient(listOf(Gold, Color(0xFFFF8A00)))), contentAlignment = Alignment.Center) {
                    Icon(Icons.Filled.Bolt, null, tint = Ink, modifier = Modifier.size(44.dp))
                }
                Text("Ready to check this game", color = Text1, fontWeight = FontWeight.Black, fontSize = 19.sp, modifier = Modifier.padding(top = 16.dp))
                Text("Every prop and team bet runs through the checks: last 5 and 10, this season, home or away, head-to-head, the books' fair odds, the best price and expected value.",
                    color = Muted, textAlign = TextAlign.Center, fontSize = 14.sp, modifier = Modifier.padding(top = 6.dp))
                vm.analyzeError?.let { Text(it, color = Red, modifier = Modifier.padding(top = 12.dp), textAlign = TextAlign.Center) }
                val shape = RoundedCornerShape(16.dp)
                Box(
                    Modifier.padding(top = 20.dp).fillMaxWidth().height(58.dp).shadow(14.dp, shape, ambientColor = Gold, spotColor = Gold).clip(shape)
                        .background(Brush.horizontalGradient(listOf(Gold, Color(0xFFFF8A00)))).clickable { vm.analyze(g) },
                    contentAlignment = Alignment.Center,
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Filled.Bolt, null, tint = Ink)
                        Spacer(Modifier.width(6.dp))
                        Text("Run the checks (~9 credits)", color = Ink, fontWeight = FontWeight.Black, fontSize = 16.sp)
                    }
                }
            }
            else -> {
                val list = (if (tab == 0) report.players else report.teams)
                    .filter { !onlyGood || it.pick.grade == Grade.A || it.pick.grade == Grade.B }
                    .filter { query.isBlank() || it.subject.contains(query, true) || it.market.contains(query, true) || it.teamAbbr.contains(query, true) }
                LazyColumn(contentPadding = PaddingValues(16.dp)) {
                    item {
                        Segmented(listOf("Player props (${report.players.size})", "Team props (${report.teams.size})"), tab) { tab = it }
                        report.warnings.forEach { Text(it, color = Gold, fontSize = 12.sp, modifier = Modifier.padding(top = 8.dp)) }
                        OutlinedTextField(query, { query = it }, singleLine = true, placeholder = { Text("Search player or stat", color = Muted) },
                            leadingIcon = { Icon(Icons.Filled.Search, null, tint = Muted) }, shape = RoundedCornerShape(16.dp),
                            colors = OutlinedTextFieldDefaults.colors(unfocusedBorderColor = Line, focusedBorderColor = Sky, unfocusedContainerColor = Panel, focusedContainerColor = Panel),
                            modifier = Modifier.fillMaxWidth().padding(top = 12.dp))
                        Row(Modifier.padding(vertical = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            FilterChip(!onlyGood, { onlyGood = false }, label = { Text("All", fontWeight = FontWeight.Bold) },
                                colors = FilterChipDefaults.filterChipColors(selectedContainerColor = Sky, selectedLabelColor = Ink))
                            FilterChip(onlyGood, { onlyGood = true }, label = { Text("A & B grades", fontWeight = FontWeight.Bold) },
                                leadingIcon = { Icon(Icons.Filled.Star, null, modifier = Modifier.size(16.dp)) },
                                colors = FilterChipDefaults.filterChipColors(selectedContainerColor = Green, selectedLabelColor = Ink, selectedLeadingIconColor = Ink))
                        }
                        if (list.isEmpty()) Text(if (tab == 0) "No player props posted for this game yet. Books usually post them the day of the game." else "No team lines found.", color = Muted, modifier = Modifier.padding(vertical = 20.dp))
                    }
                    items(list, key = { it.id }) { p -> PickRow(p, vm.inParlay(p.id + "|" + p.pickLabel), { vm.toggleLeg(p) }) { detail = p } }
                }
            }
        }
    }
    detail?.let { PickSheet(it, vm) { detail = null } }
}

@Composable
private fun Segmented(labels: List<String>, selected: Int, onSelect: (Int) -> Unit) {
    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Panel).border(1.dp, Line, RoundedCornerShape(16.dp)).padding(4.dp)) {
        labels.forEachIndexed { i, label ->
            val on = i == selected
            Box(
                Modifier.weight(1f).clip(RoundedCornerShape(12.dp))
                    .background(if (on) Brush.horizontalGradient(listOf(Blue, Violet)) else SolidColor(Color.Transparent))
                    .clickable { onSelect(i) }.padding(vertical = 11.dp),
                contentAlignment = Alignment.Center,
            ) { Text(label, color = if (on) Text1 else Muted, fontWeight = FontWeight.Black, fontSize = 14.sp, maxLines = 1) }
        }
    }
}

@Composable
private fun PickRow(p: PropPick, inParlay: Boolean, onAdd: () -> Unit, onClick: () -> Unit) {
    val a = p.pick
    val gc = gradeColor(a.grade)
    val top = a.grade == Grade.A || a.grade == Grade.B
    Row(
        Modifier.fillMaxWidth().padding(bottom = 12.dp).glowCard(gc, strong = a.grade == Grade.A).clickable(onClick = onClick).padding(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        ProbRing(a.finalProb, 64.dp, 6.dp, caption = "to hit", textSize = 15f)
        Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                GradeBadge(a.grade, 24.dp)
                Spacer(Modifier.width(7.dp))
                Text(p.subject + if (p.teamAbbr.isNotBlank()) " · ${p.teamAbbr}" else "", color = Text1, fontWeight = FontWeight.Black, fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Text("${p.market}: ${p.pickLabel}", color = Text1, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 4.dp))
            Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Pill("EV " + evText(a.ev), if (a.ev > 0) Green else Red, filled = top && a.ev > 0)
                Text("${Odds.format(a.bestPrice)} · ${a.bestBook}", color = Muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Text("${a.checksPassed}/${a.checksCounted} checks beat break-even", color = Muted, fontSize = 11.sp, modifier = Modifier.padding(top = 3.dp))
        }
        AddButton(inParlay, onAdd)
    }
}

@Composable
private fun AddButton(on: Boolean, onClick: () -> Unit) {
    Box(
        Modifier.size(40.dp).then(if (on) Modifier.shadow(10.dp, CircleShape, ambientColor = Green, spotColor = Green) else Modifier).clip(CircleShape)
            .background(if (on) Brush.linearGradient(listOf(Green, Color(0xFF0EA5A0))) else SolidColor(Sky.copy(alpha = 0.14f)))
            .border(1.dp, if (on) Color.Transparent else Sky.copy(alpha = 0.6f), CircleShape)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) { Icon(if (on) Icons.Filled.Check else Icons.Filled.Add, if (on) "In parlay" else "Add to parlay", tint = if (on) Ink else Sky) }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PickSheet(p: PropPick, vm: PropsViewModel, onDismiss: () -> Unit) {
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = Panel) {
        LazyColumn(contentPadding = PaddingValues(start = 18.dp, end = 18.dp, bottom = 36.dp)) {
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(p.market.uppercase() + if (p.teamAbbr.isNotBlank()) " · ${p.teamAbbr}" else "", color = Gold, fontSize = 11.sp, fontWeight = FontWeight.Black, letterSpacing = 1.sp)
                        Text(p.subject, color = Text1, fontSize = 24.sp, fontWeight = FontWeight.Black)
                        Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            GradeBadge(p.pick.grade, 26.dp)
                            Pill(p.pickLabel, Text1)
                        }
                    }
                    ProbRing(p.pick.finalProb, 104.dp, 9.dp, caption = "to hit", textSize = 24f)
                }
                p.note?.let { Text(it, color = Gold, fontSize = 13.sp, modifier = Modifier.padding(top = 8.dp)) }
            }
            item { SideCard(p.pickLabel, p.pick, true, vm.inParlay(p.id + "|" + p.pickLabel)) { vm.toggleLeg(p) } }
            if (p.other !== p.pick) item { SideCard(p.otherLabel, p.other, false, vm.inParlay(p.id + "|" + p.otherLabel)) { vm.toggleLeg(p, useOther = true) } }
            item {
                Section("Prices at each book")
                Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                    Text("Book", color = Muted, fontSize = 12.sp, modifier = Modifier.weight(1f))
                    Text(p.sideNames.first, color = Muted, fontSize = 12.sp, modifier = Modifier.width(104.dp), textAlign = TextAlign.End, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(p.sideNames.second, color = Muted, fontSize = 12.sp, modifier = Modifier.width(104.dp), textAlign = TextAlign.End, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            val bestA = p.books.mapNotNull { it.sideA }.maxByOrNull { Odds.decimal(it) }
            val bestB = p.books.mapNotNull { it.sideB }.maxByOrNull { Odds.decimal(it) }
            items(p.books) { b ->
                Row(Modifier.fillMaxWidth().padding(vertical = 3.dp).clip(RoundedCornerShape(10.dp)).background(Panel2.copy(alpha = 0.6f)).padding(horizontal = 10.dp, vertical = 7.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(b.book, color = Text1, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
                    PriceCell(b.sideA, b.sideA != null && b.sideA == bestA)
                    PriceCell(b.sideB, b.sideB != null && b.sideB == bestB)
                }
            }
            item {
                Text(
                    "How it's scored: the % starts from the books' fair odds (each book's cut removed, sharp books like Pinnacle counting extra, " +
                        "stale prices dropped). The checks can nudge it by at most 5 points. EV compares that to the best price, judged against " +
                        "the other books. A = EV 4%+ and most checks beat the break-even; B = EV 2%+; C = slightly positive; PASS = no edge.",
                    color = Muted, fontSize = 12.sp, modifier = Modifier.padding(top = 16.dp),
                )
            }
        }
    }
}

@Composable
private fun PriceCell(price: Int?, best: Boolean) {
    Box(Modifier.width(104.dp), contentAlignment = Alignment.CenterEnd) {
        when {
            price == null -> Text("–", color = Muted)
            best -> Pill(Odds.format(price) + " BEST", Green, filled = true)
            else -> Text(Odds.format(price), color = Text1, fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
private fun SideCard(label: String, a: Analysis, best: Boolean, inParlay: Boolean, onToggle: () -> Unit) {
    val gc = gradeColor(a.grade)
    Column(Modifier.fillMaxWidth().padding(top = 16.dp).glowCard(gc, strong = best && a.grade == Grade.A).padding(14.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Pill(if (best) "BETTER SIDE" else "OTHER SIDE", gc, filled = best)
                Text(label, color = Text1, fontSize = 21.sp, fontWeight = FontWeight.Black, modifier = Modifier.padding(top = 6.dp))
                Text("Best price ${Odds.format(a.bestPrice)} at ${a.bestBook}", color = Muted, fontSize = 13.sp)
            }
            ProbRing(a.finalProb, 78.dp, 7.dp, caption = "Grade ${a.grade.label}", textSize = 19f)
        }
        StatStrip(
            listOf(
                Triple("Stats", a.statsProb?.let { pct(it) } ?: "–", Text1),
                Triple("Fair odds", a.marketProb?.let { pct(it) } ?: "–", Sky),
                Triple("Break-even", pct(a.breakEven), Gold),
                Triple("EV", evText(a.ev), if (a.ev > 0) Green else Red),
            ),
            Modifier.padding(top = 12.dp),
        )
        a.checks.forEach { CheckBar(it, a.breakEven) }
        val avgs = listOfNotNull(a.avgLast10?.let { "Last 10 avg %.1f".format(it) }, a.seasonAvg?.let { "Season avg %.1f".format(it) }, "Line ${fmtLine(a.line)}")
        Text(avgs.joinToString(" · "), color = Muted, fontSize = 12.sp, modifier = Modifier.padding(top = 10.dp))
        Text("White tick = break-even for the best price", color = Muted, fontSize = 11.sp)
        val shape = RoundedCornerShape(12.dp)
        Row(
            Modifier.padding(top = 12.dp).fillMaxWidth().clip(shape)
                .background(if (inParlay) Brush.horizontalGradient(listOf(Green, Color(0xFF0EA5A0))) else SolidColor(Sky.copy(alpha = 0.14f)))
                .clickable(onClick = onToggle).padding(vertical = 12.dp),
            horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(if (inParlay) Icons.Filled.CheckCircle else Icons.Filled.AddCircleOutline, null, tint = if (inParlay) Ink else Sky)
            Spacer(Modifier.width(6.dp))
            Text(if (inParlay) "In your parlay (tap to remove)" else "Add to parlay", color = if (inParlay) Ink else Sky, fontWeight = FontWeight.Black)
        }
    }
}

private fun fmtLine(x: Double) = if (x % 1.0 == 0.0) x.toInt().toString() else x.toString()

@Composable
private fun CheckBar(c: Check, breakEven: Double) {
    val rate = c.rate
    val color = when { rate == null || c.n < 3 -> Muted; rate > breakEven -> Green; abs(rate - breakEven) < 0.05 -> Amber; else -> Red }
    Column(Modifier.padding(top = 12.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(c.label, color = Text1, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
            Text(if (c.n == 0) "no games" else "${c.hits}/${c.n}" + (if (c.pushes > 0) " (${c.pushes} push)" else "") + " · ${pct(rate!!)}", color = color, fontSize = 13.sp, fontWeight = FontWeight.Black)
        }
        Box(Modifier.padding(top = 5.dp)) { AnimatedBar((rate ?: 0.0).toFloat(), color, marker = breakEven.toFloat(), height = 9.dp) }
    }
}

// ---------------- Parlay ----------------

@Composable
fun ParlayScreen(vm: PropsViewModel) {
    var stake by remember { mutableStateOf("10") }
    val r = Parlay.combine(vm.legs.map { it.prob }, vm.legs.map { it.price }, vm.legs.map { it.gameId })
    Column(Modifier.fillMaxSize()) {
        Hero("PROPS AI", "Parlay builder", if (vm.legs.isEmpty()) null else "${vm.legs.size} legs", Icons.Filled.Layers)
        if (r == null) {
            Empty(Icons.Filled.Layers, "No legs yet", "Tap the + next to any prop to add it here. You'll see the combined chance of every leg hitting, the payout, and the expected value.", null, null)
            return@Column
        }
        LazyColumn(contentPadding = PaddingValues(16.dp)) {
            item {
                val s = stake.toDoubleOrNull() ?: 0.0
                val shape = RoundedCornerShape(24.dp)
                Column(
                    Modifier.fillMaxWidth().shadow(18.dp, shape, ambientColor = Violet, spotColor = Violet).clip(shape)
                        .background(Brush.linearGradient(listOf(Color(0xFF16204A), Blue.copy(alpha = 0.85f), Violet)))
                        .border(1.dp, Color.White.copy(alpha = 0.15f), shape).padding(18.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text("CHANCE ALL ${r.legs} LEGS HIT", color = Gold, fontSize = 11.sp, fontWeight = FontWeight.Black, letterSpacing = 1.5.sp)
                    HalfGauge(r.probability, 250.dp, "fair odds ${Odds.format(Odds.american(1 / r.probability.coerceAtLeast(0.0001)))}")
                    Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Stat("Odds", Odds.format(r.american), Modifier.weight(1f), light = true)
                        Stat("Break-even", pct(1 / r.decimal), Modifier.weight(1f), light = true)
                        Stat("EV", evText(r.ev), Modifier.weight(1f), if (r.ev > 0) Green else Red, light = true)
                    }
                    Row(Modifier.padding(top = 14.dp).fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(stake, { stake = it.filter { c -> c.isDigit() || c == '.' } }, singleLine = true, prefix = { Text("$") },
                            label = { Text("Stake") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.width(130.dp))
                        Spacer(Modifier.width(14.dp))
                        Column {
                            Text("Pays", color = Text1.copy(alpha = 0.8f), fontSize = 12.sp)
                            Text("$" + "%,.2f".format(s * r.decimal), color = Gold, fontSize = 26.sp, fontWeight = FontWeight.Black)
                        }
                    }
                }
                if (r.sameGameLegs > 0) {
                    Row(Modifier.padding(top = 12.dp).fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(Amber.copy(alpha = 0.12f)).padding(10.dp)) {
                        Icon(Icons.Filled.Warning, null, tint = Amber, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(8.dp))
                        Text("${r.sameGameLegs} legs are from the same game. Same-game legs move together, so books price them as a same-game parlay and the real odds and chance will differ from this.",
                            color = Amber, fontSize = 12.sp)
                    }
                }
                Text("Prices are each leg's best price, which may be at different books. A parlay pays only at one book, so check its price there.",
                    color = Muted, fontSize = 12.sp, modifier = Modifier.padding(top = 10.dp))
                Row(Modifier.padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                    Section("Legs", Modifier.weight(1f))
                    TextButton(onClick = vm::clearParlay) { Text("Clear all", color = Red, fontWeight = FontWeight.Bold) }
                }
            }
            items(vm.legs, key = { it.id }) { l ->
                Row(Modifier.fillMaxWidth().padding(bottom = 10.dp).glowCard(gradeColor(l.grade), radius = 16.dp).padding(10.dp), verticalAlignment = Alignment.CenterVertically) {
                    ProbRing(l.prob, 50.dp, 5.dp, textSize = 12f)
                    Column(Modifier.weight(1f).padding(horizontal = 10.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            GradeBadge(l.grade, 20.dp)
                            Spacer(Modifier.width(6.dp))
                            Text(l.subject, color = Text1, fontWeight = FontWeight.Black, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                        Text("${l.market}: ${l.label}", color = Text1, fontSize = 13.sp)
                        Text("${Odds.format(l.price)} at ${l.book} · ${l.game}", color = Muted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                    IconButton(onClick = { vm.removeLeg(l.id) }) { Icon(Icons.Filled.Close, "Remove", tint = Muted) }
                }
            }
        }
    }
}

// ---------------- Settings ----------------

@Composable
fun SettingsScreen(vm: PropsViewModel, openUrl: (String) -> Unit) {
    var key by remember { mutableStateOf(if (vm.usingBuiltInKey) "" else vm.apiKey) }
    var saved by remember { mutableStateOf(false) }
    LazyColumn(Modifier.fillMaxSize()) {
        item { Hero("PROPS AI", "Settings", null, Icons.Filled.Settings) }
        item {
            Column(Modifier.padding(16.dp)) {
                Section("Odds API key")
                if (vm.usingBuiltInKey) Text("Using the key built into this app, so there's nothing to set up. " +
                    "Only paste a key here if you want to use a different one.", color = Green, fontSize = 13.sp)
                Text("Lines come from The Odds API (free plan: 500 credits a month, about 55 games checked).", color = Muted, fontSize = 13.sp)
                OutlinedTextField(key, { key = it; saved = false }, singleLine = true, label = { Text("API key") },
                    visualTransformation = PasswordVisualTransformation(), modifier = Modifier.fillMaxWidth().padding(top = 10.dp))
                Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Button(onClick = { vm.saveKey(key); saved = true }, enabled = key.isNotBlank() || !vm.usingBuiltInKey, colors = ButtonDefaults.buttonColors(containerColor = Gold, contentColor = Ink)) { Text("Save key", fontWeight = FontWeight.Bold) }
                    OutlinedButton(onClick = { openUrl("https://the-odds-api.com/#get-access") }) { Text("Get a key") }
                }
                if (saved) Text("Saved. Head to Slate to load games.", color = Green, fontSize = 13.sp, modifier = Modifier.padding(top = 6.dp))
                vm.credits?.let { Text("Credits left this month: $it", color = Text1, modifier = Modifier.padding(top = 10.dp)) }

                Section("What the checks are")
                listOf(
                    "Last 5 and last 10 games" to "How often the player or team cleared tonight's exact line recently.",
                    "This season" to "Hit rate for the whole season so far.",
                    "Home / road" to "Hit rate in games at the same kind of venue as tonight.",
                    "Head-to-head" to "Hit rate against tonight's opponent, this season and last.",
                    "Fair odds (the anchor)" to "Each book's price with its cut removed (power method), averaged across books with " +
                        "sharp books like Pinnacle counting 3x. Prices that haven't updated in 30+ minutes are dropped. " +
                        "The % is built on this, and the checks above can only nudge it a few points, because over " +
                        "thousands of bets the market predicts far better than a player's last few games.",
                    "Line shopping" to "The best price across every book, since a better price lowers the break-even.",
                    "Expected value (EV)" to "Our chance times the payout at the best price, with the fair odds taken from the " +
                        "OTHER books so an off-market book can't vouch for itself. Real edges are usually 1–8%; " +
                        "anything far above that means the books disagree, so double-check the line.",
                    "Parlay" to "Multiplies each leg's chance and price. It assumes legs don't affect each other, which isn't true within one game.",
                ).forEach { (t, d) ->
                    Text(t, color = Text1, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 10.dp))
                    Text(d, color = Muted, fontSize = 13.sp)
                }
                Text("Stats come free from ESPN. Injuries, lineups and minutes aren't modeled, so check news before betting. " +
                    "These are estimates, not guarantees. Bet only what you can afford to lose. Problem gambling help: 1-800-GAMBLER.",
                    color = Gold, fontSize = 12.sp, modifier = Modifier.padding(top = 18.dp))
            }
        }
    }
}

// ---------------- Shared ----------------

@Composable
fun Hero(kicker: String, title: String, sub: String?, icon: androidx.compose.ui.graphics.vector.ImageVector? = null) {
    Box(Modifier.fillMaxWidth().background(animatedHeroBrush())) {
        icon?.let {
            Icon(it, null, tint = Color.White.copy(alpha = 0.10f), modifier = Modifier.align(Alignment.CenterEnd).padding(end = 12.dp).size(110.dp))
        }
        Column(Modifier.statusBarsPadding().padding(20.dp, 12.dp, 20.dp, 18.dp)) {
            Text(kicker, color = Gold, fontSize = 12.sp, fontWeight = FontWeight.Black, letterSpacing = 3.sp)
            Text(title, color = Text1, fontSize = 30.sp, fontWeight = FontWeight.Black)
            sub?.let {
                Box(Modifier.padding(top = 6.dp)) { Pill(it, Text1, icon = Icons.Filled.Bolt) }
            }
        }
    }
}

@Composable
fun Section(text: String, modifier: Modifier = Modifier) {
    Row(modifier.padding(top = 18.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(4.dp, 16.dp).clip(RoundedCornerShape(2.dp)).background(Gold))
        Text(text, color = Text1, fontWeight = FontWeight.Black, fontSize = 16.sp, modifier = Modifier.padding(start = 8.dp))
    }
}

@Composable
fun Stat(label: String, value: String, modifier: Modifier, color: Color = Text1, light: Boolean = false) {
    Column(modifier.clip(RoundedCornerShape(10.dp)).background(if (light) Text1.copy(alpha = 0.14f) else Ink.copy(alpha = 0.5f)).padding(8.dp)) {
        Text(label.uppercase(), color = if (light) Text1.copy(alpha = 0.75f) else Muted, fontSize = 9.sp, fontWeight = FontWeight.Black, maxLines = 1)
        Text(value, color = color, fontWeight = FontWeight.Black, fontSize = 15.sp, maxLines = 1)
    }
}

@Composable
private fun Empty(icon: androidx.compose.ui.graphics.vector.ImageVector, title: String, body: String, action: String?, onAction: (() -> Unit)?) {
    Column(Modifier.fillMaxWidth().padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Box(Modifier.size(72.dp).clip(CircleShape).background(Brush.linearGradient(listOf(Blue, Violet))), contentAlignment = Alignment.Center) {
            Icon(icon, null, tint = Text1, modifier = Modifier.size(34.dp))
        }
        Text(title, color = Text1, fontWeight = FontWeight.Black, fontSize = 18.sp, modifier = Modifier.padding(top = 14.dp))
        Text(body, color = Muted, textAlign = TextAlign.Center, modifier = Modifier.padding(top = 6.dp))
        if (action != null && onAction != null) Button(onClick = onAction, modifier = Modifier.padding(top = 14.dp), colors = ButtonDefaults.buttonColors(containerColor = Gold, contentColor = Ink)) { Text(action, fontWeight = FontWeight.Bold) }
    }
}
