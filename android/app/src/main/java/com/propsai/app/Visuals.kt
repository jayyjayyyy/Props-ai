package com.propsai.app

import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.SportsBasketball
import androidx.compose.material.icons.filled.SportsFootball
import androidx.compose.material.icons.filled.SportsHockey
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.roundToInt

val Amber = Color(0xFFFFB020)
val Lime = Color(0xFFA3E635)
val Pink = Color(0xFFEC4899)

/** Red under 45%, amber, lime, then green from 65%. */
fun probColor(p: Double): Color = when {
    p < 0.45 -> Red
    p < 0.55 -> Amber
    p < 0.65 -> Lime
    else -> Green
}

fun leagueIcon(l: League): ImageVector = when (l) {
    League.NBA, League.NCAAB -> Icons.Filled.SportsBasketball
    League.NHL -> Icons.Filled.SportsHockey
    League.NFL, League.NCAAF -> Icons.Filled.SportsFootball
}

private val TeamPalette = listOf(
    Color(0xFF2F6BFF), Color(0xFF8B5CF6), Color(0xFFEC4899), Color(0xFFF97316), Color(0xFF14B8A6),
    Color(0xFF22C55E), Color(0xFFEAB308), Color(0xFF06B6D4), Color(0xFFEF4444), Color(0xFF6366F1),
)

fun teamColor(name: String): Color = TeamPalette[Math.floorMod(name.hashCode(), TeamPalette.size)]

/** "Boston Celtics" -> "CEL" (the nickname, so every team is distinct within a league). */
fun teamInitials(name: String): String = name.trim().split(" ").last().take(3).uppercase()

/** Plays its animation once, the first time the element appears. */
@Composable
private fun appear(target: Float, millis: Int = 900): Float {
    var started by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { started = true }
    val v by animateFloatAsState(if (started) target else 0f, tween(millis, easing = FastOutSlowInEasing), label = "appear")
    return v
}

/** Round, glowing team badge in a color picked from the team name. */
@Composable
fun TeamBadge(name: String, size: Dp = 40.dp) {
    val c = teamColor(name)
    Box(
        Modifier.size(size).shadow(10.dp, CircleShape, ambientColor = c, spotColor = c).clip(CircleShape)
            .background(Brush.linearGradient(listOf(c, c.copy(alpha = 0.55f))))
            .border(1.5.dp, Color.White.copy(alpha = 0.25f), CircleShape),
        contentAlignment = Alignment.Center,
    ) {
        Text(teamInitials(name), color = Color.White, fontWeight = FontWeight.Black, fontSize = (size.value * 0.3f).sp, letterSpacing = 0.5.sp)
    }
}

/**
 * Ring gauge for a probability: a 270° track that fills red → amber → green, with a soft glow,
 * and the percentage counting up in the middle.
 */
@Composable
fun ProbRing(prob: Double, size: Dp, stroke: Dp = 6.dp, caption: String? = null, textSize: Float = 15f) {
    val target = prob.toFloat().coerceIn(0f, 1f)
    val anim = appear(target)
    val col = probColor(prob)
    Box(Modifier.size(size), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val sw = stroke.toPx()
            val d = this.size.minDimension - sw * 2
            val tl = Offset((this.size.width - d) / 2, (this.size.height - d) / 2)
            val sz = Size(d, d)
            drawArc(Line, 135f, 270f, false, tl, sz, style = Stroke(sw, cap = StrokeCap.Round))
            if (anim > 0.001f) {
                drawArc(col.copy(alpha = 0.22f), 135f, 270f * anim, false, tl, sz, style = Stroke(sw * 2.4f, cap = StrokeCap.Round))
                drawArc(
                    Brush.linearGradient(listOf(Red, Amber, Green), Offset(0f, 0f), Offset(this.size.width, 0f)),
                    135f, 270f * anim, false, tl, sz, style = Stroke(sw, cap = StrokeCap.Round),
                )
            }
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text("${(anim * 100).roundToInt()}%", color = col, fontWeight = FontWeight.Black, fontSize = textSize.sp)
            caption?.let { Text(it, color = Muted, fontSize = (textSize * 0.42f).sp, fontWeight = FontWeight.Bold) }
        }
    }
}

/** Big half-circle gauge for the parlay screen. */
@Composable
fun HalfGauge(prob: Double, width: Dp = 260.dp, caption: String) {
    val anim = appear(prob.toFloat().coerceIn(0f, 1f), 1200)
    val col = probColor(prob)
    Box(Modifier.width(width).height(width * 0.62f), contentAlignment = Alignment.BottomCenter) {
        Canvas(Modifier.fillMaxSize()) {
            val sw = 18.dp.toPx()
            val d = this.size.width - sw * 2
            val tl = Offset(sw, sw)
            val sz = Size(d, d)
            drawArc(Line, 180f, 180f, false, tl, sz, style = Stroke(sw, cap = StrokeCap.Round))
            if (anim > 0.001f) {
                drawArc(col.copy(alpha = 0.25f), 180f, 180f * anim, false, tl, sz, style = Stroke(sw * 2.2f, cap = StrokeCap.Round))
                drawArc(
                    Brush.linearGradient(listOf(Red, Amber, Green), Offset(0f, 0f), Offset(this.size.width, 0f)),
                    180f, 180f * anim, false, tl, sz, style = Stroke(sw, cap = StrokeCap.Round),
                )
            }
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.padding(bottom = 4.dp)) {
            Text(if (prob < 0.01) "<1%" else "${(anim * 100).roundToInt()}%", color = col, fontSize = 46.sp, fontWeight = FontWeight.Black)
            Text(caption, color = Text1.copy(alpha = 0.8f), fontSize = 13.sp, fontWeight = FontWeight.Bold)
        }
    }
}

/** Letter grade in a tile. A and B glow. */
@Composable
fun GradeBadge(g: Grade, size: Dp = 26.dp) {
    val c = gradeColor(g)
    val glow = g == Grade.A || g == Grade.B
    val shape = RoundedCornerShape(size * 0.3f)
    Box(
        Modifier.size(size)
            .then(if (glow) Modifier.shadow(8.dp, shape, ambientColor = c, spotColor = c) else Modifier)
            .clip(shape)
            .background(if (glow) Brush.linearGradient(listOf(c, c.copy(alpha = 0.65f))) else SolidColor(c.copy(alpha = 0.16f))),
        contentAlignment = Alignment.Center,
    ) {
        Text(g.label, color = if (glow) Ink else c, fontWeight = FontWeight.Black, fontSize = if (g == Grade.PASS) (size.value * 0.27f).sp else (size.value * 0.55f).sp)
    }
}

/** Small rounded label. */
@Composable
fun Pill(text: String, color: Color, filled: Boolean = false, icon: ImageVector? = null) {
    Row(
        Modifier.clip(CircleShape).background(if (filled) color else color.copy(alpha = 0.16f)).padding(horizontal = 9.dp, vertical = 3.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        icon?.let {
            Icon(it, null, tint = if (filled) Ink else color, modifier = Modifier.size(12.dp))
            Spacer(Modifier.width(3.dp))
        }
        Text(text, color = if (filled) Ink else color, fontSize = 11.sp, fontWeight = FontWeight.Black, maxLines = 1)
    }
}

/** Card surface with a gradient edge in the accent color; [strong] adds a colored glow. */
fun Modifier.glowCard(accent: Color, strong: Boolean = false, radius: Dp = 18.dp): Modifier {
    val shape = RoundedCornerShape(radius)
    return this
        .then(if (strong) Modifier.shadow(16.dp, shape, ambientColor = accent, spotColor = accent) else Modifier)
        .clip(shape)
        .background(Brush.linearGradient(listOf(Panel2, Panel)))
        .border(
            1.dp,
            Brush.linearGradient(listOf(accent.copy(alpha = if (strong) 0.95f else 0.45f), accent.copy(alpha = 0.08f), Line.copy(alpha = 0.6f))),
            shape,
        )
}

/** Progress bar that fills on appear, with an optional white tick (e.g. the break-even point). */
@Composable
fun AnimatedBar(fraction: Float, color: Color, marker: Float? = null, height: Dp = 8.dp) {
    val f = appear(fraction.coerceIn(0f, 1f), 800)
    Box(Modifier.fillMaxWidth().height(height).clip(CircleShape).background(Line)) {
        Box(Modifier.fillMaxWidth(f).fillMaxHeight().clip(CircleShape).background(Brush.horizontalGradient(listOf(color.copy(alpha = 0.5f), color))))
        marker?.let { m ->
            Canvas(Modifier.fillMaxSize()) {
                val x = this.size.width * m.coerceIn(0f, 1f)
                drawLine(Text1, Offset(x, 0f), Offset(x, this.size.height), strokeWidth = 2.5.dp.toPx())
            }
        }
    }
}

/** Spinning gradient ring shown while the checks run. */
@Composable
fun ScanningLoader(text: String) {
    val t = rememberInfiniteTransition(label = "scan")
    val angle by t.animateFloat(0f, 360f, infiniteRepeatable(tween(1100, easing = LinearEasing)), label = "angle")
    val pulse by t.animateFloat(0.6f, 1f, infiniteRepeatable(tween(700), RepeatMode.Reverse), label = "pulse")
    Column(Modifier.fillMaxWidth().padding(36.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Box(Modifier.size(96.dp), contentAlignment = Alignment.Center) {
            Canvas(Modifier.fillMaxSize()) {
                rotate(angle) {
                    drawArc(
                        Brush.sweepGradient(listOf(Color.Transparent, Sky, Violet, Gold)),
                        0f, 320f, false, style = Stroke(9.dp.toPx(), cap = StrokeCap.Round),
                    )
                }
            }
            Box(Modifier.size(46.dp * pulse).clip(CircleShape).background(Brush.radialGradient(listOf(Gold.copy(alpha = 0.6f), Color.Transparent))))
        }
        Text(text.ifBlank { "Running the checks…" }, color = Text1, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 14.dp))
    }
}

/** Header background that slowly drifts between blue, violet and pink. */
@Composable
fun animatedHeroBrush(): Brush {
    val t = rememberInfiniteTransition(label = "hero")
    val x by t.animateFloat(0f, 600f, infiniteRepeatable(tween(7000, easing = LinearEasing), RepeatMode.Reverse), label = "x")
    return Brush.linearGradient(listOf(Color(0xFF0B1430), Blue, Violet, Pink.copy(alpha = 0.85f)), Offset(x - 300f, 0f), Offset(x + 900f, 700f))
}

/** Row of equal-width stat tiles. */
@Composable
fun StatStrip(items: List<Triple<String, String, Color>>, modifier: Modifier = Modifier) {
    Row(modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        items.forEach { (label, value, color) ->
            Column(Modifier.weight(1f).clip(RoundedCornerShape(12.dp)).background(Ink.copy(alpha = 0.45f)).padding(horizontal = 10.dp, vertical = 8.dp)) {
                Text(label.uppercase(), color = Muted, fontSize = 9.sp, fontWeight = FontWeight.Black, maxLines = 1, letterSpacing = 0.5.sp)
                Text(value, color = color, fontSize = 18.sp, fontWeight = FontWeight.Black, maxLines = 1)
            }
        }
    }
}
