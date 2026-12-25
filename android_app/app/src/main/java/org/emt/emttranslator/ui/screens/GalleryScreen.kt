package org.emt.emttranslator.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateCentroid
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.BrokenImage
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.DeleteSweep
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChanged
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil.compose.SubcomposeAsyncImage
import coil.request.ImageRequest
import org.emt.emttranslator.state.EMTViewModel
import org.emt.emttranslator.ui.components.CompactPillButton
import org.emt.emttranslator.ui.components.EMTModalBottomSheet
import org.emt.emttranslator.ui.components.EMTTopBar
import org.emt.emttranslator.ui.components.ThinDivider
import org.emt.emttranslator.ui.theme.LocalEMTColors
import org.emt.emttranslator.ui.theme.PlusJakartaSans
import java.io.File

@Composable
fun GalleryScreen(
    vm: EMTViewModel,
    onOpenSettings: () -> Unit,
    onOpenFullscreen: (Int) -> Unit,
) {
    val c = LocalEMTColors.current
    var showArcSheet by remember { mutableStateOf(false) }
    var showVolumeSheet by remember { mutableStateOf(false) }
    var showPartialInfoSheet by remember { mutableStateOf(false) }
    var showClearCacheConfirm by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        if (vm.galleryItems.isEmpty()) {
            vm.loadGallery(vm.galleryArc, vm.galleryVolume, persist = false)
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        EMTTopBar(
            title = "Galeri",
            subtitle = if (vm.galleryVolume > 0) "Arc ${vm.galleryArc} · Cilt ${vm.galleryVolume}" else "Arc ${vm.galleryArc} · Tüm Ciltler",
            onOpenSettings = onOpenSettings,
            trailing = {
                IconButton(
                    enabled = !vm.galleryRefreshing,
                    onClick = { vm.refreshGalleryFromWeb() },
                ) {
                    if (vm.galleryRefreshing) {
                        CircularProgressIndicator(
                            color = c.accent,
                            strokeWidth = 2.dp,
                            modifier = Modifier.size(18.dp),
                        )
                    } else {
                        Icon(
                            imageVector = Icons.Outlined.Refresh,
                            contentDescription = "Galeriyi yenile",
                            tint = c.textSub,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                }
            },
        )
        // Filter strip below top bar so "Galeri" and subtitle never truncate
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .padding(bottom = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(
                modifier = Modifier
                    .height(36.dp)
                    .clip(RoundedCornerShape(18.dp))
                    .background(c.surface)
                    .border(1.dp, c.divider, RoundedCornerShape(18.dp))
                    .clickable { showArcSheet = true }
                    .padding(horizontal = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "Arc ${vm.galleryArc}",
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
                    contentDescription = "Arc seç",
                    tint = c.textSub,
                    modifier = Modifier.size(16.dp),
                )
            }
            if (vm.galleryVolumes.isNotEmpty()) {
                Row(
                    modifier = Modifier
                        .height(36.dp)
                        .clip(RoundedCornerShape(18.dp))
                        .background(if (vm.galleryVolume > 0) c.accentSoft else c.surface)
                        .border(1.dp, c.divider, RoundedCornerShape(18.dp))
                        .clickable { showVolumeSheet = true }
                        .padding(horizontal = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = if (vm.galleryVolume > 0) "Cilt ${vm.galleryVolume}" else "Tüm Ciltler",
                        color = if (vm.galleryVolume > 0) c.accentSoftOn else c.textSub,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.SemiBold,
                        fontSize = 12.sp,
                        maxLines = 1,
                        softWrap = false,
                    )
                    Spacer(Modifier.width(3.dp))
                    Icon(
                        imageVector = Icons.Outlined.KeyboardArrowDown,
                        contentDescription = "Cilt filtrele",
                        tint = if (vm.galleryVolume > 0) c.accentSoftOn else c.textSub,
                        modifier = Modifier.size(16.dp),
                    )
                }
            }
            if (vm.galleryPartialVolumes.isNotEmpty()) {
                Row(
                    modifier = Modifier
                        .height(36.dp)
                        .clip(RoundedCornerShape(18.dp))
                        .background(c.accentSoft)
                        .clickable { showPartialInfoSheet = true }
                        .padding(horizontal = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Info,
                        contentDescription = "Kısmi yayın bilgisi",
                        tint = c.accentSoftOn,
                        modifier = Modifier.size(15.dp),
                    )
                    Spacer(Modifier.width(4.dp))
                    Text(
                        text = "Kısmi",
                        color = c.accentSoftOn,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.SemiBold,
                        fontSize = 11.sp,
                        maxLines = 1,
                        softWrap = false,
                    )
                }
            }
        }
        ThinDivider()

        if ((vm.galleryLoading || vm.galleryRefreshing) && vm.galleryItems.isEmpty()) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = c.accent, strokeWidth = 2.dp)
            }
        } else if (vm.galleryItems.isEmpty()) {
            Box(Modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(
                        text = if (vm.galleryVolume > 0) {
                            "Cilt ${vm.galleryVolume} için görsel bulunamadı"
                        } else {
                            "Arc ${vm.galleryArc} için illüstrasyon önbelleği boş"
                        },
                        color = c.textSub,
                        fontFamily = PlusJakartaSans,
                        fontSize = 14.sp,
                    )
                    Spacer(Modifier.height(12.dp))
                    CompactPillButton(
                        text = "İllüstrasyonları Yükle",
                        filled = false,
                        enabled = !vm.galleryRefreshing,
                        onClick = { vm.refreshGalleryFromWeb() },
                    )
                }
            }
        } else {
            LazyVerticalGrid(
                columns = GridCells.Fixed(2),
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 14.dp),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                itemsIndexed(vm.galleryItems, key = { idx, item -> "${item.id}_$idx" }) { idx, item ->
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { onOpenFullscreen(idx) },
                    ) {
                        val context = LocalContext.current
                        val model: Any = item.thumbPath.takeIf { it.isNotBlank() && File(it).isFile }
                            ?.let { File(it) }
                            ?: item.thumbUrl.ifBlank { item.fullUrl }
                        val thumbRequest = remember(model) {
                            ImageRequest.Builder(context)
                                .data(model)
                                .size(420, 560)
                                .crossfade(false)
                                .build()
                        }
                        SubcomposeAsyncImage(
                            model = thumbRequest,
                            contentDescription = item.caption,
                            contentScale = ContentScale.Fit,
                            loading = {
                                Box(
                                    modifier = Modifier.fillMaxSize().background(c.surface),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    CircularProgressIndicator(
                                        color = c.accent.copy(alpha = 0.6f),
                                        strokeWidth = 2.dp,
                                        modifier = Modifier.size(22.dp),
                                    )
                                }
                            },
                            error = {
                                Box(
                                    modifier = Modifier.fillMaxSize().background(c.surfaceAlt),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Icon(
                                        imageVector = Icons.Outlined.BrokenImage,
                                        contentDescription = "Görsel yüklenemedi",
                                        tint = c.textMuted,
                                        modifier = Modifier.size(26.dp),
                                    )
                                }
                            },
                            modifier = Modifier
                                .fillMaxWidth()
                                .aspectRatio(0.76f)
                                .clip(RoundedCornerShape(12.dp))
                                .background(c.surface)
                                .border(1.dp, c.divider, RoundedCornerShape(12.dp)),
                        )
                        val label = buildString {
                            if (item.volume.isNotBlank()) append(item.volume)
                            if (item.caption.isNotBlank()) {
                                if (isNotEmpty() && !item.caption.startsWith(item.volume)) append(" · ")
                                if (!item.caption.startsWith(item.volume)) append(item.caption) else {
                                    clear()
                                    append(item.caption)
                                }
                            }
                        }
                        if (label.isNotBlank()) {
                            Spacer(Modifier.height(5.dp))
                            Text(
                                text = label,
                                color = c.textSub,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Medium,
                                fontSize = 11.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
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
                    .padding(bottom = 16.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "Galeri Arc Seçimi",
                        color = c.text,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.Bold,
                        fontSize = 16.sp,
                    )
                    Row(
                        modifier = Modifier
                            .clip(RoundedCornerShape(12.dp))
                            .clickable {
                                showArcSheet = false
                                showClearCacheConfirm = true
                            }
                            .padding(horizontal = 8.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Outlined.DeleteSweep, contentDescription = null, tint = c.textMuted, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Önbellek (${vm.galleryCacheSizeText})", color = c.textMuted, fontSize = 11.sp)
                    }
                }
                ThinDivider()
                vm.galleryAvailableArcs.forEach { arc ->
                    val active = arc == vm.galleryArc
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                showArcSheet = false
                                vm.loadGallery(arc, volume = 0, persist = true)
                            }
                            .padding(horizontal = 20.dp, vertical = 13.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            text = "Arc $arc",
                            color = if (active) c.accent else c.text,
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

    if (showVolumeSheet) {
        EMTModalBottomSheet(onDismissRequest = { showVolumeSheet = false }) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState())
                    .padding(bottom = 16.dp),
            ) {
                Text(
                    text = "Cilt Filtresi (Arc ${vm.galleryArc})",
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
                            showVolumeSheet = false
                            vm.selectGalleryVolume(0)
                        }
                        .padding(horizontal = 20.dp, vertical = 13.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = "Tüm Ciltler",
                        color = if (vm.galleryVolume == 0) c.accent else c.text,
                        fontWeight = if (vm.galleryVolume == 0) FontWeight.Bold else FontWeight.Medium,
                        fontSize = 15.sp,
                    )
                    if (vm.galleryVolume == 0) {
                        Text("Seçili", color = c.accent, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
                vm.galleryVolumes.forEach { vol ->
                    val active = vol == vm.galleryVolume
                    val isPartial = vm.galleryPartialVolumes.any { it.volume == vol }
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                showVolumeSheet = false
                                vm.selectGalleryVolume(vol)
                            }
                            .padding(horizontal = 20.dp, vertical = 13.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Text(
                                text = "Cilt $vol",
                                color = if (active) c.accent else c.text,
                                fontWeight = if (active) FontWeight.Bold else FontWeight.Medium,
                                fontSize = 15.sp,
                            )
                            if (isPartial) {
                                Text(
                                    text = "Kısmi",
                                    color = c.accentSoftOn,
                                    fontFamily = PlusJakartaSans,
                                    fontWeight = FontWeight.SemiBold,
                                    fontSize = 10.sp,
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(6.dp))
                                        .background(c.accentSoft)
                                        .padding(horizontal = 6.dp, vertical = 2.dp),
                                )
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

    if (showPartialInfoSheet && vm.galleryPartialVolumes.isNotEmpty()) {
        EMTModalBottomSheet(onDismissRequest = { showPartialInfoSheet = false }) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 12.dp)
                    .padding(bottom = 12.dp),
            ) {
                Text(
                    text = "Kısmi Yayın Bilgisi",
                    color = c.text,
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 16.sp,
                )
                Spacer(Modifier.height(8.dp))
                vm.galleryPartialVolumes.forEach { pv ->
                    Text(
                        text = "Cilt ${pv.volume}: ${pv.availableCount} görsel hazır (kapak/renkli), ${pv.missingCount} çizim henüz Wiki'de yayınlanmadı. Eksikler belirli aralıklarla arka planda otomatik kontrol edilir.",
                        color = c.textSub,
                        fontFamily = PlusJakartaSans,
                        fontSize = 13.sp,
                        lineHeight = 19.sp,
                    )
                    Spacer(Modifier.height(8.dp))
                }
                Spacer(Modifier.height(6.dp))
                CompactPillButton(
                    text = if (vm.galleryRefreshing) "Yenileniyor…" else "Şimdi Yenile",
                    enabled = !vm.galleryRefreshing,
                    onClick = {
                        showPartialInfoSheet = false
                        vm.refreshGalleryFromWeb()
                    },
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }
    }

    if (showClearCacheConfirm) {
        AlertDialog(
            onDismissRequest = { showClearCacheConfirm = false },
            containerColor = c.surface,
            titleContentColor = c.text,
            textContentColor = c.textSub,
            title = {
                Text(
                    text = "Görsel Önbelleği Temizlensin mi?",
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                )
            },
            text = {
                Text(
                    text = "Cihaza indirilmiş illüstrasyonlar (${vm.galleryCacheSizeText}) silinecek. Görüntülediğinizde internetten yeniden indirilirler.",
                    fontFamily = PlusJakartaSans,
                    fontSize = 13.sp,
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        showClearCacheConfirm = false
                        vm.clearGalleryCache()
                    },
                ) {
                    Text("Temizle", color = c.danger, fontWeight = FontWeight.SemiBold)
                }
            },
            dismissButton = {
                TextButton(onClick = { showClearCacheConfirm = false }) {
                    Text("Vazgeç", color = c.textSub)
                }
            },
        )
    }
}

/**
 * Rendered directly inside MainActivity's root edge-to-edge Box (NOT an Android Dialog window),
 * so status/nav bar insets are 100% exact, bottom caption is never pushed off-screen, and
 * MainActivity's topmost SnackbarHost floats visibly above the fullscreen viewer!
 */
@Composable
fun GalleryFullscreenOverlay(
    vm: EMTViewModel,
    startIndex: Int,
    onDismiss: () -> Unit,
    onSaveImage: (String, String) -> Unit,
    onShareFile: (String) -> Unit,
) {
    val itemsSnapshot = vm.galleryItems
    if (itemsSnapshot.isEmpty()) {
        LaunchedEffect(Unit) { onDismiss() }
        return
    }
    val safeStart = startIndex.coerceIn(0, itemsSnapshot.lastIndex)
    val pagerState = rememberPagerState(initialPage = safeStart) { itemsSnapshot.size }
    var currentPageScale by remember { mutableFloatStateOf(1f) }

    LaunchedEffect(pagerState.currentPage) {
        currentPageScale = 1f
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color.Black),
    ) {
        HorizontalPager(
            state = pagerState,
            // Unlock HorizontalPager swiping at 1x zoom; lock it when zoomed in so 1-finger pan never fights!
            userScrollEnabled = currentPageScale <= 1.01f,
            modifier = Modifier.fillMaxSize(),
        ) { page ->
            val item = itemsSnapshot.getOrNull(page) ?: return@HorizontalPager
            val isCurrent = page == pagerState.currentPage
            val model: Any = item.fullPath.takeIf { it.isNotBlank() && File(it).isFile }
                ?.let { File(it) }
                ?: item.fullUrl.ifBlank { item.thumbUrl }

            ZoomableGalleryPage(
                model = model,
                contentDescription = item.caption,
                isActivePage = isCurrent,
                onScaleChanged = { newScale ->
                    if (isCurrent) currentPageScale = newScale
                },
            )
        }

        // Top floating action bar (Save, Share, Close)
        val current = itemsSnapshot.getOrNull(pagerState.currentPage)
        Row(
            modifier = Modifier
                .align(Alignment.TopEnd)
                .statusBarsPadding()
                .padding(horizontal = 12.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (current != null) {
                Box(
                    modifier = Modifier
                        .size(40.dp)
                        .clip(CircleShape)
                        .background(Color.Black.copy(alpha = 0.58f))
                        .clickable(enabled = !vm.galleryImageBusy) {
                            vm.ensureGalleryLocalFile(current) { path ->
                                onSaveImage(path, current.caption.ifBlank { current.id })
                            }
                        },
                    contentAlignment = Alignment.Center,
                ) {
                    if (vm.galleryImageBusy) {
                        CircularProgressIndicator(
                            color = Color.White,
                            strokeWidth = 2.dp,
                            modifier = Modifier.size(18.dp),
                        )
                    } else {
                        Icon(Icons.Outlined.Download, contentDescription = "Kaydet", tint = Color.White, modifier = Modifier.size(20.dp))
                    }
                }
                Box(
                    modifier = Modifier
                        .size(40.dp)
                        .clip(CircleShape)
                        .background(Color.Black.copy(alpha = 0.58f))
                        .clickable(enabled = !vm.galleryImageBusy) {
                            vm.ensureGalleryLocalFile(current) { path ->
                                onShareFile(path)
                            }
                        },
                    contentAlignment = Alignment.Center,
                ) {
                    if (vm.galleryImageBusy) {
                        CircularProgressIndicator(
                            color = Color.White,
                            strokeWidth = 2.dp,
                            modifier = Modifier.size(18.dp),
                        )
                    } else {
                        Icon(Icons.Outlined.Share, contentDescription = "Paylaş", tint = Color.White, modifier = Modifier.size(20.dp))
                    }
                }
            }
            Box(
                modifier = Modifier
                    .size(40.dp)
                    .clip(CircleShape)
                    .background(Color.Black.copy(alpha = 0.58f))
                    .clickable { onDismiss() },
                contentAlignment = Alignment.Center,
            ) {
                Icon(Icons.Outlined.Close, contentDescription = "Kapat", tint = Color.White, modifier = Modifier.size(20.dp))
            }
        }

        // Bottom caption pill: guaranteed above system navigation bar with exact window bounds!
        if (current != null) {
            val captionText = buildString {
                append("${pagerState.currentPage + 1}/${itemsSnapshot.size}")
                val label = current.caption.ifBlank { current.volume }
                if (label.isNotBlank()) {
                    append(" · ")
                    append(label)
                }
            }
            Box(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .navigationBarsPadding()
                    .padding(horizontal = 20.dp, vertical = 16.dp)
                    .clip(RoundedCornerShape(16.dp))
                    .background(Color.Black.copy(alpha = 0.76f))
                    .padding(horizontal = 16.dp, vertical = 10.dp),
            ) {
                Text(
                    text = captionText,
                    color = Color.White.copy(alpha = 0.95f),
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Medium,
                    fontSize = 13.sp,
                    textAlign = TextAlign.Center,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

/**
 * Fullscreen zoomable + pannable image page that cooperates cleanly with HorizontalPager:
 * - At 1x zoom, single-finger horizontal drags are NOT consumed -> HorizontalPager swipes smoothly (#9).
 * - Double-tap zooms 1x <-> 2.5x anchored around the tap point (#8).
 * - Pinch zoom (2 fingers) scales 1x..4x around the centroid + pans freely (#8).
 * - While zoomed (> 1.01x), single-finger drag pans smoothly within clamped bounds (#8, #9).
 */
@Composable
private fun ZoomableGalleryPage(
    model: Any,
    contentDescription: String,
    isActivePage: Boolean,
    onScaleChanged: (Float) -> Unit,
) {
    val latestOnScaleChanged by rememberUpdatedState(onScaleChanged)
    var scale by remember(model) { mutableFloatStateOf(1f) }
    var offset by remember(model) { mutableStateOf(Offset.Zero) }
    var containerSize by remember { mutableStateOf(IntSize.Zero) }

    LaunchedEffect(isActivePage) {
        if (!isActivePage && scale != 1f) {
            scale = 1f
            offset = Offset.Zero
        }
    }

    fun clampOffset(raw: Offset, targetScale: Float): Offset {
        if (targetScale <= 1.01f || containerSize == IntSize.Zero) return Offset.Zero
        val maxX = (containerSize.width * (targetScale - 1f)) / 2f
        val maxY = (containerSize.height * (targetScale - 1f)) / 2f
        return Offset(
            x = raw.x.coerceIn(-maxX, maxX),
            y = raw.y.coerceIn(-maxY, maxY),
        )
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .onSizeChanged {
                containerSize = it
                if (scale > 1.01f) {
                    offset = clampOffset(offset, scale)
                }
            }
            .pointerInput(model) {
                detectTapGestures(
                    onDoubleTap = { tapOffset ->
                        if (scale > 1.05f) {
                            scale = 1f
                            offset = Offset.Zero
                        } else {
                            val newScale = 2.5f
                            val centerX = containerSize.width / 2f
                            val centerY = containerSize.height / 2f
                            val rawOffset = Offset(
                                x = (centerX - tapOffset.x) * (newScale - 1f),
                                y = (centerY - tapOffset.y) * (newScale - 1f),
                            )
                            scale = newScale
                            offset = clampOffset(rawOffset, newScale)
                        }
                        latestOnScaleChanged(scale)
                    },
                )
            }
            .pointerInput(model) {
                awaitEachGesture {
                    awaitFirstDown(requireUnconsumed = false)
                    do {
                        val event = awaitPointerEvent()
                        val pressedCount = event.changes.count { it.pressed }
                        if (pressedCount >= 2) {
                            val zoomChange = event.calculateZoom()
                            val panChange = event.calculatePan()
                            val centroid = event.calculateCentroid(useCurrent = true)
                            val oldScale = scale
                            val newScale = (oldScale * zoomChange).coerceIn(1f, 4f)
                            val scaleRatio = if (oldScale > 0f) newScale / oldScale else 1f
                            val center = Offset(containerSize.width / 2f, containerSize.height / 2f)
                            val focusDelta = centroid - center
                            val newOffset = if (newScale <= 1.01f) {
                                Offset.Zero
                            } else {
                                clampOffset(
                                    (offset - focusDelta) * scaleRatio + focusDelta + panChange,
                                    newScale,
                                )
                            }
                            scale = newScale
                            offset = newOffset
                            latestOnScaleChanged(scale)
                            event.changes.forEach { if (it.positionChanged()) it.consume() }
                        } else if (pressedCount == 1 && scale > 1.01f) {
                            val panChange = event.calculatePan()
                            if (panChange != Offset.Zero) {
                                offset = clampOffset(offset + panChange, scale)
                                event.changes.forEach { if (it.positionChanged()) it.consume() }
                            }
                        }
                        // When pressedCount == 1 && scale <= 1.01f, DO NOT consume so HorizontalPager swipes!
                    } while (event.changes.any { it.pressed })
                }
            },
        contentAlignment = Alignment.Center,
    ) {
        SubcomposeAsyncImage(
            model = model,
            contentDescription = contentDescription,
            contentScale = ContentScale.Fit,
            loading = {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = Color.White.copy(alpha = 0.8f), strokeWidth = 2.dp)
                }
            },
            error = {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = Icons.Outlined.BrokenImage,
                        contentDescription = "Görsel yüklenemedi",
                        tint = Color.White.copy(alpha = 0.6f),
                        modifier = Modifier.size(40.dp),
                    )
                }
            },
            modifier = Modifier
                .fillMaxSize()
                .graphicsLayer {
                    scaleX = scale
                    scaleY = scale
                    translationX = offset.x
                    translationY = offset.y
                },
        )
    }
}
