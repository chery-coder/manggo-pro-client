package com.manggo.manggo_pro

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import com.manggo.manggo_pro.ime.DemoTranslator
import com.manggo.manggo_pro.ime.RemoteTranslator
import java.util.concurrent.Executors
import kotlin.math.abs

/**
 * Android 全局悬浮翻译小窗（对标 iOS 画中画悬浮翻译）。
 *
 * - 使用 WindowManager TYPE_APPLICATION_OVERLAY 常驻任意 App（微信/浏览器/PDF）上方；
 * - 支持自由拖拽、一键收起为「译」迷你悬浮球、深/浅色自适应；
 * - 译文区使用可滚动多行 ScrollView，长段落完整展示不截断；
 * - 监听剪贴板变化：询问模式下提示用户点「翻译剪贴板」确认，自动模式下即时翻译；
 * - 点击「翻译剪贴板」时短暂获取窗口焦点以兼容 Android 10+ 后台剪贴板限制，读完立即归还焦点。
 */
class FloatingTranslatorService : Service() {

    private var windowManager: WindowManager? = null
    private var clipboardManager: ClipboardManager? = null
    private var layoutParams: WindowManager.LayoutParams? = null
    private var rootView: View? = null

    private var isDark = true
    private var autoTranslate = false
    private var collapsed = false

    private var titleText = "Manggo 悬浮翻译"
    private var sourceText = "复制任意文本后，点下方「翻译剪贴板」"
    private var bodyText = "已开启全局悬浮小窗，可切到微信、浏览器等任意 App 使用"
    private var lastTranslatedText = ""
    private var lastClipSig = ""
    private var selfClipSig = ""
    private var translateSeq = 0

    private var titleView: TextView? = null
    private var sourceView: TextView? = null
    private var bodyView: TextView? = null
    private var copyBtnView: TextView? = null

    private val handler = Handler(Looper.getMainLooper())
    private val ioExecutor = Executors.newSingleThreadExecutor()

    private val clipListener = ClipboardManager.OnPrimaryClipChangedListener {
        handler.post { onClipboardChanged() }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        instance = this
        isRunning = true
        windowManager = getSystemService(Context.WINDOW_SERVICE) as? WindowManager
        clipboardManager = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
        clipboardManager?.addPrimaryClipChangedListener(clipListener)
        lastClipSig = currentClipSignature()
        startForegroundCompat()
        attachOverlay()
        stateListener?.invoke(true)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent != null) {
            when (intent.action) {
                ACTION_STOP -> {
                    stopSelf()
                    return START_NOT_STICKY
                }
                ACTION_UPDATE_OPTIONS -> {
                    isDark = intent.getBooleanExtra(EXTRA_DARK, isDark)
                    autoTranslate = intent.getBooleanExtra(EXTRA_AUTO, autoTranslate)
                    rebuildOverlayView()
                }
                ACTION_UPDATE_TEXT -> {
                    if (intent.hasExtra(EXTRA_DARK)) {
                        isDark = intent.getBooleanExtra(EXTRA_DARK, isDark)
                    }
                    val src = intent.getStringExtra(EXTRA_SOURCE).orEmpty().trim()
                    val dst = intent.getStringExtra(EXTRA_TRANSLATED).orEmpty().trim()
                    if (dst.isNotEmpty()) {
                        titleText = "Manggo 悬浮翻译"
                        sourceText = src.ifEmpty { "点下方按钮翻译最新剪贴板" }
                        bodyText = dst
                        lastTranslatedText = dst
                        lastClipSig = currentClipSignature()
                        updateTexts()
                    }
                }
                else -> {
                    isDark = intent.getBooleanExtra(EXTRA_DARK, isDark)
                    autoTranslate = intent.getBooleanExtra(EXTRA_AUTO, autoTranslate)
                    sourceText = if (autoTranslate) {
                        "自动模式：复制文本后自动翻译"
                    } else {
                        "询问模式：复制后点「翻译剪贴板」"
                    }
                    rebuildOverlayView()
                }
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        clipboardManager?.removePrimaryClipChangedListener(clipListener)
        handler.removeCallbacksAndMessages(null)
        translateSeq += 1
        ioExecutor.shutdownNow()
        removeOverlay()
        isRunning = false
        if (instance === this) {
            instance = null
        }
        stateListener?.invoke(false)
        super.onDestroy()
    }

    // ---------------- 前台通知 ----------------

    private fun startForegroundCompat() {
        val channelId = "manggo_floating_translator"
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
            val ch = NotificationChannel(
                channelId,
                "Manggo 悬浮翻译小窗",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                setShowBadge(false)
            }
            nm?.createNotificationChannel(ch)
        }
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, channelId)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        val notification = builder
            .setContentTitle("Manggo 悬浮翻译运行中")
            .setContentText("切到任意 App 复制文本即可在悬浮窗翻译")
            .setSmallIcon(R.mipmap.ic_launcher)
            .setOngoing(true)
            .build()

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    // ---------------- 悬浮窗装配与 UI ----------------

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun rounded(color: Int, radiusDp: Int, strokeColor: Int? = null): GradientDrawable =
        GradientDrawable().apply {
            setColor(color)
            cornerRadius = dp(radiusDp).toFloat()
            if (strokeColor != null) {
                setStroke(dp(1), strokeColor)
            }
        }

    private fun attachOverlay() {
        val wm = windowManager ?: return
        val type = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
        } else {
            @Suppress("DEPRECATION")
            WindowManager.LayoutParams.TYPE_PHONE
        }
        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            type,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = dp(16)
            y = dp(96)
        }
        layoutParams = params
        val view = buildOverlayContent()
        rootView = view
        runCatching { wm.addView(view, params) }
    }

    private fun removeOverlay() {
        val v = rootView ?: return
        runCatching { windowManager?.removeView(v) }
        rootView = null
    }

    private fun rebuildOverlayView() {
        val wm = windowManager ?: return
        val params = layoutParams ?: return
        removeOverlay()
        val view = buildOverlayContent()
        rootView = view
        runCatching { wm.addView(view, params) }
    }

    private fun buildOverlayContent(): View {
        val bg = if (isDark) Color.parseColor("#F2141416") else Color.parseColor("#FAFFFFFF")
        val border = if (isDark) Color.parseColor("#26EDEDEC") else Color.parseColor("#24171717")
        val accent = if (isDark) Color.parseColor("#E86B25") else Color.parseColor("#C84B09")
        val subColor = if (isDark) Color.parseColor("#A3A3A8") else Color.parseColor("#737373")
        val bodyColor = if (isDark) Color.parseColor("#EDEDEC") else Color.parseColor("#171717")
        val btnBg = if (isDark) Color.parseColor("#232327") else Color.parseColor("#F4F4F5")

        if (collapsed) {
            val bubble = TextView(this).apply {
                text = "译"
                gravity = Gravity.CENTER
                setTextColor(Color.WHITE)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 16f)
                setTypeface(typeface, Typeface.BOLD)
                background = rounded(accent, 24)
                elevation = dp(6).toFloat()
                layoutParams = LinearLayout.LayoutParams(dp(48), dp(48))
            }
            installDragAndTap(bubble) {
                collapsed = false
                rebuildOverlayView()
            }
            return bubble
        }

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = rounded(bg, 16, border)
            elevation = dp(8).toFloat()
            setPadding(dp(14), dp(10), dp(14), dp(12))
            minimumWidth = dp(300)
        }

        // 顶部标题栏（可拖拽）
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val title = TextView(this).apply {
            text = titleText
            setTextColor(accent)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setTypeface(typeface, Typeface.BOLD)
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        titleView = title
        header.addView(title)

        val minBtn = TextView(this).apply {
            text = "—"
            gravity = Gravity.CENTER
            setTextColor(subColor)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            setPadding(dp(10), dp(2), dp(10), dp(2))
            setOnClickListener {
                collapsed = true
                rebuildOverlayView()
            }
        }
        header.addView(minBtn)

        val closeBtn = TextView(this).apply {
            text = "×"
            gravity = Gravity.CENTER
            setTextColor(subColor)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 18f)
            setPadding(dp(8), dp(0), dp(4), dp(0))
            setOnClickListener { stopSelf() }
        }
        header.addView(closeBtn)
        installDragAndTap(header, onTap = null)
        card.addView(header, LinearLayout.LayoutParams(dp(286), LinearLayout.LayoutParams.WRAP_CONTENT))

        // 原文摘要（单行）
        val src = TextView(this).apply {
            text = sourceText.replace('\n', ' ')
            setTextColor(subColor)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            maxLines = 2
            ellipsize = TextUtils.TruncateAt.END
            setPadding(0, dp(4), 0, dp(6))
        }
        sourceView = src
        card.addView(src, LinearLayout.LayoutParams(dp(286), LinearLayout.LayoutParams.WRAP_CONTENT))

        // 完整多行可滚动译文区（绝不截断！）
        val scroll = ScrollView(this).apply {
            isVerticalScrollBarEnabled = true
        }
        val body = TextView(this).apply {
            text = bodyText
            setTextColor(bodyColor)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 15.5f)
            setLineSpacing(dp(3).toFloat(), 1f)
            setTextIsSelectable(false)
        }
        bodyView = body
        scroll.addView(body, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        card.addView(
            scroll,
            LinearLayout.LayoutParams(dp(286), LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                topMargin = dp(2)
                bottomMargin = dp(10)
            }
        )
        // 限制最大高度 180dp，超长内容在框内自由上下滚动
        scroll.addOnLayoutChangeListener { v, _, _, _, _, _, _, _, _ ->
            val maxH = dp(180)
            if (v.height > maxH) {
                val lp = v.layoutParams
                lp.height = maxH
                v.layoutParams = lp
            }
        }

        // 操作栏：翻译剪贴板 + 复制译文
        val actions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val translateBtn = TextView(this).apply {
            text = "▶ 翻译剪贴板"
            gravity = Gravity.CENTER
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setTypeface(typeface, Typeface.BOLD)
            background = rounded(accent, 8)
            setPadding(dp(12), dp(7), dp(12), dp(7))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginEnd = dp(8)
            }
            setOnClickListener { translateClipboardWithFocusFallback() }
        }
        actions.addView(translateBtn)

        val copyBtn = TextView(this).apply {
            text = "复制译文"
            gravity = Gravity.CENTER
            setTextColor(bodyColor)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            background = rounded(btnBg, 8)
            setPadding(dp(12), dp(7), dp(12), dp(7))
            visibility = if (lastTranslatedText.isNotEmpty()) View.VISIBLE else View.GONE
            setOnClickListener { copyCurrentTranslation() }
        }
        copyBtnView = copyBtn
        actions.addView(copyBtn)

        card.addView(actions, LinearLayout.LayoutParams(dp(286), LinearLayout.LayoutParams.WRAP_CONTENT))
        return card
    }

    private fun updateTexts() {
        titleView?.text = titleText
        sourceView?.text = sourceText.replace('\n', ' ')
        bodyView?.text = bodyText
        copyBtnView?.visibility = if (lastTranslatedText.isNotEmpty()) View.VISIBLE else View.GONE
    }

    private fun installDragAndTap(target: View, onTap: (() -> Unit)?) {
        var initX = 0
        var initY = 0
        var downRawX = 0f
        var downRawY = 0f
        var dragged = false

        target.setOnTouchListener { _, event ->
            val params = layoutParams ?: return@setOnTouchListener false
            val wm = windowManager ?: return@setOnTouchListener false
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    initX = params.x
                    initY = params.y
                    downRawX = event.rawX
                    downRawY = event.rawY
                    dragged = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (event.rawX - downRawX).toInt()
                    val dy = (event.rawY - downRawY).toInt()
                    if (abs(dx) > dp(4) || abs(dy) > dp(4)) {
                        dragged = true
                    }
                    params.x = initX + dx
                    params.y = initY + dy
                    runCatching { wm.updateViewLayout(rootView, params) }
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (!dragged) {
                        onTap?.invoke()
                    }
                    true
                }
                else -> false
            }
        }
    }

    // ---------------- 剪贴板监听与翻译 ----------------

    private fun currentClipSignature(): String {
        val cm = clipboardManager ?: return ""
        val desc = cm.primaryClipDescription ?: return ""
        val ts = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) desc.timestamp else 0L
        val mime = if (desc.mimeTypeCount > 0) desc.getMimeType(0) else ""
        return "$ts|$mime"
    }

    private fun onClipboardChanged() {
        val sig = currentClipSignature()
        if (sig.isEmpty() || sig == lastClipSig || sig == selfClipSig) return
        lastClipSig = sig
        if (autoTranslate) {
            translateClipboardWithFocusFallback()
        } else {
            titleText = "检测到新复制内容"
            sourceText = "点击下方「翻译剪贴板」立即翻译"
            bodyText = "不想翻译可直接忽略，或点右上角收起悬浮窗"
            updateTexts()
        }
    }

    /**
     * Android 10+ 仅允许当前获得焦点的窗口读取剪贴板。
     * 点按钮时临时去掉 FLAG_NOT_FOCUSABLE 获取 80ms 窗口焦点读取，再立刻恢复，不影响下层 App 输入。
     */
    private fun translateClipboardWithFocusFallback() {
        val direct = readClipboardText()
        if (direct.isNotEmpty()) {
            runTranslation(direct)
            return
        }
        val wm = windowManager
        val params = layoutParams
        val view = rootView
        if (wm == null || params == null || view == null) {
            showClipboardBlockedHint()
            return
        }
        params.flags = params.flags and WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE.inv()
        runCatching { wm.updateViewLayout(view, params) }
        view.isFocusableInTouchMode = true
        view.requestFocus()
        handler.postDelayed({
            val text = readClipboardText()
            params.flags = params.flags or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
            runCatching { wm.updateViewLayout(view, params) }
            if (text.isNotEmpty()) {
                runTranslation(text)
            } else {
                showClipboardBlockedHint()
            }
        }, 90L)
    }

    private fun readClipboardText(): String {
        val cm = clipboardManager ?: return ""
        return runCatching {
            cm.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString()?.trim().orEmpty()
        }.getOrDefault("")
    }

    private fun showClipboardBlockedHint() {
        titleText = "未读到剪贴板文本"
        sourceText = "请先复制一段文字再试"
        bodyText = "若当前系统限制后台读剪贴板，可切到 Manggo 键盘点顶部「翻译」，或切回 Manggo Pro 顶部横幅一键翻译。"
        updateTexts()
    }

    private fun runTranslation(raw: String) {
        val clipped = if (raw.length > 1500) raw.substring(0, 1500) else raw
        val isZh = hasCJK(clipped)
        val fromCode = if (isZh) "zh" else "en"
        val toCode = if (isZh) "en" else "zh"

        titleText = "翻译中…"
        sourceText = clipped
        bodyText = "正在请求译文…"
        updateTexts()

        translateSeq += 1
        val seq = translateSeq
        ioExecutor.execute {
            val remote = RemoteTranslator.translate(clipped)
            val offline = if (remote == null) DemoTranslator.translate(clipped) else null
            handler.post {
                if (seq != translateSeq) return@post
                val dst = remote ?: offline
                if (dst.isNullOrBlank()) {
                    titleText = "翻译失败"
                    bodyText = "请检查网络后点「翻译剪贴板」重试"
                    updateTexts()
                    return@post
                }
                titleText = if (isZh) "中 → 英 · 悬浮翻译" else "英 → 中 · 悬浮翻译"
                sourceText = clipped
                bodyText = dst
                lastTranslatedText = dst
                updateTexts()
                translatedListener?.invoke(clipped, dst, fromCode, toCode)
            }
        }
    }

    private fun copyCurrentTranslation() {
        if (lastTranslatedText.isEmpty()) return
        val cm = clipboardManager ?: return
        cm.setPrimaryClip(ClipData.newPlainText("Manggo Pro", lastTranslatedText))
        selfClipSig = currentClipSignature()
        lastClipSig = selfClipSig
        titleText = "已复制译文 ✓"
        updateTexts()
    }

    private fun hasCJK(text: String): Boolean =
        text.any { it in '\u4E00'..'\u9FFF' || it in '\u3400'..'\u4DBF' }

    companion object {
        private const val NOTIFICATION_ID = 20261
        const val ACTION_START = "com.manggo.manggo_pro.FLOATING_START"
        const val ACTION_STOP = "com.manggo.manggo_pro.FLOATING_STOP"
        const val ACTION_UPDATE_OPTIONS = "com.manggo.manggo_pro.FLOATING_OPTIONS"
        const val ACTION_UPDATE_TEXT = "com.manggo.manggo_pro.FLOATING_TEXT"

        const val EXTRA_DARK = "isDark"
        const val EXTRA_AUTO = "autoTranslate"
        const val EXTRA_SOURCE = "source"
        const val EXTRA_TRANSLATED = "translated"

        @Volatile
        var isRunning: Boolean = false
            private set

        @Volatile
        private var instance: FloatingTranslatorService? = null

        var stateListener: ((Boolean) -> Unit)? = null
        var translatedListener: ((String, String, String, String) -> Unit)? = null
    }
}
