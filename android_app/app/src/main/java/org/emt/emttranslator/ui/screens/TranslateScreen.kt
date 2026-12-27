package org.emt.emttranslator.ui.screens

import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowForward
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Stop
import androidx.compose.material.icons.outlined.Terminal
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.emt.emttranslator.state.EMTViewModel
import org.emt.emttranslator.ui.components.CompactPillButton
import org.emt.emttranslator.ui.components.EMTModalBottomSheet
import org.emt.emttranslator.ui.components.EMTTopBar
import org.emt.emttranslator.ui.components.ThinDivider
import org.emt.emttranslator.ui.theme.LocalEMTColors
import org.emt.emttranslator.ui.theme.PlusJakartaSans
import org.emt.emttranslator.ui.theme.paletteForId

@Composable
fun TranslateScreen(
    vm: EMTViewModel,
    onOpenSettings: () -> Unit,
    onStartTranslationRequested: () -> Unit,
    onCopyText: (String, String) -> Unit,
) {
    val c = LocalEMTColors.current
    val palette = paletteForId(vm.themeId)
    val focusManager = LocalFocusManager.current
    val keyboardController = LocalSoftwareKeyboardController.current
    var showArcSheet by remember { mutableStateOf(false) }
    var showLogsSheet by remember { mutableStateOf(false) }
    var showToolsMenu by remember { mutableStateOf(false) }
    var showModelModeSheet by remember { mutableStateOf(false) }
    var confirmResetMode by remember { mutableStateOf<String?>(null) } // "range" or "all"
    val density = LocalDensity.current
    val imeBottomPx = WindowInsets.ime.getBottom(density)
    var restingHeightPx by remember { mutableIntStateOf(0) }
    var currentHeightPx by remember { mutableIntStateOf(0) }
    var lastWidthPx by remember { mutableIntStateOf(0) }
    val artShiftDownPx = if (imeBottomPx > 0) {
        if (restingHeightPx > currentHeightPx) restingHeightPx - currentHeightPx else imeBottomPx
    } else {
        0
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .clipToBounds()
            .onSizeChanged { size ->
                if (size.width != lastWidthPx) {
                    lastWidthPx = size.width
                    restingHeightPx = if (imeBottomPx == 0) size.height else 0
                }
                currentHeightPx = size.height
                if (imeBottomPx == 0 && size.height > 0) {
                    restingHeightPx = size.height
                }
            },
    ) {
        // Bottom atmospheric character illustration (TranslateScreen only: 45% dark / 62% light, 13% fade, centered)
        Box(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .height(380.dp)
                .graphicsLayer { translationY = artShiftDownPx.toFloat() },
        ) {
            Crossfade(
                targetState = palette.bgArtRes,
                animationSpec = tween(220),
                label = "translateCharArt",
                modifier = Modifier.fillMaxSize(),
            ) { resId ->
                Image(
                    painter = painterResource(resId),
                    contentDescription = null,
                    contentScale = ContentScale.Fit,
                    alignment = Alignment.BottomCenter,
                    alpha = if (palette.isLight) 0.62f else 0.45f,
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(top = 8.dp),
                )
            }
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(
                        Brush.verticalGradient(
                            0.00f to c.bg,
                            0.06f to c.bg.copy(alpha = 0.90f),
                            0.15f to c.bg.copy(alpha = 0.22f),
                            0.29f to Color.Transparent,
                            0.86f to Color.Transparent,
                            0.98f to c.bg.copy(alpha = if (palette.isLight) 0.42f else 0.72f),
                            1.00f to c.bg.copy(alpha = 0.95f),
                        ),
                    ),
            )
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(
                        Brush.horizontalGradient(
                            0.00f to c.bg.copy(alpha = 0.11f),
                            0.14f to Color.Transparent,
                            0.86f to Color.Transparent,
                            1.00f to c.bg.copy(alpha = 0.11f),
                        ),
                    ),
            )
        }

        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState()),
        ) {
            EMTTopBar(
                title = "EMT Translator",
                onOpenSettings = onOpenSettings,
            trailing = {
                Box {
                    IconButton(onClick = { showToolsMenu = true }) {
                        Icon(
                            imageVector = Icons.Outlined.MoreVert,
                            contentDescription = "Araçlar",
                            tint = c.textSub,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                    DropdownMenu(
                        expanded = showToolsMenu,
                        onDismissRequest = { showToolsMenu = false },
                        containerColor = c.surface,
                    ) {
                        DropdownMenuItem(
                            text = { Text("Seçili Aralığı Sıfırla", color = c.text, fontFamily = PlusJakartaSans) },
                            enabled = !vm.progress.isRunning,
                            onClick = {
                                showToolsMenu = false
                                confirmResetMode = "range"
                            },
                        )
                        DropdownMenuItem(
                            text = { Text("Tüm Bölümleri Sıfırla", color = c.danger, fontFamily = PlusJakartaSans) },
                            enabled = !vm.progress.isRunning,
                            onClick = {
                                showToolsMenu = false
                                confirmResetMode = "all"
                            },
                        )
                    }
                }
            },
        )

        // Only show API key warning AFTER bootstrap confirms 0 keys -> ZERO startup flash!
        if (vm.isBootstrapped && vm.apiKeyCount == 0) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 4.dp)
                    .clip(RoundedCornerShape(12.dp))
                    .background(c.accentSoft)
                    .clickable { onOpenSettings() }
                    .padding(horizontal = 14.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "Çeviri için Gemini API anahtarı ekleyin",
                    color = c.accentSoftOn,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Medium,
                    fontSize = 13.sp,
                )
                Text(
                    text = "Ayarlar ›",
                    color = c.accentSoftOn,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 13.sp,
                )
            }
            Spacer(Modifier.height(8.dp))
        }

        // HERO: Kaldığın yerden devam (fills form, leaves Start to user per User Decision #4)
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 16.dp),
        ) {
            Text(
                text = "${vm.resume.source.uppercase()} · ARC ${vm.resume.arc}",
                color = c.accent,
                fontFamily = PlusJakartaSans,
                fontWeight = FontWeight.SemiBold,
                fontSize = 11.sp,
                letterSpacing = 1.1.sp,
            )
            Spacer(Modifier.height(6.dp))
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = if (vm.resume.allCatalogCompleted) "Fihrist Tamamlandı" else "Bölüm ${vm.resume.chapterKey}",
                        color = c.text,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.Bold,
                        fontSize = 28.sp,
                        letterSpacing = (-0.5).sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Spacer(Modifier.height(4.dp))
                    val sub = vm.resume.reason.ifBlank {
                        if (vm.resume.lastCompletedKey != null) {
                            "Son çevrilen: Arc ${vm.resume.lastCompletedArc ?: vm.resume.arc} · Bölüm ${vm.resume.lastCompletedKey}"
                        } else {
                            ""
                        }
                    }
                    if (sub.isNotBlank()) {
                        Text(
                            text = sub,
                            color = c.textSub,
                            fontFamily = PlusJakartaSans,
                            fontWeight = FontWeight.Normal,
                            fontSize = 13.sp,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                Spacer(Modifier.width(12.dp))
                CompactPillButton(
                    text = if (vm.resume.resumeIncomplete) "Devam Seç" else "Seç",
                    filled = true,
                    tonal = true,
                    enabled = !vm.progress.isRunning && !vm.resume.allCatalogCompleted,
                    onClick = {
                        focusManager.clearFocus()
                        vm.applyResumeToForm()
                    },
                )
            }
        }

        ThinDivider(Modifier.padding(horizontal = 20.dp))

        // SOURCE & INLINE RANGE SELECTOR
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 18.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "Bölüm veya Aralık",
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 14.sp,
                )
                Row(
                    modifier = Modifier
                        .clip(RoundedCornerShape(16.dp))
                        .background(c.surface)
                        .border(1.dp, c.divider, RoundedCornerShape(16.dp))
                        .padding(2.dp),
                ) {
                    listOf("syosetu" to "Syosetu", "wct" to "WCT").forEach { (key, label) ->
                        val active = vm.selectedSource == key
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(14.dp))
                                .background(if (active) c.accentSoft else Color.Transparent)
                                .clickable(enabled = !vm.progress.isRunning) { vm.selectSource(key) }
                                .padding(horizontal = 10.dp, vertical = 5.dp),
                        ) {
                            Text(
                                text = label,
                                color = if (active) c.accentSoftOn else c.textMuted,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 12.sp,
                            )
                        }
                    }
                }
            }

            Spacer(Modifier.height(12.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Row(
                    modifier = Modifier
                        .height(44.dp)
                        .clip(RoundedCornerShape(12.dp))
                        .background(c.surface)
                        .border(1.dp, c.divider, RoundedCornerShape(12.dp))
                        .clickable(enabled = !vm.progress.isRunning) {
                            focusManager.clearFocus()
                            keyboardController?.hide()
                            showArcSheet = true
                        }
                        .padding(horizontal = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "Arc ${vm.selectedArc}",
                        color = c.text,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.SemiBold,
                        fontSize = 13.sp,
                    )
                    Spacer(Modifier.width(4.dp))
                    Icon(
                        imageVector = Icons.Outlined.KeyboardArrowDown,
                        contentDescription = "Arc seç",
                        tint = c.textSub,
                        modifier = Modifier.size(16.dp),
                    )
                }

                Row(
                    modifier = Modifier
                        .weight(1f)
                        .height(44.dp)
                        .clip(RoundedCornerShape(12.dp))
                        .background(c.surface)
                        .border(1.dp, c.divider, RoundedCornerShape(12.dp))
                        .padding(start = 12.dp, end = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(modifier = Modifier.weight(1f)) {
                        if (vm.rangeInput.isEmpty()) {
                            Text(
                                text = "Örn: 0, 11.5, 75B, 1-5",
                                color = c.textMuted,
                                fontFamily = PlusJakartaSans,
                                fontSize = 13.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        BasicTextField(
                            value = vm.rangeInput,
                            onValueChange = { vm.rangeInput = it },
                            enabled = !vm.progress.isRunning,
                            singleLine = true,
                            textStyle = TextStyle(
                                color = c.text,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Medium,
                                fontSize = 14.sp,
                            ),
                            cursorBrush = SolidColor(c.accent),
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    if (vm.rangeInput.isNotEmpty() && !vm.progress.isRunning) {
                        Box(
                            modifier = Modifier
                                .size(36.dp)
                                .clip(CircleShape)
                                .clickable { vm.rangeInput = "" },
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.Close,
                                contentDescription = "Temizle",
                                tint = c.textSub,
                                modifier = Modifier.size(15.dp),
                            )
                        }
                    }
                }

                Box(
                    modifier = Modifier
                        .size(44.dp)
                        .clip(RoundedCornerShape(12.dp))
                        .background(if (vm.progress.isRunning) c.surfaceAlt else c.accent)
                        .clickable(enabled = !vm.progress.isRunning) {
                            focusManager.clearFocus()
                            keyboardController?.hide()
                            onStartTranslationRequested()
                        },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Outlined.ArrowForward,
                        contentDescription = "Başlat",
                        tint = if (vm.progress.isRunning) c.textMuted else c.accentOn,
                        modifier = Modifier.size(20.dp),
                    )
                }
            }
        }

        ThinDivider(Modifier.padding(horizontal = 20.dp))

        // LIVE PROGRESS SECTION (Stop button lives HERE alongside the active job!)
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 18.dp),
        ) {
            val badgeColor = when (vm.progress.badge) {
                "ÇEVRİLİYOR" -> c.accent
                "DURDURULUYOR", "DURDURULDU", "KISMİ" -> c.warning
                "TAMAMLANDI" -> c.success
                "HATA", "KOTA DOLDU" -> c.danger
                else -> c.textMuted
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.weight(1f),
                ) {
                    Text(
                        text = vm.progress.badge,
                        color = badgeColor,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.SemiBold,
                        fontSize = 11.sp,
                        letterSpacing = 1.sp,
                    )
                    val activeModelText = vm.progress.activeModel.ifBlank { "Model eklenmedi" }
                    Box(
                        modifier = Modifier
                            .weight(1f, fill = false)
                            .clip(RoundedCornerShape(8.dp))
                            .background(c.surface)
                            .border(
                                1.dp,
                                if (vm.progress.activeModel.isBlank()) c.warning else c.divider,
                                RoundedCornerShape(8.dp),
                            )
                            .padding(horizontal = 7.dp, vertical = 2.dp),
                    ) {
                        Text(
                            text = activeModelText,
                            color = if (vm.progress.activeModel.isBlank()) c.warning else c.textSub,
                            fontFamily = PlusJakartaSans,
                            fontWeight = FontWeight.Medium,
                            fontSize = 10.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    val modeShort = when (vm.modelMode) {
                        "quota" -> "Kota"
                        "custom" -> "Özel"
                        else -> "Zeki"
                    }
                    Row(
                        modifier = Modifier
                            .clip(RoundedCornerShape(8.dp))
                            .background(c.accentSoft)
                            .clickable(enabled = !vm.progress.isRunning) {
                                focusManager.clearFocus()
                                keyboardController?.hide()
                                showModelModeSheet = true
                            }
                            .padding(start = 7.dp, end = 4.dp, top = 2.dp, bottom = 2.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = modeShort,
                            color = c.accentSoftOn,
                            fontFamily = PlusJakartaSans,
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 10.sp,
                            maxLines = 1,
                            softWrap = false,
                        )
                        Icon(
                            imageVector = Icons.Outlined.KeyboardArrowDown,
                            contentDescription = "Model modu seç",
                            tint = c.accentSoftOn,
                            modifier = Modifier.size(12.dp),
                        )
                    }
                }
                if (vm.progress.isRunning) {
                    CompactPillButton(
                        text = if (vm.isCancelling) "Durduruluyor…" else "Durdur",
                        icon = Icons.Outlined.Stop,
                        danger = true,
                        enabled = !vm.isCancelling,
                        onClick = { vm.cancelTranslation() },
                    )
                }
            }

            Spacer(Modifier.height(8.dp))

            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.Bottom,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = vm.progress.status,
                        color = c.text,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.Medium,
                        fontSize = 14.sp,
                    )
                    if (vm.progress.detail.isNotBlank()) {
                        Spacer(Modifier.height(3.dp))
                        Text(
                            text = vm.progress.detail,
                            color = c.textSub,
                            fontFamily = PlusJakartaSans,
                            fontSize = 12.sp,
                        )
                    }
                }
                Spacer(Modifier.width(12.dp))
                Text(
                    text = "%${vm.progress.percent}",
                    color = if (vm.progress.isRunning) c.accent else badgeColor,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 26.sp,
                )
            }

            Spacer(Modifier.height(10.dp))
            LinearProgressIndicator(
                progress = { (vm.progress.percent / 100f).coerceIn(0f, 1f) },
                modifier = Modifier
                    .fillMaxWidth()
                    .height(4.dp)
                    .clip(RoundedCornerShape(2.dp)),
                color = when (vm.progress.badge) {
                    "HATA", "KOTA DOLDU" -> c.danger
                    "KISMİ" -> c.warning
                    else -> c.accent
                },
                trackColor = c.divider,
                drawStopIndicator = {},
            )

            if (!vm.progress.isRunning && vm.progress.badge in setOf("HATA", "KOTA DOLDU", "KISMİ")) {
                val isPartial = vm.progress.badge == "KISMİ"
                val cardAccent = if (isPartial) c.warning else c.danger
                val cardTitle = when {
                    isPartial -> "Çeviri Kısmen Tamamlandı"
                    vm.progress.errorCategory == "auth_invalid" -> "API Anahtarı Geçersiz"
                    vm.progress.errorCategory == "billing_empty" -> "Bakiye Yetersiz"
                    vm.progress.errorCategory == "daily_quota" || vm.progress.badge == "KOTA DOLDU" -> "API Kotası Doldu"
                    vm.progress.errorCategory == "model_not_found" -> "Model Bulunamadı"
                    vm.progress.errorCategory == "network" -> "İnternet Bağlantısı Hatası"
                    vm.progress.errorCategory == "overloaded" -> "Sunucu Yoğun"
                    vm.progress.errorCategory == "rpm_limit" -> "Hız Sınırına Takıldı"
                    else -> "Çeviri Tamamlanamadı"
                }
                val summaryBody = vm.progress.errorSummary.ifBlank { vm.progress.status }
                val coolSec = vm.progress.cooldownSeconds
                val coolLabel = when {
                    coolSec <= 0 -> ""
                    coolSec < 60 -> "${coolSec}s"
                    coolSec < 3600 -> "${coolSec / 60} dk"
                    else -> {
                        val h = coolSec / 3600
                        val m = (coolSec % 3600) / 60
                        if (m > 0) "${h}s ${m}dk" else "${h}s"
                    }
                }
                val showSettingsBtn = vm.progress.suggestedAction in setOf("open_settings", "reenable_blocks") ||
                    vm.progress.errorCategory in setOf("auth_invalid", "billing_empty", "model_not_found", "daily_quota", "no_api_key", "no_model")
                val showReenableBtn = vm.progress.suggestedAction == "reenable_blocks" ||
                    vm.progress.errorCategory in setOf("daily_quota", "rpm_limit", "billing_empty")
                val showRetryBtn = vm.progress.suggestedAction == "retry" || isPartial

                Spacer(Modifier.height(12.dp))
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(cardAccent.copy(alpha = 0.10f))
                        .border(1.dp, cardAccent.copy(alpha = 0.35f), RoundedCornerShape(14.dp))
                        .padding(horizontal = 14.dp, vertical = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = cardTitle,
                        color = cardAccent,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.Bold,
                        fontSize = 13.sp,
                    )
                    Text(
                        text = summaryBody,
                        color = c.text,
                        fontFamily = PlusJakartaSans,
                        fontSize = 12.sp,
                        lineHeight = 17.sp,
                    )
                    if (coolLabel.isNotBlank()) {
                        Text(
                            text = "En erken açılma: ~$coolLabel",
                            color = c.textSub,
                            fontFamily = PlusJakartaSans,
                            fontWeight = FontWeight.Medium,
                            fontSize = 11.sp,
                        )
                    }
                    if (vm.progress.sharedQuotaSuspected) {
                        Text(
                            text = "Not: Birden fazla anahtarınız aynı proje/kota sınırına takılıyor olabilir.",
                            color = c.warning,
                            fontFamily = PlusJakartaSans,
                            fontSize = 11.sp,
                            lineHeight = 15.sp,
                        )
                    }
                    val actionButtons = buildList<Pair<String, () -> Unit>> {
                        if (showSettingsBtn) add("Ayarlar'a Git" to { onOpenSettings() })
                        if (showReenableBtn) add("Engelleri Sıfırla" to { vm.reenableApiBlocks() })
                        if (showRetryBtn) add("Tekrar Dene" to { onStartTranslationRequested() })
                        add("Günlüğü Gör" to {
                            focusManager.clearFocus()
                            keyboardController?.hide()
                            showLogsSheet = true
                        })
                    }
                    actionButtons.chunked(2).forEach { pair ->
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            pair.forEachIndexed { idx, (label, action) ->
                                CompactPillButton(
                                    text = label,
                                    filled = (label == "Ayarlar'a Git" || (idx == 0 && !showSettingsBtn && label != "Günlüğü Gör")),
                                    tonal = (label != "Günlüğü Gör"),
                                    onClick = action,
                                )
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(14.dp))
            Row(
                modifier = Modifier
                    .clip(RoundedCornerShape(10.dp))
                    .clickable {
                        focusManager.clearFocus()
                        keyboardController?.hide()
                        showLogsSheet = true
                    }
                    .padding(vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(
                    imageVector = Icons.Outlined.Terminal,
                    contentDescription = null,
                    tint = c.textSub,
                    modifier = Modifier.size(16.dp),
                )
                Spacer(Modifier.width(6.dp))
                Text(
                    text = if (vm.logs.isEmpty()) "İşlem günlüğü (boş)" else "İşlem günlüğünü gör (${vm.logs.size} satır)",
                    color = c.textSub,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Medium,
                    fontSize = 12.sp,
                )
            }
        }

        Spacer(Modifier.height(24.dp))
        }
    }

    if (showModelModeSheet) {
        EMTModalBottomSheet(onDismissRequest = { showModelModeSheet = false }) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 18.dp),
            ) {
                Text(
                    text = "Model Modu Seç",
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 10.dp),
                )
                ThinDivider()
                val options = listOf(
                    Triple("quality", "Zeki (Kalite)", "En iyi kalite"),
                    Triple("quota", "Yüksek Kota", "Hızlı ve yüksek kota"),
                    Triple("custom", "Özel", "Ayarlardaki özel sıra"),
                )
                options.forEach { (id, title, desc) ->
                    val active = vm.modelMode == id
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                showModelModeSheet = false
                                if (id != vm.modelMode) {
                                    vm.changeModelMode(id)
                                }
                            }
                            .padding(horizontal = 20.dp, vertical = 13.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                            Text(
                                text = title,
                                color = if (active) c.accent else c.text,
                                fontFamily = PlusJakartaSans,
                                fontWeight = if (active) FontWeight.Bold else FontWeight.SemiBold,
                                fontSize = 14.sp,
                            )
                            Spacer(Modifier.height(2.dp))
                            Text(
                                text = desc,
                                color = c.textSub,
                                fontFamily = PlusJakartaSans,
                                fontSize = 12.sp,
                                lineHeight = 16.sp,
                            )
                        }
                        if (active) {
                            Text("Seçili", color = c.accent, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                        }
                    }
                }
            }
        }
    }

    if (showArcSheet) {
        EMTModalBottomSheet(onDismissRequest = { showArcSheet = false }) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState())
                    .padding(bottom = 20.dp),
            ) {
                Text(
                    text = "Arc Seç (${vm.selectedSource.uppercase()})",
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 10.dp),
                )
                ThinDivider()
                vm.availableArcs.forEach { arc ->
                    val active = arc == vm.selectedArc
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                vm.selectArc(arc)
                                showArcSheet = false
                            }
                            .padding(horizontal = 20.dp, vertical = 14.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "Arc $arc",
                            color = if (active) c.accent else c.text,
                            fontFamily = PlusJakartaSans,
                            fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
                            fontSize = 15.sp,
                        )
                        if (active) {
                            Text("Seçili", color = c.accent, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                        }
                    }
                }
            }
        }
    }

    if (showLogsSheet) {
        EMTModalBottomSheet(onDismissRequest = { showLogsSheet = false }) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(440.dp)
                    .padding(horizontal = 20.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(bottom = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "İşlem Günlüğü (${vm.logs.size})",
                        color = c.text,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.Bold,
                        fontSize = 16.sp,
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        IconButton(
                            enabled = vm.logs.isNotEmpty(),
                            onClick = { onCopyText("EMT Logları", vm.logs.joinToString("\n")) },
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.ContentCopy,
                                contentDescription = "Logları kopyala",
                                tint = if (vm.logs.isNotEmpty()) c.textSub else c.textMuted,
                                modifier = Modifier.size(18.dp),
                            )
                        }
                        IconButton(
                            enabled = vm.logs.isNotEmpty(),
                            onClick = { vm.clearLogs() },
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.DeleteOutline,
                                contentDescription = "Logları temizle",
                                tint = if (vm.logs.isNotEmpty()) c.danger else c.textMuted,
                                modifier = Modifier.size(18.dp),
                            )
                        }
                    }
                }
                ThinDivider()
                if (vm.logs.isEmpty()) {
                    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                        Text("Henüz günlük kaydı yok.", color = c.textMuted, fontSize = 13.sp)
                    }
                } else {
                    LazyColumn(
                        modifier = Modifier.fillMaxSize().padding(top = 8.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        items(vm.logs.reversed()) { line ->
                            val lineColor = when {
                                line.contains("[Hata]", true) || line.contains("[ERROR]", true) || line.startsWith("Hata:", true) -> c.danger
                                line.contains("[WARNING]", true) || line.contains("Uyarı", true) -> c.warning
                                line.contains("tamamlandı", true) || line.contains("[Başladı]", true) -> c.success
                                else -> c.textSub
                            }
                            Text(
                                text = line,
                                color = lineColor,
                                fontFamily = PlusJakartaSans,
                                fontSize = 12.sp,
                                lineHeight = 17.sp,
                            )
                        }
                    }
                }
            }
        }
    }

    confirmResetMode?.let { mode ->
        val isAll = mode == "all"
        AlertDialog(
            onDismissRequest = { confirmResetMode = null },
            containerColor = c.surface,
            titleContentColor = c.text,
            textContentColor = c.textSub,
            title = {
                Text(
                    text = if (isAll) "Tüm Bölümleri Sıfırla?" else "Seçili Aralığı Sıfırla?",
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                )
            },
            text = {
                Text(
                    text = if (isAll) {
                        "Tüm çeviri checkpoint kayıtları silinecek. Üretilmiş EPUB dosyaları korunur."
                    } else {
                        "${vm.selectedSource.uppercase()} Arc ${vm.selectedArc} (${vm.rangeInput.ifBlank { vm.resume.chapterKey }}) aralığındaki kayıtlar sıfırlanacak."
                    },
                    fontFamily = PlusJakartaSans,
                    fontSize = 13.sp,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmResetMode = null
                        vm.resetChapters(resetAll = isAll)
                    },
                ) {
                    Text("Sıfırla", color = c.danger, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { confirmResetMode = null }) {
                    Text("Vazgeç", color = c.textSub)
                }
            },
        )
    }
}
