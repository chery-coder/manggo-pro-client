package com.manggo.manggo_pro.ime

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.inputmethodservice.InputMethodService
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.TextView
import java.util.concurrent.Executors

/**
 * Manggo 翻译输入法（Android 端，与 iOS KeyboardViewController 功能对齐）。
 *
 * 能力清单：
 * 1. 中英文双语输入（内置 446 音节 / 3,755 常用字离线拼音 + 361 高频词组 + Google 云端整句补全）+ 123 数字符号布局；
 * 2. 深/浅色主题自动跟随系统，所有功能键（⇧ / ⌫ / 123 / 中/英 / 🌐 / ↵）统一使用中性键帽色（无绿色底色）；
 * 3. 非拼写状态下连按三次空格原地翻译并替换当前行（兼容双击空格句号快捷键）；
 * 4. 任意 App 内感知外部剪贴板新内容，顶部提示「检测到剪贴板有新内容 · 翻译 / ×」，可原地译文并一键「填入 / 复制」。
 */
class ManggoImeService : InputMethodService() {

    private data class Palette(
        val bg: Int,
        val key: Int,
        val text: Int,
        val subText: Int,
        val barBg: Int,
        val sep: Int,
        val shiftActiveBg: Int,
        val shiftActiveText: Int,
        val accentText: Int,
        val pillBg: Int
    )

    private var zhMode = true
    private var symbolMode = false
    private var shiftOn = false
    private var isDark = false

    private var composingPinyin = ""
    private var candidates: List<PinyinEngine.Candidate> = emptyList()
    private var cloudQuerySeq = 0

    private var spaceTaps = 0
    private var lastSpaceAt = 0L
    private var translating = false
    private var translateToken = 0

    // 剪贴板提示条状态
    private var clipboardPromptVisible = false
    private var clipboardTranslated: String? = null
    private var clipboardTranslating = false
    private var lastClipboardSig = ""
    private var selfWrittenClipSig = ""

    private var spaceKey: TextView? = null
    private var topBarContainer: LinearLayout? = null
    private var rootContainer: LinearLayout? = null
    private var clipboardManager: ClipboardManager? = null

    private val ioExecutor = Executors.newSingleThreadExecutor()
    private val cloudExecutor = Executors.newSingleThreadExecutor()
    private val handler = Handler(Looper.getMainLooper())
    private val resetSpaceTaps = Runnable { spaceTaps = 0 }

    private val clipListener = ClipboardManager.OnPrimaryClipChangedListener {
        handler.post { checkClipboardChanged() }
    }

    override fun onCreate() {
        super.onCreate()
        val prefs = getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
        zhMode = prefs.getBoolean(KEY_ZH_MODE, true)
        clipboardManager = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
        clipboardManager?.addPrimaryClipChangedListener(clipListener)
        lastClipboardSig = currentClipboardSignature()
    }

    override fun onCreateInputView(): View {
        isDark = detectDarkMode()
        return buildKeyboard()
    }

    override fun onEvaluateInputViewShown(): Boolean = true

    override fun onStartInputView(info: EditorInfo?, restarting: Boolean) {
        super.onStartInputView(info, restarting)
        val darkNow = detectDarkMode()
        spaceTaps = 0
        translating = false
        composingPinyin = ""
        candidates = emptyList()
        handler.removeCallbacks(resetSpaceTaps)

        if (darkNow != isDark || rootContainer == null) {
            isDark = darkNow
            setInputView(buildKeyboard())
        }
        checkClipboardChanged()
        setStatus(STATUS_IDLE)
        renderTopBar()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        val darkNow = (newConfig.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
        if (darkNow != isDark) {
            isDark = darkNow
            setInputView(buildKeyboard())
            renderTopBar()
        }
    }

    override fun onDestroy() {
        clipboardManager?.removePrimaryClipChangedListener(clipListener)
        handler.removeCallbacksAndMessages(null)
        translateToken += 1
        cloudQuerySeq += 1
        ioExecutor.shutdownNow()
        cloudExecutor.shutdownNow()
        super.onDestroy()
    }

    // ---------------- 配色与尺寸 ----------------

    private fun detectDarkMode(): Boolean {
        val mode = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK
        return mode == Configuration.UI_MODE_NIGHT_YES
    }

    private fun palette(): Palette = if (isDark) {
        Palette(
            bg = Color.parseColor("#1B1C1E"),
            key = Color.parseColor("#3A3B3F"),
            text = Color.parseColor("#F2F4F7"),
            subText = Color.parseColor("#9AA0AA"),
            barBg = Color.parseColor("#232529"),
            sep = Color.parseColor("#2E3137"),
            shiftActiveBg = Color.parseColor("#E5E7EB"),
            shiftActiveText = Color.parseColor("#1B1C1E"),
            accentText = Color.parseColor("#2ECC71"),
            pillBg = Color.parseColor("#2E3035")
        )
    } else {
        Palette(
            bg = Color.parseColor("#D8DBE1"),
            key = Color.parseColor("#FFFFFF"),
            text = Color.parseColor("#1C1F24"),
            subText = Color.parseColor("#5E6672"),
            barBg = Color.parseColor("#E5E7EC"),
            sep = Color.parseColor("#C8CDD6"),
            shiftActiveBg = Color.parseColor("#1C1F24"),
            shiftActiveText = Color.parseColor("#FFFFFF"),
            accentText = Color.parseColor("#1E8449"),
            pillBg = Color.parseColor("#FFFFFF")
        )
    }

    private fun dp(value: Int): Int =
        (value * resources.displayMetrics.density).toInt()

    private fun rounded(color: Int, radiusDp: Int): GradientDrawable =
        GradientDrawable().apply {
            setColor(color)
            cornerRadius = dp(radiusDp).toFloat()
        }

    // ---------------- 键盘 UI ----------------

    private fun buildKeyboard(): View {
        val p = palette()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(p.bg)
            setPadding(dp(3), dp(4), dp(3), dp(8))
        }
        rootContainer = root

        // 顶部 42dp 状态 / 候选词 / 剪贴板提示栏
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = rounded(p.barBg, 8)
            setPadding(dp(8), dp(2), dp(8), dp(2))
        }
        topBarContainer = topBar
        root.addView(
            topBar,
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(42)).apply {
                setMargins(dp(2), dp(0), dp(2), dp(4))
            }
        )

        if (symbolMode) {
            buildSymbolRows(root, p)
        } else {
            buildLetterRows(root, p)
        }

        // 第四行：123 / 中英 / 🌐 / 空格(状态) / ↵（所有键帽统一中性色）
        val functionRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        functionRow.addView(
            makeKey(if (symbolMode) "返回" else "123", 1.15f, p, fontSp = 14f) {
                toggleSymbolMode()
            }
        )
        functionRow.addView(
            makeKey(if (zhMode) "中" else "英", 1.0f, p, fontSp = 15f) {
                toggleLanguageMode()
            }
        )
        functionRow.addView(
            makeKey("🌐", 1.0f, p, fontSp = 16f) {
                switchNextIme()
            }
        )
        val space = makeKey(STATUS_IDLE, 3.6f, p, fontSp = 12f) { onSpace() }
        spaceKey = space
        functionRow.addView(space)
        functionRow.addView(
            makeKey("↵", 1.35f, p, fontSp = 18f) { commitEnter() }
        )
        root.addView(
            functionRow,
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(48))
        )

        renderTopBar()
        return root
    }

    private fun buildLetterRows(root: LinearLayout, p: Palette) {
        val letterRows = listOf("qwertyuiop", "asdfghjkl", "zxcvbnm")
        letterRows.forEachIndexed { index, chars ->
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER
            }
            if (index == 2) {
                val shiftActive = !zhMode && shiftOn
                val bg = if (shiftActive) p.shiftActiveBg else p.key
                val fg = if (shiftActive) p.shiftActiveText else p.text
                row.addView(
                    makeKey("⇧", 1.35f, p, bgOverride = bg, fgOverride = fg) { toggleShift() }
                )
            }
            for (c in chars) {
                val label = if (!zhMode && shiftOn) c.uppercaseChar().toString() else c.toString()
                row.addView(makeKey(label, 1f, p) { onLetter(c) })
            }
            if (index == 2) {
                row.addView(makeKey("⌫", 1.35f, p) { deleteBackward() })
            }
            root.addView(
                row,
                LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(48))
            )
        }
    }

    private fun buildSymbolRows(root: LinearLayout, p: Palette) {
        val row1 = listOf("1", "2", "3", "4", "5", "6", "7", "8", "9", "0")
        val row2 = if (zhMode) {
            listOf("，", "。", "？", "！", "、", "；", "：", "“", "”")
        } else {
            listOf(",", ".", "?", "!", ";", ":", "\"", "'", "/")
        }
        val row3 = if (zhMode) {
            listOf("（", "）", "—", "…", "@", "#", "%")
        } else {
            listOf("(", ")", "-", "_", "@", "#", "%")
        }

        for (items in listOf(row1, row2)) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER
            }
            for (ch in items) {
                row.addView(makeKey(ch, 1f, p) { commitRawSymbol(ch) })
            }
            root.addView(
                row,
                LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(48))
            )
        }

        val lastRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
        }
        lastRow.addView(makeKey("返回", 1.35f, p, fontSp = 14f) { toggleSymbolMode() })
        for (ch in row3) {
            lastRow.addView(makeKey(ch, 1f, p) { commitRawSymbol(ch) })
        }
        lastRow.addView(makeKey("⌫", 1.35f, p) { deleteBackward() })
        root.addView(
            lastRow,
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, dp(48))
        )
    }

    private fun makeKey(
        label: String,
        weight: Float,
        p: Palette,
        fontSp: Float = 18f,
        bgOverride: Int? = null,
        fgOverride: Int? = null,
        onClick: () -> Unit
    ): TextView = TextView(this).apply {
        text = label
        gravity = Gravity.CENTER
        setTextColor(fgOverride ?: p.text)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, fontSp)
        background = rounded(bgOverride ?: p.key, 7)
        isClickable = true
        isFocusable = false
        setOnClickListener { onClick() }
        layoutParams = LinearLayout.LayoutParams(
            0,
            LinearLayout.LayoutParams.MATCH_PARENT,
            weight
        ).apply { setMargins(dp(2), dp(3), dp(2), dp(3)) }
    }

    private fun makeBarPill(
        label: String,
        bg: Int,
        fg: Int,
        bold: Boolean = false,
        onClick: () -> Unit
    ): TextView = TextView(this).apply {
        text = label
        gravity = Gravity.CENTER
        setTextColor(fg)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
        if (bold) setTypeface(typeface, Typeface.BOLD)
        background = rounded(bg, 6)
        setPadding(dp(10), dp(4), dp(10), dp(4))
        isClickable = true
        isFocusable = false
        setOnClickListener { onClick() }
        layoutParams = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { setMargins(dp(4), 0, dp(2), 0) }
    }

    private fun renderTopBar() {
        val bar = topBarContainer ?: return
        val p = palette()
        bar.removeAllViews()

        // 1. 拼音拼写候选模式
        if (composingPinyin.isNotEmpty()) {
            val pyLabel = TextView(this).apply {
                text = PinyinEngine.displayPinyin(composingPinyin)
                setTextColor(p.accentText)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.5f)
                setTypeface(typeface, Typeface.BOLD)
                setPadding(dp(4), 0, dp(8), 0)
                setOnClickListener { commitComposingRaw() }
            }
            bar.addView(pyLabel)

            val scroll = HorizontalScrollView(this).apply {
                isHorizontalScrollBarEnabled = false
            }
            val strip = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            for ((idx, cand) in candidates.withIndex()) {
                val item = TextView(this).apply {
                    text = cand.text
                    setTextColor(if (idx == 0) p.accentText else p.text)
                    setTextSize(TypedValue.COMPLEX_UNIT_SP, 15.5f)
                    if (idx == 0) setTypeface(typeface, Typeface.BOLD)
                    setPadding(dp(10), dp(4), dp(10), dp(4))
                    setOnClickListener { chooseCandidate(cand) }
                }
                strip.addView(item)
            }
            scroll.addView(strip)
            bar.addView(
                scroll,
                LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1f)
            )
            return
        }

        // 2. 剪贴板翻译结果预览模式
        val translatedClip = clipboardTranslated
        if (translatedClip != null) {
            val preview = TextView(this).apply {
                text = translatedClip
                setTextColor(p.text)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 13.5f)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            bar.addView(preview)
            bar.addView(makeBarPill("填入", p.pillBg, p.accentText, bold = true) {
                currentInputConnection?.commitText(translatedClip, 1)
                dismissClipboardBanner()
            })
            bar.addView(makeBarPill("复制", p.pillBg, p.text) {
                writeSelfClipboard(translatedClip)
                setStatus("已复制译文 ✓")
                dismissClipboardBanner()
            })
            bar.addView(makeBarPill("×", Color.TRANSPARENT, p.subText) {
                dismissClipboardBanner()
            })
            return
        }

        // 3. 剪贴板新内容询问模式
        if (clipboardPromptVisible) {
            val label = TextView(this).apply {
                text = if (clipboardTranslating) "正在翻译剪贴板…" else "📋 检测到剪贴板有新内容"
                setTextColor(p.text)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            bar.addView(label)
            if (!clipboardTranslating) {
                bar.addView(makeBarPill("翻译", p.pillBg, p.accentText, bold = true) {
                    translateClipboardInBar()
                })
            }
            bar.addView(makeBarPill("×", Color.TRANSPARENT, p.subText) {
                dismissClipboardBanner()
            })
            return
        }

        // 4. 空闲模式：当前语言指示 + 快捷标点
        val modeTag = TextView(this).apply {
            text = if (zhMode) "拼音" else "EN"
            setTextColor(p.subText)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            setPadding(dp(4), 0, dp(8), 0)
            setOnClickListener { toggleLanguageMode() }
        }
        bar.addView(modeTag)

        val quickPuncts = if (zhMode) listOf("，", "。", "？", "！", "、") else listOf(",", ".", "?", "!", "'")
        for (punct in quickPuncts) {
            val btn = TextView(this).apply {
                text = punct
                gravity = Gravity.CENTER
                setTextColor(p.text)
                setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1f)
                setOnClickListener { commitRawSymbol(punct) }
            }
            bar.addView(btn)
        }
    }

    // ---------------- 中英文 / 拼音输入逻辑 ----------------

    private fun onLetter(ch: Char) {
        spaceTaps = 0
        resetStatusIfIdle()
        if (zhMode && !symbolMode) {
            composingPinyin += ch.lowercaseChar()
            updatePinyinCandidates()
            return
        }
        val text = if (shiftOn) ch.uppercaseChar().toString() else ch.toString()
        currentInputConnection?.commitText(text, 1)
        if (shiftOn) {
            shiftOn = false
            refreshKeyboard()
        }
    }

    private fun updatePinyinCandidates() {
        val raw = composingPinyin
        if (raw.isEmpty()) {
            candidates = emptyList()
            renderTopBar()
            return
        }
        val local = PinyinEngine.localCandidates(raw)
        candidates = local
        renderTopBar()

        if (raw.length >= 2) {
            cloudQuerySeq += 1
            val seq = cloudQuerySeq
            cloudExecutor.execute {
                val cloud = PinyinEngine.fetchCloudCandidates(raw)
                if (cloud.isEmpty()) return@execute
                handler.post {
                    if (seq != cloudQuerySeq || composingPinyin != raw) return@post
                    candidates = PinyinEngine.mergeCandidates(cloud, local)
                    renderTopBar()
                }
            }
        }
    }

    private fun chooseCandidate(cand: PinyinEngine.Candidate) {
        currentInputConnection?.commitText(cand.text, 1)
        val consumed = cand.consumedLength.coerceIn(1, composingPinyin.length)
        composingPinyin = composingPinyin.substring(consumed)
        if (composingPinyin.isEmpty()) {
            candidates = emptyList()
            renderTopBar()
        } else {
            updatePinyinCandidates()
        }
        spaceTaps = 0
        resetStatusIfIdle()
    }

    private fun commitComposingRaw() {
        if (composingPinyin.isEmpty()) return
        currentInputConnection?.commitText(composingPinyin, 1)
        composingPinyin = ""
        candidates = emptyList()
        renderTopBar()
    }

    private fun commitRawSymbol(sym: String) {
        if (composingPinyin.isNotEmpty()) {
            val first = candidates.firstOrNull()
            if (first != null) {
                currentInputConnection?.commitText(first.text, 1)
            } else {
                currentInputConnection?.commitText(composingPinyin, 1)
            }
            composingPinyin = ""
            candidates = emptyList()
            renderTopBar()
        }
        currentInputConnection?.commitText(sym, 1)
        spaceTaps = 0
        resetStatusIfIdle()
    }

    private fun toggleLanguageMode() {
        if (composingPinyin.isNotEmpty()) {
            commitComposingRaw()
        }
        zhMode = !zhMode
        shiftOn = false
        getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
            .edit()
            .putBoolean(KEY_ZH_MODE, zhMode)
            .apply()
        refreshKeyboard()
    }

    private fun toggleSymbolMode() {
        if (composingPinyin.isNotEmpty()) {
            commitComposingRaw()
        }
        symbolMode = !symbolMode
        refreshKeyboard()
    }

    private fun toggleShift() {
        if (zhMode) {
            toggleLanguageMode()
            return
        }
        shiftOn = !shiftOn
        refreshKeyboard()
    }

    private fun switchNextIme() {
        if (composingPinyin.isNotEmpty()) {
            commitComposingRaw()
        }
        val switched = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            switchToNextInputMethod(false)
        } else {
            @Suppress("DEPRECATION")
            val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager
            @Suppress("DEPRECATION")
            imm?.switchToNextInputMethod(window?.window?.attributes?.token, false) ?: false
        }
        if (!switched) {
            val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as? InputMethodManager
            imm?.showInputMethodPicker()
        }
    }

    private fun refreshKeyboard() {
        val prevStatus = spaceKey?.text?.toString() ?: STATUS_IDLE
        setInputView(buildKeyboard())
        setStatus(prevStatus)
    }

    private fun deleteBackward() {
        if (composingPinyin.isNotEmpty()) {
            composingPinyin = composingPinyin.dropLast(1)
            updatePinyinCandidates()
            return
        }
        val ic = currentInputConnection ?: return
        val selected = ic.getSelectedText(0)
        if (!selected.isNullOrEmpty()) {
            ic.commitText("", 1)
        } else {
            ic.deleteSurroundingText(1, 0)
        }
        spaceTaps = 0
        resetStatusIfIdle()
    }

    private fun resetStatusIfIdle() {
        if (!translating && spaceKey?.text != STATUS_IDLE) setStatus(STATUS_IDLE)
    }

    private fun commitEnter() {
        if (composingPinyin.isNotEmpty()) {
            commitComposingRaw()
            return
        }
        val ic = currentInputConnection ?: return
        ic.sendKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_ENTER))
        ic.sendKeyEvent(KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_ENTER))
        spaceTaps = 0
    }

    // ---------------- 剪贴板翻译提示条 ----------------

    private fun currentClipboardSignature(): String {
        val cm = clipboardManager ?: return ""
        val desc = cm.primaryClipDescription ?: return ""
        val ts = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) desc.timestamp else 0L
        val mime = if (desc.mimeTypeCount > 0) desc.getMimeType(0) else ""
        val clipText = runCatching {
            cm.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString().orEmpty()
        }.getOrDefault("")
        if (clipText.isBlank()) return ""
        return "$ts|$mime|${clipText.hashCode()}|${clipText.length}"
    }

    private fun checkClipboardChanged() {
        val sig = currentClipboardSignature()
        if (sig.isEmpty() || sig == lastClipboardSig || sig == selfWrittenClipSig) {
            return
        }
        lastClipboardSig = sig
        clipboardTranslated = null
        clipboardTranslating = false
        clipboardPromptVisible = true
        renderTopBar()
    }

    private fun translateClipboardInBar() {
        if (clipboardTranslating) return
        val cm = clipboardManager ?: return
        val text = runCatching {
            cm.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString()?.trim().orEmpty()
        }.getOrDefault("")
        if (text.isEmpty()) {
            dismissClipboardBanner()
            setStatus("剪贴板为空")
            return
        }
        clipboardTranslating = true
        renderTopBar()
        val clipped = if (text.length > 1200) text.substring(0, 1200) else text
        ioExecutor.execute {
            val remote = RemoteTranslator.translate(clipped)
            val offline = if (remote == null) DemoTranslator.translate(clipped) else null
            handler.post {
                clipboardTranslating = false
                val result = remote ?: offline
                if (result.isNullOrBlank()) {
                    dismissClipboardBanner()
                    setStatus("剪贴板翻译失败")
                } else {
                    clipboardTranslated = result
                    clipboardPromptVisible = false
                    renderTopBar()
                }
            }
        }
    }

    private fun writeSelfClipboard(text: String) {
        val cm = clipboardManager ?: return
        cm.setPrimaryClip(ClipData.newPlainText("Manggo Pro", text))
        selfWrittenClipSig = currentClipboardSignature()
        lastClipboardSig = selfWrittenClipSig
    }

    private fun dismissClipboardBanner() {
        clipboardPromptVisible = false
        clipboardTranslated = null
        clipboardTranslating = false
        renderTopBar()
    }

    // ---------------- 三连空格 ----------------

    private fun onSpace() {
        if (translating) return
        if (composingPinyin.isNotEmpty()) {
            val first = candidates.firstOrNull()
            if (first != null) {
                chooseCandidate(first)
            } else {
                commitComposingRaw()
            }
            return
        }
        val ic = currentInputConnection ?: return
        val now = System.currentTimeMillis()
        if (now - lastSpaceAt > SPACE_WINDOW_MS) {
            spaceTaps = 0
        }
        lastSpaceAt = now
        spaceTaps += 1
        if (spaceTaps >= 3) {
            spaceTaps = 0
            handler.removeCallbacks(resetSpaceTaps)
            translateCurrentLine()
        } else {
            ic.commitText(" ", 1)
            handler.removeCallbacks(resetSpaceTaps)
            handler.postDelayed(resetSpaceTaps, SPACE_WINDOW_MS)
        }
    }

    private fun translateCurrentLine() {
        val ic = currentInputConnection ?: return
        if (isPasswordField(currentInputEditorInfo)) {
            setStatus("密码框不翻译")
            return
        }

        val before = ic.getTextBeforeCursor(MAX_SCAN, 0)?.toString().orEmpty()
        if (before.isBlank()) {
            setStatus("先输入内容")
            return
        }

        val line = before.substringAfterLast('\n')
        // 清理触发三连空格产生的末尾空格（以及可能的双空格句号）
        val content = line.trimEnd(' ', '\t', '。', '.').trim()
        if (content.isEmpty()) {
            setStatus("先输入内容")
            return
        }

        translating = true
        translateToken += 1
        val token = translateToken
        setStatus("翻译中…")

        ioExecutor.execute {
            val remote = RemoteTranslator.translate(content)
            val offline = if (remote == null) DemoTranslator.translate(content) else null

            handler.post {
                if (token != translateToken) return@post
                val translated = remote ?: offline
                if (translated == null) {
                    translating = false
                    setStatus("翻译失败，请检查网络")
                    return@post
                }
                try {
                    val now = ic.getTextBeforeCursor(MAX_SCAN, 0)?.toString().orEmpty()
                    if (!now.endsWith(line)) {
                        setStatus("内容已变化，已取消")
                    } else {
                        if (line.isNotEmpty()) {
                            ic.deleteSurroundingText(line.length, 0)
                        }
                        ic.commitText(translated, 1)
                        setStatus(
                            if (remote != null) "已翻译 ✓" else "已翻译 ✓（离线词表）"
                        )
                    }
                } catch (e: Exception) {
                    setStatus("替换失败")
                } finally {
                    translating = false
                }
            }
        }
    }

    private fun isPasswordField(info: EditorInfo?): Boolean {
        val type = info?.inputType ?: return false
        val cls = type and InputType.TYPE_MASK_CLASS
        if (cls != InputType.TYPE_CLASS_TEXT) return false
        val variation = type and InputType.TYPE_MASK_VARIATION
        return variation == InputType.TYPE_TEXT_VARIATION_PASSWORD ||
            variation == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD ||
            variation == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
    }

    private fun setStatus(text: String) {
        spaceKey?.text = text
    }

    companion object {
        private const val PREFS_NAME = "manggo_ime_prefs"
        private const val KEY_ZH_MODE = "zh_mode"
        private const val STATUS_IDLE = "空格 ×3 翻译这一段"
        private const val SPACE_WINDOW_MS = 1500L
        private const val MAX_SCAN = 1000
    }
}
