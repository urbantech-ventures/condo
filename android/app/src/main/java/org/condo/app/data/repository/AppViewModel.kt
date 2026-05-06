package org.condo.app.data.repository

import android.content.Context
import android.content.SharedPreferences
import androidx.compose.runtime.mutableStateOf
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.condo.app.data.api.CondoApi
import org.condo.app.data.model.*

class AppViewModel : ViewModel() {

    lateinit var api: CondoApi
    private lateinit var prefs: SharedPreferences

    // Connection state
    val instanceUrl = mutableStateOf("")
    val isConnected = mutableStateOf(false)
    val isLoggedIn = mutableStateOf(false)
    val currentUser = mutableStateOf<User?>(null)
    val isAdmin get() = currentUser.value?.role == "admin"

    // Directory
    val directory = mutableStateOf<List<DirectoryEntry>>(emptyList())
    val categoryList = mutableStateOf<Map<String, CategoryData>>(emptyMap())
    val isLoadingDirectory = mutableStateOf(false)
    val searchQuery = mutableStateOf("")
    val selectedCategory = mutableStateOf<String?>(null)

    // Pinning / Compare
    val pinnedHosts = mutableStateOf<Set<String>>(emptySet())

    // Saved comparisons
    val savedComparisons = mutableStateOf<List<SavedComparison>>(emptyList())

    // Notifications
    val notifications = mutableStateOf<List<Notification>>(emptyList())
    val unreadCount = mutableStateOf(0)

    // Discovery (admin)
    val discoveryStatus = mutableStateOf<DiscoveryStatus?>(null)

    // Users (admin)
    val users = mutableStateOf<List<User>>(emptyList())

    // Profile
    val userProfile = mutableStateOf<UserProfile?>(null)

    // Finance
    val financeSearchResults = mutableStateOf<List<FinanceQuote>>(emptyList())
    val currentQuote = mutableStateOf<FinanceQuote?>(null)
    val chartData = mutableStateOf<List<ChartPoint>>(emptyList())

    // UI state
    val error = mutableStateOf<String?>(null)
    val loading = mutableStateOf(false)
    val showSaveDialog = mutableStateOf(false)

    fun init(context: Context) {
        prefs = context.getSharedPreferences("condo_prefs", Context.MODE_PRIVATE)
        val savedUrl = prefs.getString("instance_url", "") ?: ""
        val savedSession = prefs.getString("session_cookie", null)
        instanceUrl.value = savedUrl

        if (savedUrl.isNotEmpty()) {
            api = CondoApi(savedUrl)
            if (savedSession != null) {
                api.setSessionCookie(savedSession)
            }
            checkConnection()
        } else {
            api = CondoApi("")
        }
    }

    fun setInstance(url: String) {
        val cleanUrl = url.trimEnd('/')
        instanceUrl.value = cleanUrl
        api.setBaseUrl(cleanUrl)
        prefs.edit().putString("instance_url", cleanUrl).apply()
    }

    fun checkConnection() {
        viewModelScope.launch {
            try {
                val connected = withContext(Dispatchers.IO) { api.testConnection() }
                isConnected.value = connected
                if (connected) {
                    val user = withContext(Dispatchers.IO) { api.me() }
                    if (user != null) {
                        currentUser.value = user
                        isLoggedIn.value = true
                        saveSession()
                    }
                }
            } catch (e: Exception) {
                isConnected.value = false
            }
        }
    }

    fun login(username: String, password: String, remember: Boolean, onResult: (String?) -> Unit) {
        viewModelScope.launch {
            try {
                val resp = withContext(Dispatchers.IO) { api.login(username, password, remember) }
                if (resp.ok == true && resp.user != null) {
                    currentUser.value = resp.user
                    isLoggedIn.value = true
                    saveSession()
                    onResult(null)
                } else {
                    onResult(resp.error ?: "Login failed")
                }
            } catch (e: Exception) {
                onResult(e.message ?: "Connection error")
            }
        }
    }

    fun register(username: String, password: String, onResult: (String?) -> Unit) {
        viewModelScope.launch {
            try {
                val resp = withContext(Dispatchers.IO) { api.register(username, password) }
                if (resp.ok == true && resp.user != null) {
                    currentUser.value = resp.user
                    isLoggedIn.value = true
                    saveSession()
                    onResult(null)
                } else {
                    onResult(resp.error ?: "Registration failed")
                }
            } catch (e: Exception) {
                onResult(e.message ?: "Connection error")
            }
        }
    }

    fun logout() {
        viewModelScope.launch {
            withContext(Dispatchers.IO) { api.logout() }
            isLoggedIn.value = false
            currentUser.value = null
            prefs.edit().remove("session_cookie").apply()
        }
    }

    private fun saveSession() {
        api.getSessionCookie()?.let {
            prefs.edit().putString("session_cookie", it).apply()
        }
    }

    // ── Directory ────────────────────────────────────────────

    fun loadDirectory() {
        viewModelScope.launch {
            isLoadingDirectory.value = true
            try {
                val q = searchQuery.value.takeIf { it.isNotBlank() }
                val cat = selectedCategory.value
                val entries = withContext(Dispatchers.IO) { api.directory(q, cat) }
                directory.value = entries
            } catch (e: Exception) {
                error.value = "Failed to load directory: ${e.message}"
            }
            isLoadingDirectory.value = false
        }
    }

    fun loadCategories() {
        viewModelScope.launch {
            try {
                val cats = withContext(Dispatchers.IO) { api.categories() }
                categoryList.value = cats
            } catch (_: Exception) {}
        }
    }

    fun togglePin(hostname: String) {
        val current = pinnedHosts.value.toMutableSet()
        if (hostname in current) current.remove(hostname) else current.add(hostname)
        pinnedHosts.value = current
    }

    fun clearPins() {
        pinnedHosts.value = emptySet()
    }

    // ── Comparisons ──────────────────────────────────────────

    fun loadComparisons() {
        viewModelScope.launch {
            try {
                savedComparisons.value = withContext(Dispatchers.IO) { api.listComparisons() }
            } catch (_: Exception) {}
        }
    }

    fun saveComparison(name: String, intervalDays: Int = 49, onDone: () -> Unit) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) {
                    api.saveComparison(name, pinnedHosts.value.toList(), intervalDays)
                }
                loadComparisons()
                onDone()
            } catch (e: Exception) {
                error.value = e.message
            }
        }
    }

    fun deleteComparison(id: Int) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { api.deleteComparison(id) }
                loadComparisons()
            } catch (_: Exception) {}
        }
    }

    fun takeSnapshot(id: Int) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { api.takeSnapshot(id) }
            } catch (_: Exception) {}
        }
    }

    // ── Notifications ────────────────────────────────────────

    fun loadNotifications() {
        viewModelScope.launch {
            try {
                notifications.value = withContext(Dispatchers.IO) { api.notifications() }
                unreadCount.value = notifications.value.count { !it.read }
            } catch (_: Exception) {}
        }
    }

    fun refreshUnreadCount() {
        viewModelScope.launch {
            try {
                unreadCount.value = withContext(Dispatchers.IO) { api.unreadCount() }
            } catch (_: Exception) {}
        }
    }

    fun markRead(id: Int) {
        viewModelScope.launch {
            withContext(Dispatchers.IO) { api.markNotificationRead(id) }
            loadNotifications()
        }
    }

    fun markAllRead() {
        viewModelScope.launch {
            withContext(Dispatchers.IO) { api.markAllNotificationsRead() }
            loadNotifications()
        }
    }

    // ── Admin: Discovery ─────────────────────────────────────

    fun loadDiscoveryStatus() {
        viewModelScope.launch {
            try {
                discoveryStatus.value = withContext(Dispatchers.IO) { api.discoveryStatus() }
            } catch (e: Exception) {
                error.value = e.message
            }
        }
    }

    fun submitSeed(url: String, depth: Int, onDone: (String?) -> Unit) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { api.submitSeed(url, depth) }
                loadDiscoveryStatus()
                onDone(null)
            } catch (e: Exception) {
                onDone(e.message)
            }
        }
    }

    fun triggerDiscovery(onDone: (String) -> Unit) {
        viewModelScope.launch {
            try {
                val result = withContext(Dispatchers.IO) { api.runDiscovery() }
                val added = (result["added"] as? Double)?.toInt() ?: 0
                loadDiscoveryStatus()
                onDone("Discovery complete: $added new sites")
            } catch (e: Exception) {
                onDone("Error: ${e.message}")
            }
        }
    }

    fun triggerBatch(onDone: (String) -> Unit) {
        viewModelScope.launch {
            try {
                val result = withContext(Dispatchers.IO) { api.runBatch() }
                val applied = (result["applied"] as? Double)?.toInt() ?: 0
                loadDiscoveryStatus()
                onDone("Batch complete: $applied sites categorized")
            } catch (e: Exception) {
                onDone("Error: ${e.message}")
            }
        }
    }

    // ── Admin: Users ─────────────────────────────────────────

    fun loadUsers() {
        viewModelScope.launch {
            try {
                users.value = withContext(Dispatchers.IO) { api.listUsers() }
            } catch (_: Exception) {}
        }
    }

    fun addUser(username: String, password: String, role: String, onDone: (String?) -> Unit) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { api.addUser(username, password, role) }
                loadUsers()
                onDone(null)
            } catch (e: Exception) {
                onDone(e.message)
            }
        }
    }

    fun deleteUser(id: Int) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { api.deleteUser(id) }
                loadUsers()
            } catch (_: Exception) {}
        }
    }

    // ── Admin: Sites ─────────────────────────────────────────

    fun addSite(url: String, title: String, keywords: List<String>, categories: List<String>, priority: Int, onDone: (String?) -> Unit) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { api.addSite(url, title, keywords, categories, priority) }
                loadDirectory()
                onDone(null)
            } catch (e: Exception) {
                onDone(e.message)
            }
        }
    }

    fun deleteSite(url: String) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { api.deleteSite(url) }
                loadDirectory()
            } catch (_: Exception) {}
        }
    }

    // ── Registration with verification code ─────────────────

    fun sendVerificationCode(
        username: String,
        password: String,
        email: String,
        interests: List<String>,
        emailFreq: String,
        onResult: (String?) -> Unit
    ) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) {
                    api.sendCode(username, password, email, interests, emailFreq)
                }
                onResult(null)
            } catch (e: Exception) {
                onResult(e.message ?: "Failed to send verification code")
            }
        }
    }

    fun verifyCode(email: String, code: String, onResult: (String?) -> Unit) {
        viewModelScope.launch {
            try {
                val resp = withContext(Dispatchers.IO) { api.verifyCode(email, code) }
                if (resp.ok == true && resp.user != null) {
                    currentUser.value = resp.user
                    isLoggedIn.value = true
                    saveSession()
                    onResult(null)
                } else {
                    onResult(resp.error ?: "Verification failed")
                }
            } catch (e: Exception) {
                onResult(e.message ?: "Connection error")
            }
        }
    }

    // ── Profile ─────────────────────────────────────────────

    fun loadProfile() {
        viewModelScope.launch {
            try {
                userProfile.value = withContext(Dispatchers.IO) { api.getProfile() }
            } catch (e: Exception) {
                error.value = "Failed to load profile: ${e.message}"
            }
        }
    }

    fun saveProfile(email: String, interests: List<String>, emailFreq: String, onDone: (String?) -> Unit) {
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { api.saveProfile(email, interests, emailFreq) }
                loadProfile()
                onDone(null)
            } catch (e: Exception) {
                onDone(e.message)
            }
        }
    }

    // ── Finance ─────────────────────────────────────────────

    fun searchFinance(query: String) {
        viewModelScope.launch {
            try {
                financeSearchResults.value = withContext(Dispatchers.IO) { api.financeSearch(query) }
            } catch (e: Exception) {
                financeSearchResults.value = emptyList()
            }
        }
    }

    fun loadQuote(symbol: String) {
        viewModelScope.launch {
            try {
                currentQuote.value = withContext(Dispatchers.IO) { api.financeQuote(symbol) }
            } catch (e: Exception) {
                error.value = "Failed to load quote: ${e.message}"
            }
        }
    }

    fun loadChart(symbol: String, period: String = "6mo", interval: String = "1d") {
        viewModelScope.launch {
            try {
                chartData.value = withContext(Dispatchers.IO) { api.financeChart(symbol, period, interval) }
            } catch (e: Exception) {
                chartData.value = emptyList()
            }
        }
    }
}
