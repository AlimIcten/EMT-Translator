package org.emt.emttranslator.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.automirrored.outlined.ArrowForward
import androidx.compose.material.icons.automirrored.outlined.OpenInNew
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.MoreVert
import androidx.compose.material.icons.outlined.Palette
import androidx.compose.material.icons.outlined.RecordVoiceOver
import androidx.compose.material.icons.outlined.Translate
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.filter
import org.emt.emttranslator.state.EMTViewModel
import org.emt.emttranslator.state.ReaderBlock
import org.emt.emttranslator.ui.components.CompactPillButton
import org.emt.emttranslator.ui.components.EMTModalBottomSheet
import org.emt.emttranslator.ui.components.ThemeDots
import org.emt.emttranslator.ui.components.ThinDivider
import org.emt.emttranslator.ui.theme.AllCharacterPalettes
import org.emt.emttranslator.ui.theme.EMTTheme
import org.emt.emttranslator.ui.theme.LiterataFont
import org.emt.emttranslator.ui.theme.LocalEMTColors
import org.emt.emttranslator.ui.theme.PlusJakartaSans

private val INLINE_ITALIC_REGEX = Regex("""\*(?!\s)([^*\n]+?)(?<!\s)\*""")

private fun parseInlineItalics(text: String): AnnotatedString {
    if (!text.contains('*')) return AnnotatedString(text)
    return buildAnnotatedString {
        var cursor = 0
        for (match in INLINE_ITALIC_REGEX.findAll(text)) {
            if (match.range.first > cursor) {
                append(text.substring(cursor, match.range.first))
            }
            val start = length
            append(match.groupValues[1])
            addStyle(SpanStyle(fontStyle = FontStyle.Italic), start, length)
            cursor = match.range.last + 1
        }
        if (cursor < text.length) {
            append(text.substring(cursor))
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ReaderScreen(
    vm: EMTViewModel,
    onBack: () -> Unit,
    onOpenExternalFile: (String) -> Unit,
) {
    val effectiveTheme = if (vm.readerThemeId == "same") vm.themeId else vm.readerThemeId
    EMTTheme(themeId = effectiveTheme) {
        val c = LocalEMTColors.current
        val state = vm.reader
        val latestState by rememberUpdatedState(state)
        val listState = rememberLazyListState()
        val lifecycleOwner = LocalLifecycleOwner.current
        var showThemeSheet by remember { mutableStateOf(false) }
        var showSpeakerMenuSheet by remember { mutableStateOf(false) }
        var showReaderMenu by remember { mutableStateOf(false) }
        var editingSpeakerBlock by remember { mutableStateOf<ReaderBlock?>(null) }
        var speakerNameDraft by remember { mutableStateOf("") }
        var editingParagraphBlock by remember { mutableStateOf<ReaderBlock?>(null) }
        var paragraphTextDraft by remember { mutableStateOf("") }
        var controlsVisible by remember { mutableStateOf(true) }
        var restoredForId by remember { mutableStateOf("") }

        // Header is index 0; paragraph blocks are indices 1..blocks.size
        fun computeCurrentPosition(): Pair<Int, Float> {
            val st = latestState
            if (st.blocks.isEmpty()) return 0 to 0f
            val firstIdx = listState.firstVisibleItemIndex
            val blockIdx = (firstIdx - 1).coerceAtLeast(0).coerceAtMost(st.blocks.lastIndex)
            val progress = when {
                firstIdx == 0 && listState.firstVisibleItemScrollOffset < 32 -> 0f
                !listState.canScrollForward -> 1f
                else -> (blockIdx.toFloat() / st.blocks.size.coerceAtLeast(1)).coerceIn(0f, 1f)
            }
            return blockIdx to progress
        }

        val readPercent by remember(state.blocks.size) {
            derivedStateOf {
                if (state.blocks.isEmpty()) {
                    0
                } else {
                    val (_, prog) = computeCurrentPosition()
                    (prog * 100f).toInt().coerceIn(0, 100)
                }
            }
        }

        // Restore saved position once per loaded chapter (accounting for +1 header item)
        LaunchedEffect(state.chapterId, state.isLoading, state.blocks.size) {
            if (!state.isLoading && state.blocks.isNotEmpty() && restoredForId != state.chapterId) {
                val targetBlock = state.savedBlockIndex.coerceIn(0, state.blocks.lastIndex)
                val listIndex = if (targetBlock > 0) targetBlock + 1 else 0
                listState.scrollToItem(listIndex)
                restoredForId = state.chapterId
            }
        }

        // Save position automatically whenever scrolling settles (only AFTER initial restore completes!)
        LaunchedEffect(state.chapterId, state.isLoading, restoredForId) {
            if (state.isLoading || state.blocks.isEmpty() || restoredForId != state.chapterId) return@LaunchedEffect
            snapshotFlow { listState.isScrollInProgress }
                .distinctUntilChanged()
                .filter { scrolling -> !scrolling }
                .drop(1)
                .collect {
                    val st = latestState
                    if (!st.isLoading && st.chapterId.isNotBlank() && st.blocks.isNotEmpty() && restoredForId == st.chapterId) {
                        val (idx, prog) = computeCurrentPosition()
                        vm.saveReaderPosition(st.chapterId, idx, prog, refreshAfter = false)
                    }
                }
        }

        // Save position on app background (ON_STOP) and on exiting ReaderScreen (onDispose)
        DisposableEffect(lifecycleOwner) {
            val observer = LifecycleEventObserver { _, event ->
                if (event == Lifecycle.Event.ON_STOP) {
                    val st = latestState
                    if (!st.isLoading && st.chapterId.isNotBlank() && st.blocks.isNotEmpty() && restoredForId == st.chapterId) {
                        val (idx, prog) = computeCurrentPosition()
                        vm.saveReaderPosition(st.chapterId, idx, prog, refreshAfter = false)
                    }
                }
            }
            lifecycleOwner.lifecycle.addObserver(observer)
            onDispose {
                lifecycleOwner.lifecycle.removeObserver(observer)
                val st = latestState
                if (!st.isLoading && st.chapterId.isNotBlank() && st.blocks.isNotEmpty() && restoredForId == st.chapterId) {
                    val (idx, prog) = computeCurrentPosition()
                    vm.saveReaderPosition(st.chapterId, idx, prog, refreshAfter = true)
                }
            }
        }

        fun switchChapter(targetId: String) {
            val st = latestState
            if (!st.isLoading && st.chapterId.isNotBlank() && st.blocks.isNotEmpty()) {
                val (idx, prog) = computeCurrentPosition()
                vm.saveReaderPosition(st.chapterId, idx, prog, refreshAfter = false)
            }
            restoredForId = ""
            vm.openReader(targetId)
        }

        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(c.bg),
        ) {
            if (state.isLoading) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = c.accent, strokeWidth = 2.dp)
                }
            } else {
                LazyColumn(
                    state = listState,
                    modifier = Modifier
                        .fillMaxSize()
                        .statusBarsPadding()
                        .navigationBarsPadding()
                        .clickable(
                            interactionSource = remember { MutableInteractionSource() },
                            indication = null,
                        ) {
                            controlsVisible = !controlsVisible
                        },
                    contentPadding = PaddingValues(
                        start = 22.dp,
                        end = 22.dp,
                        top = 74.dp,
                        bottom = 116.dp,
                    ),
                    verticalArrangement = Arrangement.spacedBy(16.dp),
                ) {
                    item(key = "header") {
                        Column(Modifier.padding(bottom = 12.dp)) {
                            Text(
                                text = state.title,
                                color = c.text,
                                fontFamily = LiterataFont,
                                fontWeight = FontWeight.Bold,
                                fontSize = (vm.readerFontSize + 6).sp,
                                lineHeight = (vm.readerFontSize + 13).sp,
                            )
                            Spacer(Modifier.height(10.dp))
                            Box(
                                Modifier
                                    .width(44.dp)
                                    .height(2.dp)
                                    .background(c.accent),
                            )
                        }
                    }
                    itemsIndexed(state.blocks, key = { idx, _ -> idx }) { _, block ->
                        if (block.kind == "sep") {
                            Text(
                                text = block.text,
                                color = c.textMuted,
                                fontFamily = LiterataFont,
                                fontSize = vm.readerFontSize.sp,
                                textAlign = TextAlign.Center,
                                modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
                            )
                        } else {
                            val hasSpeaker = state.showSpeakers && block.speaker.isNotBlank() && block.speakerStatus != "rejected"
                            Column(modifier = Modifier.fillMaxWidth()) {
                                if (hasSpeaker) {
                                    Row(
                                        modifier = Modifier
                                            .padding(bottom = 4.dp)
                                            .clip(RoundedCornerShape(10.dp))
                                            .background(c.accentSoft)
                                            .clickable {
                                                editingSpeakerBlock = block
                                                speakerNameDraft = block.speaker
                                            }
                                            .padding(horizontal = 10.dp, vertical = 5.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        Text(
                                            text = block.speaker,
                                            color = c.accentSoftOn,
                                            fontFamily = PlusJakartaSans,
                                            fontWeight = FontWeight.SemiBold,
                                            fontSize = 11.sp,
                                        )
                                    }
                                }
                                val isBusyPara = vm.paragraphBusyIndex == block.paragraphIndex
                                Text(
                                    text = parseInlineItalics(block.text),
                                    color = if (isBusyPara) c.textMuted else c.text,
                                    fontFamily = LiterataFont,
                                    fontWeight = FontWeight.Normal,
                                    fontSize = vm.readerFontSize.sp,
                                    lineHeight = (vm.readerFontSize * 1.65f).sp,
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .combinedClickable(
                                            interactionSource = remember { MutableInteractionSource() },
                                            indication = null,
                                            onClick = { controlsVisible = !controlsVisible },
                                            onLongClick = {
                                                editingParagraphBlock = block
                                                paragraphTextDraft = block.text
                                            },
                                        ),
                                )
                                if (state.showOriginal && block.originalText.isNotBlank()) {
                                    Text(
                                        text = parseInlineItalics(block.originalText),
                                        color = c.textMuted,
                                        fontFamily = LiterataFont,
                                        fontStyle = FontStyle.Italic,
                                        fontSize = (vm.readerFontSize - 2).coerceAtLeast(11).sp,
                                        lineHeight = ((vm.readerFontSize - 2).coerceAtLeast(11) * 1.5f).sp,
                                        modifier = Modifier.padding(top = 4.dp),
                                    )
                                }
                            }
                        }
                    }
                }
            }

            // Toggleable Top Bar
            AnimatedVisibility(
                visible = controlsVisible || state.isLoading,
                enter = fadeIn() + slideInVertically { -it },
                exit = fadeOut() + slideOutVertically { -it },
                modifier = Modifier.align(Alignment.TopCenter),
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(c.bg.copy(alpha = 0.96f))
                        .statusBarsPadding(),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 6.dp, vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        IconButton(onClick = onBack) {
                            Icon(
                                imageVector = Icons.AutoMirrored.Outlined.ArrowBack,
                                contentDescription = "Geri",
                                tint = c.text,
                            )
                        }
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = if (state.isLoading) "Yükleniyor…" else "Arc ${state.arcNumber} · Bölüm ${state.chapterKey}",
                                color = c.accent,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 11.sp,
                                maxLines = 1,
                            )
                            Text(
                                text = if (state.isLoading) "Okuyucu" else state.title.ifBlank { "Okuyucu" },
                                color = c.text,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 14.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        // A− | size | A+ with 44dp accessible touch height
                        Row(
                            modifier = Modifier
                                .height(40.dp)
                                .clip(RoundedCornerShape(20.dp))
                                .background(c.surface)
                                .border(1.dp, c.divider, RoundedCornerShape(20.dp)),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Box(
                                modifier = Modifier
                                    .height(40.dp)
                                    .clickable(enabled = vm.readerFontSize > 12) { vm.adjustReaderFontSize(-1) }
                                    .padding(horizontal = 10.dp),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(
                                    text = "A−",
                                    color = if (vm.readerFontSize > 12) c.text else c.textMuted,
                                    fontFamily = PlusJakartaSans,
                                    fontWeight = FontWeight.SemiBold,
                                    fontSize = 12.sp,
                                )
                            }
                            Text(
                                text = "${vm.readerFontSize}",
                                color = c.accent,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Bold,
                                fontSize = 11.sp,
                            )
                            Box(
                                modifier = Modifier
                                    .height(40.dp)
                                    .clickable(enabled = vm.readerFontSize < 24) { vm.adjustReaderFontSize(1) }
                                    .padding(horizontal = 10.dp),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(
                                    text = "A+",
                                    color = if (vm.readerFontSize < 24) c.text else c.textMuted,
                                    fontFamily = PlusJakartaSans,
                                    fontWeight = FontWeight.SemiBold,
                                    fontSize = 12.sp,
                                )
                            }
                        }
                        Spacer(Modifier.width(4.dp))
                        Box {
                            IconButton(onClick = { showReaderMenu = true }) {
                                if (vm.taggingSpeakers) {
                                    CircularProgressIndicator(
                                        color = c.accent,
                                        strokeWidth = 2.dp,
                                        modifier = Modifier.size(18.dp),
                                    )
                                } else {
                                    Icon(
                                        imageVector = Icons.Outlined.MoreVert,
                                        contentDescription = "Okuyucu seçenekleri",
                                        tint = c.textSub,
                                        modifier = Modifier.size(20.dp),
                                    )
                                }
                            }
                            DropdownMenu(
                                expanded = showReaderMenu,
                                onDismissRequest = { showReaderMenu = false },
                                containerColor = c.surface,
                            ) {
                                if (!state.isLoading && state.chapterId.isNotBlank()) {
                                    DropdownMenuItem(
                                        text = {
                                            Text(
                                                text = if (state.speakerCount > 0) "Konuşmacılar (${state.speakerCount})" else "Konuşmacıları Bul",
                                                color = c.text,
                                                fontFamily = PlusJakartaSans,
                                            )
                                        },
                                        leadingIcon = {
                                            Icon(Icons.Outlined.RecordVoiceOver, contentDescription = null, tint = if (state.speakerCount > 0 && state.showSpeakers) c.accent else c.textSub, modifier = Modifier.size(18.dp))
                                        },
                                        onClick = {
                                            showReaderMenu = false
                                            showSpeakerMenuSheet = true
                                        },
                                    )
                                    DropdownMenuItem(
                                        text = {
                                            Text(
                                                text = if (state.showOriginal) "Orijinali Gizle" else "Orijinal Metni Göster",
                                                color = c.text,
                                                fontFamily = PlusJakartaSans,
                                            )
                                        },
                                        leadingIcon = {
                                            Icon(Icons.Outlined.Translate, contentDescription = null, tint = if (state.showOriginal) c.accent else c.textSub, modifier = Modifier.size(18.dp))
                                        },
                                        onClick = {
                                            showReaderMenu = false
                                            vm.toggleReaderShowOriginal()
                                        },
                                    )
                                    DropdownMenuItem(
                                        text = { Text("Çift Dilli EPUB Oluştur", color = c.text, fontFamily = PlusJakartaSans) },
                                        leadingIcon = {
                                            Icon(Icons.AutoMirrored.Outlined.OpenInNew, contentDescription = null, tint = c.textSub, modifier = Modifier.size(18.dp))
                                        },
                                        onClick = {
                                            showReaderMenu = false
                                            vm.exportBilingualEpub(state.chapterId) { path ->
                                                onOpenExternalFile(path)
                                            }
                                        },
                                    )
                                    DropdownMenuItem(
                                        text = { Text("Harici EPUB Okuyucuda Aç", color = c.text, fontFamily = PlusJakartaSans) },
                                        leadingIcon = {
                                            Icon(Icons.AutoMirrored.Outlined.OpenInNew, contentDescription = null, tint = c.textSub, modifier = Modifier.size(18.dp))
                                        },
                                        onClick = {
                                            showReaderMenu = false
                                            if (state.epubPath.isNotBlank()) {
                                                onOpenExternalFile(state.epubPath)
                                            } else {
                                                vm.exportChapterEpub(state.chapterId, silent = true) { path ->
                                                    onOpenExternalFile(path)
                                                }
                                            }
                                        },
                                    )
                                }
                                DropdownMenuItem(
                                    text = { Text("Okuyucu Teması", color = c.text, fontFamily = PlusJakartaSans) },
                                    leadingIcon = {
                                        Icon(Icons.Outlined.Palette, contentDescription = null, tint = c.textSub, modifier = Modifier.size(18.dp))
                                    },
                                    onClick = {
                                        showReaderMenu = false
                                        showThemeSheet = true
                                    },
                                )
                            }
                        }
                    }
                    ThinDivider()
                }
            }

            // Toggleable Floating Bottom Dock (hidden during loading or when user taps text)
            val bothNavVisible = state.prevChapterId.isNotBlank() && state.nextChapterId.isNotBlank()
            AnimatedVisibility(
                visible = controlsVisible && !state.isLoading,
                enter = fadeIn() + slideInVertically { it },
                exit = fadeOut() + slideOutVertically { it },
                modifier = Modifier.align(Alignment.BottomCenter),
            ) {
                Row(
                    modifier = Modifier
                        .navigationBarsPadding()
                        .padding(horizontal = 12.dp, vertical = 14.dp)
                        .shadow(12.dp, RoundedCornerShape(26.dp), ambientColor = Color.Black.copy(alpha = 0.28f))
                        .clip(RoundedCornerShape(26.dp))
                        .background(c.pillBg)
                        .border(1.dp, c.pillBorder, RoundedCornerShape(26.dp))
                        .padding(horizontal = 10.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(if (bothNavVisible) 6.dp else 10.dp),
                ) {
                    if (state.prevChapterId.isNotBlank()) {
                        Row(
                            modifier = Modifier
                                .clip(RoundedCornerShape(16.dp))
                                .clickable { switchChapter(state.prevChapterId) }
                                .padding(horizontal = 6.dp, vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(
                                imageVector = Icons.AutoMirrored.Outlined.ArrowBack,
                                contentDescription = "Önceki bölüm",
                                tint = c.accent,
                                modifier = Modifier.size(15.dp),
                            )
                            Spacer(Modifier.width(3.dp))
                            Text(
                                text = "Önceki",
                                color = c.accent,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 12.sp,
                                maxLines = 1,
                                softWrap = false,
                            )
                        }
                    }

                    Row(
                        modifier = Modifier
                            .clip(RoundedCornerShape(16.dp))
                            .background(if (state.isRead) c.accentSoft else Color.Transparent)
                            .clickable { vm.toggleReadStatus(state.chapterId) }
                            .padding(horizontal = 8.dp, vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.Check,
                            contentDescription = null,
                            tint = if (state.isRead) c.accentSoftOn else c.textSub,
                            modifier = Modifier.size(15.dp),
                        )
                        Spacer(Modifier.width(4.dp))
                        Text(
                            text = when {
                                state.isRead -> "Okundu"
                                bothNavVisible -> "İşaretle"
                                else -> "Okundu işaretle"
                            },
                            color = if (state.isRead) c.accentSoftOn else c.textSub,
                            fontFamily = PlusJakartaSans,
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 12.sp,
                            maxLines = 1,
                            softWrap = false,
                        )
                    }

                    Text(
                        text = "%$readPercent",
                        color = c.text,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.Bold,
                        fontSize = 12.sp,
                        maxLines = 1,
                        softWrap = false,
                    )

                    if (state.nextChapterId.isNotBlank()) {
                        Row(
                            modifier = Modifier
                                .clip(RoundedCornerShape(16.dp))
                                .clickable { switchChapter(state.nextChapterId) }
                                .padding(horizontal = 6.dp, vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "Sonraki",
                                color = c.accent,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 12.sp,
                                maxLines = 1,
                                softWrap = false,
                            )
                            Spacer(Modifier.width(3.dp))
                            Icon(
                                imageVector = Icons.AutoMirrored.Outlined.ArrowForward,
                                contentDescription = "Sonraki bölüm",
                                tint = c.accent,
                                modifier = Modifier.size(15.dp),
                            )
                        }
                    }
                }
            }
        }

        if (showSpeakerMenuSheet) {
            EMTModalBottomSheet(onDismissRequest = { showSpeakerMenuSheet = false }) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 12.dp)
                        .padding(bottom = 10.dp),
                ) {
                    Text(
                        text = if (state.speakerCount > 0) "Konuşmacı Etiketleri (${state.speakerCount})" else "Konuşmacı Tespiti",
                        color = c.text,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.Bold,
                        fontSize = 16.sp,
                    )
                    Spacer(Modifier.height(10.dp))
                    if (state.speakerCount == 0) {
                        Text(
                            text = "Henüz konuşmacı etiketi yok. Ek API kotası kullanır.",
                            color = c.textSub,
                            fontFamily = PlusJakartaSans,
                            fontSize = 13.sp,
                            lineHeight = 19.sp,
                        )
                        Spacer(Modifier.height(14.dp))
                        CompactPillButton(
                            text = if (vm.taggingSpeakers) "Taranıyor…" else "Konuşmacıları Tara",
                            filled = true,
                            enabled = !vm.taggingSpeakers && !vm.progress.isRunning,
                            onClick = {
                                showSpeakerMenuSheet = false
                                vm.tagSpeakersForChapter(state.chapterId, force = false)
                            },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    } else {
                        CompactPillButton(
                            text = if (state.showSpeakers) "Konuşmacıları Gizle" else "Konuşmacıları Göster",
                            filled = true,
                            tonal = true,
                            onClick = {
                                showSpeakerMenuSheet = false
                                vm.toggleReaderShowSpeakers()
                            },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Spacer(Modifier.height(8.dp))
                        CompactPillButton(
                            text = if (vm.taggingSpeakers) "Taranıyor…" else "Yeniden Tara",
                            filled = false,
                            enabled = !vm.taggingSpeakers && !vm.progress.isRunning,
                            onClick = {
                                showSpeakerMenuSheet = false
                                vm.tagSpeakersForChapter(state.chapterId, force = true)
                            },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Spacer(Modifier.height(8.dp))
                        CompactPillButton(
                            text = "EPUB'ı Konuşmacılarla Güncelle",
                            filled = false,
                            enabled = !vm.exportingEpub,
                            onClick = {
                                showSpeakerMenuSheet = false
                                vm.exportChapterEpub(state.chapterId, silent = false, force = true)
                            },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                }
            }
        }

        editingSpeakerBlock?.let { blk ->
            EMTModalBottomSheet(onDismissRequest = { editingSpeakerBlock = null }) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .imePadding()
                        .verticalScroll(rememberScrollState())
                        .padding(horizontal = 20.dp, vertical = 12.dp)
                        .padding(bottom = 10.dp),
                ) {
                    val pct = (blk.speakerConfidence * 100f).toInt().coerceIn(0, 100)
                    Text(
                        text = if (blk.speakerStatus == "approved") "Onaylı Konuşmacı" else "Konuşmacı · %$pct",
                        color = c.accent,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.SemiBold,
                        fontSize = 12.sp,
                    )
                    if (blk.speakerReason.isNotBlank()) {
                        Spacer(Modifier.height(6.dp))
                        Text(
                            text = blk.speakerReason,
                            color = c.textSub,
                            fontFamily = PlusJakartaSans,
                            fontSize = 13.sp,
                        )
                    }
                    Spacer(Modifier.height(12.dp))
                    OutlinedTextField(
                        value = speakerNameDraft,
                        onValueChange = { speakerNameDraft = it },
                        label = { Text("Konuşmacı adı") },
                        singleLine = true,
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedTextColor = c.text,
                            unfocusedTextColor = c.text,
                            focusedBorderColor = c.accent,
                            unfocusedBorderColor = c.outline,
                            focusedLabelColor = c.accent,
                            unfocusedLabelColor = c.textSub,
                            cursorColor = c.accent,
                        ),
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Spacer(Modifier.height(14.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        CompactPillButton(
                            text = "Kaydet",
                            filled = true,
                            enabled = speakerNameDraft.isNotBlank(),
                            modifier = Modifier.weight(1f),
                            onClick = {
                                val name = speakerNameDraft.trim()
                                editingSpeakerBlock = null
                                if (name.isNotBlank()) {
                                    val act = if (name == blk.speaker) "approve" else "change"
                                    vm.updateParagraphSpeaker(state.chapterId, blk.paragraphIndex, act, name)
                                }
                            },
                        )
                        CompactPillButton(
                            text = "Gizle",
                            filled = false,
                            danger = true,
                            modifier = Modifier.weight(1f),
                            onClick = {
                                editingSpeakerBlock = null
                                vm.updateParagraphSpeaker(state.chapterId, blk.paragraphIndex, "reject")
                            },
                        )
                    }
                }
            }
        }

        val editPara = editingParagraphBlock
        if (editPara != null) {
            val isSavingPara = vm.paragraphBusyIndex == editPara.paragraphIndex
            EMTModalBottomSheet(onDismissRequest = { if (!isSavingPara) editingParagraphBlock = null }) {
                Column(
                    Modifier
                        .verticalScroll(rememberScrollState())
                        .imePadding()
                        .padding(horizontal = 20.dp, vertical = 12.dp),
                ) {
                    Text(
                        text = "Paragrafı Düzenle",
                        color = c.text,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.Bold,
                        fontSize = 16.sp,
                    )
                    if (editPara.originalText.isNotBlank()) {
                        Spacer(Modifier.height(8.dp))
                        Text(
                            text = editPara.originalText,
                            color = c.textMuted,
                            fontFamily = LiterataFont,
                            fontStyle = FontStyle.Italic,
                            fontSize = 12.sp,
                            lineHeight = 18.sp,
                            modifier = Modifier
                                .fillMaxWidth()
                                .clip(RoundedCornerShape(10.dp))
                                .background(c.surfaceAlt)
                                .padding(10.dp),
                        )
                    }
                    Spacer(Modifier.height(10.dp))
                    OutlinedTextField(
                        value = paragraphTextDraft,
                        onValueChange = { paragraphTextDraft = it },
                        enabled = !isSavingPara,
                        label = { Text("Türkçe Metin", fontFamily = PlusJakartaSans) },
                        minLines = 3,
                        maxLines = 8,
                        modifier = Modifier.fillMaxWidth(),
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedTextColor = c.text,
                            unfocusedTextColor = c.text,
                            focusedBorderColor = c.accent,
                            unfocusedBorderColor = c.divider,
                            cursorColor = c.accent,
                        ),
                    )
                    Spacer(Modifier.height(12.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        CompactPillButton(
                            text = if (isSavingPara) "İşleniyor…" else "Kaydet",
                            filled = true,
                            enabled = !isSavingPara && paragraphTextDraft.isNotBlank(),
                            modifier = Modifier.weight(1f),
                            onClick = {
                                vm.updateParagraphTranslation(
                                    state.chapterId,
                                    editPara.paragraphIndex,
                                    paragraphTextDraft,
                                ) { ok ->
                                    if (ok) editingParagraphBlock = null
                                }
                            },
                        )
                        CompactPillButton(
                            text = "Yeniden Çevir",
                            filled = false,
                            enabled = !isSavingPara,
                            modifier = Modifier.weight(1f),
                            onClick = {
                                vm.retranslateParagraph(state.chapterId, editPara.paragraphIndex) { newText ->
                                    if (newText != null) {
                                        paragraphTextDraft = newText
                                        editingParagraphBlock = null
                                    }
                                }
                            },
                        )
                    }
                    Spacer(Modifier.height(12.dp))
                }
            }
        }

        if (showThemeSheet) {
            EMTModalBottomSheet(onDismissRequest = { showThemeSheet = false }) {
                Column(
                    Modifier
                        .verticalScroll(rememberScrollState())
                        .padding(bottom = 16.dp),
                ) {
                    Text(
                        text = "Okuyucu Teması",
                        color = c.text,
                        fontFamily = PlusJakartaSans,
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
                                showThemeSheet = false
                            }
                            .padding(horizontal = 20.dp, vertical = 14.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            text = "Uygulama Temasıyla Aynı",
                            color = if (vm.readerThemeId == "same") c.accent else c.text,
                            fontWeight = FontWeight.SemiBold,
                            fontSize = 14.sp,
                        )
                        if (vm.readerThemeId == "same") {
                            Text("Seçili", color = c.accent, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                        }
                    }
                    AllCharacterPalettes.forEach { pal ->
                        val active = vm.readerThemeId == pal.id
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    vm.setReaderTheme(pal.id)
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
                                        fontSize = 14.sp,
                                    )
                                    Text(pal.subtitle, color = c.textSub, fontSize = 12.sp)
                                }
                            }
                            if (active) {
                                Text("Seçili", color = c.accent, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                            }
                        }
                    }
                }
            }
        }
    }
}
