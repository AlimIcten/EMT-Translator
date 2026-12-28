package org.emt.emttranslator

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.PowerManager
import android.provider.MediaStore
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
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
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Snackbar
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.emt.background.UpdateCheckJobService
import org.emt.emttranslator.bridge.PythonBridge
import org.emt.emttranslator.state.AppUpdateInfo
import org.emt.emttranslator.state.EMTViewModel
import org.emt.emttranslator.ui.components.FloatingPillNavBar
import org.emt.emttranslator.ui.components.MainTab
import org.emt.emttranslator.ui.screens.ChaptersScreen
import org.emt.emttranslator.ui.screens.GalleryFullscreenOverlay
import org.emt.emttranslator.ui.screens.GalleryScreen
import org.emt.emttranslator.ui.screens.GlossaryScreen
import org.emt.emttranslator.ui.screens.LibraryScreen
import org.emt.emttranslator.ui.screens.ReaderScreen
import org.emt.emttranslator.ui.screens.SettingsScreen
import org.emt.emttranslator.ui.screens.TranslateBackgroundArt
import org.emt.emttranslator.ui.screens.TranslateScreen
import org.emt.emttranslator.ui.theme.EMTTheme
import org.emt.emttranslator.ui.theme.LocalEMTColors
import org.emt.emttranslator.ui.theme.PlusJakartaSans
import org.emt.emttranslator.ui.theme.paletteForId
import java.io.File
import java.security.MessageDigest

private sealed interface OverlayRoute {
    data object None : OverlayRoute
    data object Settings : OverlayRoute
    data class Reader(val chapterId: String) : OverlayRoute
    data class GalleryViewer(val startIndex: Int) : OverlayRoute
}

class MainActivity : ComponentActivity() {
    private lateinit var viewModel: EMTViewModel
    private var pendingRestoreFile by mutableStateOf<File?>(null)

    private val notificationPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { /* optional notification permission result */ }

    private val importGlossaryLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument(),
    ) { uri ->
        if (uri != null) {
            lifecycleScope.launch(Dispatchers.IO) {
                try {
                    val maxBytes = 8L * 1024L * 1024L
                    val raw = contentResolver.openInputStream(uri)?.use { inp ->
                        val out = java.io.ByteArrayOutputStream()
                        val buf = ByteArray(65536)
                        var total = 0L
                        while (true) {
                            val n = inp.read(buf)
                            if (n <= 0) break
                            total += n
                            if (total > maxBytes) {
                                throw IllegalArgumentException("Sözlük dosyası 8 MB sınırını aşıyor.")
                            }
                            out.write(buf, 0, n)
                        }
                        out.toString(Charsets.UTF_8.name())
                    } ?: ""
                    withContext(Dispatchers.Main) {
                        if (raw.isNotBlank()) {
                            viewModel.importGlossaryJson(raw)
                        } else {
                            viewModel.showMessage("Seçilen dosya boş.")
                        }
                    }
                } catch (e: IllegalArgumentException) {
                    withContext(Dispatchers.Main) {
                        viewModel.showMessage(e.message ?: "Sözlük dosyası çok büyük.")
                    }
                } catch (_: Exception) {
                    withContext(Dispatchers.Main) {
                        viewModel.showMessage("Sözlük dosyası okunamadı.")
                    }
                }
            }
        }
    }

    private val restoreBackupLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument(),
    ) { uri ->
        if (uri != null) {
            lifecycleScope.launch(Dispatchers.IO) {
                val restoreDir = File(cacheDir, "emt-restore").apply { mkdirs() }
                val dest = File(restoreDir, "restore_incoming_${System.currentTimeMillis()}.zip")
                var handedOff = false
                try {
                    val maxBytes = 128L * 1024L * 1024L
                    val copiedOk = contentResolver.openInputStream(uri)?.use { inp ->
                        dest.outputStream().use { out ->
                            val buf = ByteArray(65536)
                            var total = 0L
                            while (true) {
                                val n = inp.read(buf)
                                if (n <= 0) break
                                total += n
                                if (total > maxBytes) {
                                    throw IllegalArgumentException("Yedek dosyası 128 MB sınırını aşıyor.")
                                }
                                out.write(buf, 0, n)
                            }
                        }
                        true
                    } ?: false
                    if (!copiedOk) {
                        withContext(Dispatchers.Main) { viewModel.showMessage("Yedek dosyası okunamadı.") }
                        return@launch
                    }
                    handedOff = true
                    withContext(Dispatchers.Main) {
                        pendingRestoreFile?.delete()
                        pendingRestoreFile = dest
                    }
                } catch (e: IllegalArgumentException) {
                    withContext(Dispatchers.Main) {
                        viewModel.showMessage(e.message ?: "Yedek dosyası geçersiz.")
                    }
                } catch (_: Exception) {
                    withContext(Dispatchers.Main) { viewModel.showMessage("Yedek dosyası açılamadı.") }
                } finally {
                    if (!handedOff) {
                        dest.delete()
                    }
                }
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as EMTApplication
        val bridge = PythonBridge(app.dataRoot, app.seedRoot) { app.ensurePythonAndSeedsStarted() }
        viewModel = ViewModelProvider(this, EMTViewModel.Factory(bridge, app))[EMTViewModel::class.java]

        // Apply cached theme background synchronously BEFORE first frame so zero flash occurs!
        val initialPalette = paletteForId(viewModel.themeId)
        window.decorView.setBackgroundColor(initialPalette.bg.toArgb())
        val initialBarStyle = if (initialPalette.isLight) {
            SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT)
        } else {
            SystemBarStyle.dark(android.graphics.Color.TRANSPARENT)
        }
        enableEdgeToEdge(statusBarStyle = initialBarStyle, navigationBarStyle = initialBarStyle)

        setContent {
            var overlayType by rememberSaveable { mutableStateOf("none") }
            var overlayReaderId by rememberSaveable { mutableStateOf("") }
            var overlayGalleryIndex by rememberSaveable { mutableIntStateOf(0) }
            val overlay = when (overlayType) {
                "settings" -> OverlayRoute.Settings
                "reader" -> if (overlayReaderId.isNotBlank()) OverlayRoute.Reader(overlayReaderId) else OverlayRoute.None
                "gallery" -> OverlayRoute.GalleryViewer(overlayGalleryIndex)
                else -> OverlayRoute.None
            }
            val updateOverlay: (OverlayRoute) -> Unit = { route ->
                when (route) {
                    OverlayRoute.None -> {
                        overlayType = "none"
                    }
                    OverlayRoute.Settings -> {
                        overlayType = "settings"
                    }
                    is OverlayRoute.Reader -> {
                        overlayReaderId = route.chapterId
                        overlayType = "reader"
                    }
                    is OverlayRoute.GalleryViewer -> {
                        overlayGalleryIndex = route.startIndex
                        overlayType = "gallery"
                    }
                }
            }

            LaunchedEffect(Unit) {
                viewModel.bootstrap()
            }

            LaunchedEffect(overlayType, overlayReaderId, viewModel.isBootstrapped) {
                if (viewModel.isBootstrapped && overlayType == "reader" && overlayReaderId.isNotBlank()) {
                    if (viewModel.reader.chapterId != overlayReaderId && !viewModel.reader.isLoading) {
                        viewModel.openReader(overlayReaderId) { updateOverlay(OverlayRoute.None) }
                    }
                }
                if (viewModel.isBootstrapped && overlayType == "gallery" && viewModel.galleryItems.isEmpty() && !viewModel.galleryLoading) {
                    viewModel.loadGallery(viewModel.galleryArc, viewModel.galleryVolume, persist = false)
                }
            }

            val effectiveThemeId = if (overlay is OverlayRoute.Reader && viewModel.readerThemeId != "same") {
                viewModel.readerThemeId
            } else {
                viewModel.themeId
            }
            val palette = paletteForId(effectiveThemeId)
            val useDarkBars = overlay is OverlayRoute.GalleryViewer || !palette.isLight
            LaunchedEffect(effectiveThemeId, useDarkBars) {
                window.decorView.setBackgroundColor(
                    if (overlay is OverlayRoute.GalleryViewer) android.graphics.Color.BLACK else palette.bg.toArgb()
                )
                val barStyle = if (!useDarkBars) {
                    SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT)
                } else {
                    SystemBarStyle.dark(android.graphics.Color.TRANSPARENT)
                }
                enableEdgeToEdge(statusBarStyle = barStyle, navigationBarStyle = barStyle)
            }

            EMTTheme(themeId = viewModel.themeId) {
                EMTAppShell(
                    vm = viewModel,
                    overlay = overlay,
                    onOverlayChange = updateOverlay,
                    onEnsureNotificationPermission = { ensureNotificationPermission() },
                    onIsNotificationPermissionGranted = { isNotificationPermissionGranted() },
                    onSendTestNotification = { sendTestNotification() },
                    onOpenExternalFile = { path -> openExternalEpub(path) },
                    onShareFile = { path -> shareLocalFile(path) },
                    onSaveImageToGallery = { path, title -> saveImageToGallery(path, title) },
                    onCopyText = { label, text -> copyToClipboard(label, text) },
                    onExportGlossaryJson = { jsonText, count -> exportGlossaryJsonToShare(jsonText, count) },
                    onRequestImportGlossary = { importGlossaryLauncher.launch(arrayOf("application/json", "text/plain", "*/*")) },
                    onScheduleUpdateCheck = { hours -> scheduleUpdateCheckJob(hours) },
                    onRequestBatteryOptimization = { requestIgnoreBatteryOptimization() },
                    onIsBatteryOptimizationExempt = { isBatteryOptimizationExempt() },
                    onInstallApk = { apkPath -> installApkFile(apkPath) },
                    onOpenUrl = { url -> openExternalUrl(url) },
                    onMinimizeApp = { moveTaskToBack(true) },
                    onRequestRestoreBackup = { restoreBackupLauncher.launch(arrayOf("application/zip", "application/octet-stream", "*/*")) },
                    onShareDiagnosticsText = { text -> exportDiagnosticsToShare(text) },
                    deviceInfoJson = buildDeviceInfoJson(),
                )

                pendingRestoreFile?.let { file ->
                    val dc = LocalEMTColors.current
                    AlertDialog(
                        onDismissRequest = {
                            pendingRestoreFile = null
                            file.delete()
                        },
                        containerColor = dc.surface,
                        titleContentColor = dc.text,
                        textContentColor = dc.textSub,
                        title = {
                            Text(
                                text = "Yedekten Geri Yüklensin mi?",
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Bold,
                            )
                        },
                        text = {
                            Text(
                                text = "Seçilen yedek mevcut ayarlarınızı, özel sözlüğünüzü, okuma konumlarınızı ve eşleşen bölüm kayıtlarınızı değiştirecektir. API anahtarlarınız korunur. Devam etmek istiyor musunuz?",
                                fontFamily = PlusJakartaSans,
                                fontSize = 13.sp,
                                lineHeight = 19.sp,
                            )
                        },
                        confirmButton = {
                            TextButton(
                                onClick = {
                                    pendingRestoreFile = null
                                    viewModel.restoreBackup(file.absolutePath) {
                                        file.delete()
                                    }
                                },
                            ) {
                                Text("Geri Yükle", color = dc.danger, fontWeight = FontWeight.SemiBold)
                            }
                        },
                        dismissButton = {
                            TextButton(
                                onClick = {
                                    pendingRestoreFile = null
                                    file.delete()
                                },
                            ) {
                                Text("Vazgeç", color = dc.textSub)
                            }
                        },
                    )
                }
            }
        }
    }

    private fun isNotificationPermissionGranted(): Boolean {
        val manager = getSystemService(android.app.NotificationManager::class.java)
        val systemAllowed = manager?.areNotificationsEnabled() != false
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED && systemAllowed
        } else {
            systemAllowed
        }
    }

    private fun sendTestNotification() {
        if (!isNotificationPermissionGranted()) {
            ensureNotificationPermission()
            viewModel.showMessage("Bildirim izni kapalı; izin verdikten sonra tekrar deneyin.")
            return
        }
        val posted = UpdateCheckJobService.postNewChapterNotification(
            this,
            "EMT Translator · Bildirim Testi",
            "Yeni bölüm ve çeviri tamamlandı bildirimleri bu kanalda çalışıyor.",
        )
        if (posted) {
            viewModel.showMessage("Test bildirimi gönderildi.")
        } else {
            viewModel.showMessage("Bildirim kanalı kapalı görünüyor; sistem bildirim ayarlarını kontrol edin.")
        }
    }

    private fun ensureNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val granted = ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED
            if (!granted) {
                notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
    }

    /**
     * Launch direct ACTION_VIEW (no Intent.createChooser!) so Android's ResolverActivity
     * offers "Always / Just once" ("Her zaman / Yalnızca bir kez") for EPUB reader apps.
     */
    private fun openExternalEpub(path: String) {
        try {
            val f = File(path)
            if (!f.isFile) {
                viewModel.showMessage("EPUB dosyası bulunamadı.")
                return
            }
            val uri = FileProvider.getUriForFile(this, "${packageName}.fileprovider", f)
            val mime = guessMimeType(f.name)
            val viewIntent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, mime)
                clipData = ClipData.newRawUri(f.name, uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            try {
                startActivity(viewIntent)
            } catch (_: ActivityNotFoundException) {
                viewModel.showMessage("Kurulu EPUB okuyucu bulunamadı; paylaşım menüsü açılıyor.")
                shareLocalFile(path)
            }
        } catch (_: Exception) {
            viewModel.showMessage("Dosya açılamadı.")
        }
    }

    private fun shareLocalFile(path: String) {
        try {
            val f = File(path)
            if (!f.isFile) {
                viewModel.showMessage("Paylaşılacak dosya bulunamadı.")
                return
            }
            val uri = FileProvider.getUriForFile(this, "${packageName}.fileprovider", f)
            val mime = guessMimeType(f.name)
            val title = when {
                mime.startsWith("image/") -> "Görseli Paylaş"
                mime == "application/json" -> "Sözlüğü Paylaş"
                mime == "application/zip" -> "Yedeği Paylaş"
                mime == "text/plain" -> "Tanılama Raporunu Paylaş"
                else -> "EPUB Paylaş"
            }
            val intent = Intent(Intent.ACTION_SEND).apply {
                type = mime
                putExtra(Intent.EXTRA_STREAM, uri)
                clipData = ClipData.newRawUri(f.name, uri)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            val chooser = Intent.createChooser(intent, title).apply {
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            startActivity(chooser)
        } catch (_: Exception) {
            viewModel.showMessage("Dosya paylaşılamadı.")
        }
    }

    private fun saveImageToGallery(path: String, title: String) {
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                val f = File(path)
                if (!f.isFile) {
                    withContext(Dispatchers.Main) { viewModel.showMessage("Görsel dosyası bulunamadı.") }
                    return@launch
                }
                val ext = f.extension.lowercase().ifBlank { "jpg" }
                val mime = if (ext == "png") "image/png" else "image/jpeg"
                val safeName = title.replace(Regex("[^a-zA-Z0-9._-]+"), "_").take(50).ifBlank { "ReZero_Illust" }
                val fileName = "${safeName}_${System.currentTimeMillis() % 10000}.$ext"
                val values = ContentValues().apply {
                    put(MediaStore.Images.Media.DISPLAY_NAME, fileName)
                    put(MediaStore.Images.Media.MIME_TYPE, mime)
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        put(MediaStore.Images.Media.RELATIVE_PATH, "${Environment.DIRECTORY_PICTURES}/EMT_Translator")
                        put(MediaStore.Images.Media.IS_PENDING, 1)
                    }
                }
                val uri = contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
                if (uri == null) {
                    withContext(Dispatchers.Main) { viewModel.showMessage("Görsel galeriye kaydedilemedi.") }
                    return@launch
                }
                contentResolver.openOutputStream(uri)?.use { out ->
                    f.inputStream().use { inp -> inp.copyTo(out) }
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    values.clear()
                    values.put(MediaStore.Images.Media.IS_PENDING, 0)
                    contentResolver.update(uri, values, null, null)
                }
                withContext(Dispatchers.Main) {
                    viewModel.showMessage("Görsel Pictures/EMT_Translator klasörüne kaydedildi")
                }
            } catch (_: Exception) {
                withContext(Dispatchers.Main) { viewModel.showMessage("Görsel kaydedilemedi.") }
            }
        }
    }

    private fun exportGlossaryJsonToShare(jsonText: String, count: Int) {
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                val shareDir = File(cacheDir, "emt-share").apply { mkdirs() }
                val out = File(shareDir, "emt_user_glossary.json")
                out.writeText(jsonText, Charsets.UTF_8)
                withContext(Dispatchers.Main) {
                    viewModel.showMessage("$count özel terim dışa aktarılıyor…")
                    shareLocalFile(out.absolutePath)
                }
            } catch (_: Exception) {
                withContext(Dispatchers.Main) { viewModel.showMessage("Sözlük dışa aktarılamadı.") }
            }
        }
    }

    private fun exportDiagnosticsToShare(text: String) {
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                val shareDir = File(cacheDir, "emt-share").apply { mkdirs() }
                val out = File(shareDir, "emt_diagnostics.txt")
                out.writeText(text, Charsets.UTF_8)
                withContext(Dispatchers.Main) {
                    viewModel.showMessage("Tanılama raporu paylaşılıyor…")
                    shareLocalFile(out.absolutePath)
                }
            } catch (_: Exception) {
                withContext(Dispatchers.Main) { viewModel.showMessage("Tanılama raporu paylaşılamadı.") }
            }
        }
    }

    private fun buildDeviceInfoJson(): String = org.json.JSONObject().apply {
        put("app_version", BuildConfig.VERSION_NAME)
        put("version_code", BuildConfig.VERSION_CODE)
        put("android_sdk", Build.VERSION.SDK_INT)
        put("android_release", Build.VERSION.RELEASE)
        put("device", "${Build.MANUFACTURER} ${Build.MODEL}")
        put("abis", Build.SUPPORTED_ABIS.joinToString(", "))
    }.toString()

    private fun copyToClipboard(label: String, text: String) {
        try {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
            cm?.setPrimaryClip(ClipData.newPlainText(label, text))
            viewModel.showMessage("Panoya kopyalandı")
        } catch (_: Exception) {
            viewModel.showMessage("Kopyalanamadı")
        }
    }

    private fun guessMimeType(name: String): String = when {
        name.endsWith(".epub", true) -> "application/epub+zip"
        name.endsWith(".png", true) -> "image/png"
        name.endsWith(".jpg", true) || name.endsWith(".jpeg", true) -> "image/jpeg"
        name.endsWith(".webp", true) -> "image/webp"
        name.endsWith(".json", true) -> "application/json"
        name.endsWith(".zip", true) -> "application/zip"
        name.endsWith(".txt", true) -> "text/plain"
        else -> "*/*"
    }

    private fun scheduleUpdateCheckJob(hours: Int) {
        try {
            UpdateCheckJobService.schedule(this, hours.toLong() * 3600_000L)
        } catch (_: Exception) {
        }
    }

    private fun isBatteryOptimizationExempt(): Boolean {
        return try {
            val pm = getSystemService(PowerManager::class.java)
            pm?.isIgnoringBatteryOptimizations(packageName) == true
        } catch (_: Exception) {
            false
        }
    }

    private fun requestIgnoreBatteryOptimization() {
        try {
            if (isBatteryOptimizationExempt()) {
                viewModel.showMessage("Pil optimizasyonu zaten devre dışı.")
                return
            }
            val intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                data = Uri.parse("package:$packageName")
            }
            startActivity(intent)
        } catch (_: Exception) {
            viewModel.showMessage("Pil ayarları açılamadı.")
        }
    }

    private fun extractSigningDigests(info: android.content.pm.PackageInfo?): Set<String> {
        if (info == null) return emptySet()
        val sigs = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            info.signingInfo?.apkContentsSigners ?: info.signingInfo?.signingCertificateHistory
        } else {
            @Suppress("DEPRECATION")
            info.signatures
        } ?: return emptySet()
        val md = MessageDigest.getInstance("SHA-256")
        return sigs.map { sig ->
            md.digest(sig.toByteArray()).joinToString("") { "%02x".format(it) }
        }.toSet()
    }

    private fun verifyUpdateApkMatchesApp(apkFile: File): String? {
        return try {
            val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                PackageManager.GET_SIGNING_CERTIFICATES
            } else {
                @Suppress("DEPRECATION")
                PackageManager.GET_SIGNATURES
            }
            val archiveInfo = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                packageManager.getPackageArchiveInfo(
                    apkFile.absolutePath,
                    PackageManager.PackageInfoFlags.of(flags.toLong()),
                )
            } else {
                @Suppress("DEPRECATION")
                packageManager.getPackageArchiveInfo(apkFile.absolutePath, flags)
            } ?: return "APK paketi geçersiz veya okunamadı."
            if (archiveInfo.packageName != packageName) {
                return "APK paket kimliği uyuşmuyor (${archiveInfo.packageName})."
            }
            val currentInfo = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                packageManager.getPackageInfo(packageName, PackageManager.PackageInfoFlags.of(flags.toLong()))
            } else {
                @Suppress("DEPRECATION")
                packageManager.getPackageInfo(packageName, flags)
            }
            val archiveVersion = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) archiveInfo.longVersionCode else @Suppress("DEPRECATION") archiveInfo.versionCode.toLong()
            val currentVersion = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) currentInfo.longVersionCode else @Suppress("DEPRECATION") currentInfo.versionCode.toLong()
            if (archiveVersion <= currentVersion) {
                return "İndirilen APK mevcut sürümden daha yeni değil."
            }
            val archiveDigests = extractSigningDigests(archiveInfo)
            val currentDigests = extractSigningDigests(currentInfo)
            if (currentDigests.isEmpty() || archiveDigests.isEmpty()) {
                return "APK imzası doğrulanamadı; kurulum güvenlik nedeniyle engellendi."
            }
            if (archiveDigests.intersect(currentDigests).isEmpty()) {
                return "APK imzası mevcut uygulama ile uyuşmuyor; kurulum engellendi."
            }
            null
        } catch (_: Exception) {
            "APK doğrulaması sırasında hata oluştu; kurulum güvenlik nedeniyle engellendi."
        }
    }

    private fun installApkFile(apkPath: String) {
        try {
            val f = File(apkPath)
            if (!f.isFile) {
                viewModel.showMessage("APK dosyası bulunamadı.")
                return
            }
            val verifyError = verifyUpdateApkMatchesApp(f)
            if (verifyError != null) {
                viewModel.showMessage(verifyError)
                return
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packageManager.canRequestPackageInstalls()) {
                viewModel.showMessage("Bilinmeyen uygulama kurulum iznini açıp tekrar 'İndir ve Kur' deyin.")
                val permIntent = Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:$packageName"),
                )
                startActivity(permIntent)
                return
            }
            val uri = FileProvider.getUriForFile(this, "${packageName}.fileprovider", f)
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(intent)
        } catch (_: Exception) {
            viewModel.showMessage("APK yükleyici açılamadı.")
        }
    }

    private fun openExternalUrl(url: String) {
        try {
            val uri = Uri.parse(url)
            if (uri.scheme?.lowercase() != "https") {
                viewModel.showMessage("Yalnızca güvenli (HTTPS) bağlantılar açılabilir.")
                return
            }
            startActivity(Intent(Intent.ACTION_VIEW, uri))
        } catch (_: Exception) {
            viewModel.showMessage("Bağlantı açılamadı.")
        }
    }
}

@Composable
private fun EMTAppShell(
    vm: EMTViewModel,
    overlay: OverlayRoute,
    onOverlayChange: (OverlayRoute) -> Unit,
    onEnsureNotificationPermission: () -> Unit,
    onIsNotificationPermissionGranted: () -> Boolean,
    onSendTestNotification: () -> Unit,
    onOpenExternalFile: (String) -> Unit,
    onShareFile: (String) -> Unit,
    onSaveImageToGallery: (String, String) -> Unit,
    onCopyText: (String, String) -> Unit,
    onExportGlossaryJson: (String, Int) -> Unit,
    onRequestImportGlossary: () -> Unit,
    onScheduleUpdateCheck: (Int) -> Unit,
    onRequestBatteryOptimization: () -> Unit,
    onIsBatteryOptimizationExempt: () -> Boolean,
    onInstallApk: (String) -> Unit,
    onOpenUrl: (String) -> Unit,
    onMinimizeApp: () -> Unit,
    onRequestRestoreBackup: () -> Unit,
    onShareDiagnosticsText: (String) -> Unit,
    deviceInfoJson: String,
) {
    val c = LocalEMTColors.current
    val scope = rememberCoroutineScope()
    var savedTabIndex by rememberSaveable { mutableIntStateOf(MainTab.TRANSLATE.ordinal) }
    val pagerState = rememberPagerState(initialPage = savedTabIndex.coerceIn(0, MainTab.entries.lastIndex)) { MainTab.entries.size }
    LaunchedEffect(pagerState.currentPage) {
        savedTabIndex = pagerState.currentPage
    }
    val activeTab by remember {
        derivedStateOf { MainTab.entries[pagerState.currentPage.coerceIn(0, MainTab.entries.lastIndex)] }
    }
    val snackbarHostState = remember { SnackbarHostState() }
    val density = LocalDensity.current
    val imeInsets = WindowInsets.ime
    val imeVisible by remember { derivedStateOf { imeInsets.getBottom(density) > 0 } }
    var lastBackPressMs by remember { mutableLongStateOf(0L) }

    LaunchedEffect(activeTab, vm.isBootstrapped) {
        if (vm.isBootstrapped) {
            vm.ensureTabWarm(activeTab.name)
        }
    }

    // Replace queued snackbars immediately instead of stacking 5x repeats!
    LaunchedEffect(Unit) {
        vm.toast.collectLatest { msg ->
            snackbarHostState.currentSnackbarData?.dismiss()
            snackbarHostState.showSnackbar(msg, duration = SnackbarDuration.Short)
        }
    }

    // Hierarchical Back navigation: Overlay -> Translate tab -> Active-translation guard
    BackHandler(enabled = overlay != OverlayRoute.None || activeTab != MainTab.TRANSLATE || vm.progress.isRunning) {
        when {
            overlay != OverlayRoute.None -> onOverlayChange(OverlayRoute.None)
            activeTab != MainTab.TRANSLATE -> scope.launch {
                pagerState.animateScrollToPage(MainTab.TRANSLATE.ordinal)
            }
            vm.progress.isRunning -> {
                val now = System.currentTimeMillis()
                if (now - lastBackPressMs < 2500L) {
                    onMinimizeApp()
                } else {
                    lastBackPressMs = now
                    vm.showMessage("Çeviri sürüyor — arka plana atmak için tekrar Geri'ye basın.")
                }
            }
        }
    }

    val showTranslateArt by remember {
        derivedStateOf {
            overlay == OverlayRoute.None &&
                (pagerState.currentPage + pagerState.currentPageOffsetFraction) < 1.02f
        }
    }

    Box(modifier = Modifier.fillMaxSize().background(c.bg).clipToBounds()) {
        // Anchored in the immutable full-screen root Box behind Scaffold so IME never shifts it,
        // and translated 1:1 horizontally with page 0 (Translate) so it slides glued to the tab.
        if (showTranslateArt) {
            TranslateBackgroundArt(
                themeId = vm.themeId,
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .fillMaxWidth()
                    .navigationBarsPadding()
                    .padding(bottom = 70.dp)
                    .height(380.dp)
                    .graphicsLayer {
                        val pos = pagerState.currentPage + pagerState.currentPageOffsetFraction
                        translationX = -pos * size.width
                    },
            )
        }

        // Keep main Scaffold alive beneath Overlays so Library/Chapters scroll states are NEVER lost!
        Scaffold(
            containerColor = Color.Transparent,
            bottomBar = {
                if (!imeVisible && overlay == OverlayRoute.None) {
                    FloatingPillNavBar(
                        activeTab = activeTab,
                        isTranslating = vm.progress.isRunning,
                        onSelect = { tab ->
                            scope.launch { pagerState.animateScrollToPage(tab.ordinal) }
                        },
                    )
                }
            },
        ) { innerPadding ->
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .statusBarsPadding()
                    .imePadding()
                    .padding(bottom = innerPadding.calculateBottomPadding()),
            ) {
                // Global subtle active-translation indicator when browsing other tabs
                if (vm.progress.isRunning && activeTab != MainTab.TRANSLATE) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(c.surface)
                            .clickable {
                                scope.launch { pagerState.animateScrollToPage(MainTab.TRANSLATE.ordinal) }
                            }
                            .padding(horizontal = 20.dp, vertical = 8.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "Çeviri sürüyor · ${vm.progress.detail.ifBlank { vm.progress.status }}",
                                color = c.text,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Medium,
                                fontSize = 12.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f),
                            )
                            Text(
                                text = "%${vm.progress.percent}",
                                color = c.accent,
                                fontFamily = PlusJakartaSans,
                                fontWeight = FontWeight.Bold,
                                fontSize = 12.sp,
                                modifier = Modifier.padding(start = 8.dp),
                            )
                        }
                        Spacer(Modifier.height(4.dp))
                        LinearProgressIndicator(
                            progress = { (vm.progress.percent / 100f).coerceIn(0f, 1f) },
                            modifier = Modifier.fillMaxWidth().height(3.dp).clip(RoundedCornerShape(2.dp)),
                            color = c.accent,
                            trackColor = c.surfaceAlt,
                            drawStopIndicator = {},
                        )
                    }
                }

                HorizontalPager(
                    state = pagerState,
                    beyondViewportPageCount = if (vm.isBootstrapped) 1 else 0,
                    userScrollEnabled = overlay == OverlayRoute.None,
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                ) { page ->
                    when (MainTab.entries[page]) {
                        MainTab.TRANSLATE -> TranslateScreen(
                            vm = vm,
                            onOpenSettings = { onOverlayChange(OverlayRoute.Settings) },
                            onStartTranslationRequested = {
                                onEnsureNotificationPermission()
                                vm.startTranslation()
                            },
                            onCopyText = onCopyText,
                        )
                        MainTab.CHAPTERS -> ChaptersScreen(
                            vm = vm,
                            onOpenSettings = { onOverlayChange(OverlayRoute.Settings) },
                            onOpenExternalFile = onOpenExternalFile,
                            onOpenReader = { id ->
                                vm.openReader(id) { onOverlayChange(OverlayRoute.None) }
                                onOverlayChange(OverlayRoute.Reader(id))
                            },
                            onStartChapterQuick = { source, arc, key ->
                                onEnsureNotificationPermission()
                                if (vm.startTranslation(source, arc, key)) {
                                    scope.launch { pagerState.animateScrollToPage(MainTab.TRANSLATE.ordinal) }
                                }
                            },
                            onNavigateToTranslate = {
                                scope.launch { pagerState.animateScrollToPage(MainTab.TRANSLATE.ordinal) }
                            },
                        )
                        MainTab.LIBRARY -> LibraryScreen(
                            vm = vm,
                            onOpenSettings = { onOverlayChange(OverlayRoute.Settings) },
                            onOpenExternalFile = onOpenExternalFile,
                            onOpenReader = { id ->
                                vm.openReader(id) { onOverlayChange(OverlayRoute.None) }
                                onOverlayChange(OverlayRoute.Reader(id))
                            },
                            onShareFile = onShareFile,
                            onResumeInTranslate = { source, arc, key ->
                                vm.prepareChapterForTranslation(source, arc, key)
                                scope.launch { pagerState.animateScrollToPage(MainTab.TRANSLATE.ordinal) }
                            },
                        )
                        MainTab.GALLERY -> GalleryScreen(
                            vm = vm,
                            onOpenSettings = { onOverlayChange(OverlayRoute.Settings) },
                            onOpenFullscreen = { idx -> onOverlayChange(OverlayRoute.GalleryViewer(idx)) },
                        )
                        MainTab.GLOSSARY -> GlossaryScreen(
                            vm = vm,
                            onOpenSettings = { onOverlayChange(OverlayRoute.Settings) },
                            onExportJson = onExportGlossaryJson,
                            onImportJsonRequested = onRequestImportGlossary,
                        )
                    }
                }
            }
        }

        // Overlays layered on top so underlying Pager & LazyColumn scroll positions persist
        when (overlay) {
            OverlayRoute.None -> Unit
            OverlayRoute.Settings -> SettingsScreen(
                vm = vm,
                onBack = { onOverlayChange(OverlayRoute.None) },
                onScheduleUpdateCheck = onScheduleUpdateCheck,
                onRequestBatteryOptimization = onRequestBatteryOptimization,
                onIsBatteryOptimizationExempt = onIsBatteryOptimizationExempt,
                onEnsureNotificationPermission = onEnsureNotificationPermission,
                onIsNotificationPermissionGranted = onIsNotificationPermissionGranted,
                onSendTestNotification = onSendTestNotification,
                onOpenUrl = onOpenUrl,
                onShareFile = onShareFile,
                onRequestRestoreBackup = onRequestRestoreBackup,
                onShareDiagnosticsText = onShareDiagnosticsText,
                deviceInfoJson = deviceInfoJson,
            )
            is OverlayRoute.Reader -> ReaderScreen(
                vm = vm,
                onBack = { onOverlayChange(OverlayRoute.None) },
                onOpenExternalFile = onOpenExternalFile,
            )
            is OverlayRoute.GalleryViewer -> GalleryFullscreenOverlay(
                vm = vm,
                startIndex = overlay.startIndex,
                onDismiss = { onOverlayChange(OverlayRoute.None) },
                onSaveImage = onSaveImageToGallery,
                onShareFile = onShareFile,
            )
        }

        // App Update confirmation modal (in-app SHA-256 download & install + browser fallback)
        vm.pendingAppUpdate?.let { upd ->
            AppUpdateDialog(
                info = upd,
                currentVersion = vm.version,
                isDownloading = vm.updateDownloading,
                downloadPercent = vm.updateDownloadPercent,
                downloadDetail = vm.updateDownloadDetail,
                onDownloadAndInstall = {
                    vm.downloadAndInstallAppUpdate { apkPath, _ ->
                        onInstallApk(apkPath)
                    }
                },
                onOpenRelease = {
                    vm.dismissPendingAppUpdate(skipVersion = false)
                    onOpenUrl(upd.releaseUrl)
                },
                onSkipVersion = { vm.dismissPendingAppUpdate(skipVersion = true) },
                onLater = { vm.dismissPendingAppUpdate(skipVersion = false) },
            )
        }

        // Matte themed topmost SnackbarHost (never glaring white on dark themes!)
        SnackbarHost(
            hostState = snackbarHostState,
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .imePadding()
                .navigationBarsPadding()
                .padding(horizontal = 16.dp)
                .padding(
                    bottom = when {
                        overlay is OverlayRoute.GalleryViewer -> 72.dp
                        overlay == OverlayRoute.None && !imeVisible -> 74.dp
                        else -> 12.dp
                    },
                ),
        ) { data ->
            Snackbar(
                snackbarData = data,
                containerColor = c.snackbarBg,
                contentColor = c.snackbarOn,
                shape = RoundedCornerShape(14.dp),
            )
        }
    }
}

@Composable
private fun AppUpdateDialog(
    info: AppUpdateInfo,
    currentVersion: String,
    isDownloading: Boolean,
    downloadPercent: Int,
    downloadDetail: String,
    onDownloadAndInstall: () -> Unit,
    onOpenRelease: () -> Unit,
    onSkipVersion: () -> Unit,
    onLater: () -> Unit,
) {
    val c = LocalEMTColors.current
    AlertDialog(
        onDismissRequest = { if (!isDownloading) onLater() },
        containerColor = c.surface,
        titleContentColor = c.text,
        textContentColor = c.textSub,
        title = {
            Column {
                Text(
                    text = "Yeni Sürüm Mevcut: v${info.latestVersion}",
                    fontFamily = PlusJakartaSans,
                    fontWeight = FontWeight.Bold,
                    fontSize = 17.sp,
                )
                Text(
                    text = "Mevcut sürüm: v$currentVersion",
                    color = c.textMuted,
                    fontFamily = PlusJakartaSans,
                    fontSize = 12.sp,
                )
            }
        },
        text = {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .verticalScroll(rememberScrollState()),
            ) {
                Text(
                    text = info.notes.ifBlank { "GitHub Releases üzerinde yeni sürüm yayınlandı." },
                    color = c.textSub,
                    fontFamily = PlusJakartaSans,
                    fontSize = 13.sp,
                    lineHeight = 19.sp,
                )
                if (isDownloading) {
                    Spacer(Modifier.height(14.dp))
                    LinearProgressIndicator(
                        progress = { (downloadPercent / 100f).coerceIn(0f, 1f) },
                        modifier = Modifier.fillMaxWidth().height(4.dp).clip(RoundedCornerShape(2.dp)),
                        color = c.accent,
                        trackColor = c.divider,
                        drawStopIndicator = {},
                    )
                    Spacer(Modifier.height(6.dp))
                    Text(
                        text = downloadDetail.ifBlank { "İndiriliyor…" },
                        color = c.accent,
                        fontFamily = PlusJakartaSans,
                        fontWeight = FontWeight.Medium,
                        fontSize = 12.sp,
                    )
                }
            }
        },
        confirmButton = {
            if (info.apkUrl.isNotBlank()) {
                TextButton(
                    enabled = !isDownloading,
                    onClick = onDownloadAndInstall,
                ) {
                    Text(
                        text = if (isDownloading) "İndiriliyor…" else "İndir ve Kur",
                        color = if (isDownloading) c.textMuted else c.accent,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
            } else {
                TextButton(onClick = onOpenRelease) {
                    Text("Tarayıcıda Aç", color = c.accent, fontWeight = FontWeight.SemiBold)
                }
            }
        },
        dismissButton = {
            Row(horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                if (info.apkUrl.isNotBlank()) {
                    TextButton(enabled = !isDownloading, onClick = onOpenRelease) {
                        Text("Tarayıcı", color = c.textSub)
                    }
                }
                TextButton(enabled = !isDownloading, onClick = onSkipVersion) {
                    Text("Atla", color = c.textMuted)
                }
                TextButton(enabled = !isDownloading, onClick = onLater) {
                    Text("Sonra", color = c.textSub)
                }
            }
        },
    )
}
