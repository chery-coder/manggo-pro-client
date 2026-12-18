package com.manggo.manggo_pro.ime

import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.Callable
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import org.json.JSONArray
import org.json.JSONObject

/**
 * 真实翻译（供输入法使用）：复用 Keep-Alive 连接池 + LRU 缓存 + 并发分段 + 多通道冷却回退。
 */
object RemoteTranslator {

    private const val GOOGLE_ENDPOINT =
        "https://translate.googleapis.com/translate_a/single"
    private const val MYMEMORY_ENDPOINT =
        "https://api.mymemory.translated.net/get"

    private const val CONNECT_TIMEOUT_MS = 3500
    private const val READ_TIMEOUT_MS = 5000
    private const val FALLBACK_READ_TIMEOUT_MS = 4000
    private const val COOLDOWN_MS = 60_000L
    private const val CACHE_LIMIT = 200
    private const val MYMEMORY_MAX_CHARS = 450

    /** 单次请求上限，超长按句切分 */
    private const val CHUNK_LIMIT = 1800

    private val cacheLock = Any()
    private val cache = object : LinkedHashMap<String, String>(64, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, String>?): Boolean {
            return size > CACHE_LIMIT
        }
    }
    private val channelCooldown = ConcurrentHashMap<String, Long>()
    private val chunkPool = Executors.newFixedThreadPool(4) { runnable ->
        Thread(runnable, "manggo-ime-translate").apply { isDaemon = true }
    }

    /** 源文本含中日韩字符时译成英文，否则译成中文（自绘键盘只能打拉丁字母） */
    fun targetFor(text: String): String = if (hasCjk(text)) "en" else "zh-CN"

    private fun sourceFor(text: String): String = if (hasCjk(text)) "zh-CN" else "en"

    /**
     * 阻塞调用，**必须在子线程执行**。
     * @return 译文；失败返回 null（调用方负责提示）
     */
    fun translate(text: String): String? {
        val input = text.trim()
        if (input.isEmpty()) return null
        val source = sourceFor(input)
        val target = targetFor(input)
        val cacheKey = "$source\u0001$target\u0001$input"
        synchronized(cacheLock) {
            cache[cacheKey]?.let { return it }
        }

        val chunks = split(input)
        val translatedParts: List<String> = if (chunks.size == 1) {
            val part = requestChunk(chunks[0], source, target) ?: return null
            listOf(part)
        } else {
            val futures = chunks.map { chunk ->
                chunkPool.submit(Callable { requestChunk(chunk, source, target) })
            }
            val collected = ArrayList<String>(chunks.size)
            for (fut in futures) {
                val part = try {
                    fut.get()
                } catch (_: Exception) {
                    null
                }
                if (part == null) {
                    futures.forEach { it.cancel(true) }
                    return null
                }
                collected.add(part)
            }
            collected
        }

        val out = StringBuilder()
        for (part in translatedParts) {
            if (out.isNotEmpty() && !out.endsWith("\n")) out.append(' ')
            out.append(part)
        }
        val finalText = out.toString().trim().ifEmpty { null } ?: return null
        if (cacheKey.length <= 2048) {
            synchronized(cacheLock) {
                cache[cacheKey] = finalText
            }
        }
        return finalText
    }

    private fun isCooled(name: String): Boolean {
        val until = channelCooldown[name] ?: return false
        return System.currentTimeMillis() < until
    }

    private fun requestChunk(text: String, source: String, target: String): String? {
        val channels = mutableListOf("google")
        if (text.length <= MYMEMORY_MAX_CHARS) {
            channels.add("mymemory")
        }
        channels.sortBy { if (isCooled(it)) 1 else 0 }
        for (ch in channels) {
            val res = if (ch == "google") {
                requestGoogle(text, source, target)
            } else {
                requestMyMemory(text, source, target)
            }
            if (!res.isNullOrEmpty()) {
                channelCooldown.remove(ch)
                return res
            }
            channelCooldown[ch] = System.currentTimeMillis() + COOLDOWN_MS
        }
        return null
    }

    /** 按句末标点切分，只在超长时才切 */
    private fun split(text: String): List<String> {
        if (text.length <= CHUNK_LIMIT) return listOf(text)
        val parts = mutableListOf<String>()
        val buf = StringBuilder()
        for (ch in text) {
            buf.append(ch)
            if ("。！？.!?\n".indexOf(ch) >= 0 && buf.length >= CHUNK_LIMIT / 3) {
                parts.add(buf.toString())
                buf.setLength(0)
            }
        }
        if (buf.isNotEmpty()) parts.add(buf.toString())

        val out = mutableListOf<String>()
        for (p in parts) {
            if (p.length <= CHUNK_LIMIT) {
                out.add(p)
            } else {
                var i = 0
                while (i < p.length) {
                    val end = minOf(i + CHUNK_LIMIT, p.length)
                    out.add(p.substring(i, end))
                    i = end
                }
            }
        }
        return out
    }

    private fun requestGoogle(text: String, source: String, target: String): String? {
        var conn: HttpURLConnection? = null
        try {
            val body = listOf(
                "client" to "gtx",
                "sl" to source,
                "tl" to target,
                "dt" to "t",
                "q" to text
            ).joinToString("&") { (k, v) ->
                URLEncoder.encode(k, "UTF-8") + "=" + URLEncoder.encode(v, "UTF-8")
            }

            conn = (URL(GOOGLE_ENDPOINT).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = CONNECT_TIMEOUT_MS
                readTimeout = READ_TIMEOUT_MS
                doOutput = true
                setRequestProperty(
                    "Content-Type",
                    "application/x-www-form-urlencoded; charset=utf-8"
                )
                setRequestProperty("User-Agent", "ManggoPro/1.0 (Android)")
                setRequestProperty("Connection", "keep-alive")
            }
            conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }

            if (conn.responseCode != 200) {
                try { conn.errorStream?.use { it.readBytes() } } catch (_: Exception) {}
                return null
            }
            // 不调用 conn.disconnect()：正常读完并关闭 inputStream 即可把底层连接归还 Keep-Alive 池。
            val raw = BufferedReader(InputStreamReader(conn.inputStream, Charsets.UTF_8))
                .use { it.readText() }

            return parseGoogle(raw)
        } catch (_: Exception) {
            conn?.disconnect()
            return null
        }
    }

    private fun requestMyMemory(text: String, source: String, target: String): String? {
        var conn: HttpURLConnection? = null
        try {
            val url = "$MYMEMORY_ENDPOINT?q=${URLEncoder.encode(text, "UTF-8")}" +
                "&langpair=${URLEncoder.encode("$source|$target", "UTF-8")}"
            conn = (URL(url).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = CONNECT_TIMEOUT_MS
                readTimeout = FALLBACK_READ_TIMEOUT_MS
                setRequestProperty("User-Agent", "ManggoPro/1.0 (Android)")
                setRequestProperty("Connection", "keep-alive")
            }
            if (conn.responseCode != 200) {
                try { conn.errorStream?.use { it.readBytes() } } catch (_: Exception) {}
                return null
            }
            val raw = BufferedReader(InputStreamReader(conn.inputStream, Charsets.UTF_8))
                .use { it.readText() }
            val trans = JSONObject(raw)
                .optJSONObject("responseData")
                ?.optString("translatedText", "")
                ?.trim()
                ?: return null
            val upper = trans.uppercase()
            if (trans.isEmpty() || upper.startsWith("MYMEMORY") || upper.contains("QUERY LENGTH LIMIT")) {
                return null
            }
            return trans
        } catch (_: Exception) {
            conn?.disconnect()
            return null
        }
    }

    /** 响应形如 [[["译文","原文",null,...]],null,"en",...]，长句会分多段 */
    private fun parseGoogle(raw: String): String? = try {
        val data = JSONArray(raw)
        val segs = data.optJSONArray(0) ?: return null
        val sb = StringBuilder()
        for (i in 0 until segs.length()) {
            val seg = segs.optJSONArray(i) ?: continue
            val piece = seg.optString(0, "")
            if (piece.isNotEmpty()) sb.append(piece)
        }
        sb.toString().trim().ifEmpty { null }
    } catch (_: Exception) {
        null
    }

    private fun hasCjk(text: String): Boolean = text.any {
        it.code in 0x4E00..0x9FFF || it.code in 0x3400..0x4DBF
    }
}
