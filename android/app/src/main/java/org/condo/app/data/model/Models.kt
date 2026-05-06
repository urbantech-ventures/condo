package org.condo.app.data.model

data class User(
    val id: Int,
    val username: String,
    val role: String
)

data class LoginResponse(
    val ok: Boolean? = null,
    val error: String? = null,
    val user: User? = null
)

data class DirectoryEntry(
    val hostname: String,
    val title: String,
    val url: String,
    val pages: Int = 0,
    val keywords: List<String> = emptyList(),
    val categories: List<String> = emptyList(),
    val cat_scores: Map<String, Double> = emptyMap(),
    val rating: Double = 0.0,
    val match_pct: Int? = null
)

data class Category(
    val slug: String,
    val description: String,
    val keywords: List<String> = emptyList()
)

data class SitesData(
    val categories: Map<String, CategoryData> = emptyMap(),
    val sites: List<SiteEntry> = emptyList()
)

data class CategoryData(
    val description: String = "",
    val keywords: List<String> = emptyList()
)

data class SiteEntry(
    val url: String,
    val title: String = "",
    val keywords: List<String> = emptyList(),
    val categories: List<String> = emptyList(),
    val priority: Int = 5
)

data class SavedComparison(
    val id: Int,
    val name: String,
    val pinned_hosts: List<String>,
    val created_at: String,
    val interval_days: Int = 49
)

data class Notification(
    val id: Int,
    val comparison_id: Int? = null,
    val type: String,
    val message: String,
    val data: Map<String, Any> = emptyMap(),
    val read: Boolean = false,
    val created_at: String
)

data class DiscoveryStatus(
    val solr_hosts: Int = 0,
    val known_sites: Int = 0,
    val site_cap: Int = 20000,
    val new_in_solr: Int = 0,
    val queue_pending: Int = 0
)

data class ApiResult<T>(
    val ok: Boolean = false,
    val error: String? = null,
    val data: T? = null
)

data class FinanceQuote(
    val symbol: String = "",
    val name: String = "",
    val price: Double = 0.0,
    val change: Double = 0.0,
    val changePct: Double = 0.0,
    val volume: Long = 0,
    val high52: Double = 0.0,
    val low52: Double = 0.0,
    val exchange: String = "",
    val currency: String = "USD"
)

data class ChartPoint(
    val t: Long = 0,
    val c: Double = 0.0,
    val v: Long = 0
)

data class UserProfile(
    val user_id: Int = 0,
    val username: String = "",
    val role: String = "",
    val email: String = "",
    val interests: List<String> = emptyList(),
    val email_freq: String = "weekly",
    val recommendations: Map<String, List<DirectoryEntry>> = emptyMap()
)

data class SendCodeRequest(
    val username: String,
    val password: String,
    val email: String,
    val interests: List<String> = emptyList(),
    val email_freq: String = "weekly"
)

data class VerifyCodeRequest(
    val email: String,
    val code: String
)

data class ProfileUpdateRequest(
    val email: String,
    val interests: List<String>,
    val email_freq: String
)

data class DiscoverSearchResult(
    val url: String = "",
    val title: String = "",
    val description: String = "",
    val category: String = ""
)
