package app.homeflix.tv.ui.theme

import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.tv.material3.MaterialTheme
import androidx.tv.material3.darkColorScheme

val Amber = Color(0xFFF5A623)
val Background = Color(0xFF0B0E17)
val SurfaceDark = Color(0xFF161B28)
val TextDim = Color(0xFFB4BAC8)

private val colors = darkColorScheme(
    primary = Amber,
    onPrimary = Color(0xFF1A1200),
    secondary = Color(0xFF8AB4F8),
    background = Background,
    onBackground = Color.White,
    surface = SurfaceDark,
    onSurface = Color.White,
    surfaceVariant = Color(0xFF232A3B),
    onSurfaceVariant = TextDim,
    border = Amber,
)

@Composable
fun HomeFlixTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = colors, content = content)
}
