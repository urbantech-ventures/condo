package org.condo.app.ui.theme

import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val Purple700 = Color(0xFF5B21B6)
val Purple600 = Color(0xFF6D28D9)
val Purple500 = Color(0xFF7C3AED)
val Purple100 = Color(0xFFEDE9FE)
val Purple50 = Color(0xFFF5F3FF)
val Background = Color(0xFFFAFAFA)
val Surface = Color(0xFFFFFFFF)
val OnSurface = Color(0xFF1E1E1E)
val OnSurfaceVariant = Color(0xFF525252)
val ErrorRed = Color(0xFFEF4444)
val ScoreGreen = Color(0xFF22C55E)
val ScoreYellow = Color(0xFFFBBF24)

private val LightColorScheme = lightColorScheme(
    primary = Purple700,
    onPrimary = Color.White,
    primaryContainer = Purple100,
    onPrimaryContainer = Purple700,
    secondary = Purple600,
    onSecondary = Color.White,
    background = Background,
    surface = Surface,
    onBackground = OnSurface,
    onSurface = OnSurface,
    onSurfaceVariant = OnSurfaceVariant,
    error = ErrorRed,
    onError = Color.White,
    outline = Color(0xFFDDDDDD),
    surfaceVariant = Color(0xFFF5F5F5)
)

@Composable
fun CondoTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = LightColorScheme,
        content = content
    )
}
