package com.propsai.app

import android.app.Application
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/** A parlay leg: one side of one checked prop. */
data class Leg(
    val id: String, val gameId: String, val game: String, val subject: String, val market: String,
    val label: String, val prob: Double, val price: Int, val book: String, val grade: Grade,
)

class PropsViewModel(app: Application) : AndroidViewModel(app) {
    private val prefs = app.getSharedPreferences("props", Context.MODE_PRIVATE)

    /** Your own key if you saved one in Settings, otherwise the key built into the app. */
    var apiKey by mutableStateOf(prefs.getString("odds_key", "").orEmpty().ifBlank { BuildConfig.ODDS_API_KEY })
        private set
    val usingBuiltInKey get() = prefs.getString("odds_key", "").isNullOrBlank() && BuildConfig.ODDS_API_KEY.isNotBlank()
    var league by mutableStateOf(League.NBA)
        private set
    var games by mutableStateOf<List<Game>?>(null)
        private set
    var gamesError by mutableStateOf<String?>(null)
        private set
    var loadingGames by mutableStateOf(false)
        private set
    var selected by mutableStateOf<Game?>(null)
        private set
    val reports = mutableStateMapOf<String, GameReport>()
    var analyzing by mutableStateOf<String?>(null)
        private set
    var progress by mutableStateOf("")
        private set
    var analyzeError by mutableStateOf<String?>(null)
        private set
    val legs = mutableStateListOf<Leg>()
    var credits by mutableStateOf(OddsApi.remaining)
        private set
    private var job: Job? = null

    init {
        if (apiKey.isNotBlank()) loadGames()
    }

    fun saveKey(k: String) {
        prefs.edit().putString("odds_key", k.trim()).apply()
        apiKey = k.trim().ifBlank { BuildConfig.ODDS_API_KEY }
        Net.clear()
        loadGames()
    }

    fun pickLeague(l: League) {
        if (l == league && games != null) return
        league = l
        loadGames()
    }

    fun loadGames() {
        if (apiKey.isBlank()) return
        job?.cancel()
        loadingGames = true
        gamesError = null
        games = null
        val l = league
        job = viewModelScope.launch {
            try {
                val list = OddsApi.games(l, apiKey)
                games = list
                credits = OddsApi.remaining
            } catch (e: CancellationException) {
                throw e // a newer league tap replaced this load; it shows its own result
            } catch (e: Exception) {
                gamesError = e.message ?: "Couldn't load games."
            } finally {
                if (isActive) loadingGames = false
            }
        }
    }

    fun open(g: Game?) {
        selected = g
        analyzeError = null
    }

    fun analyze(g: Game) {
        if (analyzing != null) return
        analyzing = g.id
        analyzeError = null
        viewModelScope.launch {
            try {
                reports[g.id] = Engine.analyze(g, apiKey) { progress = it }
            } catch (e: Exception) {
                analyzeError = e.message ?: "Something went wrong running the checks."
            } finally {
                credits = OddsApi.remaining
                analyzing = null
                progress = ""
            }
        }
    }

    fun inParlay(id: String) = legs.any { it.id == id }

    fun toggleLeg(p: PropPick, useOther: Boolean = false) {
        val label = if (useOther) p.otherLabel else p.pickLabel
        val a = if (useOther) p.other else p.pick
        val id = p.id + "|" + label
        val existing = legs.indexOfFirst { it.id == id }
        if (existing >= 0) { legs.removeAt(existing); return }
        // Only one side of the same prop at a time.
        legs.removeAll { it.id.startsWith(p.id + "|") }
        legs += Leg(id, p.game.id, "${p.game.away} @ ${p.game.home}", p.subject, p.market, label, a.finalProb, a.bestPrice, a.bestBook, a.grade)
    }

    fun removeLeg(id: String) { legs.removeAll { it.id == id } }
    fun clearParlay() = legs.clear()
}

private enum class Tab(val label: String, val icon: ImageVector) {
    SLATE("Slate", Icons.Filled.SportsBasketball),
    PARLAY("Parlay", Icons.Filled.Layers),
    SETTINGS("Settings", Icons.Filled.Settings),
}

class MainActivity : ComponentActivity() {
    private val vm: PropsViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        CrashLog.install(this)
        val lastCrash = CrashLog.take(this)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(primary = Sky, onPrimary = Ink, secondary = Gold, background = Ink, surface = Panel, surfaceContainer = Panel, onSurface = Text1)) {
                Surface(color = Ink, modifier = Modifier.fillMaxSize()) { App(vm, ::openUrl) }
                var crash by remember { mutableStateOf(lastCrash) }
                crash?.let { text -> CrashDialog(text) { crash = null } }
            }
        }
    }

    private fun openUrl(url: String) {
        runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) }
    }
}

@Composable
private fun App(vm: PropsViewModel, openUrl: (String) -> Unit) {
    var tab by rememberSaveable { mutableStateOf(if (vm.apiKey.isBlank()) Tab.SETTINGS else Tab.SLATE) }
    BackHandler(enabled = vm.selected != null && tab == Tab.SLATE) { vm.open(null) }
    Scaffold(
        containerColor = Ink,
        // Each screen pads its own header for the status bar.
        contentWindowInsets = WindowInsets(0, 0, 0, 0),
        bottomBar = {
            NavigationBar(containerColor = Panel) {
                Tab.entries.forEach { t ->
                    NavigationBarItem(
                        selected = tab == t,
                        onClick = { tab = t },
                        icon = {
                            if (t == Tab.PARLAY && vm.legs.isNotEmpty()) BadgedBox(badge = { Badge(containerColor = Gold, contentColor = Ink) { Text("${vm.legs.size}") } }) { Icon(t.icon, null) }
                            else Icon(t.icon, null)
                        },
                        label = { Text(t.label, fontSize = 11.sp) },
                        colors = NavigationBarItemDefaults.colors(selectedIconColor = Ink, indicatorColor = Gold, selectedTextColor = Gold, unselectedIconColor = Muted, unselectedTextColor = Muted),
                    )
                }
            }
        },
    ) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            when (tab) {
                Tab.SLATE -> if (vm.selected == null) SlateScreen(vm, onSettings = { tab = Tab.SETTINGS }) else GameScreen(vm, vm.selected!!)
                Tab.PARLAY -> ParlayScreen(vm)
                Tab.SETTINGS -> SettingsScreen(vm, openUrl)
            }
        }
    }
}

/** If the app ever closes on its own, the error is saved and shown on the next open so it can be sent along. */
object CrashLog {
    fun install(ctx: Context) {
        val prefs = ctx.applicationContext.getSharedPreferences("props", Context.MODE_PRIVATE)
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            runCatching { prefs.edit().putString("last_crash", e.stackTraceToString().take(4000)).commit() }
            previous?.uncaughtException(t, e)
        }
    }

    fun take(ctx: Context): String? {
        val prefs = ctx.getSharedPreferences("props", Context.MODE_PRIVATE)
        return prefs.getString("last_crash", null)?.also { prefs.edit().remove("last_crash").apply() }
    }
}

@Composable
private fun CrashDialog(text: String, onDismiss: () -> Unit) {
    val clipboard = androidx.compose.ui.platform.LocalClipboardManager.current
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Panel,
        title = { Text("Props AI closed unexpectedly last time") },
        text = {
            androidx.compose.foundation.layout.Column {
                Text("Screenshot this or tap Copy and send it over so it can be fixed.", color = Muted)
                Text(text.lines().take(12).joinToString("\n"), color = Text1, fontSize = 11.sp, modifier = Modifier.padding(top = 8.dp))
            }
        },
        confirmButton = { TextButton(onClick = { clipboard.setText(androidx.compose.ui.text.AnnotatedString(text)); onDismiss() }) { Text("Copy") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Close") } },
    )
}
