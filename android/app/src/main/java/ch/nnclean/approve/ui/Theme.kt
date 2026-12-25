package ch.nnclean.approve.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

// Brand colours from generator/assets/brand.json
val BrandPrimary = Color(0xFF0F75BC)
val BrandDark = Color(0xFF0F4C9D)
val BrandAccent = Color(0xFF00A4E6)
val BrandNavy = Color(0xFF172B6E)
val Ok = Color(0xFF1E8E3E)
val Warn = Color(0xFFB3261E)
val Pending = Color(0xFF9A5B00) // orange, dark enough to read as text
val WhatsAppGreen = Color(0xFF1B8755) // darker than WhatsApp's green so white text stays readable

private val Colors = lightColorScheme(
    primary = BrandPrimary,
    onPrimary = Color.White,
    primaryContainer = Color(0xFFD9ECFA),
    onPrimaryContainer = BrandNavy,
    secondary = BrandAccent,
    secondaryContainer = Color(0xFFD9ECFA), // selected tab
    onSecondaryContainer = BrandNavy,
    tertiary = BrandDark,
    background = Color(0xFFF7FAFD),
    surface = Color.White,
    surfaceContainerLow = Color.White,
    surfaceContainer = Color(0xFFF1F6FB),
    surfaceContainerHigh = Color.White, // dialogs
    surfaceContainerHighest = Color(0xFFE8F0F8), // cards
    error = Warn,
)

@Composable
fun NncleanTheme(content: @Composable () -> Unit) = MaterialTheme(colorScheme = Colors, content = content)
