package org.condo.app.data.api

import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.condo.app.data.model.*
import java.io.IOException
import java.util.concurrent.TimeUnit

class CondoApi(private var baseUrl: String) {

    private val gson = Gson()
    private val jsonType = "application/json; charset=utf-8".toMediaType()
    private var sessionCookie: String? = null

    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .cookieJar(object : CookieJar {
            private val store = mutableListOf<Cookie>()

            override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
                cookies.find { it.name == "session" }?.let { cookie ->
                    sessionCookie = cookie.value
                    store.removeAll { it.name == "session" }
                    store.add(cookie)
                }
            }

            override fun loadForRequest(url: HttpUrl): List<Cookie> {
                return store.filter { it.name == "session" && !it.isExpired() }
            }

            private fun Cookie.isExpired(): Boolean =
                expiresAt < System.currentTimeMillis()
        })
        .build()

    fun setBaseUrl(url: String) {
        baseUrl = url.trimEnd('/')
    }

    fun getBaseUrl(): String = baseUrl

    fun getSessionCookie(): String? = sessionCookie

    fun setSessionCookie(cookie: String?) {
        sessionCookie = cookie
    }

    // ── Auth ─────────────────────────────────────────────────

    fun login(username: String, password: String, remember: Boolean = false): LoginResponse {
        val body = gson.toJson(mapOf(
            "username" to username,
            "password" to password,
            "remember" to remember
        ))
        val resp = post("/api/auth/login", body)
        return gson.fromJson(resp, LoginResponse::class.java)
    }

    fun register(username: String, password: String): LoginResponse {
        val body = gson.toJson(mapOf("username" to username, "password" to password))
        val resp = post("/api/auth/register", body)
        return gson.fromJson(resp, LoginResponse::class.java)
    }

    fun sendCode(
        username: String,
        password: String,
        email: String,
        interests: List<String>,
        emailFreq: String
    ): Map<String, Any> {
        val body = gson.toJson(mapOf(
            "username" to username,
            "password" to password,
            "email" to email,
            "interests" to interests,
            "email_freq" to emailFreq
        ))
        val resp = post("/api/auth/send-code", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun verifyCode(email: String, code: String): LoginResponse {
        val body = gson.toJson(mapOf("email" to email, "code" to code))
        val resp = post("/api/auth/register", body)
        return gson.fromJson(resp, LoginResponse::class.java)
    }

    fun me(): User? {
        return try {
            val resp = get("/api/auth/me")
            gson.fromJson(resp, User::class.java)
        } catch (e: ApiException) {
            null
        }
    }

    fun logout() {
        try { post("/api/auth/logout", "{}") } catch (_: Exception) {}
        sessionCookie = null
    }

    // ── Directory ────────────────────────────────────────────

    fun directory(query: String? = null, category: String? = null): List<DirectoryEntry> {
        val params = mutableListOf<String>()
        query?.let { params.add("q=$it") }
        category?.let { params.add("category=$it") }
        val qs = if (params.isNotEmpty()) "?" + params.joinToString("&") else ""
        val resp = get("/api/directory$qs")
        val type = object : TypeToken<List<DirectoryEntry>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun sites(): SitesData {
        val resp = get("/api/sites")
        return gson.fromJson(resp, SitesData::class.java)
    }

    fun categories(): Map<String, CategoryData> {
        val resp = get("/api/categories")
        val type = object : TypeToken<Map<String, CategoryData>>() {}.type
        return gson.fromJson(resp, type)
    }

    // ── Search ───────────────────────────────────────────────

    fun search(query: String, category: String? = null): List<DirectoryEntry> {
        val params = mutableListOf("q=$query")
        category?.let { params.add("category=$it") }
        val resp = get("/api/directory?" + params.joinToString("&"))
        val type = object : TypeToken<List<DirectoryEntry>>() {}.type
        return gson.fromJson(resp, type)
    }

    // ── Comparisons ──────────────────────────────────────────

    fun listComparisons(): List<SavedComparison> {
        val resp = get("/api/comparisons")
        val type = object : TypeToken<List<SavedComparison>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun saveComparison(name: String, pinnedHosts: List<String>, intervalDays: Int = 49): Map<String, Any> {
        val body = gson.toJson(mapOf(
            "name" to name,
            "pinned_hosts" to pinnedHosts,
            "interval_days" to intervalDays
        ))
        val resp = post("/api/comparisons/save", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun deleteComparison(id: Int): Map<String, Any> {
        val body = gson.toJson(mapOf("id" to id))
        val resp = post("/api/comparisons/delete", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun takeSnapshot(id: Int): Map<String, Any> {
        val body = gson.toJson(mapOf("id" to id))
        val resp = post("/api/comparisons/snapshot", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    // ── Notifications ────────────────────────────────────────

    fun notifications(): List<Notification> {
        val resp = get("/api/notifications")
        val type = object : TypeToken<List<Notification>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun unreadCount(): Int {
        val resp = get("/api/notifications/count")
        val type = object : TypeToken<Map<String, Any>>() {}.type
        val map: Map<String, Any> = gson.fromJson(resp, type)
        return (map["unread"] as? Double)?.toInt() ?: 0
    }

    fun markNotificationRead(id: Int) {
        post("/api/notifications/read", gson.toJson(mapOf("id" to id)))
    }

    fun markAllNotificationsRead() {
        post("/api/notifications/read", gson.toJson(mapOf("all" to true)))
    }

    // ── Admin: Users ─────────────────────────────────────────

    fun listUsers(): List<User> {
        val resp = get("/api/users")
        val type = object : TypeToken<List<User>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun addUser(username: String, password: String, role: String): Map<String, Any> {
        val body = gson.toJson(mapOf("username" to username, "password" to password, "role" to role))
        val resp = post("/api/users/add", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun deleteUser(id: Int): Map<String, Any> {
        val body = gson.toJson(mapOf("id" to id))
        val resp = post("/api/users/delete", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    // ── Admin: Discovery ─────────────────────────────────────

    fun discoveryStatus(): DiscoveryStatus {
        val resp = get("/api/discovery/status")
        return gson.fromJson(resp, DiscoveryStatus::class.java)
    }

    fun submitSeed(url: String, depth: Int = 3): Map<String, Any> {
        val body = gson.toJson(mapOf("url" to url, "depth" to depth))
        val resp = post("/api/discovery/seed", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun runDiscovery(): Map<String, Any> {
        val resp = post("/api/discovery/run", "{}")
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun runBatch(): Map<String, Any> {
        val resp = post("/api/discovery/batch", "{}")
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    // ── Admin: Sites ─────────────────────────────────────────

    fun addSite(url: String, title: String, keywords: List<String>, categories: List<String>, priority: Int): Map<String, Any> {
        val body = gson.toJson(mapOf(
            "url" to url, "title" to title,
            "keywords" to keywords, "categories" to categories,
            "priority" to priority
        ))
        val resp = post("/api/sites/add", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun deleteSite(url: String): Map<String, Any> {
        val body = gson.toJson(mapOf("url" to url))
        val resp = post("/api/sites/delete", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    // ── Admin: Categories ────────────────────────────────────

    fun addCategory(slug: String, description: String, keywords: List<String>): Map<String, Any> {
        val body = gson.toJson(mapOf("slug" to slug, "description" to description, "keywords" to keywords))
        val resp = post("/api/categories/add", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun deleteCategory(slug: String): Map<String, Any> {
        val body = gson.toJson(mapOf("slug" to slug))
        val resp = post("/api/categories/delete", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    // ── Profile ──────────────────────────────────────────────

    fun getProfile(): UserProfile {
        val resp = get("/api/profile")
        return gson.fromJson(resp, UserProfile::class.java)
    }

    fun saveProfile(email: String, interests: List<String>, emailFreq: String): Map<String, Any> {
        val body = gson.toJson(mapOf(
            "email" to email,
            "interests" to interests,
            "email_freq" to emailFreq
        ))
        val resp = post("/api/profile", body)
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    // ── Finance ─────────────────────────────────────────────

    fun financeMatchSites(hosts: List<String> = emptyList()): List<FinanceQuote> {
        val qs = if (hosts.isNotEmpty()) "?hosts=${hosts.joinToString(",")}" else ""
        val resp = get("/api/finance/match-sites$qs")
        val type = object : TypeToken<List<FinanceQuote>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun financeSearch(query: String): List<FinanceQuote> {
        val resp = get("/api/finance/search?q=$query")
        val type = object : TypeToken<List<FinanceQuote>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun financeQuote(symbol: String): FinanceQuote {
        val resp = get("/api/finance/quote?symbol=$symbol")
        return gson.fromJson(resp, FinanceQuote::class.java)
    }

    fun financeChart(symbol: String, period: String = "6mo", interval: String = "1d"): List<ChartPoint> {
        val resp = get("/api/finance/chart?symbol=$symbol&period=$period&interval=$interval")
        val type = object : TypeToken<List<ChartPoint>>() {}.type
        return gson.fromJson(resp, type)
    }

    // ── Discover ────────────────────────────────────────────

    fun discoverSearch(query: String? = null, category: String? = null): List<DiscoverSearchResult> {
        val params = mutableListOf<String>()
        query?.let { params.add("q=$it") }
        category?.let { params.add("category=$it") }
        val qs = if (params.isNotEmpty()) "?" + params.joinToString("&") else ""
        val resp = get("/api/discover/search$qs")
        val type = object : TypeToken<List<DiscoverSearchResult>>() {}.type
        return gson.fromJson(resp, type)
    }

    fun discoverAuto(): Map<String, Any> {
        val resp = post("/api/discover/auto", "{}")
        val type = object : TypeToken<Map<String, Any>>() {}.type
        return gson.fromJson(resp, type)
    }

    // ── Connection test ──────────────────────────────────────

    fun testConnection(): Boolean {
        return try {
            get("/api/sites")
            true
        } catch (e: Exception) {
            false
        }
    }

    // ── HTTP primitives ──────────────────────────────────────

    private fun get(path: String): String {
        val reqBuilder = Request.Builder().url("$baseUrl$path").get()
        sessionCookie?.let {
            reqBuilder.addHeader("Cookie", "session=$it")
        }
        val response = client.newCall(reqBuilder.build()).execute()
        val body = response.body?.string() ?: ""
        if (!response.isSuccessful) throw ApiException(response.code, body)
        return body
    }

    private fun post(path: String, json: String): String {
        val reqBuilder = Request.Builder()
            .url("$baseUrl$path")
            .post(json.toRequestBody(jsonType))
        sessionCookie?.let {
            reqBuilder.addHeader("Cookie", "session=$it")
        }
        val response = client.newCall(reqBuilder.build()).execute()
        // Extract session cookie from Set-Cookie header
        response.headers("Set-Cookie").forEach { header ->
            if (header.startsWith("session=")) {
                val value = header.substringAfter("session=").substringBefore(";")
                if (value.isNotEmpty() && value != "") {
                    sessionCookie = value
                }
            }
        }
        val body = response.body?.string() ?: ""
        if (!response.isSuccessful && response.code != 401) throw ApiException(response.code, body)
        return body
    }

    class ApiException(val code: Int, message: String) : IOException("HTTP $code: $message")
}
