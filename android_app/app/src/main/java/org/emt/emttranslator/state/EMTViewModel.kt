package org.emt.emttranslator.state

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.launch
import org.emt.background.TranslationForegroundService
import org.emt.background.UpdateCheckJobService
import org.emt.emttranslator.BuildConfig
import org.emt.emttranslator.EMTApplication
import org.emt.emttranslator.bridge.PythonBridge
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

class EMTViewModel(
    private val bridge: PythonBridge,
    private val app: EMTApplication,
) : ViewModel() {

    private val _toast = MutableSharedFlow<String>(extraBufferCapacity = 2)
    val toast = _toast.asSharedFlow()

    var isBootstrapped by mutableStateOf(false)
        private set
    var version by mutableStateOf(BuildConfig.VERSION_NAME)
        private set
    // Synchronously initialized from SharedPreferences / user_settings.json before first frame -> ZERO flash!
    var themeId by mutableStateOf(app.readCachedThemeId())
        private set
    var readerThemeId by mutableStateOf(app.readCachedReaderThemeId())
        private set
    var readerFontSize by mutableIntStateOf(16)
        private set

    private val cachedResume = app.readCachedResume()
    var selectedSource by mutableStateOf(cachedResume.source)
        private set
    var selectedArc by mutableIntStateOf(cachedResume.arc)
        private set
    var availableArcs by mutableStateOf((1..10).toList())
        private set
    var apiKeyCount by mutableIntStateOf(if (app.readCachedHasApiKeys()) 1 else 0)
        private set
    var resume by mutableStateOf(cachedResume)
        private set
    var progress by mutableStateOf(TranslationProgressInfo())
        private set
    var logs by mutableStateOf<List<String>>(emptyList())
        private set
    var rangeInput by mutableStateOf(cachedResume.chapterKey)
    var isCancelling by mutableStateOf(false)
        private set
    var testingKeyIndex by mutableStateOf<Int?>(null)
        private set

    // Independent Chapters (TOC) state
    var tocSource by mutableStateOf("syosetu")
        private set
    var tocArc by mutableIntStateOf(10)
        private set
    var tocAvailableArcs by mutableStateOf((1..10).toList())
        private set
    var tocArcTitle by mutableStateOf("Arc 10")
        private set
    var tocFilter by mutableStateOf("all")
        private set
    var tocQuery by mutableStateOf("")
        private set
    var tocTotalCount by mutableIntStateOf(0)
        private set
    var tocDoneCount by mutableIntStateOf(0)
        private set
    var tocPendingCount by mutableIntStateOf(0)
        private set
    var tocUntranslatedTitles by mutableIntStateOf(0)
        private set
    var tocItems by mutableStateOf<List<TocChapterItem>>(emptyList())
        private set
    var tocLoading by mutableStateOf(false)
        private set
    var tocFetchingWeb by mutableStateOf(false)
        private set
    var tocTranslatingTitles by mutableStateOf(false)
        private set

    // Library
    var libraryFilter by mutableStateOf("all")
        private set
    var libraryQuery by mutableStateOf("")
        private set
    var libraryTotalCount by mutableIntStateOf(0)
        private set
    var libraryCompletedCount by mutableIntStateOf(0)
        private set
    var libraryUnreadCount by mutableIntStateOf(0)
        private set
    var libraryIncompleteCount by mutableIntStateOf(0)
        private set
    var libraryOmnibusCount by mutableIntStateOf(0)
        private set
    var omnibusArcCounts by mutableStateOf<Map<String, Map<Int, Int>>>(emptyMap())
        private set
    var libraryItems by mutableStateOf<List<LibraryChapterItem>>(emptyList())
        private set
    var libraryLoading by mutableStateOf(false)
        private set
    var omnibusBuilding by mutableStateOf(false)
        private set

    // Reader
    var reader by mutableStateOf(ReaderChapterState())
        private set

    // Gallery
    var galleryArc by mutableIntStateOf(10)
        private set
    var galleryVolume by mutableIntStateOf(0) // 0 = all volumes
        private set
    var galleryAvailableArcs by mutableStateOf((1..10).toList())
        private set
    var galleryVolumes by mutableStateOf<List<Int>>(emptyList())
        private set
    var galleryCacheSizeText by mutableStateOf("0 B")
        private set
    var galleryItems by mutableStateOf<List<GalleryItem>>(emptyList())
        private set
    var galleryPartialVolumes by mutableStateOf<List<PartialVolumeInfo>>(emptyList())
        private set
    var galleryNeedsRefresh by mutableStateOf(false)
        private set
    var galleryLoading by mutableStateOf(false)
        private set
    var galleryRefreshing by mutableStateOf(false)
        private set
    var taggingSpeakers by mutableStateOf(false)
    var paragraphBusyIndex by mutableStateOf<Int?>(null)
        private set
    var discoveringModels by mutableStateOf(false)
        private set
    var modelMode by mutableStateOf("quality")
        private set

    // Glossary
    var glossaryFilter by mutableStateOf("all")
        private set
    var glossaryCategory by mutableStateOf("all")
        private set
    var glossaryQuery by mutableStateOf("")
        private set
    var glossaryTotal by mutableIntStateOf(0)
        private set
    var glossaryTotalAll by mutableIntStateOf(0)
        private set
    var glossaryCustomCount by mutableIntStateOf(0)
        private set
    var glossaryBaseCount by mutableIntStateOf(0)
        private set
    var glossaryHasMore by mutableStateOf(false)
        private set
    var glossaryItems by mutableStateOf<List<GlossaryEntryItem>>(emptyList())
        private set
    var glossarySyncSummary by mutableStateOf("Otomatik tarama hazır")
        private set
    var glossarySyncDetail by mutableStateOf("")
        private set
    var glossaryLoading by mutableStateOf(false)
        private set
    var glossarySyncing by mutableStateOf(false)
        private set
    var glossaryAuditing by mutableStateOf(false)
        private set
    var glossaryAuditApplying by mutableStateOf(false)
        private set
    var glossaryAuditReport by mutableStateOf<GlossaryAuditReportState?>(null)
        private set

    // Settings & Updates
    var settings by mutableStateOf(SettingsState(uiTheme = themeId, uiReaderTheme = readerThemeId))
        private set
    var checkingNewChapters by mutableStateOf(false)
        private set
    var checkingAppUpdate by mutableStateOf(false)
        private set
    var pendingAppUpdate by mutableStateOf<AppUpdateInfo?>(null)
        private set
    var updateDownloading by mutableStateOf(false)
        private set
    var updateDownloadPercent by mutableIntStateOf(0)
        private set
    var updateDownloadDetail by mutableStateOf("")
        private set
    var exportingEpub by mutableStateOf(false)
        private set
    var galleryImageBusy by mutableStateOf(false)
        private set
    var creatingBackup by mutableStateOf(false)
        private set
    var restoringBackup by mutableStateOf(false)
        private set
    val backupBusy: Boolean
        get() = creatingBackup || restoringBackup
    var formSaving by mutableStateOf(false)
        private set
    var diagnosticsBusy by mutableStateOf(false)
        private set

    // Coroutine jobs & foreground service token
    private var tocSearchJob: Job? = null
    private var librarySearchJob: Job? = null
    private var glossarySearchJob: Job? = null
    private var sourceJob: Job? = null
    private var readerJob: Job? = null
    private var galleryJob: Job? = null
    private var saveModelsJob: Job? = null
    private var fgServiceToken: String? = null
    private var lastFgNotifyMs: Long = 0L
    private var tocLoadedOnce = false
    private var libraryLoadedOnce = false
    private var glossaryLoadedOnce = false
    private var galleryLoadedOnce = false
    private var prewarmJob: Job? = null

    override fun onCleared() {
        bridge.detachEventListenerAsync()
        super.onCleared()
    }

    fun showMessage(msg: String) {
        emitToast(msg)
    }

    private fun emitToast(msg: String) {
        if (msg.isNotBlank()) _toast.tryEmit(msg)
    }

    fun bootstrap() {
        if (isBootstrapped) return
        viewModelScope.launch {
            val res = bridge.getBootstrapState()
            if (!res.optBoolean("ok", false)) {
                isBootstrapped = true
                emitToast(res.optString("error", "Başlatma hatası"))
                return@launch
            }
            version = res.optString("version", BuildConfig.VERSION_NAME)
            val serverTheme = res.optString("ui_theme", themeId).ifBlank { "emilia" }
            val serverReaderTheme = res.optString("ui_reader_theme", readerThemeId).ifBlank { "same" }
            themeId = serverTheme
            readerThemeId = serverReaderTheme
            readerFontSize = res.optInt("ui_reader_font_size", 16)
            modelMode = res.optString("model_mode", "quality").ifBlank { "quality" }
            selectedSource = res.optString("selected_source", "syosetu")
            selectedArc = res.optInt("selected_arc", 10)
            tocSource = res.optString("ui_toc_source", selectedSource)
            tocArc = res.optInt("ui_toc_arc", selectedArc)
            tocFilter = res.optString("ui_toc_filter", "all")
            libraryFilter = res.optString("ui_library_filter", "all")
            galleryArc = res.optInt("ui_gallery_arc", 10)
            galleryVolume = res.optInt("ui_gallery_volume", 0)
            apiKeyCount = res.optInt("api_key_count", 0)
            app.cacheUiPrefs(
                themeId = serverTheme,
                readerThemeId = serverReaderTheme,
                hasApiKeys = apiKeyCount > 0,
            )
            availableArcs = parseIntList(res.optJSONArray("available_arcs"), (1..10).toList())
            tocAvailableArcs = availableArcs
            res.optJSONObject("resume")?.let {
                resume = parseResume(it)
                app.cacheUiPrefs(resume = resume)
            }
            val secretErr = res.optString("secret_storage_error", "")
            if (secretErr.isNotBlank()) {
                emitToast("API anahtarı okunamadı — Ayarlar'dan yeniden girebilirsiniz.")
            }
            res.optJSONObject("progress")?.let { progress = parseProgress(it) }
            logs = parseStringList(res.optJSONArray("logs"))
            // Re-attach live translation event listener so recreated Activities/ViewModels stay synced!
            val attachRes = bridge.attachEventListener { event ->
                viewModelScope.launch(Dispatchers.Main) {
                    handleTranslationEvent(event)
                }
            }
            attachRes.optJSONObject("progress")?.let { progress = parseProgress(it) }
            if (rangeInput.isBlank() || rangeInput == cachedResume.chapterKey) {
                rangeInput = if (resume.allCatalogCompleted) "" else resume.chapterKey
            }
            isBootstrapped = true
            val updateHours = res.optInt("update_check_interval_hours", 0)
            if (updateHours > 0) {
                try {
                    UpdateCheckJobService.schedule(app, updateHours.toLong() * 3600_000L)
                } catch (_: Exception) {
                }
            }
            startStaggeredTabPrewarm()
        }
    }

    /**
     * Pre-warm every tab sequentially with gentle gaps so Python's GIL is never contended
     * during cold start, while all tabs are already warm in memory when the user swipes!
     */
    private fun startStaggeredTabPrewarm() {
        if (prewarmJob != null) return
        prewarmJob = viewModelScope.launch {
            delay(320)
            if (!libraryLoadedOnce) {
                libraryLoadedOnce = true
                refreshLibraryNow()
            }
            delay(260)
            if (!tocLoadedOnce) {
                tocLoadedOnce = true
                refreshTocListNow()
            }
            delay(260)
            if (!glossaryLoadedOnce) {
                glossaryLoadedOnce = true
                refreshGlossaryNow(append = false)
            }
            delay(260)
            if (!galleryLoadedOnce && galleryItems.isEmpty()) {
                galleryLoadedOnce = true
                val res = bridge.getGalleryState(galleryArc, galleryVolume)
                applyGalleryResponse(res)
                if (galleryNeedsRefresh && !galleryRefreshing) {
                    autoRefreshGalleryIfStale(galleryArc, galleryVolume)
                }
            }
            delay(2800)
            checkAppUpdateSilent()
            if (apiKeyCount > 0 && !progress.isRunning) {
                delay(800)
                autoRefreshModelsIfDue()
            }
        }
    }

    fun ensureTabWarm(tabName: String) {
        if (!isBootstrapped) return
        when (tabName) {
            "CHAPTERS" -> if (!tocLoadedOnce) {
                tocLoadedOnce = true
                refreshTocList()
            }
            "LIBRARY" -> if (!libraryLoadedOnce) {
                libraryLoadedOnce = true
                refreshLibrary()
            }
            "GLOSSARY" -> if (!glossaryLoadedOnce) {
                glossaryLoadedOnce = true
                refreshGlossary()
            }
            "GALLERY" -> if (!galleryLoadedOnce && galleryItems.isEmpty()) {
                galleryLoadedOnce = true
                loadGallery(galleryArc, galleryVolume, persist = false)
            }
        }
    }

    private fun checkAppUpdateSilent() {
        viewModelScope.launch {
            val res = bridge.checkAppUpdateNow(false)
            BridgeParser.parseAppUpdate(res, silent = true)?.let {
                pendingAppUpdate = it
            }
        }
    }

    fun selectSource(source: String) {
        if (source == selectedSource) return
        selectedSource = source
        sourceJob?.cancel()
        sourceJob = viewModelScope.launch {
            bridge.saveSetting("ui_selected_source", JSONObject.quote(source))
            val res = bridge.getResumeSummary(source)
            if (source != selectedSource) return@launch
            if (res.optBoolean("ok", false)) {
                availableArcs = parseIntList(res.optJSONArray("available_arcs"), (1..10).toList())
                res.optJSONObject("resume")?.let {
                    resume = parseResume(it)
                    app.cacheUiPrefs(resume = resume)
                    if (selectedArc !in availableArcs && availableArcs.isNotEmpty()) {
                        selectedArc = availableArcs.last()
                    }
                    if (rangeInput.isBlank()) {
                        rangeInput = resume.chapterKey
                    }
                }
            }
        }
    }

    fun selectArc(arc: Int) {
        selectedArc = arc
        viewModelScope.launch {
            bridge.saveSetting("ui_translate_arc", arc.toString())
        }
    }

    /** User Decision #4: Hero button fills the form without immediately burning API quota. */
    fun applyResumeToForm() {
        selectedSource = resume.source
        selectedArc = resume.arc
        rangeInput = resume.chapterKey
        viewModelScope.launch {
            bridge.saveSetting("ui_selected_source", JSONObject.quote(resume.source))
            bridge.saveSetting("ui_translate_arc", resume.arc.toString())
        }
        emitToast("Form dolduruldu: Arc ${resume.arc} · Bölüm ${resume.chapterKey}")
    }

    /** Fill Translate form from TOC detail sheet or Library partial chapter. */
    fun prepareChapterForTranslation(source: String, arc: Int, chapterKey: String) {
        selectedSource = source
        selectedArc = arc
        rangeInput = chapterKey
        sourceJob?.cancel()
        sourceJob = viewModelScope.launch {
            bridge.saveSetting("ui_selected_source", JSONObject.quote(source))
            bridge.saveSetting("ui_translate_arc", arc.toString())
            val res = bridge.getResumeSummary(source)
            if (source != selectedSource) return@launch
            if (res.optBoolean("ok", false)) {
                availableArcs = parseIntList(res.optJSONArray("available_arcs"), availableArcs)
                res.optJSONObject("resume")?.let { resume = parseResume(it) }
            }
        }
    }

    fun startTranslation(source: String = selectedSource, arc: Int = selectedArc, range: String = rangeInput): Boolean {
        if (progress.isRunning) {
            emitToast("Zaten aktif bir çeviri işi var.")
            return false
        }
        val cleanRange = range.trim()
        if (cleanRange.isEmpty()) {
            emitToast("Lütfen çevrilecek bölüm veya aralık girin.")
            return false
        }
        selectedSource = source
        selectedArc = arc
        rangeInput = cleanRange
        isCancelling = false
        // Immediately reset progress to 0 BEFORE launching so stale 100% never lingers!
        progress = TranslationProgressInfo(
            isRunning = true,
            status = "Başlatılıyor: Arc $arc · Bölüm $cleanRange",
            badge = "ÇEVRİLİYOR",
            percent = 0,
            detail = "${source.uppercase()} · Arc $arc · Blm $cleanRange",
            activeModel = progress.activeModel,
            rangeLabel = "",
            activeSource = source,
            activeArc = arc,
            activeRange = cleanRange,
        )
        val token = UUID.randomUUID().toString()
        fgServiceToken = token
        lastFgNotifyMs = 0L
        TranslationForegroundService.begin(app, token)

        viewModelScope.launch {
            val res = bridge.startTranslation(source, arc, cleanRange) { event ->
                viewModelScope.launch(Dispatchers.Main) {
                    handleTranslationEvent(event)
                }
            }
            if (!res.optBoolean("ok", false)) {
                fgServiceToken?.let { TranslationForegroundService.finish(app, it) }
                fgServiceToken = null
                val errMsg = res.optString("error", "Çeviri başlatılamadı")
                val errCat = res.optString("category", res.optString("code", ""))
                val suggested = res.optString("suggested_action", "")
                val coolSec = res.optInt("cooldown_seconds", 0)
                val badge = if (errCat == "daily_quota") "KOTA DOLDU" else "HATA"
                progress = progress.copy(
                    isRunning = false,
                    badge = badge,
                    status = errMsg,
                    outcome = "failed",
                    errorCategory = errCat,
                    errorSummary = errMsg,
                    suggestedAction = suggested,
                    cooldownSeconds = coolSec,
                )
                emitToast(errMsg)
            }
        }
        return true
    }

    private fun handleTranslationEvent(ev: JSONObject) {
        when (ev.optString("type")) {
            "status" -> {
                val st = ev.optString("status", progress.status)
                val badge = ev.optString("badge", "").ifBlank { progress.badge }
                val activeM = ev.optString("active_model", "").ifBlank { progress.activeModel }
                progress = progress.copy(status = st, badge = badge, activeModel = activeM)
                maybeUpdateFgNotification(st, progress.detail, progress.percent)
            }
            "progress" -> {
                val pct = ev.optInt("percent", progress.percent)
                val detail = ev.optString("detail", progress.detail)
                val activeM = ev.optString("active_model", "").ifBlank { progress.activeModel }
                progress = progress.copy(percent = pct, detail = detail, activeModel = activeM)
                maybeUpdateFgNotification(progress.status, detail, pct)
            }
            "range" -> {
                val rLabel = ev.optString("range_label", progress.rangeLabel)
                val label = ev.optString("label", "")
                val newDetail = if (label.isNotBlank()) "$rLabel $label".trim() else progress.detail
                progress = progress.copy(rangeLabel = rLabel, detail = newDetail)
            }
            "log" -> {
                val msg = ev.optString("message")
                if (msg.isNotBlank()) {
                    logs = (logs + msg).takeLast(250)
                }
            }
            "error" -> {
                val msg = ev.optString("message", "Çeviri hatası")
                progress = progress.copy(badge = "HATA", status = msg)
                emitToast(msg)
            }
            "finished" -> {
                isCancelling = false
                val finalProg = ev.optJSONObject("progress")?.let { parseProgress(it) }
                    ?: progress.copy(isRunning = false)
                progress = finalProg
                TranslationForegroundService.finish(app, fgServiceToken)
                fgServiceToken = null
                val notifTitle = when (finalProg.badge) {
                    "TAMAMLANDI" -> "Çeviri Tamamlandı"
                    "KISMİ" -> "Çeviri Kısmen Tamamlandı"
                    "KOTA DOLDU" -> "API Kotası Doldu"
                    "DURDURULDU" -> "Çeviri Durduruldu"
                    else -> "Çeviri Başarısız"
                }
                val notifBody = finalProg.errorSummary.ifBlank { finalProg.status }
                TranslationForegroundService.showFinishedNotification(app, notifTitle, notifBody)
                if (finalProg.badge in setOf("HATA", "KOTA DOLDU", "KISMİ")) {
                    emitToast(notifBody)
                }
                refreshResume()
                refreshTocList()
                refreshLibrary()
                loadSettings()
            }
        }
    }

    private fun maybeUpdateFgNotification(title: String, detail: String, percent: Int) {
        val now = System.currentTimeMillis()
        if (now - lastFgNotifyMs < 900L && percent < 100) return
        lastFgNotifyMs = now
        TranslationForegroundService.updateProgress(app, title, detail, percent)
    }

    fun cancelTranslation() {
        if (!progress.isRunning || isCancelling) return
        isCancelling = true
        progress = progress.copy(badge = "DURDURULUYOR", status = "Durduruluyor…")
        viewModelScope.launch {
            bridge.cancelTranslation()
        }
    }

    fun clearLogs() {
        logs = emptyList()
        viewModelScope.launch {
            bridge.clearLogs()
        }
    }

    fun resetChapters(resetAll: Boolean) {
        if (progress.isRunning) {
            emitToast("Aktif çeviri sürerken sıfırlanamaz.")
            return
        }
        viewModelScope.launch {
            val res = bridge.resetChapters(selectedSource, selectedArc, rangeInput, resetAll)
            if (res.optBoolean("ok", false)) {
                val removed = res.optInt("removed", 0)
                emitToast(if (removed > 0) "$removed bölüm kaydı sıfırlandı" else "Eşleşen bölüm kaydı yok")
                refreshResume()
                refreshTocList()
                refreshLibrary()
            } else {
                emitToast(res.optString("error", "Sıfırlanamadı"))
            }
        }
    }

    private fun refreshResume() {
        viewModelScope.launch {
            val res = bridge.getResumeSummary(selectedSource)
            if (res.optBoolean("ok", false)) {
                res.optJSONObject("resume")?.let {
                    resume = parseResume(it)
                    app.cacheUiPrefs(resume = resume)
                }
            }
        }
    }

    // ---------------- TOC (Independent from Translate tab) ----------------

    fun selectTocSource(source: String) {
        if (source == tocSource) return
        tocSource = source
        viewModelScope.launch {
            bridge.saveSetting("ui_toc_source", JSONObject.quote(source))
            refreshTocList()
        }
    }

    fun selectTocArc(arc: Int) {
        if (arc == tocArc) return
        tocArc = arc
        viewModelScope.launch {
            bridge.saveSetting("ui_toc_arc", arc.toString())
            refreshTocList()
        }
    }

    fun setTocFilterMode(mode: String) {
        tocFilter = mode
        viewModelScope.launch {
            bridge.saveSetting("ui_toc_filter", JSONObject.quote(mode))
        }
        refreshTocList()
    }

    fun setTocSearchQuery(q: String) {
        tocQuery = q
        tocSearchJob?.cancel()
        tocSearchJob = viewModelScope.launch {
            delay(180)
            refreshTocListNow()
        }
    }

    fun refreshTocList() {
        tocSearchJob?.cancel()
        tocSearchJob = viewModelScope.launch {
            refreshTocListNow()
        }
    }

    private suspend fun refreshTocListNow() {
        tocLoading = true
        val res = bridge.getTocChapters(tocSource, tocArc, tocFilter, tocQuery)
        tocLoading = false
        if (!res.optBoolean("ok", false)) return
        tocArcTitle = res.optString("arc_title", "Arc $tocArc")
        tocTotalCount = res.optInt("total_count", 0)
        tocDoneCount = res.optInt("done_count", 0)
        tocPendingCount = res.optInt("pending_count", 0)
        tocUntranslatedTitles = res.optInt("untranslated_title_count", 0)
        tocAvailableArcs = parseIntList(res.optJSONArray("available_arcs"), tocAvailableArcs)
        val arr = res.optJSONArray("items") ?: JSONArray()
        val list = ArrayList<TocChapterItem>(arr.length())
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            list.add(
                TocChapterItem(
                    chapterKey = o.optString("chapter_key", ""),
                    chapterId = o.optString("chapter_id", ""),
                    title = o.optString("title", ""),
                    originalTitle = o.optString("original_title", ""),
                    isInterlude = o.optBoolean("is_interlude", false),
                    status = o.optString("status", "pending"),
                    progressPercent = o.optInt("progress_percent", 0),
                    isRead = o.optBoolean("is_read", false),
                )
            )
        }
        tocItems = list
    }

    fun fetchTocFromWeb() {
        if (tocFetchingWeb) return
        tocFetchingWeb = true
        viewModelScope.launch {
            val res = bridge.refreshToc(tocSource, tocArc)
            tocFetchingWeb = false
            if (res.optBoolean("ok", false)) {
                emitToast("Bölüm listesi güncellendi (${res.optInt("fetched", 0)} bölüm)")
                refreshTocList()
            } else {
                emitToast(res.optString("error", "Bölüm listesi alınamadı"))
            }
        }
    }

    fun translateTocTitles() {
        if (tocTranslatingTitles) return
        if (progress.isRunning) {
            emitToast("Aktif çeviri sürerken bölüm başlıkları çevrilemez.")
            return
        }
        tocTranslatingTitles = true
        viewModelScope.launch {
            val res = bridge.translateTocTitles(tocSource, tocArc)
            tocTranslatingTitles = false
            if (res.optBoolean("ok", false)) {
                val cnt = res.optInt("translated", 0)
                emitToast(if (cnt > 0) "$cnt başlık Türkçeye çevrildi" else "Çevrilecek eksik başlık yok")
                refreshTocList()
            } else {
                emitToast(res.optString("error", "Başlıklar çevrilemedi"))
            }
        }
    }

    fun resetTocTitles(resetAll: Boolean = false) {
        if (progress.isRunning) {
            emitToast("Aktif çeviri sürerken başlıklar sıfırlanamaz.")
            return
        }
        viewModelScope.launch {
            val res = bridge.resetTocTitles(tocSource, tocArc, resetAll)
            if (res.optBoolean("ok", false)) {
                val cleared = res.optInt("cleared", 0)
                emitToast(
                    if (cleared > 0) {
                        "$cleared başlık çevirisi sıfırlandı (bölüm metinleri korundu)"
                    } else {
                        "Sıfırlanacak başlık çevirisi yok"
                    }
                )
                refreshTocList()
            } else {
                emitToast(res.optString("error", "Başlık çevirileri sıfırlanamadı"))
            }
        }
    }

    // ---------------- LIBRARY & READER ----------------

    fun setLibraryFilterMode(mode: String) {
        libraryFilter = mode
        viewModelScope.launch {
            bridge.saveSetting("ui_library_filter", JSONObject.quote(mode))
        }
        refreshLibrary()
    }

    fun setLibrarySearchQuery(q: String) {
        libraryQuery = q
        librarySearchJob?.cancel()
        librarySearchJob = viewModelScope.launch {
            delay(180)
            refreshLibraryNow()
        }
    }

    fun refreshLibrary() {
        librarySearchJob?.cancel()
        librarySearchJob = viewModelScope.launch {
            refreshLibraryNow()
        }
    }

    private suspend fun refreshLibraryNow() {
        libraryLoading = true
        val res = bridge.getLibraryEntries(libraryFilter, libraryQuery)
        libraryLoading = false
        if (!res.optBoolean("ok", false)) return
        libraryTotalCount = res.optInt("total_count", 0)
        libraryCompletedCount = res.optInt("completed_count", 0)
        libraryUnreadCount = res.optInt("unread_count", 0)
        libraryIncompleteCount = res.optInt("incomplete_count", 0)
        libraryOmnibusCount = res.optInt("omnibus_count", 0)

        res.optJSONObject("omnibus_arc_counts")?.let { outer ->
            val map = mutableMapOf<String, Map<Int, Int>>()
            for (src in listOf("syosetu", "wct")) {
                val inner = outer.optJSONObject(src)
                val arcMap = mutableMapOf<Int, Int>()
                if (inner != null) {
                    val keys = inner.keys()
                    while (keys.hasNext()) {
                        val k = keys.next()
                        k.toIntOrNull()?.let { arcNum -> arcMap[arcNum] = inner.optInt(k, 0) }
                    }
                }
                map[src] = arcMap
            }
            omnibusArcCounts = map
        }

        val arr = res.optJSONArray("items") ?: JSONArray()
        val list = ArrayList<LibraryChapterItem>(arr.length())
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            if (o.optString("kind") == "omnibus") {
                list.add(
                    LibraryChapterItem(
                        chapterId = o.optString("epub_path"),
                        chapterKey = "OMN",
                        arcNumber = o.optInt("arc_number", 0),
                        sourceType = o.optString("source_type", "syosetu"),
                        sourceLabel = o.optString("source_label", "Omnibus"),
                        title = o.optString("name", "Omnibus"),
                        isComplete = true,
                        isRead = false,
                        readPercent = 0,
                        progressPercent = 100,
                        currentIndex = 0,
                        totalParagraphs = 0,
                        epubPath = o.optString("epub_path", ""),
                        isOmnibus = true,
                        subtitle = o.optString("subtitle", ""),
                        sizeMb = o.optDouble("size_mb", 0.0),
                    )
                )
            } else {
                list.add(
                    LibraryChapterItem(
                        chapterId = o.optString("chapter_id", ""),
                        chapterKey = o.optString("chapter_key", ""),
                        arcNumber = o.optInt("arc_number", 0),
                        sourceType = o.optString("source_type", "syosetu"),
                        sourceLabel = o.optString("source_label", ""),
                        title = o.optString("title", ""),
                        isComplete = o.optBoolean("is_complete", false),
                        isRead = o.optBoolean("is_read", false),
                        readPercent = o.optInt("read_percent", 0),
                        progressPercent = o.optInt("progress_percent", 0),
                        currentIndex = o.optInt("current_index", 0),
                        totalParagraphs = o.optInt("total_paragraphs", 0),
                        epubPath = o.optString("epub_path", ""),
                        errorBadge = o.optString("error_badge", ""),
                        speakerCount = o.optInt("speaker_count", 0),
                    )
                )
            }
        }
        libraryItems = list
    }

    fun openReader(chapterId: String, onError: () -> Unit = {}) {
        readerJob?.cancel()
        readerJob = viewModelScope.launch {
            reader = ReaderChapterState(chapterId = chapterId, isLoading = true)
            val res = bridge.getReaderChapter(chapterId)
            if (reader.chapterId != chapterId) return@launch
            if (!res.optBoolean("ok", false)) {
                reader = reader.copy(isLoading = false)
                emitToast(res.optString("error", "Bölüm açılamadı"))
                onError()
                return@launch
            }
            val blocksArr = res.optJSONArray("blocks") ?: JSONArray()
            val blocks = ArrayList<ReaderBlock>(blocksArr.length())
            for (i in 0 until blocksArr.length()) {
                val b = blocksArr.optJSONObject(i) ?: continue
                blocks.add(
                    ReaderBlock(
                        kind = b.optString("kind", "text"),
                        text = b.optString("text", ""),
                        originalText = b.optString("original_text", ""),
                        paragraphIndex = b.optInt("paragraph_index", i),
                        speaker = b.optString("speaker", ""),
                        speakerConfidence = b.optDouble("speaker_confidence", 0.0).toFloat(),
                        speakerReason = b.optString("speaker_reason", ""),
                        speakerStatus = b.optString("speaker_status", ""),
                    ),
                )
            }
            reader = ReaderChapterState(
                chapterId = res.optString("chapter_id", chapterId),
                chapterKey = res.optString("chapter_key", ""),
                arcNumber = res.optInt("arc_number", 10),
                sourceType = res.optString("source_type", "syosetu"),
                title = res.optString("title", ""),
                isRead = res.optBoolean("is_read", false),
                savedBlockIndex = res.optInt("saved_block_index", 0),
                savedProgress = res.optDouble("saved_progress", 0.0).toFloat(),
                prevChapterId = res.optString("prev_chapter_id", ""),
                nextChapterId = res.optString("next_chapter_id", ""),
                epubPath = res.optString("epub_path", ""),
                speakerCount = res.optInt("speaker_count", 0),
                showSpeakers = res.optBoolean("show_speakers", true),
                showOriginal = res.optBoolean("show_original", false),
                blocks = blocks,
                isLoading = false,
            )
        }
    }

    fun toggleReaderShowSpeakers() {
        val next = !reader.showSpeakers
        reader = reader.copy(showSpeakers = next)
        viewModelScope.launch {
            bridge.saveSetting("ui_reader_show_speakers", next.toString())
        }
    }

    fun toggleReaderShowOriginal() {
        val next = !reader.showOriginal
        reader = reader.copy(showOriginal = next)
        viewModelScope.launch {
            bridge.saveSetting("ui_reader_show_original", next.toString())
        }
    }

    fun updateParagraphTranslation(
        chapterId: String,
        paragraphIndex: Int,
        newText: String,
        onDone: (Boolean) -> Unit = {},
    ) {
        if (paragraphBusyIndex != null) return
        val cleaned = newText.trim()
        if (cleaned.isEmpty()) {
            emitToast("Paragraf metni boş olamaz.")
            onDone(false)
            return
        }
        paragraphBusyIndex = paragraphIndex
        viewModelScope.launch {
            val res = bridge.updateParagraphTranslation(chapterId, paragraphIndex, cleaned)
            paragraphBusyIndex = null
            if (res.optBoolean("ok", false)) {
                val saved = res.optString("text", cleaned)
                if (reader.chapterId == chapterId) {
                    reader = reader.copy(
                        blocks = reader.blocks.map { blk ->
                            if (blk.paragraphIndex == paragraphIndex) blk.copy(text = saved) else blk
                        },
                        epubPath = "",
                    )
                }
                emitToast("Paragraf kaydedildi")
                onDone(true)
            } else {
                emitToast(res.optString("error", "Paragraf kaydedilemedi"))
                onDone(false)
            }
        }
    }

    fun retranslateParagraph(
        chapterId: String,
        paragraphIndex: Int,
        onDone: (String?) -> Unit = {},
    ) {
        if (paragraphBusyIndex != null) return
        if (progress.isRunning) {
            emitToast("Aktif çeviri sürerken paragraf yeniden çevrilemez.")
            onDone(null)
            return
        }
        paragraphBusyIndex = paragraphIndex
        viewModelScope.launch {
            val res = bridge.retranslateParagraph(chapterId, paragraphIndex)
            paragraphBusyIndex = null
            if (res.optBoolean("ok", false)) {
                val newText = res.optString("text", "")
                val model = res.optString("model_used", "")
                if (newText.isNotBlank() && reader.chapterId == chapterId) {
                    reader = reader.copy(
                        blocks = reader.blocks.map { blk ->
                            if (blk.paragraphIndex == paragraphIndex) blk.copy(text = newText) else blk
                        },
                        epubPath = "",
                    )
                }
                emitToast(if (model.isNotBlank()) "Paragraf yenilendi · $model" else "Paragraf yenilendi")
                onDone(newText.takeIf { it.isNotBlank() })
            } else {
                emitToast(res.optString("error", "Paragraf yeniden çevrilemedi"))
                onDone(null)
            }
        }
    }

    fun exportBilingualEpub(chapterId: String, onReady: (String) -> Unit = {}) {
        if (exportingEpub || chapterId.isBlank()) return
        exportingEpub = true
        emitToast("Çift dilli EPUB oluşturuluyor…")
        viewModelScope.launch {
            val res = bridge.exportBilingualEpub(chapterId)
            exportingEpub = false
            if (res.optBoolean("ok", false)) {
                val path = res.optString("epub_path", "")
                emitToast("Çift dilli EPUB hazır")
                if (path.isNotBlank()) onReady(path)
            } else {
                emitToast(res.optString("error", "Çift dilli EPUB oluşturulamadı"))
            }
        }
    }

    fun tagSpeakersForChapter(chapterId: String, force: Boolean = false, onFinished: () -> Unit = {}) {
        if (taggingSpeakers || chapterId.isBlank()) return
        if (progress.isRunning) {
            emitToast("Aktif çeviri sürerken konuşmacı tespiti başlatılamaz.")
            return
        }
        taggingSpeakers = true
        emitToast("Konuşmacı isimleri zeki modelle aranıyor…")
        viewModelScope.launch {
            val res = bridge.tagChapterSpeakers(chapterId, force)
            taggingSpeakers = false
            if (res.optBoolean("ok", false)) {
                val tagged = res.optInt("tagged_count", 0)
                val totalDlg = res.optInt("dialogue_count", 0)
                val usedModel = res.optString("model_used", "")
                val suffix = if (usedModel.isNotBlank()) " · $usedModel" else ""
                emitToast("$tagged/$totalDlg diyalog etiketlendi$suffix")
                if (reader.chapterId == chapterId) {
                    openReader(chapterId)
                }
                refreshLibrary()
            } else {
                emitToast(res.optString("error", "Konuşmacı tespiti başarısız"))
            }
            onFinished()
        }
    }

    fun updateParagraphSpeaker(
        chapterId: String,
        paragraphIndex: Int,
        action: String,
        speakerName: String = "",
    ) {
        viewModelScope.launch {
            val res = bridge.updateParagraphSpeaker(chapterId, paragraphIndex, action, speakerName)
            if (res.optBoolean("ok", false)) {
                val newName = res.optString("speaker", "")
                val newStatus = res.optString("speaker_status", "")
                if (reader.chapterId == chapterId) {
                    val updatedBlocks = reader.blocks.map { blk ->
                        if (blk.paragraphIndex == paragraphIndex) {
                            blk.copy(speaker = newName, speakerStatus = newStatus)
                        } else {
                            blk
                        }
                    }
                    val count = updatedBlocks.count { it.speaker.isNotBlank() && it.speakerStatus != "rejected" }
                    reader = reader.copy(blocks = updatedBlocks, speakerCount = count)
                }
                refreshLibrary()
                emitToast(if (action == "reject") "Konuşmacı etiketi gizlendi" else "Konuşmacı güncellendi")
            } else {
                emitToast(res.optString("error", "Konuşmacı güncellenemedi"))
            }
        }
    }

    fun toggleReadStatus(chapterId: String) {
        viewModelScope.launch {
            val res = bridge.toggleRead(chapterId)
            if (res.optBoolean("ok", false)) {
                val newVal = res.optBoolean("is_read", false)
                if (reader.chapterId == chapterId) {
                    reader = reader.copy(isRead = newVal)
                }
                refreshLibrary()
                refreshTocList()
            }
        }
    }

    fun saveReaderPosition(chapterId: String, blockIndex: Int, progress: Float, refreshAfter: Boolean = false) {
        if (chapterId.isBlank()) return
        viewModelScope.launch {
            bridge.saveReaderPosition(chapterId, blockIndex, progress.toDouble())
            if (refreshAfter) {
                refreshLibrary()
            }
        }
    }

    fun adjustReaderFontSize(delta: Int) {
        val next = (readerFontSize + delta).coerceIn(12, 24)
        if (next == readerFontSize) return
        readerFontSize = next
        settings = settings.copy(uiReaderFontSize = next)
        viewModelScope.launch {
            bridge.saveSetting("ui_reader_font_size", next.toString())
        }
    }

    fun exportChapterEpub(
        chapterId: String,
        silent: Boolean = false,
        force: Boolean = false,
        onReady: (String) -> Unit = {},
    ) {
        if (exportingEpub) return
        exportingEpub = true
        viewModelScope.launch {
            try {
                val res = bridge.exportEpub(chapterId, force = force)
                if (res.optBoolean("ok", false)) {
                    val path = res.optString("epub_path", "")
                    if (!silent) emitToast(if (force) "EPUB güncellendi" else "EPUB hazır")
                    refreshLibrary()
                    if (path.isNotBlank()) onReady(path)
                } else {
                    emitToast(res.optString("error", "EPUB oluşturulamadı"))
                }
            } finally {
                exportingEpub = false
            }
        }
    }

    fun buildArcOmnibus(source: String, arc: Int, onDone: () -> Unit = {}) {
        if (omnibusBuilding) return
        omnibusBuilding = true
        viewModelScope.launch {
            val res = bridge.buildOmnibus(source, arc)
            omnibusBuilding = false
            if (res.optBoolean("ok", false)) {
                val chs = res.optInt("chapters", 0)
                emitToast("Arc $arc Omnibus oluşturuldu ($chs bölüm)")
                setLibraryFilterMode("omnibus")
                onDone()
            } else {
                emitToast(res.optString("error", "Omnibus oluşturulamadı"))
            }
        }
    }

    fun deleteChapter(chapterId: String) {
        viewModelScope.launch {
            val res = bridge.deleteChapter(chapterId)
            if (res.optBoolean("ok", false)) {
                emitToast("Bölüm kaydı silindi")
                refreshResume()
                refreshLibrary()
                refreshTocList()
            } else {
                emitToast(res.optString("error", "Silinemedi"))
            }
        }
    }

    fun deleteOmnibus(epubPath: String) {
        viewModelScope.launch {
            val res = bridge.deleteOmnibus(epubPath)
            if (res.optBoolean("ok", false)) {
                emitToast("Omnibus silindi")
                refreshLibrary()
            } else {
                emitToast(res.optString("error", "Omnibus silinemedi"))
            }
        }
    }

    // ---------------- GALLERY ----------------

    fun loadGallery(arc: Int = galleryArc, volume: Int = galleryVolume, persist: Boolean = false) {
        val arcChanged = arc != galleryArc
        galleryArc = arc
        galleryVolume = if (arcChanged) 0 else volume
        val reqArc = galleryArc
        val reqVol = galleryVolume
        galleryJob?.cancel()
        galleryJob = viewModelScope.launch {
            if (persist) {
                bridge.saveSetting("ui_gallery_arc", reqArc.toString())
                bridge.saveSetting("ui_gallery_volume", reqVol.toString())
            }
            galleryLoading = true
            val res = bridge.getGalleryState(reqArc, reqVol)
            if (galleryArc != reqArc || galleryVolume != reqVol) return@launch
            galleryLoading = false
            applyGalleryResponse(res)
            if (galleryNeedsRefresh && !galleryRefreshing) {
                autoRefreshGalleryIfStale(reqArc, reqVol)
            }
        }
    }

    fun selectGalleryVolume(volume: Int) {
        galleryVolume = volume
        val reqArc = galleryArc
        val reqVol = volume
        galleryJob?.cancel()
        galleryJob = viewModelScope.launch {
            bridge.saveSetting("ui_gallery_volume", reqVol.toString())
            galleryLoading = true
            val res = bridge.getGalleryState(reqArc, reqVol)
            if (galleryArc != reqArc || galleryVolume != reqVol) return@launch
            galleryLoading = false
            applyGalleryResponse(res)
            if (galleryNeedsRefresh && !galleryRefreshing) {
                autoRefreshGalleryIfStale(reqArc, reqVol)
            }
        }
    }

    private fun autoRefreshGalleryIfStale(arc: Int, volume: Int) {
        if (galleryRefreshing) return
        galleryRefreshing = true
        viewModelScope.launch {
            val res = bridge.refreshGallery(arc, volume, force = false)
            galleryRefreshing = false
            if (res.optBoolean("ok", false) && galleryArc == arc && galleryVolume == volume) {
                applyGalleryResponse(res)
            }
        }
    }

    fun refreshGalleryFromWeb() {
        if (galleryRefreshing) return
        galleryRefreshing = true
        viewModelScope.launch {
            val res = bridge.refreshGallery(galleryArc, galleryVolume, force = true)
            galleryRefreshing = false
            if (res.optBoolean("ok", false)) {
                applyGalleryResponse(res)
                emitToast("Galeri güncellendi")
            } else {
                emitToast(res.optString("error", "Galeri yenilenemedi"))
            }
        }
    }

    fun clearGalleryCache() {
        viewModelScope.launch {
            val res = bridge.clearGalleryCache()
            if (res.optBoolean("ok", false)) {
                emitToast("Görsel önbelleği temizlendi")
                loadGallery(galleryArc, galleryVolume)
            }
        }
    }

    fun ensureGalleryLocalFile(item: GalleryItem, onReady: (String) -> Unit) {
        if (item.fullPath.isNotBlank() && java.io.File(item.fullPath).isFile) {
            onReady(item.fullPath)
            return
        }
        if (galleryImageBusy) return
        galleryImageBusy = true
        viewModelScope.launch {
            try {
                val url = item.fullUrl.ifBlank { item.thumbUrl }
                val res = bridge.ensureGalleryImage(url, "full")
                val path = res.optString("path", "")
                if (res.optBoolean("ok", false) && path.isNotBlank()) {
                    onReady(path)
                } else {
                    emitToast(res.optString("error", "Görsel indirilemedi"))
                }
            } finally {
                galleryImageBusy = false
            }
        }
    }

    private fun applyGalleryResponse(res: JSONObject) {
        if (!res.optBoolean("ok", false)) return
        galleryAvailableArcs = parseIntList(res.optJSONArray("available_arcs"), galleryAvailableArcs)
        galleryVolumes = parseIntList(res.optJSONArray("volumes"), emptyList())
        galleryCacheSizeText = res.optString("cache_size_text", "0 B")
        galleryNeedsRefresh = res.optBoolean("needs_refresh", false)
        val partialsArr = res.optJSONArray("partial_volumes") ?: JSONArray()
        val partials = ArrayList<PartialVolumeInfo>(partialsArr.length())
        for (i in 0 until partialsArr.length()) {
            val p = partialsArr.optJSONObject(i) ?: continue
            val vol = p.optInt("volume", 0)
            if (vol > 0) {
                partials.add(
                    PartialVolumeInfo(
                        volume = vol,
                        availableCount = p.optInt("available_count", 0),
                        missingCount = p.optInt("missing_count", 0),
                    ),
                )
            }
        }
        galleryPartialVolumes = partials
        val arr = res.optJSONArray("items") ?: JSONArray()
        val list = ArrayList<GalleryItem>(arr.length())
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            list.add(
                GalleryItem(
                    id = o.optString("id", "$i"),
                    volume = o.optString("volume", ""),
                    volumeNumber = o.optInt("volume_number", 0),
                    caption = o.optString("caption", ""),
                    kind = o.optString("kind", "illustration"),
                    thumbUrl = o.optString("thumb_url", ""),
                    fullUrl = o.optString("full_url", ""),
                    thumbPath = o.optString("thumb_path", ""),
                    fullPath = o.optString("full_path", ""),
                )
            )
        }
        galleryItems = list
    }

    // ---------------- GLOSSARY ----------------

    fun setGlossaryFilterMode(mode: String) {
        glossaryFilter = mode
        if (mode == "custom") {
            glossaryCategory = "all"
        }
        refreshGlossary()
    }

    fun setGlossaryCategoryFilter(cat: String) {
        glossaryCategory = cat
        refreshGlossary()
    }

    fun setGlossarySearchQuery(q: String) {
        glossaryQuery = q
        glossarySearchJob?.cancel()
        glossarySearchJob = viewModelScope.launch {
            delay(180)
            refreshGlossaryNow(append = false)
        }
    }

    fun refreshGlossary() {
        glossarySearchJob?.cancel()
        glossarySearchJob = viewModelScope.launch {
            refreshGlossaryNow(append = false)
        }
    }

    fun loadMoreGlossary() {
        if (glossaryLoading || !glossaryHasMore) return
        glossarySearchJob?.cancel()
        glossarySearchJob = viewModelScope.launch {
            refreshGlossaryNow(append = true)
        }
    }

    private suspend fun refreshGlossaryNow(append: Boolean) {
        glossaryLoading = true
        val offset = if (append) glossaryItems.size else 0
        val catParam = if (glossaryFilter == "custom" || glossaryCategory == "all") "" else glossaryCategory
        val res = bridge.getGlossaryEntries(glossaryFilter, glossaryQuery, limit = 300, offset = offset, category = catParam)
        val sync = if (!append) bridge.getGlossarySyncStatus() else null
        glossaryLoading = false
        if (res.optBoolean("ok", false)) {
            glossaryTotal = res.optInt("total", 0)
            glossaryTotalAll = res.optInt("total_all", glossaryTotal)
            glossaryCustomCount = res.optInt("custom_count", 0)
            glossaryBaseCount = res.optInt("base_count", (glossaryTotalAll - glossaryCustomCount).coerceAtLeast(0))
            glossaryHasMore = res.optBoolean("has_more", false)
            val arr = res.optJSONArray("items") ?: JSONArray()
            val list = ArrayList<GlossaryEntryItem>(arr.length())
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val cat = o.optString("category", "")
                list.add(
                    GlossaryEntryItem(
                        src = o.optString("src", ""),
                        tr = o.optString("tr", ""),
                        category = cat,
                        categoryLabel = o.optString("category_label", cat),
                        isCustom = o.optBoolean("is_custom", false),
                    )
                )
            }
            glossaryItems = if (append) (glossaryItems + list).distinctBy { it.src } else list
        }
        if (sync != null && sync.optBoolean("ok", false)) {
            val st = sync.optJSONObject("status")
            glossarySyncSummary = st?.optString("label")
                ?.takeIf { it.isNotBlank() }
                ?: "Otomatik tarama hazır"
            glossarySyncDetail = st?.optString("detail", "") ?: ""
        }
    }

    fun upsertGlossaryTerm(
        src: String,
        tr: String,
        previousSrc: String = "",
        onSuccess: () -> Unit = {},
    ) {
        if (formSaving) return
        formSaving = true
        viewModelScope.launch {
            try {
                val res = bridge.upsertGlossaryTerm(src, tr, previousSrc = previousSrc)
                if (res.optBoolean("ok", false)) {
                    emitToast(
                        if (res.optBoolean("unchanged", false)) "Terim zaten temel sözlükte mevcut"
                        else "Terim kaydedildi",
                    )
                    refreshGlossary()
                    onSuccess()
                } else {
                    emitToast(res.optString("error", "Terim kaydedilemedi"))
                }
            } finally {
                formSaving = false
            }
        }
    }

    fun deleteGlossaryTerm(src: String) {
        viewModelScope.launch {
            val res = bridge.deleteGlossaryTerm(src)
            if (res.optBoolean("ok", false)) {
                emitToast("Terim silindi")
                refreshGlossary()
            }
        }
    }

    fun exportGlossaryJson(onReady: (String, Int) -> Unit) {
        viewModelScope.launch {
            val res = bridge.exportUserGlossaryJson()
            if (res.optBoolean("ok", false)) {
                val jsonText = res.optString("json_text", "")
                val count = res.optInt("count", 0)
                onReady(jsonText, count)
            } else {
                emitToast(res.optString("error", "Dışa aktarılamadı"))
            }
        }
    }

    fun importGlossaryJson(rawJson: String) {
        viewModelScope.launch {
            val res = bridge.importUserGlossaryJson(rawJson)
            if (res.optBoolean("ok", false)) {
                val count = res.optInt("imported", 0)
                emitToast("$count özel terim içe aktarıldı")
                refreshGlossary()
            } else {
                emitToast(res.optString("error", "İçe aktarılamadı"))
            }
        }
    }

    fun syncGlossaryNow() {
        if (glossarySyncing) return
        glossarySyncing = true
        viewModelScope.launch {
            val res = bridge.syncGlossaryNow(true)
            glossarySyncing = false
            if (res.optBoolean("ok", false)) {
                emitToast(res.optString("summary", "Sözlük taraması tamamlandı"))
                refreshGlossary()
            } else {
                emitToast(res.optString("error", "Tarama başarısız"))
            }
        }
    }

    fun runGlossaryAudit() {
        if (glossaryAuditing) return
        glossaryAuditing = true
        viewModelScope.launch {
            val res = bridge.auditUserGlossary()
            glossaryAuditing = false
            if (!res.optBoolean("ok", false)) {
                emitToast(res.optString("error", "Sözlük denetimi başarısız"))
                return@launch
            }
            val totalChecked = res.optInt("total_checked", 0)
            if (totalChecked == 0) {
                emitToast("Denetlenecek özel terim bulunmuyor")
                return@launch
            }
            glossaryAuditReport = BridgeParser.parseGlossaryAuditReport(res)
        }
    }

    fun toggleGlossaryAuditItem(key: String) {
        val current = glossaryAuditReport ?: return
        glossaryAuditReport = current.copy(
            items = current.items.map { item ->
                if (item.key == key) item.copy(selected = !item.selected) else item
            },
        )
    }

    fun dismissGlossaryAudit() {
        glossaryAuditReport = null
    }

    fun applySelectedGlossaryAudit() {
        val current = glossaryAuditReport ?: return
        if (glossaryAuditApplying) return
        val selected = current.items.filter { it.selected }
        if (selected.isEmpty()) {
            dismissGlossaryAudit()
            return
        }
        glossaryAuditApplying = true
        viewModelScope.launch {
            val payload = JSONArray()
            for (it in selected) {
                val obj = JSONObject()
                obj.put("key", it.key)
                obj.put("action", it.action)
                obj.put("current_tr", it.currentTr)
                if (it.action == "fix") {
                    obj.put("suggested_tr", it.suggestedTr)
                }
                payload.put(obj)
            }
            val res = bridge.applyGlossaryAudit(payload.toString())
            glossaryAuditApplying = false
            if (res.optBoolean("ok", false)) {
                val deleted = res.optInt("deleted", 0)
                val updated = res.optInt("updated", 0)
                glossaryAuditReport = null
                emitToast("Denetim uygulandı: $deleted silindi, $updated düzeltildi")
                refreshGlossary()
            } else {
                emitToast(res.optString("error", "Denetim uygulanamadı"))
            }
        }
    }

    // ---------------- SETTINGS ----------------

    fun loadSettings() {
        viewModelScope.launch {
            settings = settings.copy(isLoading = true)
            val res = bridge.getSettingsSnapshot()
            if (!res.optBoolean("ok", false)) {
                settings = settings.copy(isLoading = false)
                emitToast(res.optString("error", "Ayarlar okunamadı"))
                return@launch
            }
            applySettingsSnapshot(res)
        }
    }

    private fun applySettingsSnapshot(res: JSONObject) {
        val parsed = BridgeParser.parseSettings(res, fallbackTheme = themeId)
        themeId = parsed.uiTheme
        readerThemeId = parsed.uiReaderTheme
        readerFontSize = parsed.uiReaderFontSize
        modelMode = parsed.modelMode
        syncIdleActiveModel(parsed.models)
        apiKeyCount = parsed.apiKeys.size
        app.cacheUiPrefs(themeId = themeId, readerThemeId = readerThemeId, hasApiKeys = apiKeyCount > 0)
        settings = parsed.copy(
            version = parsed.version.ifBlank { version },
            isLoading = false,
        )
    }

    fun setAppTheme(id: String) {
        themeId = id
        settings = settings.copy(uiTheme = id)
        app.cacheUiPrefs(themeId = id)
        viewModelScope.launch {
            bridge.saveSetting("ui_theme", JSONObject.quote(id))
        }
    }

    fun setReaderTheme(id: String) {
        readerThemeId = id
        settings = settings.copy(uiReaderTheme = id)
        app.cacheUiPrefs(readerThemeId = id)
        viewModelScope.launch {
            bridge.saveSetting("ui_reader_theme", JSONObject.quote(id))
        }
    }

    fun setUpdateIntervalHours(hours: Int, onScheduled: (Int) -> Unit = {}) {
        val label = settings.intervalOptions.firstOrNull { it.hours == hours }?.label
            ?: if (hours == 0) "Kapalı" else "$hours saatte bir"
        settings = settings.copy(
            updateCheckIntervalHours = hours,
            updateCheckIntervalLabel = label,
        )
        viewModelScope.launch {
            bridge.saveSetting("update_check_interval_hours", hours.toString())
            onScheduled(hours)
            emitToast("Kontrol aralığı: $label")
        }
    }

    fun addApiKey(key: String, onSuccess: () -> Unit = {}) {
        if (formSaving) return
        formSaving = true
        viewModelScope.launch {
            try {
                val res = bridge.addApiKey(key)
                if (res.optBoolean("ok", false)) {
                    applySettingsSnapshot(res)
                    emitToast("API anahtarı güvenli depoya kaydedildi")
                    onSuccess()
                } else {
                    emitToast(res.optString("error", "Anahtar eklenemedi"))
                }
            } finally {
                formSaving = false
            }
        }
    }

    fun deleteApiKey(index: Int) {
        viewModelScope.launch {
            val res = bridge.deleteApiKey(index)
            if (res.optBoolean("ok", false)) {
                applySettingsSnapshot(res)
                emitToast("API anahtarı kaldırıldı")
            } else {
                emitToast(res.optString("error", "Anahtar silinemedi"))
            }
        }
    }

    fun reenableApiBlocks() {
        viewModelScope.launch {
            val res = bridge.reenableApiBlocks(clearCooldowns = true)
            if (res.optBoolean("ok", false)) {
                val n = res.optInt("reopened", 0)
                emitToast(if (n > 0) "$n engel/bekleme temizlendi" else "Kaldırılacak engel veya bekleme yok")
                if (!progress.isRunning && progress.badge in setOf("HATA", "KOTA DOLDU")) {
                    progress = progress.copy(
                        badge = "HAZIR",
                        outcome = "",
                        errorCategory = "",
                        errorSummary = "",
                        suggestedAction = "",
                        cooldownSeconds = 0,
                        sharedQuotaSuspected = false,
                        status = "API engelleri temizlendi; tekrar başlatabilirsiniz.",
                    )
                }
                loadSettings()
            } else {
                emitToast(res.optString("error", "Engeller sıfırlanamadı"))
            }
        }
    }

    fun testApiKey(index: Int) {
        if (testingKeyIndex != null || progress.isRunning) return
        testingKeyIndex = index
        viewModelScope.launch {
            try {
                val res = bridge.testApiKey(index)
                if (res.optBoolean("ok", false)) {
                    emitToast(res.optString("message", "Test tamamlandı"))
                    loadSettings()
                } else {
                    emitToast(res.optString("error", "Anahtar test edilemedi"))
                }
            } finally {
                testingKeyIndex = null
            }
        }
    }

    private fun syncIdleActiveModel(models: List<String>) {
        if (!progress.isRunning) {
            progress = progress.copy(activeModel = models.firstOrNull().orEmpty())
        }
    }

    private fun parseModelTiers(obj: JSONObject?): Map<String, String> {
        if (obj == null) return settings.modelTiers
        val map = mutableMapOf<String, String>()
        val it = obj.keys()
        while (it.hasNext()) {
            val k = it.next()
            map[k] = obj.optString(k, "balanced")
        }
        return map
    }

    private fun parseModelRpms(obj: JSONObject?): Map<String, Int> {
        if (obj == null) return settings.modelRpms
        val map = mutableMapOf<String, Int>()
        val it = obj.keys()
        while (it.hasNext()) {
            val k = it.next()
            val v = obj.optInt(k, 0)
            if (v > 0) map[k] = v
        }
        return map
    }

    fun changeModelMode(mode: String) {
        if (progress.isRunning) {
            emitToast("Çeviri sürerken model modu değiştirilemez.")
            return
        }
        viewModelScope.launch {
            val res = bridge.setModelMode(mode)
            if (res.optBoolean("ok", false)) {
                val newMode = res.optString("model_mode", mode)
                modelMode = newMode
                val updatedModels = parseStringList(res.optJSONArray("models")).ifEmpty { settings.models }
                syncIdleActiveModel(updatedModels)
                settings = settings.copy(
                    models = updatedModels,
                    modelMode = newMode,
                    modelTiers = parseModelTiers(res.optJSONObject("model_tiers")),
                    modelRpms = parseModelRpms(res.optJSONObject("model_rpms")),
                )
                val label = when (newMode) {
                    "quota" -> "Yüksek Kota modu"
                    "custom" -> "Özel sıralama"
                    else -> "Zeki (Kalite) modu"
                }
                emitToast("Model modu: $label")
            } else {
                emitToast(res.optString("error", "Model modu değiştirilemedi"))
            }
        }
    }

    fun setAutoUpdateModels(enabled: Boolean) {
        settings = settings.copy(autoUpdateModels = enabled)
        viewModelScope.launch {
            bridge.saveSetting("auto_update_models", enabled.toString())
        }
    }

    fun setAutoTagSpeakers(enabled: Boolean) {
        settings = settings.copy(autoTagSpeakers = enabled)
        viewModelScope.launch {
            bridge.saveSetting("auto_tag_speakers", enabled.toString())
        }
    }

    fun setIncludeSpeakersInEpub(enabled: Boolean) {
        settings = settings.copy(includeSpeakersInEpub = enabled)
        viewModelScope.launch {
            bridge.saveSetting("include_speakers_in_epub", enabled.toString())
        }
    }

    fun setIncludeBilingualEpub(enabled: Boolean) {
        settings = settings.copy(includeBilingualEpub = enabled)
        viewModelScope.launch {
            bridge.saveSetting("include_bilingual_epub", enabled.toString())
        }
    }

    fun setAdvancedQualityMode(enabled: Boolean) {
        settings = settings.copy(advancedQualityMode = enabled)
        viewModelScope.launch {
            bridge.saveSetting("advanced_quality_mode", enabled.toString())
        }
    }

    fun setLayerCPreSpeaker(enabled: Boolean) {
        settings = settings.copy(layerCPreSpeaker = enabled)
        viewModelScope.launch {
            bridge.saveSetting("layer_c_pre_speaker", enabled.toString())
        }
    }

    fun setLayerCSelectivePolish(enabled: Boolean) {
        settings = settings.copy(layerCSelectivePolish = enabled)
        viewModelScope.launch {
            bridge.saveSetting("layer_c_selective_polish", enabled.toString())
        }
    }

    fun setAiProvider(provider: String) {
        if (progress.isRunning) {
            emitToast("Aktif çeviri sürerken sağlayıcı değiştirilemez.")
            return
        }
        viewModelScope.launch {
            val res = bridge.setAiProvider(provider)
            if (res.optBoolean("ok", false)) {
                applySettingsSnapshot(res)
                val updatedModels = settings.models
                syncIdleActiveModel(updatedModels)
                emitToast("Sağlayıcı: ${settings.aiProviderLabel}")
            } else {
                emitToast(res.optString("error", "Sağlayıcı değiştirilemedi"))
            }
        }
    }

    fun setCustomApiBaseUrl(url: String) {
        val clean = url.trim()
        settings = settings.copy(customApiBaseUrl = clean)
        viewModelScope.launch {
            val res = bridge.saveSetting("custom_api_base_url", JSONObject.quote(clean))
            if (res.optBoolean("ok", false)) {
                emitToast(if (clean.isBlank()) "Özel URL temizlendi" else "Özel API URL'si kaydedildi")
            } else {
                emitToast(res.optString("error", "Geçersiz URL biçimi (https://... olmalı)"))
            }
        }
    }

    fun setTranslationThinkingLevel(level: String) {
        val norm = level.lowercase().takeIf { it in setOf("off", "minimal", "low", "high", "default") } ?: "low"
        settings = settings.copy(translationThinkingLevel = norm)
        viewModelScope.launch {
            bridge.saveSetting("translation_thinking_level", JSONObject.quote(norm))
            val label = when (norm) {
                "off" -> "Kapalı (En Hızlı)"
                "minimal" -> "Minimal"
                "high" -> "Yüksek (Derin)"
                "default" -> "Model Varsayılanı"
                else -> "Düşük (Önerilen)"
            }
            emitToast("Çeviri düşünme seviyesi: $label")
        }
    }

    fun setSpeakerThinkingLevel(level: String) {
        val norm = level.lowercase().takeIf { it in setOf("off", "minimal", "low", "high", "default") } ?: "low"
        settings = settings.copy(speakerThinkingLevel = norm)
        viewModelScope.launch {
            bridge.saveSetting("speaker_thinking_level", JSONObject.quote(norm))
            val label = when (norm) {
                "off" -> "Kapalı (En Hızlı)"
                "minimal" -> "Minimal"
                "high" -> "Yüksek (Derin)"
                "default" -> "Model Varsayılanı"
                else -> "Düşük (Önerilen)"
            }
            emitToast("Konuşmacı düşünme seviyesi: $label")
        }
    }

    fun setTranslationBatchChars(chars: Int) {
        val clamped = ((chars + 250) / 500 * 500).coerceIn(1500, 10000)
        settings = settings.copy(translationBatchChars = clamped)
        viewModelScope.launch {
            bridge.saveSetting("translation_batch_chars", clamped.toString())
        }
    }

    fun setTranslationChunkSize(size: Int) {
        val clamped = size.coerceIn(6, 35)
        settings = settings.copy(translationChunkSize = clamped)
        viewModelScope.launch {
            bridge.saveSetting("translation_chunk_size", clamped.toString())
        }
    }

    fun setSpeakerWindowSize(window: Int) {
        val clamped = ((window + 5) / 10 * 10).coerceIn(30, 120)
        settings = settings.copy(speakerWindowSize = clamped)
        viewModelScope.launch {
            bridge.saveSetting("speaker_window_size", clamped.toString())
        }
    }

    fun resetTranslationPerformanceDefaults() {
        settings = settings.copy(
            translationThinkingLevel = "low",
            speakerThinkingLevel = "low",
            translationBatchChars = 5000,
            translationChunkSize = 18,
            speakerWindowSize = 80,
        )
        viewModelScope.launch {
            bridge.saveSetting("translation_thinking_level", JSONObject.quote("low"))
            bridge.saveSetting("speaker_thinking_level", JSONObject.quote("low"))
            bridge.saveSetting("translation_batch_chars", "5000")
            bridge.saveSetting("translation_chunk_size", "18")
            bridge.saveSetting("speaker_window_size", "80")
            emitToast("Çeviri ve performans ayarları sıfırlandı")
        }
    }

    fun discoverModelsNow() {
        if (discoveringModels) return
        if (progress.isRunning) {
            emitToast("Çeviri sürerken modeller taranamaz.")
            return
        }
        discoveringModels = true
        viewModelScope.launch {
            val res = bridge.discoverModels(true)
            discoveringModels = false
            if (res.optBoolean("ok", false)) {
                val newModels = parseStringList(res.optJSONArray("models"))
                val probed = res.optInt("probed_count", 0)
                val selected = res.optInt("selected_count", newModels.size)
                val mergedModels = newModels.ifEmpty { settings.models }
                syncIdleActiveModel(mergedModels)
                settings = settings.copy(
                    models = mergedModels,
                    modelTiers = parseModelTiers(res.optJSONObject("model_tiers")),
                    modelRpms = parseModelRpms(res.optJSONObject("model_rpms")),
                    modelsLastDiscoveredAt = res.optString("last_checked_at", settings.modelsLastDiscoveredAt),
                )
                emitToast("$probed model tarandı — $selected aktif model güncellendi")
            } else {
                emitToast(res.optString("error", "Modeller taranamadı"))
            }
        }
    }

    private fun autoRefreshModelsIfDue() {
        if (discoveringModels || progress.isRunning || apiKeyCount <= 0) return
        viewModelScope.launch {
            val res = bridge.autoRefreshModelsIfDue()
            if (res.optBoolean("ok", false) && res.optBoolean("updated", false)) {
                val newModels = parseStringList(res.optJSONArray("models"))
                val mergedModels = newModels.ifEmpty { settings.models }
                syncIdleActiveModel(mergedModels)
                settings = settings.copy(
                    models = mergedModels,
                    modelTiers = parseModelTiers(res.optJSONObject("model_tiers")),
                    modelRpms = parseModelRpms(res.optJSONObject("model_rpms")),
                    modelsLastDiscoveredAt = res.optString("last_checked_at", settings.modelsLastDiscoveredAt),
                )
            }
        }
    }

    fun moveModel(index: Int, delta: Int) {
        if (progress.isRunning) {
            emitToast("Çeviri sürerken model sırası değiştirilemez.")
            return
        }
        val list = settings.models.toMutableList()
        val target = index + delta
        if (index !in list.indices || target !in list.indices) return
        val item = list.removeAt(index)
        list.add(target, item)
        settings = settings.copy(models = list)
        saveModelsJob?.cancel()
        saveModelsJob = viewModelScope.launch {
            delay(120)
            val snapshot = settings.models
            val res = bridge.saveModels(snapshot)
            if (!res.optBoolean("ok", false)) {
                emitToast(res.optString("error", "Model sırası kaydedilemedi"))
                loadSettings()
            } else {
                modelMode = res.optString("model_mode", "custom")
                syncIdleActiveModel(snapshot)
                settings = settings.copy(
                    modelMode = modelMode,
                    modelTiers = parseModelTiers(res.optJSONObject("model_tiers")),
                    modelRpms = parseModelRpms(res.optJSONObject("model_rpms")),
                )
            }
        }
    }

    fun addModel(modelName: String, onSuccess: () -> Unit = {}) {
        if (progress.isRunning) {
            emitToast("Çeviri sürerken model eklenemez.")
            return
        }
        if (formSaving) return
        formSaving = true
        viewModelScope.launch {
            try {
                val res = bridge.addModel(modelName)
                if (res.optBoolean("ok", false)) {
                    modelMode = res.optString("model_mode", "custom")
                    val updatedModels = parseStringList(res.optJSONArray("models"))
                    syncIdleActiveModel(updatedModels)
                    settings = settings.copy(
                        models = updatedModels,
                        modelMode = modelMode,
                        modelTiers = parseModelTiers(res.optJSONObject("model_tiers")),
                        modelRpms = parseModelRpms(res.optJSONObject("model_rpms")),
                    )
                    emitToast("Model eklendi: ${modelName.trim()}")
                    onSuccess()
                } else {
                    emitToast(res.optString("error", "Model eklenemedi"))
                }
            } finally {
                formSaving = false
            }
        }
    }

    fun deleteModel(modelName: String) {
        if (progress.isRunning) {
            emitToast("Çeviri sürerken model silinemez.")
            return
        }
        viewModelScope.launch {
            val res = bridge.deleteModel(modelName)
            if (res.optBoolean("ok", false)) {
                val updatedModels = parseStringList(res.optJSONArray("models"))
                syncIdleActiveModel(updatedModels)
                settings = settings.copy(
                    models = updatedModels,
                    modelTiers = parseModelTiers(res.optJSONObject("model_tiers")),
                    modelRpms = parseModelRpms(res.optJSONObject("model_rpms")),
                )
                emitToast("Model kaldırıldı")
            } else {
                emitToast(res.optString("error", "Model silinemedi"))
            }
        }
    }

    fun resetModelsToDefault() {
        if (progress.isRunning) {
            emitToast("Çeviri sürerken modeller sıfırlanamaz.")
            return
        }
        viewModelScope.launch {
            val res = bridge.resetModels()
            if (res.optBoolean("ok", false)) {
                modelMode = res.optString("model_mode", "quality")
                val updatedModels = parseStringList(res.optJSONArray("models"))
                syncIdleActiveModel(updatedModels)
                settings = settings.copy(
                    models = updatedModels,
                    modelMode = modelMode,
                    modelTiers = parseModelTiers(res.optJSONObject("model_tiers")),
                    modelRpms = parseModelRpms(res.optJSONObject("model_rpms")),
                )
                emitToast(
                    if (updatedModels.isEmpty()) "Model listesi temizlendi"
                    else "Varsayılan model listesi yüklendi"
                )
            } else {
                emitToast(res.optString("error", "Sıfırlanamadı"))
            }
        }
    }

    fun checkNewChaptersNow() {
        if (checkingNewChapters) return
        checkingNewChapters = true
        viewModelScope.launch {
            val res = bridge.checkNewChaptersNow()
            checkingNewChapters = false
            if (res.optBoolean("ok", false)) {
                emitToast(res.optString("summary", "Bölüm kontrolü tamamlandı"))
                refreshTocList()
            } else {
                emitToast(res.optString("error", "Kontrol başarısız"))
            }
        }
    }

    fun checkAppUpdateNow() {
        if (checkingAppUpdate) return
        checkingAppUpdate = true
        viewModelScope.launch {
            val res = bridge.checkAppUpdateNow(true)
            checkingAppUpdate = false
            if (!res.optBoolean("ok", false)) {
                emitToast(res.optString("error", "Güncelleme kontrol edilemedi"))
                return@launch
            }
            if (res.optBoolean("has_update", false)) {
                val latest = res.optString("latest_version", "")
                val url = res.optString("release_url", "")
                pendingAppUpdate = AppUpdateInfo(
                    latestVersion = latest,
                    releaseUrl = url,
                    apkUrl = res.optString("apk_url", ""),
                    notes = res.optString("notes", ""),
                )
            } else {
                emitToast("Uygulama güncel (v$version)")
            }
        }
    }

    fun dismissPendingAppUpdate(skipVersion: Boolean = false) {
        if (updateDownloading) return
        val upd = pendingAppUpdate
        pendingAppUpdate = null
        if (skipVersion && upd != null && upd.latestVersion.isNotBlank()) {
            viewModelScope.launch {
                bridge.dismissAppUpdate(upd.latestVersion)
                emitToast("v${upd.latestVersion} sürümü atlandı")
            }
        }
    }

    fun downloadAndInstallAppUpdate(onApkReady: (String, Boolean) -> Unit) {
        if (updateDownloading) return
        updateDownloading = true
        updateDownloadPercent = 0
        updateDownloadDetail = "APK indiriliyor…"
        viewModelScope.launch {
            val res = bridge.downloadAppUpdate { ev ->
                viewModelScope.launch(Dispatchers.Main) {
                    val pct = ev.optInt("percent", updateDownloadPercent)
                    val dl = ev.optDouble("downloaded_mb", 0.0)
                    val tot = ev.optDouble("total_mb", 0.0)
                    updateDownloadPercent = pct
                    updateDownloadDetail = if (tot > 0.0) {
                        "$dl / $tot MB (%$pct)"
                    } else {
                        "$dl MB indirildi"
                    }
                }
            }
            updateDownloading = false
            if (res.optBoolean("ok", false)) {
                val apkPath = res.optString("apk_path", "")
                val verified = res.optBoolean("sha256_verified", false)
                if (apkPath.isNotBlank() && verified) {
                    pendingAppUpdate = null
                    emitToast("APK doğrulandı (SHA-256) — kurulum başlatılıyor…")
                    onApkReady(apkPath, true)
                } else if (apkPath.isNotBlank()) {
                    emitToast("Güvenlik uyarısı: APK SHA-256 özeti doğrulanamadığı için kurulum engellendi.")
                } else {
                    emitToast("İndirilen APK yolu bulunamadı.")
                }
            } else {
                emitToast(res.optString("error", "APK indirilemedi"))
            }
        }
    }

    fun exportBackup(includeEpubs: Boolean = false, onReady: (String, Int) -> Unit) {
        if (backupBusy) return
        creatingBackup = true
        viewModelScope.launch {
            try {
                val res = bridge.createBackupArchive(includeEpubs)
                if (res.optBoolean("ok", false)) {
                    val path = res.optString("path", "")
                    val count = res.optInt("file_count", 0)
                    if (path.isNotBlank()) {
                        onReady(path, count)
                    } else {
                        emitToast("Yedek dosyası oluşturulamadı.")
                    }
                } else {
                    emitToast(res.optString("error", "Yedekleme başarısız"))
                }
            } finally {
                creatingBackup = false
            }
        }
    }

    fun restoreBackup(zipPath: String, onFinished: () -> Unit = {}) {
        if (backupBusy) {
            onFinished()
            return
        }
        restoringBackup = true
        viewModelScope.launch {
            try {
                val res = bridge.restoreBackupArchive(zipPath)
                if (res.optBoolean("ok", false)) {
                    val restoredFiles = res.optInt("restored_files", 0)
                    val restoredCh = res.optInt("restored_checkpoints", 0)
                    val boot = bridge.getBootstrapState()
                    if (boot.optBoolean("ok", false)) {
                        themeId = boot.optString("ui_theme", themeId).ifBlank { "emilia" }
                        readerThemeId = boot.optString("ui_reader_theme", readerThemeId).ifBlank { "same" }
                        readerFontSize = boot.optInt("ui_reader_font_size", readerFontSize)
                        modelMode = boot.optString("model_mode", modelMode).ifBlank { "quality" }
                        selectedSource = boot.optString("selected_source", selectedSource)
                        selectedArc = boot.optInt("selected_arc", selectedArc)
                        tocSource = boot.optString("ui_toc_source", selectedSource)
                        tocArc = boot.optInt("ui_toc_arc", selectedArc)
                        tocFilter = boot.optString("ui_toc_filter", "all")
                        libraryFilter = boot.optString("ui_library_filter", "all")
                        galleryArc = boot.optInt("ui_gallery_arc", galleryArc)
                        galleryVolume = boot.optInt("ui_gallery_volume", 0)
                        availableArcs = parseIntList(boot.optJSONArray("available_arcs"), availableArcs)
                        tocAvailableArcs = availableArcs
                        boot.optJSONObject("resume")?.let {
                            resume = parseResume(it)
                            app.cacheUiPrefs(
                                themeId = themeId,
                                readerThemeId = readerThemeId,
                                resume = resume,
                            )
                            rangeInput = if (resume.allCatalogCompleted) "" else resume.chapterKey
                        }
                        val updateHours = boot.optInt("update_check_interval_hours", 0)
                        try {
                            UpdateCheckJobService.schedule(app, updateHours.toLong() * 3600_000L)
                        } catch (_: Exception) {
                        }
                    }
                    loadSettings()
                    refreshLibrary()
                    refreshTocList()
                    refreshGlossary()
                    loadGallery(galleryArc, galleryVolume, persist = false)
                    emitToast("Yedek geri yüklendi ($restoredFiles dosya · $restoredCh bölüm)")
                } else {
                    emitToast(res.optString("error", "Yedek geri yüklenemedi"))
                }
            } finally {
                restoringBackup = false
                onFinished()
            }
        }
    }

    fun exportDiagnostics(deviceInfoJson: String, onReady: (String) -> Unit) {
        if (diagnosticsBusy) return
        diagnosticsBusy = true
        viewModelScope.launch {
            val res = bridge.exportDiagnosticsReport(deviceInfoJson)
            diagnosticsBusy = false
            if (res.optBoolean("ok", false)) {
                val text = res.optString("text", "")
                if (text.isNotBlank()) {
                    onReady(text)
                } else {
                    emitToast("Tanılama raporu boş.")
                }
            } else {
                emitToast(res.optString("error", "Tanılama raporu oluşturulamadı"))
            }
        }
    }

    // ---------------- HELPERS ----------------

    private fun parseIntList(arr: JSONArray?, fallback: List<Int>): List<Int> =
        BridgeParser.parseIntList(arr, fallback)

    private fun parseStringList(arr: JSONArray?): List<String> =
        BridgeParser.parseStringList(arr)

    private fun parseResume(o: JSONObject): ResumeInfo = BridgeParser.parseResume(o)

    private fun parseProgress(o: JSONObject): TranslationProgressInfo = BridgeParser.parseProgress(o)

    class Factory(
        private val bridge: PythonBridge,
        private val app: EMTApplication,
    ) : ViewModelProvider.Factory {
        @Suppress("UNCHECKED_CAST")
        override fun <T : ViewModel> create(modelClass: Class<T>): T {
            return EMTViewModel(bridge, app) as T
        }
    }
}
