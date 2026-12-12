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
        Hero("PROPS AI", "Tonight's slate", vm.credits?.let { "$it Odds API credits left" })
        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(League.entries) { l ->
                FilterChip(
                    selected = vm.league == l, onClick = { vm.pickLeague(l) },
                    label = { Text(l.label, fontWeight = FontWeight.Bold) },
                    colors = FilterChipDefaults.filterChipColors(selectedContainerColor = Gold, selectedLabelColor = Ink),
                )
            }
        }
        // Read the list once here. The list below draws its rows later, after a league switch may have cleared vm.games.
        val games = vm.games
        val error = vm.gamesError
        when {
            vm.apiKey.isBlank() -> Empty(Icons.Filled.Key, "Add your Odds API key", "Props AI needs your key from the-odds-api.com to pull lines.", "Open Settings", onSettings)
            vm.loadingGames -> Box(Modifier.fillMaxWidth().padding(40.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = Gold) }
            error != null -> Empty(Icons.Filled.ErrorOutline, "Couldn't load games", error, "Try again") { vm.loadGames() }
            games.isNullOrEmpty() -> Empty(Icons.Filled.EventBusy, "No ${vm.league.label} games coming up", "Nothing on the board in the next ${vm.league.lookaheadDays} days.", "Refresh") { vm.loadGames() }
            else -> LazyColumn(contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 20.dp)) {
                item { Text("Listing games is free. Running the checks on a game uses about 9 credits.", color = Muted, fontSize = 12.sp, modifier = Modifier.padding(bottom = 8.dp)) }
                items(games.orEmpty(), key = { it.id }) { g -> GameRow(g, vm.reports[g.id]) { vm.open(g) } }
            }
        }
    }
}

@Composable
private fun GameRow(g: Game, report: GameReport?, onClick: () -> Unit) {
    Box(Modifier.fillMaxWidth().padding(bottom = 10.dp).clip(RoundedCornerShape(18.dp))
        .background(Brush.linearGradient(listOf(Panel2, Panel))).border(1.dp, Line, RoundedCornerShape(18.dp))
        .clickable(onClick = onClick).padding(16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(WhenFmt.format(g.start.atZone(Eastern)).uppercase(), color = Gold, fontSize = 11.sp, fontWeight = FontWeight.Black, letterSpacing = 1.sp)
                Text(g.away, color = Text1, fontWeight = FontWeight.Bold, fontSize = 17.sp)
                Text("@ " + g.home, color = Text1, fontWeight = FontWeight.Bold, fontSize = 17.sp)
            }
            if (report != null) {
                val top = (report.players + report.teams).count { it.pick.grade == Grade.A || it.pick.grade == Grade.B }
                Column(horizontalAlignment = Alignment.End) {
                    Text("$top", color = Green, fontSize = 24.sp, fontWeight = FontWeight.Black)
                    Text("A/B picks", color = Muted, fontSize = 11.sp)
                }
            } else {
                Icon(Icons.Filled.ChevronRight, null, tint = Muted)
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
        Column(Modifier.fillMaxWidth().background(Brush.linearGradient(listOf(Blue, Violet))).statusBarsPadding().padding(8.dp, 6.dp, 16.dp, 14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = { vm.open(null) }) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back", tint = Text1) }
                Text("${g.league.label} · " + WhenFmt.format(g.start.atZone(Eastern)), color = Gold, fontWeight = FontWeight.Black, fontSize = 12.sp, letterSpacing = 1.sp)
            }
            Text("${g.away} @ ${g.home}", color = Text1, fontSize = 22.sp, fontWeight = FontWeight.Black, modifier = Modifier.padding(start = 12.dp))
        }
        when {
            vm.analyzing == g.id -> Column(Modifier.fillMaxWidth().padding(40.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                CircularProgressIndicator(color = Gold)
                Text(vm.progress, color = Muted, modifier = Modifier.padding(top = 12.dp))
            }
            report == null -> Column(Modifier.fillMaxWidth().padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text("Run every prop and team bet in this game through the checks: last 5 and 10, this season, home or away, head-to-head vs tonight's opponent, the books' fair odds, the best price, and expected value.", color = Muted, textAlign = TextAlign.Center)
                vm.analyzeError?.let { Text(it, color = Red, modifier = Modifier.padding(top = 12.dp), textAlign = TextAlign.Center) }
                Button(onClick = { vm.analyze(g) }, colors = ButtonDefaults.buttonColors(containerColor = Gold, contentColor = Ink), modifier = Modifier.padding(top = 18.dp).fillMaxWidth().height(54.dp), shape = RoundedCornerShape(14.dp)) {
                    Icon(Icons.Filled.Bolt, null); Spacer(Modifier.width(6.dp)); Text("Run the checks (~9 credits)", fontWeight = FontWeight.Black)
                }
            }
            else -> {
                val list = (if (tab == 0) report.players else report.teams)
                    .filter { !onlyGood || it.pick.grade == Grade.A || it.pick.grade == Grade.B }
                    .filter { query.isBlank() || it.subject.contains(query, true) || it.market.contains(query, true) || it.teamAbbr.contains(query, true) }
                TabRow(selectedTabIndex = tab, containerColor = Panel, contentColor = Gold) {
                    Tab(tab == 0, { tab = 0 }, text = { Text("Player props (${report.players.size})") })
                    Tab(tab == 1, { tab = 1 }, text = { Text("Team props (${report.teams.size})") })
                }
                LazyColumn(contentPadding = PaddingValues(16.dp)) {
                    item {
                        report.warnings.forEach { Text(it, color = Gold, fontSize = 12.sp, modifier = Modifier.padding(bottom = 6.dp)) }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            OutlinedTextField(query, { query = it }, singleLine = true, placeholder = { Text("Search player or stat", color = Muted) },
                                leadingIcon = { Icon(Icons.Filled.Search, null, tint = Muted) }, shape = RoundedCornerShape(14.dp), modifier = Modifier.weight(1f))
                        }
                        Row(Modifier.padding(vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            FilterChip(!onlyGood, { onlyGood = false }, label = { Text("All") })
                            FilterChip(onlyGood, { onlyGood = true }, label = { Text("A & B grades") })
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
private fun PickRow(p: PropPick, inParlay: Boolean, onAdd: () -> Unit, onClick: () -> Unit) {
    val a = p.pick
    val gc = gradeColor(a.grade)
    Row(
        Modifier.fillMaxWidth().padding(bottom = 10.dp).clip(RoundedCornerShape(16.dp)).background(Panel)
            .border(1.dp, gc.copy(alpha = if (a.grade == Grade.PASS) 0.2f else 0.5f), RoundedCornerShape(16.dp))
            .clickable(onClick = onClick).padding(14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(46.dp).clip(RoundedCornerShape(12.dp)).background(gc.copy(alpha = 0.18f)), contentAlignment = Alignment.Center) {
            Text(a.grade.label, color = gc, fontWeight = FontWeight.Black, fontSize = if (a.grade == Grade.PASS) 11.sp else 22.sp)
        }
        Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
            Text(p.subject + if (p.teamAbbr.isNotBlank()) " · ${p.teamAbbr}" else "", color = Text1, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text("${p.market}: ${p.pickLabel}", color = Text1, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text("${Odds.format(a.bestPrice)} at ${a.bestBook} · ${a.checksPassed}/${a.checksCounted} checks", color = Muted, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Column(horizontalAlignment = Alignment.End) {
            Text(pct(a.finalProb), color = Text1, fontWeight = FontWeight.Black, fontSize = 20.sp)
            Text("EV " + evText(a.ev), color = if (a.ev > 0) Green else Red, fontSize = 12.sp, fontWeight = FontWeight.Bold)
        }
        IconButton(onClick = onAdd) {
            Icon(if (inParlay) Icons.Filled.CheckCircle else Icons.Filled.AddCircleOutline, "Add to parlay", tint = if (inParlay) Green else Sky)
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PickSheet(p: PropPick, vm: PropsViewModel, onDismiss: () -> Unit) {
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true), containerColor = Panel) {
        LazyColumn(contentPadding = PaddingValues(start = 20.dp, end = 20.dp, bottom = 36.dp)) {
            item {
                Text(p.subject, color = Text1, fontSize = 24.sp, fontWeight = FontWeight.Black)
                Text(p.market + if (p.teamAbbr.isNotBlank()) " · ${p.teamAbbr}" else "", color = Muted)
                p.note?.let { Text(it, color = Gold, fontSize = 13.sp, modifier = Modifier.padding(top = 6.dp)) }
            }
            item { SideCard(p.pickLabel, p.pick, true, vm.inParlay(p.id + "|" + p.pickLabel)) { vm.toggleLeg(p) } }
            if (p.other !== p.pick) item { SideCard(p.otherLabel, p.other, false, vm.inParlay(p.id + "|" + p.otherLabel)) { vm.toggleLeg(p, useOther = true) } }
            item {
                Section("Prices at each book")
                Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                    Text("Book", color = Muted, fontSize = 12.sp, modifier = Modifier.weight(1f))
                    Text(p.sideNames.first, color = Muted, fontSize = 12.sp, modifier = Modifier.width(110.dp), textAlign = TextAlign.End, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(p.sideNames.second, color = Muted, fontSize = 12.sp, modifier = Modifier.width(110.dp), textAlign = TextAlign.End, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
            items(p.books) { b ->
                Row(Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                    Text(b.book, color = Text1, modifier = Modifier.weight(1f))
                    Text(b.sideA?.let { Odds.format(it) } ?: "–", color = Text1, modifier = Modifier.width(110.dp), textAlign = TextAlign.End)
                    Text(b.sideB?.let { Odds.format(it) } ?: "–", color = Text1, modifier = Modifier.width(110.dp), textAlign = TextAlign.End)
                }
            }
            item {
                Text(
                    "How it's scored: the stats checks are weighted (season 30%, last 10 25%, last 5 15%, home/away 15%, head-to-head 15%), " +
                        "small samples are pulled toward the books' fair odds, then blended 60% stats / 40% fair odds. EV compares that to the best price. " +
                        "A = EV 5%+ and most checks beat the break-even; B = EV 2%+; C = slightly positive; PASS = no edge.",
                    color = Muted, fontSize = 12.sp, modifier = Modifier.padding(top = 16.dp),
                )
            }
        }
    }
}

@Composable
private fun SideCard(label: String, a: Analysis, best: Boolean, inParlay: Boolean, onToggle: () -> Unit) {
    val gc = gradeColor(a.grade)
    Column(Modifier.fillMaxWidth().padding(top = 14.dp).clip(RoundedCornerShape(16.dp))
        .background(if (best) Brush.linearGradient(listOf(gc.copy(alpha = 0.22f), Panel2)) else Brush.linearGradient(listOf(Panel2, Panel2)))
        .border(1.dp, gc.copy(alpha = 0.4f), RoundedCornerShape(16.dp)).padding(14.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(if (best) "BETTER SIDE" else "OTHER SIDE", color = gc, fontSize = 10.sp, fontWeight = FontWeight.Black, letterSpacing = 1.sp)
                Text(label, color = Text1, fontSize = 20.sp, fontWeight = FontWeight.Black)
                Text("Best price ${Odds.format(a.bestPrice)} at ${a.bestBook}", color = Muted, fontSize = 13.sp)
            }
            Column(horizontalAlignment = Alignment.End) {
                Text(pct(a.finalProb), color = Text1, fontSize = 28.sp, fontWeight = FontWeight.Black)
                Text("Grade ${a.grade.label}", color = gc, fontWeight = FontWeight.Bold)
            }
        }
        Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Stat("Stats", a.statsProb?.let { pct(it) } ?: "–", Modifier.weight(1f))
            Stat("Fair odds", a.marketProb?.let { pct(it) } ?: "–", Modifier.weight(1f))
            Stat("Break-even", pct(a.breakEven), Modifier.weight(1f))
            Stat("EV", evText(a.ev), Modifier.weight(1f), if (a.ev > 0) Green else Red)
        }
        a.checks.forEach { CheckBar(it, a.breakEven) }
        val avgs = listOfNotNull(a.avgLast10?.let { "Last 10 avg %.1f".format(it) }, a.seasonAvg?.let { "Season avg %.1f".format(it) }, "Line ${fmtLine(a.line)}")
        Text(avgs.joinToString(" · "), color = Muted, fontSize = 12.sp, modifier = Modifier.padding(top = 8.dp))
        OutlinedButton(onClick = onToggle, modifier = Modifier.padding(top = 10.dp).fillMaxWidth()) {
            Icon(if (inParlay) Icons.Filled.CheckCircle else Icons.Filled.AddCircleOutline, null, tint = if (inParlay) Green else Sky)
            Spacer(Modifier.width(6.dp))
            Text(if (inParlay) "In your parlay (tap to remove)" else "Add to parlay")
        }
    }
}

private fun fmtLine(x: Double) = if (x % 1.0 == 0.0) x.toInt().toString() else x.toString()

@Composable
private fun CheckBar(c: Check, breakEven: Double) {
    val rate = c.rate
    val color = when { rate == null || c.n < 3 -> Muted; rate > breakEven -> Green; abs(rate - breakEven) < 0.05 -> Gold; else -> Red }
    Column(Modifier.padding(top = 10.dp)) {
        Row {
            Text(c.label, color = Text1, fontSize = 13.sp, modifier = Modifier.weight(1f))
            Text(if (c.n == 0) "no games" else "${c.hits}/${c.n}" + (if (c.pushes > 0) " (${c.pushes} push)" else "") + " · ${pct(rate!!)}", color = color, fontSize = 13.sp, fontWeight = FontWeight.Bold)
        }
        Box(Modifier.padding(top = 4.dp).fillMaxWidth().height(7.dp).clip(CircleShape).background(Line)) {
            Box(Modifier.fillMaxWidth((rate ?: 0.0).toFloat().coerceIn(0f, 1f)).fillMaxHeight().clip(CircleShape).background(color))
        }
    }
}

// ---------------- Parlay ----------------

@Composable
fun ParlayScreen(vm: PropsViewModel) {
    var stake by remember { mutableStateOf("10") }
    val r = Parlay.combine(vm.legs.map { it.prob }, vm.legs.map { it.price }, vm.legs.map { it.gameId })
    Column(Modifier.fillMaxSize()) {
        Hero("PROPS AI", "Parlay builder", if (vm.legs.isEmpty()) null else "${vm.legs.size} legs")
        if (r == null) {
            Empty(Icons.Filled.Layers, "No legs yet", "Tap the + next to any prop to add it here. You'll see the combined chance of every leg hitting, the payout, and the expected value.", null, null)
            return@Column
        }
        LazyColumn(contentPadding = PaddingValues(16.dp)) {
            item {
                val s = stake.toDoubleOrNull() ?: 0.0
                Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(20.dp)).background(Brush.linearGradient(listOf(Blue, Violet))).padding(18.dp)) {
                    Text("CHANCE ALL ${r.legs} HIT", color = Gold, fontSize = 11.sp, fontWeight = FontWeight.Black, letterSpacing = 1.sp)
                    Text(if (r.probability < 0.01) "<1%" else pct(r.probability), color = Text1, fontSize = 44.sp, fontWeight = FontWeight.Black)
                    Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Stat("Odds", Odds.format(r.american), Modifier.weight(1f), light = true)
                        Stat("Break-even", pct(1 / r.decimal), Modifier.weight(1f), light = true)
                        Stat("EV", evText(r.ev), Modifier.weight(1f), if (r.ev > 0) Green else Red, light = true)
                    }
                    Row(Modifier.padding(top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(stake, { stake = it.filter { c -> c.isDigit() || c == '.' } }, singleLine = true, prefix = { Text("$") },
                            label = { Text("Stake") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.width(130.dp))
                        Spacer(Modifier.width(14.dp))
                        Column {
                            Text("Pays", color = Text1.copy(alpha = 0.8f), fontSize = 12.sp)
                            Text("$" + "%,.2f".format(s * r.decimal), color = Text1, fontSize = 22.sp, fontWeight = FontWeight.Black)
                        }
                    }
                }
                if (r.sameGameLegs > 0) {
                    Text("${r.sameGameLegs} legs are from the same game. Same-game legs move together, so books price them as a same-game parlay and the real odds and chance will differ from this.",
                        color = Gold, fontSize = 12.sp, modifier = Modifier.padding(top = 10.dp))
                }
                Text("Prices are each leg's best price, which may be at different books. A parlay pays only at one book, so check its price there.",
                    color = Muted, fontSize = 12.sp, modifier = Modifier.padding(top = 8.dp))
                Row(Modifier.padding(top = 14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Section("Legs", Modifier.weight(1f))
                    TextButton(onClick = vm::clearParlay) { Text("Clear all", color = Red) }
                }
            }
            items(vm.legs, key = { it.id }) { l ->
                Row(Modifier.fillMaxWidth().padding(bottom = 8.dp).clip(RoundedCornerShape(14.dp)).background(Panel).padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(l.grade.label, color = gradeColor(l.grade), fontWeight = FontWeight.Black, modifier = Modifier.width(44.dp))
                    Column(Modifier.weight(1f)) {
                        Text(l.subject, color = Text1, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text("${l.market}: ${l.label}", color = Text1, fontSize = 13.sp)
                        Text("${Odds.format(l.price)} at ${l.book} · ${l.game}", color = Muted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                    Text(pct(l.prob), color = Text1, fontWeight = FontWeight.Black)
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
        item { Hero("PROPS AI", "Settings", null) }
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
fun Hero(kicker: String, title: String, sub: String?) {
    Column(Modifier.fillMaxWidth().background(Brush.linearGradient(listOf(Color(0xFF0B1430), Blue, Violet))).statusBarsPadding().padding(20.dp, 12.dp, 20.dp, 16.dp)) {
        Text(kicker, color = Gold, fontSize = 12.sp, fontWeight = FontWeight.Black, letterSpacing = 2.sp)
        Text(title, color = Text1, fontSize = 28.sp, fontWeight = FontWeight.Black)
        sub?.let { Text(it, color = Text1.copy(alpha = 0.8f), fontSize = 13.sp) }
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
