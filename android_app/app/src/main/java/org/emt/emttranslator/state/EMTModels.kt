package org.emt.emttranslator.state

import org.emt.emttranslator.BuildConfig

data class ResumeInfo(
    val source: String = "syosetu",
    val arc: Int = 10,
    val chapterKey: String = "1",
    val hasHistory: Boolean = false,
    val lastCompletedArc: Int? = null,
    val lastCompletedKey: String? = null,
    val resumeIncomplete: Boolean = false,
    val allCatalogCompleted: Boolean = false,
    val reason: String = "",
)

data class TranslationProgressInfo(
    val isRunning: Boolean = false,
    val status: String = "Hazır",
    val badge: String = "HAZIR",
    val percent: Int = 0,
    val detail: String = "",
    val activeModel: String = "",
    val rangeLabel: String = "",
    val activeSource: String = "",
    val activeArc: Int = 0,
    val activeRange: String = "",
    val outcome: String = "",
    val errorCategory: String = "",
    val errorSummary: String = "",
    val suggestedAction: String = "",
    val cooldownSeconds: Int = 0,
    val sharedQuotaSuspected: Boolean = false,
    val completedChapters: Int = 0,
    val totalChapters: Int = 0,
)

data class TocChapterItem(
    val chapterKey: String,
    val chapterId: String,
    val title: String,
    val originalTitle: String = "",
    val isInterlude: Boolean = false,
    val status: String, // "completed", "partial", "pending"
    val progressPercent: Int,
    val isRead: Boolean,
)

data class LibraryChapterItem(
    val chapterId: String,
    val chapterKey: String,
    val arcNumber: Int,
    val sourceType: String,
    val sourceLabel: String = "",
    val title: String,
    val isComplete: Boolean,
    val isRead: Boolean,
    val readPercent: Int,
    val progressPercent: Int,
    val currentIndex: Int,
    val totalParagraphs: Int,
    val epubPath: String,
    val errorBadge: String = "",
    val isOmnibus: Boolean = false,
    val subtitle: String = "",
    val sizeMb: Double = 0.0,
    val speakerCount: Int = 0,
)

data class ReaderBlock(
    val kind: String, // "text" or "sep"
    val text: String,
    val originalText: String = "",
    val paragraphIndex: Int = 0,
    val speaker: String = "",
    val speakerConfidence: Float = 0f,
    val speakerReason: String = "",
    val speakerStatus: String = "", // "", "suggested", "approved", "rejected"
)

data class ReaderChapterState(
    val chapterId: String = "",
    val chapterKey: String = "",
    val arcNumber: Int = 10,
    val sourceType: String = "syosetu",
    val title: String = "",
    val isRead: Boolean = false,
    val savedBlockIndex: Int = 0,
    val savedProgress: Float = 0f,
    val prevChapterId: String = "",
    val nextChapterId: String = "",
    val epubPath: String = "",
    val speakerCount: Int = 0,
    val showSpeakers: Boolean = true,
    val showOriginal: Boolean = false,
    val blocks: List<ReaderBlock> = emptyList(),
    val isLoading: Boolean = false,
)

data class PartialVolumeInfo(
    val volume: Int,
    val availableCount: Int,
    val missingCount: Int,
)

data class GalleryItem(
    val id: String,
    val volume: String,
    val volumeNumber: Int = 0,
    val caption: String,
    val kind: String = "illustration",
    val thumbUrl: String,
    val fullUrl: String,
    val thumbPath: String,
    val fullPath: String,
)

data class GlossaryEntryItem(
    val src: String,
    val tr: String,
    val category: String,
    val categoryLabel: String = category,
    val isCustom: Boolean,
)

data class GlossaryAuditItem(
    val key: String,
    val currentTr: String,
    val action: String, // "delete" | "fix"
    val suggestedTr: String,
    val reason: String,
    val source: String, // "deterministic" | "ai"
    val selected: Boolean = true,
)

data class GlossaryAuditReportState(
    val totalChecked: Int,
    val cleanCount: Int,
    val aiUsed: Boolean,
    val aiNote: String,
    val items: List<GlossaryAuditItem>,
)

data class MaskedApiKey(
    val index: Int,
    val label: String,
    val requests: Int,
    val dailyLimit: Int,
    val tokens: Int,
    val dailyRequests: Int = requests,
    val dailyTokens: Int = 0,
    val totalRequests: Int = requests,
    val totalTokens: Int = tokens,
    val failedRequests: Int = 0,
    val unknownRequests: Int = 0,
    val isDisabled: Boolean = false,
    val cooldownSeconds: Int = 0,
    val effectiveCooldownSeconds: Int = 0,
    val blockedModelsCount: Int = 0,
    val blockReason: String = "",
    val statusCode: String = "active",
    val statusLabel: String = "Aktif",
)

data class IntervalOption(
    val hours: Int,
    val label: String,
)

data class AppUpdateInfo(
    val latestVersion: String,
    val releaseUrl: String,
    val apkUrl: String,
    val notes: String,
)

data class ProviderOption(
    val id: String,
    val label: String,
    val protocol: String = "openai",
    val defaultRpm: Int = 30,
    val keyHint: String = "sk-...",
    val docsHint: String = "",
    val supportsThinking: Boolean = false,
)

data class SettingsState(
    val version: String = BuildConfig.VERSION_NAME,
    val aiProvider: String = "gemini",
    val aiProviderLabel: String = "Google Gemini",
    val customApiBaseUrl: String = "",
    val providerOptions: List<ProviderOption> = emptyList(),
    val uiTheme: String = "emilia",
    val uiReaderTheme: String = "same",
    val uiReaderFontSize: Int = 16,
    val rpm: Int = 12,
    val updateCheckIntervalHours: Int = 0,
    val updateCheckIntervalLabel: String = "Kapalı",
    val intervalOptions: List<IntervalOption> = emptyList(),
    val apiKeys: List<MaskedApiKey> = emptyList(),
    val models: List<String> = emptyList(),
    val modelMode: String = "quality",
    val autoUpdateModels: Boolean = true,
    val autoTagSpeakers: Boolean = false,
    val includeSpeakersInEpub: Boolean = true,
    val includeBilingualEpub: Boolean = false,
    val advancedQualityMode: Boolean = false,
    val layerCPreSpeaker: Boolean = true,
    val layerCSelectivePolish: Boolean = true,
    val translationThinkingLevel: String = "low",
    val speakerThinkingLevel: String = "low",
    val translationBatchChars: Int = 5000,
    val translationChunkSize: Int = 18,
    val speakerWindowSize: Int = 80,
    val modelTiers: Map<String, String> = emptyMap(),
    val modelRpms: Map<String, Int> = emptyMap(),
    val modelsLastDiscoveredAt: String = "",
    val isLoading: Boolean = false,
)
