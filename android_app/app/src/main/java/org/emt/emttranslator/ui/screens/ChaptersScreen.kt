package org.emt.emttranslator.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowDownward
import androidx.compose.material.icons.outlined.ArrowUpward
import androidx.compose.material.icons.outlined.GTranslate
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import org.emt.emttranslator.state.EMTViewModel
import org.emt.emttranslator.state.TocChapterItem
import org.emt.emttranslator.ui.components.CompactPillButton
import org.emt.emttranslator.ui.components.EMTModalBottomSheet
import org.emt.emttranslator.ui.components.EMTSearchBar
import org.emt.emttranslator.ui.components.EMTTopBar
import org.emt.emttranslator.ui.components.ThinDivider
import org.emt.emttranslator.ui.components.UnderlinedFilterRow
import org.emt.emttranslator.ui.theme.LocalEMTColors
import org.emt.emttranslator.ui.theme.PlusJakartaSans

@Composable
fun ChaptersScreen(
    vm: EMTViewModel,
    onOpenSettings: () -> Unit,
    onOpenExternalFile: (String) -> Unit,
    onOpenReader: (String) -> Unit,
    onStartChapterQuick: (String, Int, String) -> Unit,
    onNavigateToTranslate: () -> Unit,
) {
    val c = LocalEMTColors.current
    val listState = rememberLazyListState()
    val scope = rememberCoroutineScope()
    var showSelectorSheet by remember { mutableStateOf(false) }
    var detailChapter by remember { mutableStateOf<TocChapterItem?>(null) }
    var showOverflowMenu by remember { mutableStateOf(false) }
    var resetTitlesConfirmMode by remember { mutableStateOf<String?>(null) } // "arc" | "all"

    // Reset scroll position when switching TOC source or Arc
    LaunchedEffect(vm.tocSource, vm.tocArc) {
        listState.scrollToItem(0)
    }

    val nearBottom by remember {
        derivedStateOf {
            val total = listState.layoutInfo.totalItemsCount
            val lastVisible = listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            total > 6 && lastVisible >= total - 3
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        EMTTopBar(
            title = "Bölümler",
            subtitle = vm.tocArcTitle,
            onOpenSettings = onOpenSettings,
            trailing = {
                Box {
                    IconButton(
                        onClick = { showOverflowMenu = true },
                        modifier = Modifier.size(40.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.MoreVert,
                            contentDescription = "Başlık seçenekleri",
                            tint = c.textSub,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                    DropdownMenu(
                        expanded = showOverflowMenu,
                        onDismissRequest = { showOverflowMenu = false },
                        containerColor = c.surface,
                    ) {
                        DropdownMenuItem(
                            text = {
                                Text(
                                    "Bu Arc'ın Başlıklarını Sıfırla",
                                    color = c.text,
                                    fontFamily = PlusJakartaSans,
                                    fontSize = 13.sp,
                                )
                            },
                            enabled = !vm.progress.isRunning,
                            onClick = {
                                showOverflowMenu = false
                                resetTitlesConfirmMode = "arc"
                            },
                        )
                        DropdownMenuItem(
                            text = {
                                Text(
                                    "Tüm Başlık Çevirilerini Sıfırla",
                                    color = c.danger,
                                    fontFamily = PlusJakartaSans,
                                    fontSize = 13.sp,
                                )
                            },
                            enabled = !vm.progress.isRunning,
                            onClick = {
                                showOverflowMenu = false
                                resetTitlesConfirmMode = "all"
                            },
                        )
                    }
                }
            },
        )

        // Compact control row below top bar so "Bölümler" and Arc title never truncate
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                modifier = Modifier
                    .height(36.dp)
                    .clip(RoundedCornerShape(18.dp))
                    .background(c.surface)
                    .border(1.dp, c.divider, RoundedCornerShape(18.dp))
                    .clickable { showSelectorSheet = true }
                    .padding(horizontal = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "${if (vm.tocSource == "wct") "WCT" else "Syosetu"} · Arc ${vm.tocArc}",
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 12.sp,
                    maxLines = 1,
                    softWrap = false,
                )
                Spacer(Modifier.width(4.dp))
                Icon(
                    imageVector = Icons.Outlined.KeyboardArrowDown,
                    contentDescription = "Kaynak ve Arc seç",
                    tint = c.textSub,
                    modifier = Modifier.size(16.dp),
                )
            }
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (vm.tocUntranslatedTitles > 0) {
                    val canTranslateTitles = !vm.tocTranslatingTitles && !vm.progress.isRunning
                    Row(
                        modifier = Modifier
                            .height(36.dp)
                            .clip(RoundedCornerShape(18.dp))
                            .background(if (canTranslateTitles) c.accentSoft else c.surfaceAlt)
                            .clickable(enabled = canTranslateTitles) { vm.translateTocTitles() }
                            .padding(horizontal = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        if (vm.tocTranslatingTitles) {
                            CircularProgressIndicator(
                                color = c.accentSoftOn,
                                strokeWidth = 2.dp,
                                modifier = Modifier.size(14.dp),
                            )
                        } else {
                            Icon(
                                imageVector = Icons.Outlined.GTranslate,
                                contentDescription = "Eksik başlıkları Türkçeye çevir",
                                tint = if (canTranslateTitles) c.accentSoftOn else c.textMuted,
                                modifier = Modifier.size(16.dp),
                            )
                        }
                        Spacer(Modifier.width(5.dp))
                        Text(
                            text = if (vm.tocTranslatingTitles) "Çevriliyor…" else "Başlık (${vm.tocUntranslatedTitles})",
                            color = if (canTranslateTitles) c.accentSoftOn else c.textMuted,
                            fontFamily = PlusJakartaSans,
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 11.sp,
                            maxLines = 1,
                            softWrap = false,
                        )
                    }
                }
                IconButton(
                    enabled = !vm.tocFetchingWeb,
                    onClick = { vm.fetchTocFromWeb() },
                    modifier = Modifier
                        .size(38.dp)
                        .clip(RoundedCornerShape(19.dp))
                        .background(c.surface)
                        .border(1.dp, c.divider, RoundedCornerShape(19.dp)),
                ) {
                    if (vm.tocFetchingWeb) {
                        CircularProgressIndicator(
                            color = c.accent,
                            strokeWidth = 2.dp,
                            modifier = Modifier.size(16.dp),
                        )
                    } else {
                        Icon(
                            imageVector = Icons.Outlined.Refresh,
                            contentDescription = "Listeyi yenile",
                            tint = c.textSub,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                }
            }
        }

        // Single-row search (with clear X) + Sona ↓ / Başa ↑ toggle
        val canScroll = vm.tocItems.isNotEmpty()
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 2.dp)
                .padding(bottom = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            EMTSearchBar(
                query = vm.tocQuery,
                onQueryChange = { vm.setTocSearchQuery(it) },
                placeholder = "Bölüm veya başlık ara…",
                horizontalPadding = 0.dp,
                modifier = Modifier.weight(1f),
            )
            Row(
                modifier = Modifier
                    .height(40.dp)
                    .clip(RoundedCornerShape(12.dp))
                    .background(if (canScroll) c.surface else c.surfaceAlt.copy(alpha = 0.5f))
                    .border(1.dp, c.divider, RoundedCornerShape(12.dp))
                    .clickable(enabled = canScroll) {
                        scope.launch {
                            val target = if (nearBottom) 0 else (vm.tocItems.size - 1).coerceAtLeast(0)
                            listState.animateScrollToItem(target)
                        }
                    }
                    .padding(horizontal = 11.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = if (nearBottom) "Başa" else "Sona",
                    color = if (canScroll) c.textSub else c.textMuted.copy(alpha = 0.45f),
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 12.sp,
                )
                Spacer(Modifier.width(3.dp))
                Icon(
                    imageVector = if (nearBottom) Icons.Outlined.ArrowUpward else Icons.Outlined.ArrowDownward,
                    contentDescription = if (nearBottom) "Başa git" else "Sona git",
                    tint = if (canScroll) c.textSub else c.textMuted.copy(alpha = 0.45f),
                    modifier = Modifier.size(14.dp),
                )
            }
        }

        UnderlinedFilterRow(
            items = listOf(
                "all" to "Tümü (${vm.tocTotalCount})",
                "done" to "Çevrildi (${vm.tocDoneCount})",
                "pending" to "Bekliyor (${vm.tocPendingCount})",
            ),
            selectedKey = vm.tocFilter,
            onSelect = { vm.setTocFilterMode(it) },
        )
        ThinDivider()

        if ((vm.tocLoading || vm.tocFetchingWeb) && vm.tocItems.isEmpty()) {
            Box(Modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    CircularProgressIndicator(color = c.accent, strokeWidth = 2.dp)
                    if (vm.tocFetchingWeb) {
                        Spacer(Modifier.height(12.dp))
                        Text(
                            text = if (vm.tocSource == "syosetu") {
                                "Syosetu fihristi alınıyor… (15–30 sn sürebilir)"
                            } else {
                                "WCT fihristi alınıyor…"
                            },
                            color = c.textSub,
                            fontFamily = PlusJakartaSans,
                            fontSize = 13.sp,
                        )
                    }
                }
            }
        } else if (vm.tocItems.isEmpty()) {
            Box(Modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    val hasCachedChapters = vm.tocTotalCount > 0
                    Text(
                        text = if (hasCachedChapters) {
                            "Arama veya filtreyle eşleşen bölüm yok"
                        } else {
                            "Bu Arc için kayıtlı bölüm bulunamadı"
                        },
                        color = c.textSub,
                        fontFamily = PlusJakartaSans,
                        fontSize = 14.sp,
                    )
                    Spacer(Modifier.height(12.dp))
                    if (hasCachedChapters) {
                        CompactPillButton(
                            text = "Filtreyi Temizle",
                            filled = false,
                            onClick = {
                                vm.setTocSearchQuery("")
                                vm.setTocFilterMode("all")
                            },
                        )
                    } else {
                        CompactPillButton(
                            text = "Listeyi Web'den Al",
                            filled = false,
                            enabled = !vm.tocFetchingWeb,
                            onClick = { vm.fetchTocFromWeb() },
                        )
                    }
                }
            }
        } else {
            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(bottom = 24.dp),
            ) {
                itemsIndexed(
                    items = vm.tocItems,
                    key = { idx, item -> "${item.chapterKey}_${item.chapterId}_$idx" },
                ) { _, item ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            // User Decision #3: tapping row opens Detail Sheet (never accidental API burn!)
                            .clickable { detailChapter = item }
                            .padding(horizontal = 20.dp, vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.widthIn(min = 46.dp).padding(end = 8.dp)) {
                            Text(
                                text = item.chapterKey,
                                color = if (item.status == "completed") c.accent else c.textMuted,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Bold,
                                fontSize = 14.sp,
                                maxLines = 1,
                            )
                            if (item.isInterlude) {
                                Text(
                                    text = if (item.chapterKey == "0") "PROLOG" else "ARA",
                                    color = c.secondary,
                                    fontFamily = PlusJakartaSans,
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 9.sp,
                                )
                            }
                        }
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = item.title,
                                color = c.text,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Medium,
                                fontSize = 14.sp,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis,
                            )
                            if (item.originalTitle.isNotBlank() && item.originalTitle != item.title) {
                                Spacer(Modifier.height(2.dp))
                                Text(
                                    text = item.originalTitle,
                                    color = c.textMuted,
                                    fontFamily = PlusJakartaSans,
                                    fontSize = 11.sp,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            Spacer(Modifier.height(3.dp))
                            val statusText = when (item.status) {
                                "completed" -> if (item.isRead) "✓ Okundu" else "✓ Çevrildi"
                                "partial" -> "Yarım · %${item.progressPercent}"
                                else -> "Bekliyor"
                            }
                            val statusColor = when (item.status) {
                                "completed" -> c.success
                                "partial" -> c.warning
                                else -> c.textMuted
                            }
                            Text(
                                text = statusText,
                                color = statusColor,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Medium,
                                fontSize = 12.sp,
                            )
                        }
                        Spacer(Modifier.width(10.dp))
                        when {
                            item.status == "completed" && item.chapterId.isNotBlank() -> {
                                CompactPillButton(
                                    text = "Oku",
                                    filled = false,
                                    onClick = {
                                        vm.exportChapterEpub(item.chapterId, silent = true) { path ->
                                            onOpenExternalFile(path)
                                        }
                                    },
                                )
                            }
                            item.status == "partial" -> {
                                CompactPillButton(
                                    text = "Devam Et",
                                    filled = true,
                                    tonal = true,
                                    enabled = !vm.progress.isRunning,
                                    onClick = { onStartChapterQuick(vm.tocSource, vm.tocArc, item.chapterKey) },
                                )
                            }
                            else -> {
                                CompactPillButton(
                                    text = "Çevir",
                                    filled = true,
                                    tonal = true,
                                    enabled = !vm.progress.isRunning,
                                    onClick = { onStartChapterQuick(vm.tocSource, vm.tocArc, item.chapterKey) },
                                )
                            }
                        }
                    }
                    ThinDivider(Modifier.padding(horizontal = 20.dp))
                }
            }
        }
    }

    // Chapter Detail / Confirmation Sheet (User Decision #3)
    detailChapter?.let { item ->
        EMTModalBottomSheet(onDismissRequest = { detailChapter = null }) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 10.dp)
                    .padding(bottom = 16.dp),
            ) {
                Text(
                    text = "${if (vm.tocSource == "wct") "WCT" else "Syosetu"} · Arc ${vm.tocArc} · Bölüm ${item.chapterKey}",
                    color = c.accent,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 12.sp,
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    text = item.title,
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 17.sp,
                )
                if (item.originalTitle.isNotBlank() && item.originalTitle != item.title) {
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = item.originalTitle,
                        color = c.textMuted,
                        fontFamily = PlusJakartaSans,
                        fontSize = 12.sp,
                    )
                }
                Spacer(Modifier.height(8.dp))
                val statusLabel = when (item.status) {
                    "completed" -> if (item.isRead) "Durum: Çevrildi · Okundu" else "Durum: Çevrildi"
                    "partial" -> "Durum: Yarım (%${item.progressPercent})"
                    else -> "Durum: Henüz çevrilmedi"
                }
                Text(
                    text = statusLabel,
                    color = c.textSub,
                    fontFamily = PlusJakartaSans,
                    fontSize = 13.sp,
                )
                Spacer(Modifier.height(18.dp))

                if (item.status == "completed" && item.chapterId.isNotBlank()) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        CompactPillButton(
                            text = "Harici Oku",
                            filled = true,
                            modifier = Modifier.weight(1f),
                            onClick = {
                                detailChapter = null
                                vm.exportChapterEpub(item.chapterId, silent = true) { path ->
                                    onOpenExternalFile(path)
                                }
                            },
                        )
                        CompactPillButton(
                            text = "Yerel Okuyucu",
                            filled = false,
                            modifier = Modifier.weight(1f),
                            onClick = {
                                detailChapter = null
                                onOpenReader(item.chapterId)
                            },
                        )
                    }
                } else {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        CompactPillButton(
                            text = if (item.status == "partial") "Devam Et" else "Çeviriyi Başlat",
                            icon = Icons.Outlined.PlayArrow,
                            filled = true,
                            enabled = !vm.progress.isRunning,
                            modifier = Modifier.weight(1f),
                            onClick = {
                                detailChapter = null
                                onStartChapterQuick(vm.tocSource, vm.tocArc, item.chapterKey)
                            },
                        )
                        CompactPillButton(
                            text = "Formda Seç",
                            filled = false,
                            modifier = Modifier.weight(1f),
                            onClick = {
                                detailChapter = null
                                vm.prepareChapterForTranslation(vm.tocSource, vm.tocArc, item.chapterKey)
                                onNavigateToTranslate()
                            },
                        )
                    }
                }
            }
        }
    }

    if (showSelectorSheet) {
        EMTModalBottomSheet(onDismissRequest = { showSelectorSheet = false }) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState())
                    .padding(bottom = 20.dp),
            ) {
                Text(
                    text = "Kaynak & Arc (Bölümler)",
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 10.dp),
                )
                Row(
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    listOf("syosetu" to "Syosetu (JP)", "wct" to "WCT (EN)").forEach { (key, label) ->
                        CompactPillButton(
                            text = label,
                            filled = vm.tocSource == key,
                            tonal = vm.tocSource == key,
                            onClick = { vm.selectTocSource(key) },
                        )
                    }
                }
                ThinDivider(Modifier.padding(top = 8.dp))
                vm.tocAvailableArcs.forEach { arc ->
                    val active = arc == vm.tocArc
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                vm.selectTocArc(arc)
                                showSelectorSheet = false
                            }
                            .padding(horizontal = 20.dp, vertical = 13.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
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

    resetTitlesConfirmMode?.let { mode ->
        val isAll = mode == "all"
        AlertDialog(
            onDismissRequest = { resetTitlesConfirmMode = null },
            containerColor = c.surface,
            titleContentColor = c.text,
            textContentColor = c.textSub,
            title = {
                Text(
                    text = if (isAll) "Tüm Başlık Çevirileri Sıfırlansın mı?" else "Arc ${vm.tocArc} Başlıkları Sıfırlansın mı?",
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                )
            },
            text = {
                Text(
                    text = "Çevrilmiş bölüm metinleri silinmez. Yalnızca kayıtlı bölüm başlığı çevirileri temizlenir; ardından çeviri düğmesiyle zeki model kullanarak yeniden çevirebilirsiniz.",
                    fontSize = 13.sp,
                    lineHeight = 19.sp,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        resetTitlesConfirmMode = null
                        vm.resetTocTitles(resetAll = isAll)
                    },
                ) {
                    Text("Sıfırla", color = c.danger, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { resetTitlesConfirmMode = null }) {
                    Text("Vazgeç", color = c.textSub)
                }
            },
        )
    }
}
