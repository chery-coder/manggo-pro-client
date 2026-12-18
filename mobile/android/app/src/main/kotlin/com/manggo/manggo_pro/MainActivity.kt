package com.manggo.manggo_pro

import android.Manifest
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.view.inputmethod.InputMethodManager
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.security.MessageDigest
import java.util.Locale

class MainActivity : FlutterActivity() {

    private var platformChannel: MethodChannel? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var pendingSpeak: Pair<String, String>? = null

    // 剪贴板轻探测（单调递增版本号）
    private var clipboardManager: ClipboardManager? = null
    private var clipboardChangeCount = 0
    private var lastClipTimestamp = -1L
    private var lastClipHash = 0
    private val clipListener = ClipboardManager.OnPrimaryClipChangedListener {
        clipboardChangeCount += 1
    }

    // 系统语音识别
    private var speechRecognizer: SpeechRecognizer? = null
    private var speechListening = false
    private var pendingSpeechLang: String? = null
    private var pendingSpeechResult: MethodChannel.Result? = null

    /** 安装包哈希要读整个文件（几十 MB），不能占主线程 */
    private val ioExecutor = java.util.concurrent.Executors.newSingleThreadExecutor()

    private fun sha256Of(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(64 * 1024)
            while (true) {
                val n = input.read(buf)
                if (n <= 0) break
                md.update(buf, 0, n)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)

        clipboardManager = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
        clipboardManager?.addPrimaryClipChangedListener(clipListener)

        val channel = MethodChannel(flutterEngine.dartExecutor.binaryMessenger, CHANNEL)
        platformChannel = channel
        channel.setMethodCallHandler { call, result -> handle(call, result) }

        // 旧通道，保留兼容
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, LEGACY_CHANNEL)
            .setMethodCallHandler { call, result -> handle(call, result) }

        FloatingTranslatorService.stateListener = { active ->
            runOnUiThread {
                platformChannel?.invokeMethod("onPipState", mapOf("active" to active))
            }
        }
        FloatingTranslatorService.translatedListener = { src, dst, fromCode, toCode ->
            runOnUiThread {
                platformChannel?.invokeMethod(
                    "onPipTranslated",
                    mapOf("src" to src, "dst" to dst, "from" to fromCode, "to" to toCode)
                )
            }
        }
    }

    private fun handle(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "openImeSettings" -> {
                startActivity(Intent(Settings.ACTION_INPUT_METHOD_SETTINGS))
                result.success(true)
            }

            "openAppSettings" -> {
                startActivity(
                    Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS)
                        .setData(Uri.parse("package:$packageName"))
                )
                result.success(true)
            }

            "isKeyboardEnabled" -> {
                val imm = getSystemService(INPUT_METHOD_SERVICE) as? InputMethodManager
                val enabled = imm?.enabledInputMethodList?.any { it.packageName == packageName } ?: false
                result.success(enabled)
            }

            "getStorageDir" -> {
                result.success(filesDir.absolutePath)
            }

            "showImePicker" -> {
                val imm = getSystemService(INPUT_METHOD_SERVICE) as? InputMethodManager
                imm?.showInputMethodPicker()
                result.success(imm != null)
            }

            // ---- 剪贴板轻探测 ----

            "peekClipboard" -> {
                val cm = clipboardManager
                val desc = cm?.primaryClipDescription
                val hasStrings = cm?.hasPrimaryClip() == true && desc != null && (
                    desc.hasMimeType(ClipDescription.MIMETYPE_TEXT_PLAIN) ||
                        desc.hasMimeType(ClipDescription.MIMETYPE_TEXT_HTML)
                    )
                if (hasStrings && desc != null) {
                    val ts = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) desc.timestamp else 0L
                    val textHash = runCatching {
                        cm?.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString()?.hashCode() ?: 0
                    }.getOrDefault(0)
                    if (ts != lastClipTimestamp || textHash != lastClipHash) {
                        if (lastClipTimestamp != -1L || lastClipHash != 0) {
                            clipboardChangeCount += 1
                        }
                        lastClipTimestamp = ts
                        lastClipHash = textHash
                    }
                }
                result.success(
                    mapOf(
                        "changeCount" to clipboardChangeCount,
                        "hasStrings" to hasStrings
                    )
                )
            }

            // ---- 全局悬浮翻译小窗（对应 iOS 画中画通道） ----

            "pipIsSupported" -> {
                result.success(true)
            }

            "pipIsActive" -> {
                result.success(FloatingTranslatorService.isRunning)
            }

            "pipStart" -> {
                val isDark = call.argument<Boolean>("isDark") ?: true
                val autoTranslate = call.argument<Boolean>("autoTranslate") ?: false
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M && !Settings.canDrawOverlays(this)) {
                    val intent = Intent(
                        Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                        Uri.parse("package:$packageName")
                    )
                    runCatching { startActivity(intent) }
                    result.success(
                        mapOf(
                            "ok" to false,
                            "error" to "请先在系统设置中授予「悬浮窗权限」，返回后再点击开启"
                        )
                    )
                } else {
                    val intent = Intent(this, FloatingTranslatorService::class.java).apply {
                        action = FloatingTranslatorService.ACTION_START
                        putExtra(FloatingTranslatorService.EXTRA_DARK, isDark)
                        putExtra(FloatingTranslatorService.EXTRA_AUTO, autoTranslate)
                    }
                    try {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                            startForegroundService(intent)
                        } else {
                            startService(intent)
                        }
                        result.success(mapOf("ok" to true, "active" to true))
                    } catch (e: Exception) {
                        result.success(
                            mapOf(
                                "ok" to false,
                                "error" to "启动悬浮翻译小窗失败：${e.message ?: e.javaClass.simpleName}"
                            )
                        )
                    }
                }
            }

            "pipStop" -> {
                val intent = Intent(this, FloatingTranslatorService::class.java).apply {
                    action = FloatingTranslatorService.ACTION_STOP
                }
                runCatching { stopService(intent) }
                result.success(true)
            }

            "pipUpdateText" -> {
                if (FloatingTranslatorService.isRunning) {
                    val intent = Intent(this, FloatingTranslatorService::class.java).apply {
                        action = FloatingTranslatorService.ACTION_UPDATE_TEXT
                        putExtra(FloatingTranslatorService.EXTRA_SOURCE, call.argument<String>("source").orEmpty())
                        putExtra(FloatingTranslatorService.EXTRA_TRANSLATED, call.argument<String>("translated").orEmpty())
                        call.argument<Boolean>("isDark")?.let {
                            putExtra(FloatingTranslatorService.EXTRA_DARK, it)
                        }
                    }
                    runCatching { startService(intent) }
                }
                result.success(true)
            }

            "pipUpdateOptions" -> {
                if (FloatingTranslatorService.isRunning) {
                    val intent = Intent(this, FloatingTranslatorService::class.java).apply {
                        action = FloatingTranslatorService.ACTION_UPDATE_OPTIONS
                        putExtra(FloatingTranslatorService.EXTRA_DARK, call.argument<Boolean>("isDark") ?: true)
                        putExtra(FloatingTranslatorService.EXTRA_AUTO, call.argument<Boolean>("autoTranslate") ?: false)
                    }
                    runCatching { startService(intent) }
                }
                result.success(true)
            }

            // ---- 系统语音识别 ----

            "startSpeechRecognition" -> {
                val lang = call.argument<String>("lang").orEmpty().ifEmpty { "zh-CN" }
                startSpeechRecognition(lang, result)
            }

            "stopSpeechRecognition" -> {
                stopSpeechRecognitionInternal()
                result.success(true)
            }

            // ---- 语音播报与系统分享 ----

            "speak" -> {
                val text = call.argument<String>("text").orEmpty()
                val lang = call.argument<String>("lang").orEmpty()
                if (text.isEmpty()) {
                    result.success(false)
                } else {
                    ensureTts()
                    if (ttsReady) {
                        doSpeak(text, lang)
                    } else {
                        pendingSpeak = text to lang
                    }
                    result.success(true)
                }
            }

            "stopSpeak" -> {
                tts?.stop()
                result.success(true)
            }

            "share" -> {
                val text = call.argument<String>("text").orEmpty()
                val subject = call.argument<String>("subject").orEmpty()
                if (text.isEmpty()) {
                    result.success(false)
                } else {
                    val send = Intent(Intent.ACTION_SEND).apply {
                        type = "text/plain"
                        putExtra(Intent.EXTRA_TEXT, text)
                        if (subject.isNotEmpty()) putExtra(Intent.EXTRA_SUBJECT, subject)
                    }
                    startActivity(Intent.createChooser(send, "分享"))
                    result.success(true)
                }
            }

            // ---- 在线更新 ----

            "appVersion" -> {
                val info = packageManager.getPackageInfo(packageName, 0)
                val code = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                    info.longVersionCode.toInt()
                } else {
                    @Suppress("DEPRECATION")
                    info.versionCode
                }
                result.success(
                    mapOf(
                        "versionCode" to code,
                        "versionName" to (info.versionName ?: "")
                    )
                )
            }

            "sha256" -> {
                val path = call.argument<String>("path").orEmpty()
                ioExecutor.execute {
                    val digest = runCatching { sha256Of(File(path)) }.getOrNull()
                    runOnUiThread { result.success(digest) }
                }
            }

            "canInstallPackages" -> {
                val ok = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    packageManager.canRequestPackageInstalls()
                } else {
                    true
                }
                result.success(ok)
            }

            "openInstallPermission" -> {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    startActivity(
                        Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES)
                            .setData(Uri.parse("package:$packageName"))
                    )
                }
                result.success(true)
            }

            "installApk" -> {
                val path = call.argument<String>("path").orEmpty()
                val src = File(path)
                if (!src.exists() || src.length() == 0L) {
                    result.error("NO_FILE", "安装包不存在或为空：$path", null)
                } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
                    !packageManager.canRequestPackageInstalls()
                ) {
                    result.success("need_permission")
                } else {
                    try {
                        val dir = File(cacheDir, "updates").apply { mkdirs() }
                        val dst = File(dir, "update.apk")
                        src.copyTo(dst, overwrite = true)

                        val uri = FileProvider.getUriForFile(
                            this, "$packageName.fileprovider", dst
                        )
                        startActivity(
                            Intent(Intent.ACTION_VIEW).apply {
                                setDataAndType(
                                    uri, "application/vnd.android.package-archive"
                                )
                                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                            }
                        )
                        result.success("ok")
                    } catch (e: Exception) {
                        result.success("err:${e.javaClass.simpleName}: ${e.message}")
                    }
                }
            }

            else -> result.notImplemented()
        }
    }

    // ---------------- 系统语音识别实现 ----------------

    private fun startSpeechRecognition(lang: String, result: MethodChannel.Result) {
        if (!SpeechRecognizer.isRecognitionAvailable(this)) {
            result.success(
                mapOf(
                    "ok" to false,
                    "code" to "unavailable",
                    "error" to "当前设备未安装系统语音识别服务"
                )
            )
            return
        }
        val granted = ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        if (!granted) {
            pendingSpeechLang = lang
            pendingSpeechResult = result
            ActivityCompat.requestPermissions(
                this,
                arrayOf(Manifest.permission.RECORD_AUDIO),
                REQ_RECORD_AUDIO
            )
            return
        }
        beginSpeechListening(lang, result)
    }

    private fun beginSpeechListening(lang: String, result: MethodChannel.Result) {
        stopSpeechRecognitionInternal()
        val recognizer = SpeechRecognizer.createSpeechRecognizer(this)
        speechRecognizer = recognizer
        recognizer.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) {
                speechListening = true
                platformChannel?.invokeMethod("onSpeechState", mapOf("listening" to true))
            }

            override fun onBeginningOfSpeech() {}
            override fun onRmsChanged(rmsdB: Float) {}
            override fun onBufferReceived(buffer: ByteArray?) {}
            override fun onEndOfSpeech() {}

            override fun onError(error: Int) {
                speechListening = false
                val msg = when (error) {
                    SpeechRecognizer.ERROR_NO_MATCH -> "未听清语音内容，请重试"
                    SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "未检测到说话声音"
                    SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "语音识别网络异常"
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "请授予麦克风权限"
                    else -> "语音识别失败（$error）"
                }
                platformChannel?.invokeMethod(
                    "onSpeechState",
                    mapOf("listening" to false, "error" to msg)
                )
            }

            override fun onResults(results: Bundle?) {
                val list = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                val text = list?.firstOrNull().orEmpty().trim()
                if (text.isNotEmpty()) {
                    platformChannel?.invokeMethod(
                        "onSpeechResult",
                        mapOf("text" to text, "isFinal" to true)
                    )
                }
                speechListening = false
                platformChannel?.invokeMethod("onSpeechState", mapOf("listening" to false))
            }

            override fun onPartialResults(partialResults: Bundle?) {
                val list = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                val text = list?.firstOrNull().orEmpty().trim()
                if (text.isNotEmpty()) {
                    platformChannel?.invokeMethod(
                        "onSpeechResult",
                        mapOf("text" to text, "isFinal" to false)
                    )
                }
            }

            override fun onEvent(eventType: Int, params: Bundle?) {}
        })

        val localeTag = when {
            lang.startsWith("zh", ignoreCase = true) -> "zh-CN"
            lang.startsWith("en", ignoreCase = true) -> "en-US"
            else -> lang
        }
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, localeTag)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
        }
        try {
            recognizer.startListening(intent)
            speechListening = true
            result.success(mapOf("ok" to true))
        } catch (e: Exception) {
            stopSpeechRecognitionInternal()
            result.success(
                mapOf(
                    "ok" to false,
                    "code" to "start_failed",
                    "error" to "启动语音识别失败：${e.message ?: e.javaClass.simpleName}"
                )
            )
        }
    }

    private fun stopSpeechRecognitionInternal() {
        speechListening = false
        runCatching { speechRecognizer?.stopListening() }
        runCatching { speechRecognizer?.destroy() }
        speechRecognizer = null
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_RECORD_AUDIO) {
            val cb = pendingSpeechResult
            val lang = pendingSpeechLang ?: "zh-CN"
            pendingSpeechResult = null
            pendingSpeechLang = null
            if (cb != null) {
                val granted = grantResults.isNotEmpty() &&
                    grantResults[0] == PackageManager.PERMISSION_GRANTED
                if (granted) {
                    beginSpeechListening(lang, cb)
                } else {
                    cb.success(
                        mapOf(
                            "ok" to false,
                            "code" to "denied",
                            "error" to "未授予麦克风权限，无法使用语音输入"
                        )
                    )
                }
            }
        }
    }

    // ---------------- TTS ----------------

    private fun ensureTts() {
        if (tts != null) return
        tts = TextToSpeech(applicationContext) { status ->
            ttsReady = status == TextToSpeech.SUCCESS
            val pending = pendingSpeak
            if (ttsReady && pending != null) {
                pendingSpeak = null
                doSpeak(pending.first, pending.second)
            }
        }
    }

    private fun doSpeak(text: String, lang: String) {
        val engine = tts ?: return
        val tag = lang.ifEmpty { "en" }
        engine.setLanguage(Locale.forLanguageTag(tag))
        engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, "manggo")
    }

    override fun onDestroy() {
        clipboardManager?.removePrimaryClipChangedListener(clipListener)
        FloatingTranslatorService.stateListener = null
        FloatingTranslatorService.translatedListener = null
        stopSpeechRecognitionInternal()
        tts?.stop()
        tts?.shutdown()
        tts = null
        ttsReady = false
        ioExecutor.shutdownNow()
        super.onDestroy()
    }

    companion object {
        private const val CHANNEL = "manggo/platform"
        private const val LEGACY_CHANNEL = "manggo/ime"
        private const val REQ_RECORD_AUDIO = 3001
    }
}
