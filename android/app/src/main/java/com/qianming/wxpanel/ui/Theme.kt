package com.qianming.wxpanel.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

private val LightColors = lightColorScheme(
    primary = Color(0xFF07C160),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFE8F9EF),
    onPrimaryContainer = Color(0xFF046B38),
    secondary = Color(0xFF576B95),
    background = Color(0xFFF4F6F8),
    surface = Color.White,
    surfaceVariant = Color(0xFFF0F2F5),
    outline = Color(0xFFDDE1E6),
    error = Color(0xFFFF4D4F)
)

private val DarkColors = darkColorScheme(
    primary = Color(0xFF3FB950),
    onPrimary = Color(0xFF04170A),
    primaryContainer = Color(0xFF12341C),
    onPrimaryContainer = Color(0xFFB7F0C4),
    secondary = Color(0xFF8B949E),
    background = Color(0xFF0B0F14),
    surface = Color(0xFF141A21),
    surfaceVariant = Color(0xFF1C242E),
    outline = Color(0xFF30363D),
    error = Color(0xFFF85149)
)

/** 面板配色：浅色沿用微信绿，深色沿用面板深色主题 */
@Composable
fun WxPanelTheme(
    dark: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit
) {
    MaterialTheme(
        colorScheme = if (dark) DarkColors else LightColors,
        typography = Typography(),
        content = content
    )
}
