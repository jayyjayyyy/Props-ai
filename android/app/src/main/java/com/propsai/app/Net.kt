package com.propsai.app

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.ConcurrentHashMap

class HttpException(val code: Int, message: String) : Exception(message)

data class HttpResult(val body: String, val headers: Map<String, String>)

/** Small HTTP helper with an in-memory cache, so going back and forth between games doesn't re-spend Odds API credits. */
object Net {
    private data class Cached(val at: Long, val result: HttpResult)
    private val cache = ConcurrentHashMap<String, Cached>()

    suspend fun get(url: String, cacheMinutes: Int = 10): HttpResult = withContext(Dispatchers.IO) {
        cache[url]?.let { if (System.currentTimeMillis() - it.at < cacheMinutes * 60_000L) return@withContext it.result }
        val conn = URL(url).openConnection() as HttpURLConnection
        try {
            conn.connectTimeout = 15_000
            conn.readTimeout = 30_000
            conn.setRequestProperty("Accept", "application/json")
            conn.setRequestProperty("User-Agent", "PropsAI/1.0 (Android)")
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            if (code !in 200..299) throw HttpException(code, text.take(300))
            val headers = conn.headerFields.entries.filter { it.key != null }.associate { it.key!!.lowercase() to (it.value.firstOrNull() ?: "") }
            HttpResult(text, headers).also { cache[url] = Cached(System.currentTimeMillis(), it) }
        } finally {
            conn.disconnect()
        }
    }

    fun clear() = cache.clear()
}
