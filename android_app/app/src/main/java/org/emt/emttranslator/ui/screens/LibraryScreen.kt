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
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.MenuBook
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.PlayArrow
import androidx.compose.material.icons.outlined.RecordVoiceOver
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.emt.emttranslator.state.EMTViewModel
import org.emt.emttranslator.state.LibraryChapterItem
import org.emt.emttranslator.ui.components.CompactPillButton
import org.emt.emttranslator.ui.components.EMTModalBottomSheet
import org.emt.emttranslator.ui.components.EMTSearchBar
import org.emt.emttranslator.ui.components.EMTTopBar
import org.emt.emttranslator.ui.components.ThinDivider
import org.emt.emttranslator.ui.components.UnderlinedFilterRow
import org.emt.emttranslator.ui.theme.LocalEMTColors
import org.emt.emttranslator.ui.theme.PlusJakartaSans

@Composable
fun LibraryScreen(
    vm: EMTViewModel,
    onOpenSettings: () -> Unit,
    onOpenExternalFile: (String) -> Unit,
    onOpenReader: (String) -> Unit,
    onShareFile: (String) -> Unit,
    onResumeInTranslate: (String, Int, String) -> Unit,
) {
    val c = LocalEMTColors.current
    var menuItem by remember { mutableStateOf<LibraryChapterItem?>(null) }
    var deleteConfirmItem by remember { mutableStateOf<LibraryChapterItem?>(null) }
    var showOmnibusSheet by remember { mutableStateOf(false) }

    Column(modifier = Modifier.fillMaxSize()) {
        EMTTopBar(
            title = "Kütüphane",
            onOpenSettings = onOpenSettings,
            trailing = {
                CompactPillButton(
                    text = "Omnibus",
                    icon = Icons.Outlined.Add,
                    filled = false,
                    onClick = { showOmnibusSheet = true },
                )
            },
        )

        EMTSearchBar(
            query = vm.libraryQuery,
            onQueryChange = { vm.setLibrarySearchQuery(it) },
            placeholder = "Kütüphanede ara…",
            modifier = Modifier.padding(vertical = 4.dp),
        )

        UnderlinedFilterRow(
            items = listOf(
                "all" to "Tümü (${vm.libraryTotalCount})",
                "completed" to "Tamamlanan (${vm.libraryCompletedCount})",
                "unread" to "Okunmadı (${vm.libraryUnreadCount})",
                "incomplete" to "Yarım (${vm.libraryIncompleteCount})",
                "omnibus" to "Omnibus (${vm.libraryOmnibusCount})",
            ),
            selectedKey = vm.libraryFilter,
            onSelect = { vm.setLibraryFilterMode(it) },
        )
        ThinDivider()

        if (vm.taggingSpeakers || vm.exportingEpub) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(c.surface)
                    .padding(horizontal = 20.dp, vertical = 8.dp),
            ) {
                Text(
                    text = if (vm.taggingSpeakers) "Konuşmacılar zeki modelle taranıyor…" else "EPUB hazırlanıyor…",
                    color = c.accent,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Medium,
                    fontSize = 12.sp,
                )
                Spacer(Modifier.height(5.dp))
                LinearProgressIndicator(
                    modifier = Modifier.fillMaxWidth().height(3.dp).clip(RoundedCornerShape(2.dp)),
                    color = c.accent,
                    trackColor = c.divider,
                )
            }
            ThinDivider()
        }

        if (vm.libraryLoading && vm.libraryItems.isEmpty()) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = c.accent, strokeWidth = 2.dp)
            }
        } else if (vm.libraryItems.isEmpty()) {
            Box(Modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    val hasActiveFilter = vm.libraryQuery.isNotBlank() ||
                        (vm.libraryFilter != "all" && vm.libraryFilter != "omnibus" && vm.libraryTotalCount > 0)
                    Text(
                        text = when {
                            vm.libraryFilter == "omnibus" -> "Henüz Omnibus kitabı oluşturulmadı"
                            hasActiveFilter -> "Arama veya filtreyle eşleşen bölüm yok"
                            vm.libraryTotalCount == 0 -> "Henüz çevrilmiş bölüm yok"
                            else -> "Bu filtrede kayıtlı bölüm yok"
                        },
                        color = c.textSub,
                        fontFamily = PlusJakartaSans,
                        fontSize = 14.sp,
                    )
                    if (vm.libraryFilter == "omnibus") {
                        Spacer(Modifier.height(12.dp))
                        CompactPillButton(
                            text = "Yeni Omnibus Oluştur",
                            icon = Icons.Outlined.Add,
                            filled = true,
                            tonal = true,
                            onClick = { showOmnibusSheet = true },
                        )
                    } else if (hasActiveFilter) {
                        Spacer(Modifier.height(12.dp))
                        CompactPillButton(
                            text = "Filtreyi Temizle",
                            filled = false,
                            onClick = {
                                vm.setLibrarySearchQuery("")
                                vm.setLibraryFilterMode("all")
                            },
                        )
                    } else if (vm.libraryTotalCount == 0) {
                        Spacer(Modifier.height(6.dp))
                        Text(
                            text = "Çeviri sekmesinden ilk bölümünüzü çevirebilirsiniz.",
                            color = c.textMuted,
                            fontFamily = PlusJakartaSans,
                            fontSize = 12.sp,
                        )
                    }
                }
            }
        } else {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(bottom = 24.dp),
            ) {
                items(vm.libraryItems, key = { it.chapterId }) { item ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                when {
                                    item.isOmnibus -> {
                                        if (item.epubPath.isNotBlank()) onOpenExternalFile(item.epubPath)
                                    }
                                    item.isComplete -> {
                                        if (item.epubPath.isNotBlank()) {
                                            onOpenExternalFile(item.epubPath)
                                        } else {
                                            vm.exportChapterEpub(item.chapterId, silent = true) { path ->
                                                onOpenExternalFile(path)
                                            }
                                        }
                                    }
                                    else -> {
                                        onOpenReader(item.chapterId)
                                    }
                                }
                            }
                            .padding(horizontal = 20.dp, vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Box(
                            modifier = Modifier
                                .widthIn(min = 44.dp)
                                .height(40.dp)
                                .clip(RoundedCornerShape(10.dp))
                                .background(
                                    when {
                                        !item.isComplete -> c.surfaceAlt
                                        item.isRead -> c.surfaceAlt
                                        else -> c.accentSoft
                                    },
                                )
                                .padding(horizontal = 6.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                text = item.chapterKey,
                                color = when {
                                    !item.isComplete -> c.warning
                                    item.isRead -> c.textMuted
                                    else -> c.accentSoftOn
                                },
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Bold,
                                fontSize = 12.sp,
                                maxLines = 1,
                            )
                        }
                        Spacer(Modifier.width(12.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = item.title,
                                color = c.text,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 14.sp,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Spacer(Modifier.height(3.dp))
                            val srcTag = item.sourceLabel.ifBlank {
                                if (item.sourceType == "wct") "WCT" else "Syosetu"
                            }
                            val spSuffix = if (item.speakerCount > 0) " · ${item.speakerCount} konuşmacı" else ""
                            val meta = when {
                                item.isOmnibus -> item.subtitle.ifBlank { "EPUB · ${item.sizeMb} MB" }
                                !item.isComplete -> {
                                    val err = if (item.errorBadge.isNotBlank()) " · ${item.errorBadge}" else ""
                                    "Arc ${item.arcNumber} · $srcTag · Yarım %${item.progressPercent} (${item.currentIndex}/${item.totalParagraphs})$err"
                                }
                                item.isRead -> "Arc ${item.arcNumber} · $srcTag · ✓ Okundu$spSuffix"
                                item.readPercent > 0 -> "Arc ${item.arcNumber} · $srcTag · %${item.readPercent} okundu$spSuffix"
                                else -> "Arc ${item.arcNumber} · $srcTag · Okunmadı$spSuffix"
                            }
                            val metaColor = when {
                                !item.isComplete && item.errorBadge.isNotBlank() -> c.danger
                                !item.isComplete -> c.warning
                                item.isComplete && !item.isRead -> c.accent
                                else -> c.textSub
                            }
                            Text(
                                text = meta,
                                color = metaColor,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Medium,
                                fontSize = 12.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        IconButton(onClick = { menuItem = item }) {
                            Icon(
                                imageVector = Icons.Outlined.MoreVert,
                                contentDescription = "Seçenekler",
                                tint = c.textMuted,
                                modifier = Modifier.size(20.dp),
                            )
                        }
                    }
                    ThinDivider(Modifier.padding(horizontal = 20.dp))
                }
            }
        }
    }

    menuItem?.let { item ->
        EMTModalBottomSheet(onDismissRequest = { menuItem = null }) {
            Column(Modifier.padding(bottom = 16.dp)) {
                Text(
                    text = item.title,
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 15.sp,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 10.dp),
                )
                ThinDivider()
                if (item.isOmnibus) {
                    SheetActionRow(
                        icon = Icons.AutoMirrored.Outlined.OpenInNew,
                        label = "Harici Uygulamada Aç",
                        onClick = {
                            menuItem = null
                            if (item.epubPath.isNotBlank()) onOpenExternalFile(item.epubPath)
                        },
                    )
                    SheetActionRow(
                        icon = Icons.Outlined.Share,
                        label = "EPUB Paylaş",
                        onClick = {
                            menuItem = null
                            if (item.epubPath.isNotBlank()) onShareFile(item.epubPath)
                        },
                    )
                    if (item.arcNumber > 0) {
                        SheetActionRow(
                            icon = Icons.Outlined.Refresh,
                            label = "Yeniden Oluştur (Güncelle)",
                            onClick = {
                                menuItem = null
                                vm.buildArcOmnibus(item.sourceType, item.arcNumber)
                            },
                        )
                    }
                } else if (!item.isComplete) {
                    SheetActionRow(
                        icon = Icons.Outlined.PlayArrow,
                        label = "Çeviriye Devam Et (Formda Seç)",
                        onClick = {
                            menuItem = null
                            onResumeInTranslate(item.sourceType, item.arcNumber, item.chapterKey)
                        },
                    )
                    SheetActionRow(
                        icon = Icons.AutoMirrored.Outlined.MenuBook,
                        label = "Yerel Okuyucuda Önizle",
                        onClick = {
                            menuItem = null
                            onOpenReader(item.chapterId)
                        },
                    )
                } else {
                    SheetActionRow(
                        icon = Icons.AutoMirrored.Outlined.OpenInNew,
                        label = "Harici Uygulamada Aç",
                        onClick = {
                            menuItem = null
                            if (item.epubPath.isNotBlank()) {
                                onOpenExternalFile(item.epubPath)
                            } else {
                                vm.exportChapterEpub(item.chapterId, silent = true) { path ->
                                    onOpenExternalFile(path)
                                }
                            }
                        },
                    )
                    SheetActionRow(
                        icon = Icons.AutoMirrored.Outlined.MenuBook,
                        label = "Yerel Okuyucuda Aç",
                        onClick = {
                            menuItem = null
                            onOpenReader(item.chapterId)
                        },
                    )
                    SheetActionRow(
                        icon = Icons.Outlined.CheckCircle,
                        label = if (item.isRead) "Okunmadı olarak işaretle" else "Okundu olarak işaretle",
                        onClick = {
                            menuItem = null
                            vm.toggleReadStatus(item.chapterId)
                        },
                    )
                    SheetActionRow(
                        icon = Icons.Outlined.RecordVoiceOver,
                        label = when {
                            vm.taggingSpeakers -> "Konuşmacılar taranıyor…"
                            vm.progress.isRunning -> "Konuşmacıları Bul (Çeviri sürüyor)"
                            else -> "Konuşmacıları Bul (Zeki Model)"
                        },
                        enabled = !vm.taggingSpeakers && !vm.progress.isRunning,
                        onClick = {
                            menuItem = null
                            vm.tagSpeakersForChapter(item.chapterId, force = item.speakerCount > 0)
                        },
                    )
                    if (item.speakerCount > 0) {
                        SheetActionRow(
                            icon = Icons.Outlined.Refresh,
                            label = "EPUB'ı Güncelle (Konuşmacılı)",
                            onClick = {
                                menuItem = null
                                vm.exportChapterEpub(item.chapterId, silent = false, force = true)
                            },
                        )
                    }
                    SheetActionRow(
                        icon = Icons.Outlined.Share,
                        label = "EPUB Paylaş",
                        onClick = {
                            menuItem = null
                            vm.exportChapterEpub(item.chapterId, silent = true) { path -> onShareFile(path) }
                        },
                    )
                }
                SheetActionRow(
                    icon = Icons.Outlined.DeleteOutline,
                    label = if (item.isOmnibus) "Omnibus Dosyasını Sil" else "Bölüm Kaydını Sil",
                    danger = true,
                    onClick = {
                        menuItem = null
                        deleteConfirmItem = item
                    },
                )
            }
        }
    }

    deleteConfirmItem?.let { item ->
        AlertDialog(
            onDismissRequest = { deleteConfirmItem = null },
            containerColor = c.surface,
            titleContentColor = c.text,
            textContentColor = c.textSub,
            title = {
                Text(
                    text = if (item.isOmnibus) "Omnibus Silinsin mi?" else "Bölüm Kaydı Silinsin mi?",
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                )
            },
            text = {
                Text(
                    text = if (item.isOmnibus) {
                        "\"${item.title}\" dosyası cihazdan kalıcı olarak silinecek."
                    } else {
                        "\"${item.title}\" çeviri kaydı silinecek."
                    },
                    fontFamily = PlusJakartaSans,
                    fontSize = 13.sp,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        deleteConfirmItem = null
                        if (item.isOmnibus) {
                            vm.deleteOmnibus(item.epubPath)
                        } else {
                            vm.deleteChapter(item.chapterId)
                        }
                    },
                ) {
                    Text("Sil", color = c.danger, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { deleteConfirmItem = null }) {
                    Text("Vazgeç", color = c.textSub)
                }
            },
        )
    }

    if (showOmnibusSheet) {
        var omniSource by remember { mutableStateOf(vm.selectedSource) }
        var omniArc by remember { mutableIntStateOf(vm.selectedArc) }
        val arcRowState = rememberLazyListState()
        val arcCounts = vm.omnibusArcCounts[omniSource] ?: emptyMap()
        val selectedCount = arcCounts[omniArc] ?: 0

        // Auto-scroll horizontal Arc strip so the active Arc (e.g. Arc 10) is immediately visible!
        LaunchedEffect(omniArc, vm.availableArcs) {
            val idx = vm.availableArcs.indexOf(omniArc)
            if (idx >= 0) {
                arcRowState.scrollToItem((idx - 1).coerceAtLeast(0))
            }
        }

        EMTModalBottomSheet(onDismissRequest = { showOmnibusSheet = false }) {
            Column(Modifier.padding(horizontal = 20.dp, vertical = 12.dp)) {
                Text(
                    text = "Arc Omnibus EPUB Oluştur",
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    text = "Seçilen Arc'taki tamamlanmış tüm bölümleri tek bir EPUB kitabında birleştirir.",
                    color = c.textSub,
                    fontSize = 13.sp,
                )
                Spacer(Modifier.height(14.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("syosetu" to "Syosetu", "wct" to "WCT").forEach { (k, lbl) ->
                        CompactPillButton(
                            text = lbl,
                            filled = omniSource == k,
                            tonal = omniSource == k,
                            onClick = { omniSource = k },
                        )
                    }
                }
                Spacer(Modifier.height(12.dp))
                LazyRow(
                    state = arcRowState,
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    items(vm.availableArcs) { a ->
                        val cnt = arcCounts[a] ?: 0
                        CompactPillButton(
                            text = if (cnt > 0) "Arc $a ($cnt)" else "Arc $a",
                            filled = omniArc == a,
                            tonal = omniArc == a,
                            onClick = { omniArc = a },
                        )
                    }
                }
                Spacer(Modifier.height(18.dp))
                CompactPillButton(
                    text = when {
                        vm.omnibusBuilding -> "Oluşturuluyor…"
                        selectedCount > 0 -> "Arc $omniArc Omnibus Oluştur ($selectedCount bölüm)"
                        else -> "Arc $omniArc için tamamlanmış bölüm yok"
                    },
                    enabled = !vm.omnibusBuilding && selectedCount > 0,
                    onClick = {
                        vm.buildArcOmnibus(omniSource, omniArc) {
                            showOmnibusSheet = false
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(14.dp))
            }
        }
    }
}

@Composable
private fun SheetActionRow(
    icon: ImageVector,
    label: String,
    danger: Boolean = false,
    enabled: Boolean = true,
    onClick: () -> Unit,
) {
    val c = LocalEMTColors.current
    val fg = when {
        !enabled -> c.textMuted
        danger -> c.danger
        else -> c.text
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 20.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, contentDescription = null, tint = fg, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(14.dp))
        Text(
            text = label,
            color = fg,
            fontFamily = PlusJakartaSans,
            fontWeight = FontWeight.Medium,
            fontSize = 14.sp,
        )
    }
}
