package org.emt.emttranslator.ui.theme

import androidx.annotation.DrawableRes
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import org.emt.emttranslator.R

@Immutable
data class EMTCharacterPalette(
    val id: String,
    val title: String,
    val subtitle: String,
    val isLight: Boolean,
    val bg: Color,
    val surface: Color,
    val surfaceAlt: Color,
    val accent: Color,
    val accentSoft: Color,
    val accentOn: Color,
    val accentSoftOn: Color,
    val secondary: Color,
    val text: Color,
    val textSub: Color,
    val textMuted: Color,
    val divider: Color,
    val outline: Color,
    val success: Color,
    val warning: Color,
    val danger: Color,
    val dangerContainer: Color,
    val dangerOn: Color,
    val pillBg: Color,
    val pillBorder: Color,
    val snackbarBg: Color,
    val snackbarOn: Color,
    val previewDots: List<Color>,
    @DrawableRes val bgArtRes: Int,
)

// Komikku / Mihon-inspired matte M3 palettes: low-saturation tonal surfaces,
// off-white text (no OLED halation), pastel/matte accents, solid matte containers.

val EmiliaPalette = EMTCharacterPalette(
    id = "emilia",
    title = "Emilia",
    subtitle = "Koyu",
    isLight = false,
    bg = Color(0xFF15141B),
    surface = Color(0xFF1E1C26),
    surfaceAlt = Color(0xFF282534),
    accent = Color(0xFFA698D9),
    accentSoft = Color(0xFF2C2640),
    accentOn = Color(0xFF181426),
    accentSoftOn = Color(0xFFD9D1F2),
    secondary = Color(0xFF8FB8CC),
    text = Color(0xFFE3E1EA),
    textSub = Color(0xFFACA8BA),
    textMuted = Color(0xFF8A869B),
    divider = Color(0xFF2E2B3B),
    outline = Color(0xFF4B475E),
    success = Color(0xFF7BC49A),
    warning = Color(0xFFD9B26F),
    danger = Color(0xFFD97B7B),
    dangerContainer = Color(0xFF3E2226),
    dangerOn = Color(0xFFF4CACA),
    pillBg = Color(0xF21E1C26),
    pillBorder = Color(0xFF343044),
    snackbarBg = Color(0xFF2B2838),
    snackbarOn = Color(0xFFE8E6F0),
    previewDots = listOf(Color(0xFF2E2A40), Color(0xFFA698D9), Color(0xFF8FB8CC)),
    bgArtRes = R.drawable.theme_art_emilia,
)

val RemPalette = EMTCharacterPalette(
    id = "rem",
    title = "Rem",
    subtitle = "Koyu",
    isLight = false,
    bg = Color(0xFF14181F),
    surface = Color(0xFF1C222C),
    surfaceAlt = Color(0xFF252D3A),
    accent = Color(0xFF7FAFD4),
    accentSoft = Color(0xFF203042),
    accentOn = Color(0xFF0E1924),
    accentSoftOn = Color(0xFFCAE0F2),
    secondary = Color(0xFF9CB4CC),
    text = Color(0xFFE0E6EE),
    textSub = Color(0xFFA4B1C2),
    textMuted = Color(0xFF8292A6),
    divider = Color(0xFF2A3342),
    outline = Color(0xFF455369),
    success = Color(0xFF7BC49A),
    warning = Color(0xFFD9B26F),
    danger = Color(0xFFD97B7B),
    dangerContainer = Color(0xFF3D2228),
    dangerOn = Color(0xFFF4CACA),
    pillBg = Color(0xF21C222C),
    pillBorder = Color(0xFF313C4E),
    snackbarBg = Color(0xFF262F3E),
    snackbarOn = Color(0xFFE5ECF5),
    previewDots = listOf(Color(0xFF253244), Color(0xFF7FAFD4), Color(0xFF9CB4CC)),
    bgArtRes = R.drawable.theme_art_rem,
)

val BeatricePalette = EMTCharacterPalette(
    id = "beatrice",
    title = "Beatrice",
    subtitle = "Açık",
    isLight = true,
    bg = Color(0xFFEFEAE0),
    surface = Color(0xFFE5DFD3),
    surfaceAlt = Color(0xFFDAD2C4),
    accent = Color(0xFF8C5A2B),
    accentSoft = Color(0xFFDECBB5),
    accentOn = Color(0xFFFAF6F0),
    accentSoftOn = Color(0xFF4A2E14),
    secondary = Color(0xFF944E63),
    text = Color(0xFF26201B),
    textSub = Color(0xFF5A4E43),
    textMuted = Color(0xFF6E6154),
    divider = Color(0xFFD0C6B6),
    outline = Color(0xFFA99B87),
    success = Color(0xFF3A7A58),
    warning = Color(0xFF9B6820),
    danger = Color(0xFFA63A3A),
    dangerContainer = Color(0xFFE8CECE),
    dangerOn = Color(0xFF6B1E1E),
    pillBg = Color(0xF2E5DFD3),
    pillBorder = Color(0xFFC7BCA9),
    snackbarBg = Color(0xFF362E27),
    snackbarOn = Color(0xFFF5EFE6),
    previewDots = listOf(Color(0xFFDAD2C4), Color(0xFF8C5A2B), Color(0xFF944E63)),
    bgArtRes = R.drawable.theme_art_beatrice,
)

val SubaruPalette = EMTCharacterPalette(
    id = "subaru",
    title = "Subaru",
    subtitle = "Koyu",
    isLight = false,
    bg = Color(0xFF171619),
    surface = Color(0xFF201E23),
    surfaceAlt = Color(0xFF2A282E),
    accent = Color(0xFFD99866),
    accentSoft = Color(0xFF3A2B20),
    accentOn = Color(0xFF1E1208),
    accentSoftOn = Color(0xFFF0CEB4),
    secondary = Color(0xFFC8A66B),
    text = Color(0xFFE5E2E0),
    textSub = Color(0xFFADA7A3),
    textMuted = Color(0xFF8E8884),
    divider = Color(0xFF302E35),
    outline = Color(0xFF4E4B57),
    success = Color(0xFF7BC49A),
    warning = Color(0xFFD9B26F),
    danger = Color(0xFFD97B7B),
    dangerContainer = Color(0xFF3F2326),
    dangerOn = Color(0xFFF4CACA),
    pillBg = Color(0xF2201E23),
    pillBorder = Color(0xFF38353E),
    snackbarBg = Color(0xFF2D2A32),
    snackbarOn = Color(0xFFECE9E6),
    previewDots = listOf(Color(0xFF2D2A33), Color(0xFFD99866), Color(0xFFC8A66B)),
    bgArtRes = R.drawable.theme_art_subaru,
)

val ReinhardPalette = EMTCharacterPalette(
    id = "reinhard",
    title = "Reinhard",
    subtitle = "Açık",
    isLight = true,
    bg = Color(0xFFEEF1F6),
    surface = Color(0xFFE3E8F0),
    surfaceAlt = Color(0xFFD7DFEA),
    accent = Color(0xFFB53B45),
    accentSoft = Color(0xFFE8D3D6),
    accentOn = Color(0xFFFCF9F9),
    accentSoftOn = Color(0xFF5C1920),
    secondary = Color(0xFF2E6499),
    text = Color(0xFF1C222D),
    textSub = Color(0xFF485466),
    textMuted = Color(0xFF5C697C),
    divider = Color(0xFFCDD5E0),
    outline = Color(0xFFA5B1C2),
    success = Color(0xFF2E7D57),
    warning = Color(0xFF9B6820),
    danger = Color(0xFFA63A3A),
    dangerContainer = Color(0xFFEAD2D5),
    dangerOn = Color(0xFF6B1E1E),
    pillBg = Color(0xF2E3E8F0),
    pillBorder = Color(0xFFC5CFDC),
    snackbarBg = Color(0xFF242B38),
    snackbarOn = Color(0xFFF3F6FA),
    previewDots = listOf(Color(0xFFD7DFEA), Color(0xFFB53B45), Color(0xFF2E6499)),
    bgArtRes = R.drawable.theme_art_reinhard,
)

val PriscillaPalette = EMTCharacterPalette(
    id = "priscilla",
    title = "Priscilla",
    subtitle = "Koyu",
    isLight = false,
    bg = Color(0xFF181215),
    surface = Color(0xFF22191D),
    surfaceAlt = Color(0xFF2D2127),
    accent = Color(0xFFDE6E7B),
    accentSoft = Color(0xFF3D1E26),
    accentOn = Color(0xFF220C10),
    accentSoftOn = Color(0xFFF7CDD2),
    secondary = Color(0xFFDDA868),
    text = Color(0xFFECE3E5),
    textSub = Color(0xFFB9A5AA),
    textMuted = Color(0xFF968187),
    divider = Color(0xFF32242A),
    outline = Color(0xFF523C45),
    success = Color(0xFF7BC49A),
    warning = Color(0xFFD9B26F),
    danger = Color(0xFFE07B7B),
    dangerContainer = Color(0xFF422127),
    dangerOn = Color(0xFFF6CACA),
    pillBg = Color(0xF222191D),
    pillBorder = Color(0xFF3D2B33),
    snackbarBg = Color(0xFF2E2228),
    snackbarOn = Color(0xFFF2E9EB),
    previewDots = listOf(Color(0xFF3D1E26), Color(0xFFDE6E7B), Color(0xFFDDA868)),
    bgArtRes = R.drawable.theme_art_priscilla,
)

val AlPalette = EMTCharacterPalette(
    id = "al",
    title = "Al",
    subtitle = "Koyu",
    isLight = false,
    bg = Color(0xFF141715),
    surface = Color(0xFF1D221E),
    surfaceAlt = Color(0xFF272D28),
    accent = Color(0xFF8BB384),
    accentSoft = Color(0xFF243324),
    accentOn = Color(0xFF101A0F),
    accentSoftOn = Color(0xFFCDE3C9),
    secondary = Color(0xFFD6895C),
    text = Color(0xFFE3E6E2),
    textSub = Color(0xFFA5AEA5),
    textMuted = Color(0xFF848E84),
    divider = Color(0xFF2B322C),
    outline = Color(0xFF475248),
    success = Color(0xFF7BC49A),
    warning = Color(0xFFD9B26F),
    danger = Color(0xFFD97B7B),
    dangerContainer = Color(0xFF3D2324),
    dangerOn = Color(0xFFF4CACA),
    pillBg = Color(0xF21D221E),
    pillBorder = Color(0xFF363E37),
    snackbarBg = Color(0xFF272E28),
    snackbarOn = Color(0xFFE9EDE8),
    previewDots = listOf(Color(0xFF272D28), Color(0xFF8BB384), Color(0xFFD6895C)),
    bgArtRes = R.drawable.theme_art_al,
)

val MadelynPalette = EMTCharacterPalette(
    id = "madelyn",
    title = "Madelyn",
    subtitle = "Koyu",
    isLight = false,
    bg = Color(0xFF11171B),
    surface = Color(0xFF192228),
    surfaceAlt = Color(0xFF222E36),
    accent = Color(0xFF67C2C7),
    accentSoft = Color(0xFF1B3438),
    accentOn = Color(0xFF0A1C1E),
    accentSoftOn = Color(0xFFC2ECEF),
    secondary = Color(0xFFDFB76B),
    text = Color(0xFFE1EAEC),
    textSub = Color(0xFF9FB4BA),
    textMuted = Color(0xFF7D959C),
    divider = Color(0xFF24323A),
    outline = Color(0xFF3E535F),
    success = Color(0xFF7BC49A),
    warning = Color(0xFFD9B26F),
    danger = Color(0xFFD97B7B),
    dangerContainer = Color(0xFF3C2227),
    dangerOn = Color(0xFFF4CACA),
    pillBg = Color(0xF2192228),
    pillBorder = Color(0xFF2E3F49),
    snackbarBg = Color(0xFF212D35),
    snackbarOn = Color(0xFFE8F1F3),
    previewDots = listOf(Color(0xFF1B3438), Color(0xFF67C2C7), Color(0xFFDFB76B)),
    bgArtRes = R.drawable.theme_art_madelyn,
)

val AllCharacterPalettes = listOf(
    EmiliaPalette,
    RemPalette,
    BeatricePalette,
    SubaruPalette,
    ReinhardPalette,
    PriscillaPalette,
    AlPalette,
    MadelynPalette,
)

fun paletteForId(id: String?): EMTCharacterPalette = when (id?.lowercase()) {
    "rem" -> RemPalette
    "beatrice", "light" -> BeatricePalette
    "subaru" -> SubaruPalette
    "reinhard" -> ReinhardPalette
    "priscilla" -> PriscillaPalette
    "al" -> AlPalette
    "madelyn" -> MadelynPalette
    else -> EmiliaPalette
}

@OptIn(ExperimentalTextApi::class)
val PlusJakartaSans = FontFamily(
    Font(
        resId = R.font.plus_jakarta_sans,
        weight = FontWeight.Normal,
        variationSettings = FontVariation.Settings(FontVariation.weight(400)),
    ),
    Font(
        resId = R.font.plus_jakarta_sans,
        weight = FontWeight.Medium,
        variationSettings = FontVariation.Settings(FontVariation.weight(500)),
    ),
    Font(
        resId = R.font.plus_jakarta_sans,
        weight = FontWeight.SemiBold,
        variationSettings = FontVariation.Settings(FontVariation.weight(600)),
    ),
    Font(
        resId = R.font.plus_jakarta_sans,
        weight = FontWeight.Bold,
        variationSettings = FontVariation.Settings(FontVariation.weight(700)),
    ),
)

@OptIn(ExperimentalTextApi::class)
val LiterataFont = FontFamily(
    Font(
        resId = R.font.literata,
        weight = FontWeight.Normal,
        variationSettings = FontVariation.Settings(FontVariation.weight(400)),
    ),
    Font(
        resId = R.font.literata,
        weight = FontWeight.Medium,
        variationSettings = FontVariation.Settings(FontVariation.weight(500)),
    ),
    Font(
        resId = R.font.literata,
        weight = FontWeight.SemiBold,
        variationSettings = FontVariation.Settings(FontVariation.weight(600)),
    ),
    Font(
        resId = R.font.literata,
        weight = FontWeight.Bold,
        variationSettings = FontVariation.Settings(FontVariation.weight(700)),
    ),
)

private val EMTTypography = Typography(
    displaySmall = TextStyle(
        fontFamily = PlusJakartaSans,
        fontWeight = FontWeight.Bold,
        fontSize = 30.sp,
        lineHeight = 36.sp,
        letterSpacing = (-0.6).sp,
    ),
    headlineSmall = TextStyle(
        fontFamily = PlusJakartaSans,
        fontWeight = FontWeight.Bold,
        fontSize = 22.sp,
        lineHeight = 28.sp,
        letterSpacing = (-0.3).sp,
    ),
    titleMedium = TextStyle(
        fontFamily = PlusJakartaSans,
        fontWeight = FontWeight.SemiBold,
        fontSize = 16.sp,
        lineHeight = 22.sp,
    ),
    bodyMedium = TextStyle(
        fontFamily = PlusJakartaSans,
        fontWeight = FontWeight.Normal,
        fontSize = 14.sp,
        lineHeight = 20.sp,
    ),
    labelMedium = TextStyle(
        fontFamily = PlusJakartaSans,
        fontWeight = FontWeight.SemiBold,
        fontSize = 12.sp,
        lineHeight = 16.sp,
    ),
    labelSmall = TextStyle(
        fontFamily = PlusJakartaSans,
        fontWeight = FontWeight.Medium,
        fontSize = 11.sp,
        lineHeight = 14.sp,
    ),
)

val LocalEMTColors = staticCompositionLocalOf { EmiliaPalette }

@Composable
fun EMTTheme(
    themeId: String,
    content: @Composable () -> Unit,
) {
    val target = paletteForId(themeId)
    val anim = tween<Color>(durationMillis = 140)

    val bg by animateColorAsState(target.bg, anim, label = "bg")
    val surface by animateColorAsState(target.surface, anim, label = "surface")
    val surfaceAlt by animateColorAsState(target.surfaceAlt, anim, label = "surfaceAlt")
    val accent by animateColorAsState(target.accent, anim, label = "accent")
    val accentSoft by animateColorAsState(target.accentSoft, anim, label = "accentSoft")
    val accentOn by animateColorAsState(target.accentOn, anim, label = "accentOn")
    val accentSoftOn by animateColorAsState(target.accentSoftOn, anim, label = "accentSoftOn")
    val secondary by animateColorAsState(target.secondary, anim, label = "secondary")
    val text by animateColorAsState(target.text, anim, label = "text")
    val textSub by animateColorAsState(target.textSub, anim, label = "textSub")
    val textMuted by animateColorAsState(target.textMuted, anim, label = "textMuted")
    val divider by animateColorAsState(target.divider, anim, label = "divider")
    val outline by animateColorAsState(target.outline, anim, label = "outline")
    val success by animateColorAsState(target.success, anim, label = "success")
    val warning by animateColorAsState(target.warning, anim, label = "warning")
    val danger by animateColorAsState(target.danger, anim, label = "danger")
    val dangerContainer by animateColorAsState(target.dangerContainer, anim, label = "dangerContainer")
    val dangerOn by animateColorAsState(target.dangerOn, anim, label = "dangerOn")
    val pillBg by animateColorAsState(target.pillBg, anim, label = "pillBg")
    val pillBorder by animateColorAsState(target.pillBorder, anim, label = "pillBorder")
    val snackbarBg by animateColorAsState(target.snackbarBg, anim, label = "snackbarBg")
    val snackbarOn by animateColorAsState(target.snackbarOn, anim, label = "snackbarOn")

    val animatedPalette = target.copy(
        bg = bg,
        surface = surface,
        surfaceAlt = surfaceAlt,
        accent = accent,
        accentSoft = accentSoft,
        accentOn = accentOn,
        accentSoftOn = accentSoftOn,
        secondary = secondary,
        text = text,
        textSub = textSub,
        textMuted = textMuted,
        divider = divider,
        outline = outline,
        success = success,
        warning = warning,
        danger = danger,
        dangerContainer = dangerContainer,
        dangerOn = dangerOn,
        pillBg = pillBg,
        pillBorder = pillBorder,
        snackbarBg = snackbarBg,
        snackbarOn = snackbarOn,
    )

    val colorScheme = if (target.isLight) {
        lightColorScheme(
            primary = accent,
            onPrimary = accentOn,
            primaryContainer = accentSoft,
            onPrimaryContainer = accentSoftOn,
            secondary = secondary,
            background = bg,
            onBackground = text,
            surface = surface,
            onSurface = text,
            surfaceVariant = surfaceAlt,
            onSurfaceVariant = textSub,
            surfaceContainer = surface,
            surfaceContainerHigh = surfaceAlt,
            surfaceContainerHighest = surfaceAlt,
            inverseSurface = snackbarBg,
            inverseOnSurface = snackbarOn,
            outline = outline,
            outlineVariant = divider,
            error = danger,
            errorContainer = dangerContainer,
            onErrorContainer = dangerOn,
        )
    } else {
        darkColorScheme(
            primary = accent,
            onPrimary = accentOn,
            primaryContainer = accentSoft,
            onPrimaryContainer = accentSoftOn,
            secondary = secondary,
            background = bg,
            onBackground = text,
            surface = surface,
            onSurface = text,
            surfaceVariant = surfaceAlt,
            onSurfaceVariant = textSub,
            surfaceContainer = surface,
            surfaceContainerHigh = surfaceAlt,
            surfaceContainerHighest = surfaceAlt,
            inverseSurface = snackbarBg,
            inverseOnSurface = snackbarOn,
            outline = outline,
            outlineVariant = divider,
            error = danger,
            errorContainer = dangerContainer,
            onErrorContainer = dangerOn,
        )
    }

    CompositionLocalProvider(LocalEMTColors provides animatedPalette) {
        MaterialTheme(
            colorScheme = colorScheme,
            typography = EMTTypography,
            content = content,
        )
    }
}
