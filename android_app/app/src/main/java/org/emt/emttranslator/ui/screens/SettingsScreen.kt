package org.emt.emttranslator.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.HelpOutline
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.ArrowDownward
import androidx.compose.material.icons.outlined.ArrowUpward
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.RestartAlt
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material.icons.outlined.VisibilityOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import kotlin.math.ceil
import kotlin.math.max
import kotlin.math.roundToInt
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.emt.emttranslator.state.EMTViewModel
import org.emt.emttranslator.state.IntervalOption
import org.emt.emttranslator.state.MaskedApiKey
import org.emt.emttranslator.ui.components.CompactPillButton
import org.emt.emttranslator.ui.components.EMTModalBottomSheet
import org.emt.emttranslator.ui.components.ThemeDots
import org.emt.emttranslator.ui.components.ThinDivider
import org.emt.emttranslator.ui.theme.AllCharacterPalettes
import org.emt.emttranslator.ui.theme.LocalEMTColors
import org.emt.emttranslator.ui.theme.PlusJakartaSans
import org.emt.emttranslator.ui.theme.paletteForId
import java.text.NumberFormat
import java.util.Locale

@Composable
fun SettingsScreen(
    vm: EMTViewModel,
    onBack: () -> Unit,
    onScheduleUpdateCheck: (Int) -> Unit,
    onRequestBatteryOptimization: () -> Unit,
    onIsBatteryOptimizationExempt: () -> Boolean,
    onEnsureNotificationPermission: () -> Unit = {},
    onIsNotificationPermissionGranted: () -> Boolean = { true },
    onSendTestNotification: () -> Unit = {},
    onOpenUrl: (String) -> Unit,
    onShareFile: (String) -> Unit = {},
    onRequestRestoreBackup: () -> Unit = {},
    onShareDiagnosticsText: (String) -> Unit = {},
    deviceInfoJson: String = "{}",
) {
    val c = LocalEMTColors.current
    val st = vm.settings
    val numFmt = remember { NumberFormat.getIntegerInstance(Locale("tr", "TR")) }
    var showThemeSheet by remember { mutableStateOf(false) }
    var showReaderThemeSheet by remember { mutableStateOf(false) }
    var showProviderSheet by remember { mutableStateOf(false) }
    var showIntervalSheet by remember { mutableStateOf(false) }
    var showAddKeySheet by remember { mutableStateOf(false) }
    var showKeyHelpSheet by remember { mutableStateOf(false) }
    var showAddModelSheet by remember { mutableStateOf(false) }
    var deleteKeyConfirm by remember { mutableStateOf<MaskedApiKey?>(null) }
    var deleteModelConfirm by remember { mutableStateOf<String?>(null) }
    var resetModelsConfirm by remember { mutableStateOf(false) }
    var resetAllTitlesConfirm by remember { mutableStateOf(false) }
    var newKeyText by remember { mutableStateOf("") }
    var showKeyPlain by remember { mutableStateOf(false) }
    var newModelText by remember { mutableStateOf("") }
    var batteryExempt by remember { mutableStateOf(onIsBatteryOptimizationExempt()) }
    var notifGranted by remember { mutableStateOf(onIsNotificationPermissionGranted()) }

    val lifecycleOwner = LocalLifecycleOwner.current
    LaunchedEffect(Unit) {
        vm.loadSettings()
        batteryExempt = onIsBatteryOptimizationExempt()
        notifGranted = onIsNotificationPermissionGranted()
    }
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                batteryExempt = onIsBatteryOptimizationExempt()
                notifGranted = onIsNotificationPermissionGranted()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    val tfColors = OutlinedTextFieldDefaults.colors(
        focusedTextColor = c.text,
        unfocusedTextColor = c.text,
        focusedBorderColor = c.accent,
        unfocusedBorderColor = c.outline,
        focusedLabelColor = c.accent,
        unfocusedLabelColor = c.textSub,
        cursorColor = c.accent,
    )

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(c.bg)
            .statusBarsPadding(),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack) {
                Icon(Icons.AutoMirrored.Outlined.ArrowBack, contentDescription = "Geri", tint = c.text)
            }
            Text(
                text = "Ayarlar",
                color = c.text,
                fontFamily = PlusJakartaSans,
                fontWeight = FontWeight.Bold,
                fontSize = 19.sp,
            )
        }
        ThinDivider()

        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .navigationBarsPadding()
                .padding(bottom = 36.dp),
        ) {
            // SECTION: GÖRÜNÜM
            SectionHeader("GÖRÜNÜM")

            val activePal = paletteForId(st.uiTheme)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { showThemeSheet = true }
                    .padding(horizontal = 20.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("Karakter Teması", color = c.text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                    Spacer(Modifier.height(2.dp))
                    Text("${activePal.title} · ${activePal.subtitle}", color = c.textSub, fontSize = 12.sp)
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    ThemeDots(activePal.previewDots)
                    Spacer(Modifier.width(8.dp))
                    Icon(Icons.Outlined.KeyboardArrowDown, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(18.dp))
                }
            }
            ThinDivider(Modifier.padding(horizontal = 20.dp))

            val readerPalLabel = if (st.uiReaderTheme == "same") {
                "Uygulama temasıyla aynı"
            } else {
                val p = paletteForId(st.uiReaderTheme)
                "${p.title} · ${p.subtitle}"
            }
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { showReaderThemeSheet = true }
                    .padding(horizontal = 20.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("Okuyucu Teması", color = c.text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                    Spacer(Modifier.height(2.dp))
                    Text(readerPalLabel, color = c.textSub, fontSize = 12.sp)
                }
                Icon(Icons.Outlined.KeyboardArrowDown, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(18.dp))
            }

            ThinDivider()

            // SECTION: GEMINI API ANAHTARLARI
            // SECTION: YAPAY ZEKA SAĞLAYICISI
            SectionHeader("YAPAY ZEKA SAĞLAYICISI")
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable(enabled = !vm.progress.isRunning) { showProviderSheet = true }
                    .padding(horizontal = 20.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("Aktif Sağlayıcı", color = c.text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                    Spacer(Modifier.height(2.dp))
                    Text(st.aiProviderLabel, color = c.accent, fontWeight = FontWeight.Medium, fontSize = 12.sp)
                }
                Icon(Icons.Outlined.KeyboardArrowDown, contentDescription = "Sağlayıcı seç", tint = c.textMuted, modifier = Modifier.size(18.dp))
            }
            ThinDivider(Modifier.padding(top = 6.dp))

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(start = 20.dp, end = 20.dp, top = 18.dp, bottom = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(
                    modifier = Modifier.weight(1f),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = "API ANAHTARLARI",
                        color = c.accent,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.SemiBold,
                        fontSize = 11.sp,
                        letterSpacing = 1.sp,
                    )
                    IconButton(
                        onClick = { showKeyHelpSheet = true },
                        modifier = Modifier.size(40.dp),
                    ) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Outlined.HelpOutline,
                            contentDescription = "API anahtarı nasıl alınır?",
                            tint = c.textMuted,
                            modifier = Modifier.size(16.dp),
                        )
                    }
                }
                CompactPillButton(
                    text = "Anahtar Ekle",
                    icon = Icons.Outlined.Add,
                    filled = false,
                    onClick = {
                        newKeyText = ""
                        showKeyPlain = false
                        showAddKeySheet = true
                    },
                )
            }

            if (st.apiKeys.isEmpty()) {
                Text(
                    text = "Henüz kayıtlı API anahtarı yok.",
                    color = c.textMuted,
                    fontSize = 13.sp,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp),
                )
            } else {
                st.apiKeys.forEach { k ->
                    val statusTint = when (k.statusCode) {
                        "active" -> c.success
                        "cooldown", "partial_blocked" -> c.warning
                        "daily_quota", "billing_empty", "auth_invalid", "disabled" -> c.danger
                        else -> c.textMuted
                    }
                    val isTestingThis = vm.testingKeyIndex == k.index
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 20.dp, vertical = 8.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    Text(k.label, color = c.text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                                }
                                Spacer(Modifier.height(3.dp))
                                Box(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(6.dp))
                                        .background(statusTint.copy(alpha = 0.14f))
                                        .border(1.dp, statusTint.copy(alpha = 0.35f), RoundedCornerShape(6.dp))
                                        .padding(horizontal = 7.dp, vertical = 2.dp),
                                ) {
                                    Text(
                                        text = k.statusLabel.ifBlank { "Aktif" },
                                        color = statusTint,
                                        fontFamily = PlusJakartaSans,
                                        fontWeight = FontWeight.SemiBold,
                                        fontSize = 10.sp,
                                    )
                                }
                                Spacer(Modifier.height(4.dp))
                                Text(
                                    text = "Bugün ${numFmt.format(k.dailyRequests)}/${numFmt.format(k.dailyLimit)} istek · ${numFmt.format(k.dailyTokens)} token",
                                    color = c.textSub,
                                    fontSize = 12.sp,
                                )
                                val statusParts = buildList {
                                    add("Toplam ${numFmt.format(k.totalRequests)} istek · ${numFmt.format(k.totalTokens)} token")
                                    if (k.failedRequests > 0) add("${numFmt.format(k.failedRequests)} hatalı")
                                }
                                Text(
                                    text = statusParts.joinToString(" · "),
                                    color = if (k.failedRequests > 0) c.warning else c.textMuted,
                                    fontSize = 11.sp,
                                )
                            }
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(4.dp),
                            ) {
                                if (isTestingThis) {
                                    Box(
                                        modifier = Modifier.size(36.dp),
                                        contentAlignment = Alignment.Center,
                                    ) {
                                        CircularProgressIndicator(
                                            color = c.accent,
                                            strokeWidth = 2.dp,
                                            modifier = Modifier.size(16.dp),
                                        )
                                    }
                                } else {
                                    CompactPillButton(
                                        text = "Test Et",
                                        filled = false,
                                        enabled = (vm.testingKeyIndex == null && !vm.progress.isRunning),
                                        onClick = { vm.testApiKey(k.index) },
                                    )
                                }
                                IconButton(onClick = { deleteKeyConfirm = k }) {
                                    Icon(Icons.Outlined.DeleteOutline, contentDescription = "Sil", tint = c.danger, modifier = Modifier.size(18.dp))
                                }
                            }
                        }
                        Spacer(Modifier.height(4.dp))
                        val frac = if (k.dailyLimit > 0) (k.dailyRequests.toFloat() / k.dailyLimit).coerceIn(0f, 1f) else 0f
                        LinearProgressIndicator(
                            progress = { frac },
                            modifier = Modifier.fillMaxWidth().height(3.dp).clip(RoundedCornerShape(2.dp)),
                            color = if (k.statusCode == "active") c.accent else statusTint,
                            trackColor = c.divider,
                            drawStopIndicator = {},
                        )
                    }
                }
                Row(
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 6.dp),
                ) {
                    CompactPillButton(
                        text = "API Engellerini ve Beklemeleri Sıfırla",
                        filled = false,
                        onClick = { vm.reenableApiBlocks() },
                    )
                }
            }

            ThinDivider(Modifier.padding(horizontal = 20.dp, vertical = 8.dp))

            // SECTION: MODEL ÖNCELİK SIRASI (BUG #6 FIXED: Add + Delete + Reorder + Reset!)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(start = 20.dp, end = 20.dp, top = 12.dp, bottom = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = "MODEL ÖNCELİK SIRASI",
                    color = c.accent,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 11.sp,
                    letterSpacing = 1.sp,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                    IconButton(
                        enabled = !vm.progress.isRunning,
                        onClick = { resetModelsConfirm = true },
                        modifier = Modifier.size(40.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.RestartAlt,
                            contentDescription = "Varsayılan modellere dön",
                            tint = if (vm.progress.isRunning) c.textMuted else c.textSub,
                            modifier = Modifier.size(19.dp),
                        )
                    }
                    CompactPillButton(
                        text = "Model Ekle",
                        icon = Icons.Outlined.Add,
                        filled = false,
                        enabled = !vm.progress.isRunning,
                        onClick = {
                            newModelText = ""
                            showAddModelSheet = true
                        },
                    )
                }
            }

            if (st.aiProvider == "gemini") {
                // Model mode selector: Zeki (Kalite) / Yüksek Kota / Özel
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    listOf(
                        "quality" to "Zeki (Kalite)",
                        "quota" to "Yüksek Kota",
                        "custom" to "Özel",
                    ).forEach { (key, lbl) ->
                        val active = st.modelMode == key
                        CompactPillButton(
                            text = lbl,
                            filled = active,
                            tonal = active,
                            enabled = !vm.progress.isRunning,
                            onClick = { vm.changeModelMode(key) },
                        )
                    }
                }

                // Live model discovery + auto-update switch
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    CompactPillButton(
                        text = if (vm.discoveringModels) "Taranıyor…" else "Güncel Modelleri Tara",
                        filled = false,
                        enabled = !vm.discoveringModels && !vm.progress.isRunning,
                        onClick = { vm.discoverModelsNow() },
                    )
                    if (vm.discoveringModels) {
                        CircularProgressIndicator(
                            color = c.accent,
                            strokeWidth = 2.dp,
                            modifier = Modifier.size(16.dp),
                        )
                    } else if (st.modelsLastDiscoveredAt.isNotBlank()) {
                        val datePart = st.modelsLastDiscoveredAt.take(10)
                        Text(
                            text = "Son: $datePart",
                            color = c.textMuted,
                            fontSize = 11.sp,
                        )
                    }
                }

                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                        Text("Modelleri otomatik güncelle", color = c.text, fontWeight = FontWeight.Medium, fontSize = 13.sp)
                        Text("Haftada bir kontrol et", color = c.textMuted, fontSize = 11.sp)
                    }
                    Switch(
                        checked = st.autoUpdateModels,
                        onCheckedChange = { vm.setAutoUpdateModels(it) },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = c.accentOn,
                            checkedTrackColor = c.accent,
                        ),
                    )
                }
            }

            if (st.models.isEmpty()) {
                Text(
                    text = if (st.aiProvider == "openrouter") {
                        "Henüz model eklenmedi. 'Model Ekle' ile kullanmak istediğiniz model adını ekleyin (ör: deepseek/deepseek-chat)."
                    } else {
                        "Henüz model eklenmedi. 'Model Ekle' ile bir model ekleyin."
                    },
                    color = c.textMuted,
                    fontSize = 13.sp,
                    lineHeight = 19.sp,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 10.dp),
                )
            }

            st.models.forEachIndexed { idx, model ->
                val tier = st.modelTiers[model] ?: if (model.contains("lite", ignoreCase = true)) "lite" else "balanced"
                val tierLabel = when (tier) {
                    "smart" -> "ZEKİ"
                    "lite" -> "YÜKSEK KOTA"
                    else -> "DENGELİ"
                }
                val modelRpm = st.modelRpms[model] ?: if (model.contains("lite", ignoreCase = true)) 15 else 5
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 20.dp, end = 10.dp, top = 4.dp, bottom = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = model,
                            color = c.text,
                            fontWeight = if (idx == 0) FontWeight.SemiBold else FontWeight.Normal,
                            fontSize = 13.sp,
                        )
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Text(
                                text = if (idx == 0) "1. · ANA MODEL" else "${idx + 1}. · YEDEK",
                                color = if (idx == 0) c.accent else c.textMuted,
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 10.sp,
                            )
                            Text(
                                text = "$tierLabel · $modelRpm RPM/anahtar",
                                color = when (tier) {
                                    "smart" -> c.accent
                                    "lite" -> c.success
                                    else -> c.textSub
                                },
                                fontWeight = FontWeight.Bold,
                                fontSize = 9.sp,
                            )
                        }
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        IconButton(
                            onClick = { vm.moveModel(idx, -1) },
                            enabled = idx > 0 && !vm.progress.isRunning,
                            modifier = Modifier.size(40.dp),
                        ) {
                            Icon(
                                Icons.Outlined.ArrowUpward,
                                contentDescription = "Yukarı",
                                tint = if (idx > 0 && !vm.progress.isRunning) c.textSub else c.divider,
                                modifier = Modifier.size(17.dp),
                            )
                        }
                        IconButton(
                            onClick = { vm.moveModel(idx, 1) },
                            enabled = idx < st.models.lastIndex && !vm.progress.isRunning,
                            modifier = Modifier.size(40.dp),
                        ) {
                            Icon(
                                Icons.Outlined.ArrowDownward,
                                contentDescription = "Aşağı",
                                tint = if (idx < st.models.lastIndex && !vm.progress.isRunning) c.textSub else c.divider,
                                modifier = Modifier.size(17.dp),
                            )
                        }
                        val canDeleteModel = (st.models.size > 1 || st.aiProvider == "openrouter") && !vm.progress.isRunning
                        IconButton(
                            onClick = { deleteModelConfirm = model },
                            enabled = canDeleteModel,
                            modifier = Modifier.size(40.dp),
                        ) {
                            Icon(
                                Icons.Outlined.DeleteOutline,
                                contentDescription = "Modeli sil",
                                tint = if (canDeleteModel) c.danger else c.divider,
                                modifier = Modifier.size(17.dp),
                            )
                        }
                    }
                }
            }

            ThinDivider(Modifier.padding(top = 8.dp))

            // SECTION: ÇEVİRİ & PERFORMANS
            SectionHeader("ÇEVİRİ & PERFORMANS")
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 6.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Text(
                    text = "Büyük gruplar daha az kota harcar; atlama olursa küçültün.",
                    color = c.textMuted,
                    fontSize = 11.sp,
                    lineHeight = 15.sp,
                )

                // Translation Thinking Level Selector
                ThinkingLevelSelector(
                    title = "Çeviri Düşünme Seviyesi",
                    selectedId = st.translationThinkingLevel,
                    onSelect = { vm.setTranslationThinkingLevel(it) },
                )

                // Speaker Thinking Level Selector
                ThinkingLevelSelector(
                    title = "Konuşmacı Düşünme Seviyesi",
                    selectedId = st.speakerThinkingLevel,
                    onSelect = { vm.setSpeakerThinkingLevel(it) },
                )

                // Batch Chars Slider
                var batchCharsSlider by remember(st.translationBatchChars) {
                    mutableFloatStateOf(st.translationBatchChars.toFloat())
                }
                val batchCharsDisplay = ((batchCharsSlider.roundToInt() + 250) / 500 * 500).coerceIn(1500, 14000)
                Column {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("Grup Karakter Sınırı", color = c.text, fontWeight = FontWeight.Medium, fontSize = 13.sp)
                        Text(
                            text = "${NumberFormat.getIntegerInstance(Locale("tr", "TR")).format(batchCharsDisplay)} karakter",
                            color = c.accent,
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 12.sp,
                        )
                    }
                    Slider(
                        value = batchCharsSlider,
                        onValueChange = { batchCharsSlider = it },
                        onValueChangeFinished = { vm.setTranslationBatchChars(batchCharsDisplay) },
                        valueRange = 1500f..14000f,
                        steps = 24,
                        colors = SliderDefaults.colors(
                            thumbColor = c.accent,
                            activeTrackColor = c.accent,
                            inactiveTrackColor = c.divider,
                        ),
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text("1.500 (Güvenli)", color = c.textMuted, fontSize = 10.sp)
                        Text("8.500 (Dengeli)", color = c.textMuted, fontSize = 10.sp)
                        Text("14.000 (Az Kota)", color = c.textMuted, fontSize = 10.sp)
                    }
                }

                // Chunk Size Slider
                var chunkSizeSlider by remember(st.translationChunkSize) {
                    mutableFloatStateOf(st.translationChunkSize.toFloat())
                }
                val chunkSizeDisplay = chunkSizeSlider.roundToInt().coerceIn(6, 45)
                Column {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("Grup Maks. Paragraf", color = c.text, fontWeight = FontWeight.Medium, fontSize = 13.sp)
                        Text(
                            text = "$chunkSizeDisplay paragraf",
                            color = c.accent,
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 12.sp,
                        )
                    }
                    Slider(
                        value = chunkSizeSlider,
                        onValueChange = { chunkSizeSlider = it },
                        onValueChangeFinished = { vm.setTranslationChunkSize(chunkSizeDisplay) },
                        valueRange = 6f..45f,
                        steps = 38,
                        colors = SliderDefaults.colors(
                            thumbColor = c.accent,
                            activeTrackColor = c.accent,
                            inactiveTrackColor = c.divider,
                        ),
                    )
                }

                // Speaker Window Size Slider
                var speakerWinSlider by remember(st.speakerWindowSize) {
                    mutableFloatStateOf(st.speakerWindowSize.toFloat())
                }
                val speakerWinDisplay = ((speakerWinSlider.roundToInt() + 5) / 10 * 10).coerceIn(30, 120)
                Column {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("Konuşmacı Pencere Boyutu", color = c.text, fontWeight = FontWeight.Medium, fontSize = 13.sp)
                        Text(
                            text = "$speakerWinDisplay paragraf",
                            color = c.accent,
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 12.sp,
                        )
                    }
                    Slider(
                        value = speakerWinSlider,
                        onValueChange = { speakerWinSlider = it },
                        onValueChangeFinished = { vm.setSpeakerWindowSize(speakerWinDisplay) },
                        valueRange = 30f..120f,
                        steps = 8,
                        colors = SliderDefaults.colors(
                            thumbColor = c.accent,
                            activeTrackColor = c.accent,
                            inactiveTrackColor = c.divider,
                        ),
                    )
                }

                // Live quota estimate + reset button
                val estChunksByChars = ceil(12000.0 / batchCharsDisplay.toDouble()).toInt()
                val estChunksByParas = ceil(145.0 / chunkSizeDisplay.toDouble()).toInt()
                val estReqsPerChapter = max(estChunksByChars, estChunksByParas)
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(10.dp))
                        .background(c.surface)
                        .border(1.dp, c.divider, RoundedCornerShape(10.dp))
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
                        Text(
                            text = "Tahmini: ~$estReqsPerChapter grup / bölüm",
                            color = c.text,
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 12.sp,
                        )
                    }
                    CompactPillButton(
                        text = "Sıfırla",
                        filled = false,
                        onClick = { vm.resetTranslationPerformanceDefaults() },
                    )
                }
            }

            ThinDivider(Modifier.padding(top = 8.dp))

            // SECTION: ÇEVİRİ & KONUŞMACI
            SectionHeader("ÇEVİRİ & KONUŞMACI")
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                    Text("Çeviri sonrası konuşmacıları bul", color = c.text, fontWeight = FontWeight.Medium, fontSize = 13.sp)
                    Text("Ek kota tüketir", color = c.textMuted, fontSize = 11.sp)
                }
                Switch(
                    checked = st.autoTagSpeakers,
                    onCheckedChange = { vm.setAutoTagSpeakers(it) },
                    colors = SwitchDefaults.colors(
                        checkedThumbColor = c.accentOn,
                        checkedTrackColor = c.accent,
                    ),
                )
            }
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                    Text("Konuşmacıları EPUB'a ekle", color = c.text, fontWeight = FontWeight.Medium, fontSize = 13.sp)
                }
                Switch(
                    checked = st.includeSpeakersInEpub,
                    onCheckedChange = { vm.setIncludeSpeakersInEpub(it) },
                    colors = SwitchDefaults.colors(
                        checkedThumbColor = c.accentOn,
                        checkedTrackColor = c.accent,
                    ),
                )
            }

            ThinDivider(Modifier.padding(top = 8.dp))

            // SECTION: ÜST KALİTE MODU (Katman C - Opsiyonel)
            SectionHeader("ÜST KALİTE MODU")
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                    Text("Üst Kalite Modu", color = c.text, fontWeight = FontWeight.SemiBold, fontSize = 13.sp)
                    Text("Ön konuşmacı kılavuzu ve seçici edebi cilalama · Ek kota kullanır", color = c.textMuted, fontSize = 11.sp)
                }
                Switch(
                    checked = st.advancedQualityMode,
                    onCheckedChange = { vm.setAdvancedQualityMode(it) },
                    colors = SwitchDefaults.colors(
                        checkedThumbColor = c.accentOn,
                        checkedTrackColor = c.accent,
                    ),
                )
            }
            if (st.advancedQualityMode) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 32.dp, end = 20.dp, top = 4.dp, bottom = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                        Text("Çeviri öncesi konuşmacı kılavuzu", color = c.text, fontWeight = FontWeight.Medium, fontSize = 12.sp)
                    }
                    Switch(
                        checked = st.layerCPreSpeaker,
                        onCheckedChange = { vm.setLayerCPreSpeaker(it) },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = c.accentOn,
                            checkedTrackColor = c.accent,
                        ),
                    )
                }
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 32.dp, end = 20.dp, top = 4.dp, bottom = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                        Text("Seçici edebi cilalama", color = c.text, fontWeight = FontWeight.Medium, fontSize = 12.sp)
                    }
                    Switch(
                        checked = st.layerCSelectivePolish,
                        onCheckedChange = { vm.setLayerCSelectivePolish(it) },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = c.accentOn,
                            checkedTrackColor = c.accent,
                        ),
                    )
                }
            }

            ThinDivider(Modifier.padding(top = 8.dp))

            // SECTION: YENİ BÖLÜM TAKİBİ
            SectionHeader("YENİ BÖLÜM TAKİBİ")

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { showIntervalSheet = true }
                    .padding(horizontal = 20.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text("Kontrol Aralığı", color = c.text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                    Spacer(Modifier.height(2.dp))
                    Text(st.updateCheckIntervalLabel, color = c.accent, fontWeight = FontWeight.Medium, fontSize = 12.sp)
                }
                Icon(Icons.Outlined.KeyboardArrowDown, contentDescription = "Aralık seç", tint = c.textMuted, modifier = Modifier.size(18.dp))
            }
            ThinDivider(Modifier.padding(horizontal = 20.dp))

            Text(
                text = if (notifGranted) "Bildirim izni: Açık" else "Bildirim izni: Kapalı",
                color = if (notifGranted) c.success else c.warning,
                fontSize = 12.sp,
                modifier = Modifier.padding(horizontal = 20.dp, vertical = 4.dp),
            )
            Text(
                text = if (batteryExempt) "Pil optimizasyonu: Muaf" else "Pil optimizasyonu: Etkin",
                color = if (batteryExempt) c.success else c.textSub,
                fontSize = 12.sp,
                modifier = Modifier.padding(horizontal = 20.dp, vertical = 6.dp),
            )

            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                CompactPillButton(
                    text = if (vm.checkingNewChapters) "Kontrol ediliyor…" else "Şimdi Kontrol Et",
                    filled = false,
                    enabled = !vm.checkingNewChapters,
                    onClick = { vm.checkNewChaptersNow() },
                )
                CompactPillButton(
                    text = if (batteryExempt) "Pil Muafiyeti ✓" else "Pil İzni Ver",
                    filled = false,
                    onClick = {
                        onRequestBatteryOptimization()
                        batteryExempt = onIsBatteryOptimizationExempt()
                    },
                )
            }
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                CompactPillButton(
                    text = if (notifGranted) "Bildirim Testi" else "Bildirim İzni Ver",
                    filled = false,
                    onClick = {
                        if (notifGranted) {
                            onSendTestNotification()
                        } else {
                            onEnsureNotificationPermission()
                            notifGranted = onIsNotificationPermissionGranted()
                        }
                    },
                )
            }

            ThinDivider(Modifier.padding(top = 8.dp))

            // SECTION: VERİ YÖNETİMİ & TANILAMA
            SectionHeader("VERİ YÖNETİMİ & TANILAMA")
            Text(
                text = "API anahtarları yedek dosyasına dahil edilmez.",
                color = c.textSub,
                fontSize = 12.sp,
                lineHeight = 17.sp,
                modifier = Modifier.padding(horizontal = 20.dp, vertical = 4.dp),
            )
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                CompactPillButton(
                    text = if (vm.creatingBackup) "Hazırlanıyor…" else "Tam Yedek Al (.zip)",
                    filled = false,
                    enabled = !vm.backupBusy,
                    onClick = {
                        vm.exportBackup(includeEpubs = false) { path, count ->
                            vm.showMessage("Yedek hazır ($count dosya) — paylaşılıyor…")
                            onShareFile(path)
                        }
                    },
                )
                CompactPillButton(
                    text = if (vm.restoringBackup) "Geri yükleniyor…" else "Yedekten Geri Yükle",
                    filled = false,
                    enabled = !vm.backupBusy && !vm.progress.isRunning,
                    onClick = onRequestRestoreBackup,
                )
            }
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                CompactPillButton(
                    text = if (vm.diagnosticsBusy) "Rapor hazırlanıyor…" else "Tanılama Raporu Paylaş (.txt)",
                    filled = false,
                    enabled = !vm.diagnosticsBusy,
                    onClick = {
                        vm.exportDiagnostics(deviceInfoJson) { text ->
                            onShareDiagnosticsText(text)
                        }
                    },
                )
            }
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 4.dp),
            ) {
                CompactPillButton(
                    text = "Başlık Çevirilerini Sıfırla",
                    filled = false,
                    enabled = !vm.progress.isRunning,
                    onClick = { resetAllTitlesConfirm = true },
                )
            }

            ThinDivider(Modifier.padding(top = 8.dp))

            // SECTION: UYGULAMA
            SectionHeader("UYGULAMA")
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(Modifier.weight(1f).padding(end = 12.dp)) {
                    Text("EMT Translator", color = c.text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                    Text("Sürüm v${st.version}", color = c.textSub, fontSize = 12.sp)
                }
                CompactPillButton(
                    text = if (vm.checkingAppUpdate) "Kontrol ediliyor…" else "Güncelleme Kontrolü",
                    filled = false,
                    enabled = !vm.checkingAppUpdate,
                    onClick = { vm.checkAppUpdateNow() },
                )
            }
        }
    }

    // Delete API key confirmation
    deleteKeyConfirm?.let { key ->
        AlertDialog(
            onDismissRequest = { deleteKeyConfirm = null },
            containerColor = c.surface,
            titleContentColor = c.text,
            textContentColor = c.textSub,
            title = { Text("API Anahtarı Silinsin mi?", fontFamily = PlusJakartaSans, fontWeight = FontWeight.Bold) },
            text = { Text("${key.label} güvenli depodan kaldırılacak.", fontSize = 13.sp) },
            confirmButton = {
                TextButton(
                    onClick = {
                        deleteKeyConfirm = null
                        vm.deleteApiKey(key.index)
                    },
                ) {
                    Text("Sil", color = c.danger, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { deleteKeyConfirm = null }) {
                    Text("Vazgeç", color = c.textSub)
                }
            },
        )
    }

    // Delete model confirmation
    deleteModelConfirm?.let { model ->
        AlertDialog(
            onDismissRequest = { deleteModelConfirm = null },
            containerColor = c.surface,
            titleContentColor = c.text,
            textContentColor = c.textSub,
            title = { Text("Modeli Kaldır?", fontFamily = PlusJakartaSans, fontWeight = FontWeight.Bold) },
            text = { Text("\"$model\" öncelik listesinden silinecek.", fontSize = 13.sp) },
            confirmButton = {
                TextButton(
                    onClick = {
                        deleteModelConfirm = null
                        vm.deleteModel(model)
                    },
                ) {
                    Text("Sil", color = c.danger, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { deleteModelConfirm = null }) {
                    Text("Vazgeç", color = c.textSub)
                }
            },
        )
    }

    if (resetModelsConfirm) {
        AlertDialog(
            onDismissRequest = { resetModelsConfirm = false },
            containerColor = c.surface,
            titleContentColor = c.text,
            textContentColor = c.textSub,
            title = { Text("Varsayılan Modellere Dönülsün mü?", fontFamily = PlusJakartaSans, fontWeight = FontWeight.Bold) },
            text = {
                Text(
                    when (st.aiProvider) {
                        "openrouter" -> "Eklediğiniz OpenRouter model listesi temizlenecek. Ardından 'Model Ekle' ile yeni modeller ekleyebilirsiniz."
                        "deepseek" -> "Özel model listeniz kaldırılıp DeepSeek varsayılan modeli (deepseek-flash) yüklenecek."
                        else -> "Özel model listeniz ve sıralamanız kaldırılıp varsayılan Gemini model öncelik listesi yüklenecek."
                    },
                    fontSize = 13.sp,
                    lineHeight = 19.sp,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        resetModelsConfirm = false
                        vm.resetModelsToDefault()
                    },
                ) {
                    Text("Sıfırla", color = c.danger, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { resetModelsConfirm = false }) {
                    Text("Vazgeç", color = c.textSub)
                }
            },
        )
    }

    if (resetAllTitlesConfirm) {
        AlertDialog(
            onDismissRequest = { resetAllTitlesConfirm = false },
            containerColor = c.surface,
            titleContentColor = c.text,
            textContentColor = c.textSub,
            title = { Text("Tüm Başlık Çevirileri Sıfırlansın mı?", fontFamily = PlusJakartaSans, fontWeight = FontWeight.Bold) },
            text = {
                Text(
                    "Çevrilmiş bölüm metinleri korunur. Yalnızca başlık çevirileri temizlenir; Bölümler'den yeniden çevirebilirsiniz.",
                    fontSize = 13.sp,
                    lineHeight = 19.sp,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        resetAllTitlesConfirm = false
                        vm.resetTocTitles(resetAll = true)
                    },
                ) {
                    Text("Sıfırla", color = c.danger, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { resetAllTitlesConfirm = false }) {
                    Text("Vazgeç", color = c.textSub)
                }
            },
        )
    }

    if (showThemeSheet) {
        EMTModalBottomSheet(onDismissRequest = { showThemeSheet = false }) {
            Column(
                Modifier
                    .verticalScroll(rememberScrollState())
                    .padding(bottom = 16.dp),
            ) {
                Text(
                    text = "Karakter Teması Seç",
                    color = c.text,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 10.dp),
                )
                ThinDivider()
                AllCharacterPalettes.forEach { pal ->
                    val active = st.uiTheme == pal.id
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                vm.setAppTheme(pal.id)
                                showThemeSheet = false
                            }
                            .padding(horizontal = 20.dp, vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            ThemeDots(pal.previewDots)
                            Spacer(Modifier.width(12.dp))
                            Column {
                                Text(
                                    text = pal.title,
                                    color = if (active) c.accent else c.text,
                                    fontWeight = FontWeight.SemiBold,
                                    fontSize = 15.sp,
                                )
                                Text(pal.subtitle, color = c.textSub, fontSize = 12.sp)
                            }
                        }
                        if (active) {
                            Text("Seçili", color = c.accent, fontWeight = FontWeight.SemiBold, fontSize = 12.sp)
                        }
                    }
                }
            }
        }
    }

    if (showReaderThemeSheet) {
        EMTModalBottomSheet(onDismissRequest = { showReaderThemeSheet = false }) {
            Column(
                Modifier
                    .verticalScroll(rememberScrollState())
                    .padding(bottom = 16.dp),
            ) {
                Text(
                    text = "Okuyucu Teması",
                    color = c.text,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 10.dp),
                )
                ThinDivider()
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable {
                            vm.setReaderTheme("same")
                            showReaderThemeSheet = false
                        }
                        .padding(horizontal = 20.dp, vertical = 14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "Uygulama Temasıyla Aynı",
                        color = if (st.uiReaderTheme == "same") c.accent else c.text,
                        fontWeight = FontWeight.SemiBold,
                        fontSize = 14.sp,
                    )
                    if (st.uiReaderTheme == "same") {
                        Text("Seçili", color = c.accent, fontWeight = FontWeight.SemiBold, fontSize = 12.sp)
                    }
                }
                AllCharacterPalettes.forEach { pal ->
                    val active = st.uiReaderTheme == pal.id
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                vm.setReaderTheme(pal.id)
                                showReaderThemeSheet = false
                            }
                            .padding(horizontal = 20.dp, vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            ThemeDots(pal.previewDots)
                            Spacer(Modifier.width(12.dp))
                            Column {
                                Text(pal.title, color = if (active) c.accent else c.text, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                                Text(pal.subtitle, color = c.textSub, fontSize = 12.sp)
                            }
                        }
                        if (active) {
                            Text("Seçili", color = c.accent, fontWeight = FontWeight.SemiBold, fontSize = 12.sp)
                        }
                    }
                }
            }
        }
    }

    if (showIntervalSheet) {
        EMTModalBottomSheet(onDismissRequest = { showIntervalSheet = false }) {
            Column(Modifier.padding(bottom = 16.dp)) {
                Text(
                    text = "Yeni Bölüm Kontrol Aralığı",
                    color = c.text,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 10.dp),
                )
                ThinDivider()
                val options = st.intervalOptions.ifEmpty {
                    listOf(
                        IntervalOption(0, "Kapalı"),
                        IntervalOption(6, "6 Saatte 1"),
                        IntervalOption(12, "12 Saatte 1"),
                        IntervalOption(24, "Günde 1"),
                        IntervalOption(48, "2 Günde 1"),
                        IntervalOption(168, "Haftada 1"),
                    )
                }
                options.forEach { opt ->
                    val active = st.updateCheckIntervalHours == opt.hours
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                if (opt.hours > 0) {
                                    onEnsureNotificationPermission()
                                }
                                vm.setUpdateIntervalHours(opt.hours, onScheduleUpdateCheck)
                                showIntervalSheet = false
                            }
                            .padding(horizontal = 20.dp, vertical = 14.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            text = opt.label,
                            color = if (active) c.accent else c.text,
                            fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
                            fontSize = 15.sp,
                        )
                        if (active) {
                            Text("Seçili", color = c.accent, fontWeight = FontWeight.SemiBold, fontSize = 12.sp)
                        }
                    }
                }
            }
        }
    }

    if (showAddKeySheet) {
        EMTModalBottomSheet(onDismissRequest = { showAddKeySheet = false }) {
            Column(
                Modifier
                    .imePadding()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 20.dp, vertical = 12.dp),
            ) {
                val activeProvOpt = st.providerOptions.firstOrNull { it.id == st.aiProvider }
                val keyHintLabel = activeProvOpt?.keyHint ?: when (st.aiProvider) {
                    "openrouter" -> "sk-or-..."
                    "deepseek" -> "sk-..."
                    else -> "AIza…"
                }
                Text(
                    text = "${st.aiProviderLabel} API Anahtarı Ekle",
                    color = c.text,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    text = "Virgül veya yeni satırla birden fazla anahtar ekleyebilirsiniz.",
                    color = c.textSub,
                    fontSize = 12.sp,
                )
                Spacer(Modifier.height(14.dp))
                OutlinedTextField(
                    value = newKeyText,
                    onValueChange = { newKeyText = it },
                    label = { Text(keyHintLabel) },
                    singleLine = false,
                    minLines = 1,
                    maxLines = 4,
                    colors = tfColors,
                    visualTransformation = if (showKeyPlain) VisualTransformation.None else PasswordVisualTransformation(),
                    trailingIcon = {
                        IconButton(onClick = { showKeyPlain = !showKeyPlain }) {
                            Icon(
                                imageVector = if (showKeyPlain) Icons.Outlined.VisibilityOff else Icons.Outlined.Visibility,
                                contentDescription = if (showKeyPlain) "Gizle" else "Göster",
                                tint = c.textSub,
                            )
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(16.dp))
                CompactPillButton(
                    text = if (vm.formSaving) "Kaydediliyor…" else "Kaydet",
                    enabled = newKeyText.isNotBlank() && !vm.formSaving,
                    onClick = {
                        vm.addApiKey(newKeyText) {
                            showAddKeySheet = false
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(16.dp))
            }
        }
    }

    if (showKeyHelpSheet) {
        EMTModalBottomSheet(onDismissRequest = { showKeyHelpSheet = false }) {
            Column(Modifier.padding(horizontal = 20.dp, vertical = 12.dp)) {
                Text(
                    text = "Gemini API Anahtarı Nasıl Alınır?",
                    color = c.text,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                )
                Spacer(Modifier.height(10.dp))
                Text(
                    text = "1. Google AI Studio (aistudio.google.com/apikey) adresine Google hesabınızla giriş yapın.\n\n" +
                        "2. 'Create API Key' butonuna basıp yeni bir anahtar oluşturun.\n\n" +
                        "3. Kopyaladığınız 'AIza...' ile başlayan anahtarı 'Anahtar Ekle' ekranına yapıştırın.\n\n" +
                        "İpucu: Birden fazla anahtar eklerseniz kota dolduğunda uygulama otomatik olarak diğer anahtara geçer.",
                    color = c.textSub,
                    fontSize = 13.sp,
                    lineHeight = 20.sp,
                )
                Spacer(Modifier.height(14.dp))
                CompactPillButton(
                    text = "Google AI Studio'yu Aç",
                    filled = true,
                    tonal = true,
                    onClick = {
                        showKeyHelpSheet = false
                        onOpenUrl("https://aistudio.google.com/apikey")
                    },
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(16.dp))
            }
        }
    }

    if (showAddModelSheet) {
        EMTModalBottomSheet(onDismissRequest = { showAddModelSheet = false }) {
            Column(
                Modifier
                    .imePadding()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 20.dp, vertical = 12.dp),
            ) {
                val modelHint = when (st.aiProvider) {
                    "openrouter" -> "Örn: deepseek/deepseek-chat"
                    "deepseek" -> "Örn: deepseek-flash"
                    else -> "Örn: gemini-2.5-flash"
                }
                Text(
                    text = "${st.aiProviderLabel} Modeli Ekle",
                    color = c.text,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                )
                Spacer(Modifier.height(14.dp))
                OutlinedTextField(
                    value = newModelText,
                    onValueChange = { newModelText = it },
                    label = { Text(modelHint) },
                    singleLine = true,
                    colors = tfColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(16.dp))
                CompactPillButton(
                    text = if (vm.formSaving) "Ekleniyor…" else "Modeli Ekle",
                    enabled = newModelText.isNotBlank() && !vm.formSaving,
                    onClick = {
                        vm.addModel(newModelText) {
                            showAddModelSheet = false
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(16.dp))
            }
        }
    }
    if (showProviderSheet) {
        EMTModalBottomSheet(onDismissRequest = { showProviderSheet = false }) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .navigationBarsPadding()
                    .padding(horizontal = 20.dp, vertical = 8.dp),
            ) {
                Text(
                    text = "Yapay Zeka Sağlayıcısı Seç",
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 17.sp,
                )
                Spacer(Modifier.height(10.dp))
                val opts = st.providerOptions.ifEmpty {
                    listOf(
                        org.emt.emttranslator.state.ProviderOption("gemini", "Google Gemini", "gemini", 5, "AIza...", "aistudio.google.com", true),
                        org.emt.emttranslator.state.ProviderOption("deepseek", "DeepSeek", "openai", 60, "sk-...", "platform.deepseek.com", true),
                        org.emt.emttranslator.state.ProviderOption("openrouter", "OpenRouter", "openai", 30, "sk-or-...", "openrouter.ai", true),
                    )
                }
                opts.forEach { opt ->
                    val active = opt.id == st.aiProvider
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(10.dp))
                            .background(if (active) c.accentSoft else c.surface)
                            .border(1.dp, if (active) c.accent else c.divider, RoundedCornerShape(10.dp))
                            .clickable {
                                showProviderSheet = false
                                vm.setAiProvider(opt.id)
                            }
                            .padding(horizontal = 14.dp, vertical = 11.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = opt.label,
                                color = if (active) c.accentSoftOn else c.text,
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 14.sp,
                            )
                            Text(
                                text = "${opt.docsHint} · ~${opt.defaultRpm} RPM",
                                color = if (active) c.accentSoftOn else c.textMuted,
                                fontSize = 11.sp,
                            )
                        }
                        if (active) {
                            Text("Aktif", color = c.accent, fontWeight = FontWeight.Bold, fontSize = 11.sp)
                        }
                    }
                    Spacer(Modifier.height(6.dp))
                }
                Spacer(Modifier.height(12.dp))
            }
        }
    }
}

@Composable
private fun ThinkingLevelSelector(
    title: String,
    selectedId: String,
    onSelect: (String) -> Unit,
) {
    val c = LocalEMTColors.current
    val row1 = listOf(
        "off" to "Kapalı",
        "minimal" to "Minimal",
        "low" to "Düşük",
    )
    val row2 = listOf(
        "high" to "Yüksek",
        "default" to "Varsayılan",
    )
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(
            text = title,
            color = c.text,
            fontWeight = FontWeight.Medium,
            fontSize = 13.sp,
        )
        listOf(row1, row2).forEach { rowOpts ->
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                rowOpts.forEach { (id, lbl) ->
                    val selected = selectedId == id
                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .clip(RoundedCornerShape(10.dp))
                            .background(if (selected) c.accentSoft else c.surface)
                            .border(
                                1.dp,
                                if (selected) c.accent else c.divider,
                                RoundedCornerShape(10.dp),
                            )
                            .clickable { onSelect(id) }
                            .padding(horizontal = 6.dp, vertical = 10.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text(
                            text = lbl,
                            color = if (selected) c.accentSoftOn else c.text,
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 12.sp,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun SectionHeader(title: String) {
    val c = LocalEMTColors.current
    Text(
        text = title,
        color = c.accent,
        fontFamily = PlusJakartaSans,
        fontWeight = FontWeight.SemiBold,
        fontSize = 11.sp,
        letterSpacing = 1.sp,
        modifier = Modifier.padding(start = 20.dp, end = 20.dp, top = 18.dp, bottom = 6.dp),
    )
}
