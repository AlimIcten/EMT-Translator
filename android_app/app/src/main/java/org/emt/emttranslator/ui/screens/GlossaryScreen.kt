package org.emt.emttranslator.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Sync
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.emt.emttranslator.state.EMTViewModel
import org.emt.emttranslator.state.GlossaryEntryItem
import org.emt.emttranslator.ui.components.CompactPillButton
import org.emt.emttranslator.ui.components.EMTModalBottomSheet
import org.emt.emttranslator.ui.components.EMTSearchBar
import org.emt.emttranslator.ui.components.EMTTopBar
import org.emt.emttranslator.ui.components.ThinDivider
import org.emt.emttranslator.ui.components.UnderlinedFilterRow
import org.emt.emttranslator.ui.theme.LocalEMTColors
import org.emt.emttranslator.ui.theme.PlusJakartaSans

@Composable
fun GlossaryScreen(
    vm: EMTViewModel,
    onOpenSettings: () -> Unit,
    onExportJson: (String, Int) -> Unit,
    onImportJsonRequested: () -> Unit,
) {
    val c = LocalEMTColors.current
    var showAddSheet by remember { mutableStateOf(false) }
    var showMenu by remember { mutableStateOf(false) }
    var deleteConfirmItem by remember { mutableStateOf<GlossaryEntryItem?>(null) }
    var editSrc by remember { mutableStateOf("") }
    var editTr by remember { mutableStateOf("") }

    Column(modifier = Modifier.fillMaxSize()) {
        EMTTopBar(
            title = "Sözlük",
            onOpenSettings = onOpenSettings,
            trailing = {
                CompactPillButton(
                    text = "Ekle",
                    icon = Icons.Outlined.Add,
                    filled = true,
                    tonal = true,
                    onClick = {
                        editSrc = ""
                        editTr = ""
                        showAddSheet = true
                    },
                )
                Box {
                    IconButton(onClick = { showMenu = true }) {
                        Icon(
                            imageVector = Icons.Outlined.MoreVert,
                            contentDescription = "Sözlük araçları",
                            tint = c.textSub,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                    DropdownMenu(
                        expanded = showMenu,
                        onDismissRequest = { showMenu = false },
                        containerColor = c.surface,
                    ) {
                        DropdownMenuItem(
                            text = { Text("Özel Terimleri Dışa Aktar (JSON)", color = c.text, fontFamily = PlusJakartaSans) },
                            onClick = {
                                showMenu = false
                                vm.exportGlossaryJson(onExportJson)
                            },
                        )
                        DropdownMenuItem(
                            text = { Text("Özel Terimleri İçe Aktar (JSON)", color = c.text, fontFamily = PlusJakartaSans) },
                            onClick = {
                                showMenu = false
                                onImportJsonRequested()
                            },
                        )
                    }
                }
            },
        )

        // Two-line auto-sync summary card
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 4.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(c.surface)
                .border(1.dp, c.divider, RoundedCornerShape(12.dp))
                .padding(horizontal = 12.dp, vertical = 9.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = vm.glossarySyncSummary,
                    color = c.textSub,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Medium,
                    fontSize = 12.sp,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                if (vm.glossarySyncDetail.isNotBlank()) {
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = vm.glossarySyncDetail,
                        color = c.textMuted,
                        fontFamily = PlusJakartaSans,
                        fontSize = 11.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            Spacer(Modifier.width(8.dp))
            Row(
                modifier = Modifier
                    .clip(RoundedCornerShape(12.dp))
                    .background(c.accentSoft)
                    .clickable(enabled = !vm.glossarySyncing) { vm.syncGlossaryNow() }
                    .padding(horizontal = 10.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (vm.glossarySyncing) {
                    CircularProgressIndicator(
                        color = c.accentSoftOn,
                        strokeWidth = 2.dp,
                        modifier = Modifier.size(13.dp),
                    )
                } else {
                    Icon(Icons.Outlined.Sync, contentDescription = null, tint = c.accentSoftOn, modifier = Modifier.size(14.dp))
                }
                Spacer(Modifier.width(5.dp))
                Text(
                    text = if (vm.glossarySyncing) "Taranıyor…" else "Tara",
                    color = c.accentSoftOn,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.SemiBold,
                    fontSize = 12.sp,
                )
            }
        }

        EMTSearchBar(
            query = vm.glossaryQuery,
            onQueryChange = { vm.setGlossarySearchQuery(it) },
            placeholder = "Terim ara (JP / EN / TR)…",
            modifier = Modifier.padding(vertical = 6.dp),
        )

        UnderlinedFilterRow(
            items = listOf(
                "all" to "Tümü (${vm.glossaryTotalAll})",
                "custom" to "Özel (${vm.glossaryCustomCount})",
                "base" to "Temel (${vm.glossaryBaseCount})",
            ),
            selectedKey = vm.glossaryFilter,
            onSelect = { vm.setGlossaryFilterMode(it) },
        )

        // Category chips when viewing all or base terms
        if (vm.glossaryFilter != "custom") {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState())
                    .padding(horizontal = 20.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                listOf(
                    "all" to "Tümü",
                    "characters" to "Karakter",
                    "locations" to "Mekân",
                    "abilities" to "Yetenek",
                    "terms" to "Terim",
                    "honorifics" to "Hitap",
                ).forEach { (key, label) ->
                    val selected = vm.glossaryCategory == key
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(12.dp))
                            .background(if (selected) c.accentSoft else c.surface)
                            .border(1.dp, if (selected) c.accent.copy(alpha = 0.4f) else c.divider, RoundedCornerShape(12.dp))
                            .clickable { vm.setGlossaryCategoryFilter(key) }
                            .padding(horizontal = 10.dp, vertical = 4.dp),
                    ) {
                        Text(
                            text = label,
                            color = if (selected) c.accentSoftOn else c.textSub,
                            fontFamily = PlusJakartaSans,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            fontSize = 11.sp,
                        )
                    }
                }
            }
        }
        ThinDivider()

        if (vm.glossaryLoading && vm.glossaryItems.isEmpty()) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = c.accent, strokeWidth = 2.dp)
            }
        } else if (vm.glossaryItems.isEmpty()) {
            Box(Modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.Center) {
                Text(
                    text = "Eşleşen terim bulunamadı",
                    color = c.textSub,
                    fontFamily = PlusJakartaSans,
                    fontSize = 14.sp,
                )
            }
        } else {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(bottom = 24.dp),
            ) {
                items(vm.glossaryItems, key = { "${it.src}_${it.isCustom}_${it.category}" }) { item ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                editSrc = item.src
                                editTr = item.tr
                                showAddSheet = true
                            }
                            .padding(horizontal = 20.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = item.src,
                                color = c.text,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 14.sp,
                            )
                            Spacer(Modifier.height(2.dp))
                            Text(
                                text = "${item.tr} · ${item.categoryLabel}",
                                color = if (item.isCustom) c.accent else c.textSub,
                                fontFamily = PlusJakartaSans,
                                fontSize = 12.sp,
                            )
                        }
                        if (item.isCustom) {
                            IconButton(onClick = { deleteConfirmItem = item }) {
                                Icon(
                                    imageVector = Icons.Outlined.DeleteOutline,
                                    contentDescription = "Sil",
                                    tint = c.danger,
                                    modifier = Modifier.size(18.dp),
                                )
                            }
                        }
                    }
                    ThinDivider(Modifier.padding(horizontal = 20.dp))
                }

                // Pagination footer so ALL 2,905+ terms are accessible!
                if (vm.glossaryHasMore) {
                    item(key = "load_more") {
                        Box(
                            modifier = Modifier.fillMaxWidth().padding(vertical = 16.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            CompactPillButton(
                                text = if (vm.glossaryLoading) {
                                    "Yükleniyor…"
                                } else {
                                    "Daha Fazla Yükle (${vm.glossaryItems.size} / ${vm.glossaryTotal})"
                                },
                                filled = false,
                                enabled = !vm.glossaryLoading,
                                onClick = { vm.loadMoreGlossary() },
                            )
                        }
                    }
                }
            }
        }
    }

    deleteConfirmItem?.let { item ->
        AlertDialog(
            onDismissRequest = { deleteConfirmItem = null },
            containerColor = c.surface,
            titleContentColor = c.text,
            textContentColor = c.textSub,
            title = { Text("Terimi Sil?", fontFamily = PlusJakartaSans, fontWeight = FontWeight.Bold) },
            text = { Text("\"${item.src}\" → \"${item.tr}\" özel terimi silinecek.", fontSize = 13.sp) },
            confirmButton = {
                TextButton(
                    onClick = {
                        deleteConfirmItem = null
                        vm.deleteGlossaryTerm(item.src)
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

    if (showAddSheet) {
        EMTModalBottomSheet(onDismissRequest = { showAddSheet = false }) {
            Column(Modifier.padding(horizontal = 20.dp, vertical = 12.dp)) {
                Text(
                    text = "Terim Ekle / Düzenle",
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                )
                Spacer(Modifier.height(14.dp))
                val tfColors = OutlinedTextFieldDefaults.colors(
                    focusedTextColor = c.text,
                    unfocusedTextColor = c.text,
                    focusedBorderColor = c.accent,
                    unfocusedBorderColor = c.outline,
                    focusedLabelColor = c.accent,
                    unfocusedLabelColor = c.textSub,
                    cursorColor = c.accent,
                )
                OutlinedTextField(
                    value = editSrc,
                    onValueChange = { editSrc = it },
                    label = { Text("Kaynak Terim (JP / EN)") },
                    singleLine = true,
                    colors = tfColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(10.dp))
                OutlinedTextField(
                    value = editTr,
                    onValueChange = { editTr = it },
                    label = { Text("Türkçe Karşılık") },
                    singleLine = true,
                    colors = tfColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(16.dp))
                CompactPillButton(
                    text = "Kaydet",
                    onClick = {
                        vm.upsertGlossaryTerm(editSrc, editTr)
                        showAddSheet = false
                    },
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(16.dp))
            }
        }
    }
}
