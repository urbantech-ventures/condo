import Foundation

// MARK: - Auth

struct User: Codable, Identifiable, Equatable {
    let id: Int
    let username: String
    let role: String
}

struct LoginResponse: Codable {
    let ok: Bool?
    let error: String?
    let user: User?
}

// MARK: - Directory

struct DirectoryEntry: Codable, Identifiable, Equatable {
    var id: String { hostname }
    let hostname: String
    let title: String
    let url: String
    let pages: Int
    let keywords: [String]
    let categories: [String]
    let cat_scores: [String: Double]
    let rating: Double
    let match_pct: Int?

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        hostname = try container.decode(String.self, forKey: .hostname)
        title = try container.decode(String.self, forKey: .title)
        url = try container.decode(String.self, forKey: .url)
        pages = try container.decodeIfPresent(Int.self, forKey: .pages) ?? 0
        keywords = try container.decodeIfPresent([String].self, forKey: .keywords) ?? []
        categories = try container.decodeIfPresent([String].self, forKey: .categories) ?? []
        cat_scores = try container.decodeIfPresent([String: Double].self, forKey: .cat_scores) ?? [:]
        rating = try container.decodeIfPresent(Double.self, forKey: .rating) ?? 0.0
        match_pct = try container.decodeIfPresent(Int.self, forKey: .match_pct)
    }

    init(hostname: String, title: String, url: String, pages: Int = 0,
         keywords: [String] = [], categories: [String] = [],
         cat_scores: [String: Double] = [:], rating: Double = 0.0,
         match_pct: Int? = nil) {
        self.hostname = hostname
        self.title = title
        self.url = url
        self.pages = pages
        self.keywords = keywords
        self.categories = categories
        self.cat_scores = cat_scores
        self.rating = rating
        self.match_pct = match_pct
    }
}

// MARK: - Categories

struct CategoryData: Codable, Equatable {
    let description: String
    let keywords: [String]

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        description = try container.decodeIfPresent(String.self, forKey: .description) ?? ""
        keywords = try container.decodeIfPresent([String].self, forKey: .keywords) ?? []
    }

    init(description: String = "", keywords: [String] = []) {
        self.description = description
        self.keywords = keywords
    }
}

struct SitesData: Codable {
    let categories: [String: CategoryData]
    let sites: [SiteEntry]

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        categories = try container.decodeIfPresent([String: CategoryData].self, forKey: .categories) ?? [:]
        sites = try container.decodeIfPresent([SiteEntry].self, forKey: .sites) ?? []
    }
}

struct SiteEntry: Codable, Identifiable, Equatable {
    var id: String { url }
    let url: String
    let title: String
    let keywords: [String]
    let categories: [String]
    let priority: Int

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        url = try container.decode(String.self, forKey: .url)
        title = try container.decodeIfPresent(String.self, forKey: .title) ?? ""
        keywords = try container.decodeIfPresent([String].self, forKey: .keywords) ?? []
        categories = try container.decodeIfPresent([String].self, forKey: .categories) ?? []
        priority = try container.decodeIfPresent(Int.self, forKey: .priority) ?? 5
    }
}

// MARK: - Comparisons

struct SavedComparison: Codable, Identifiable, Equatable {
    let id: Int
    let name: String
    let pinned_hosts: [String]
    let created_at: String
    let interval_days: Int

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(Int.self, forKey: .id)
        name = try container.decode(String.self, forKey: .name)
        pinned_hosts = try container.decode([String].self, forKey: .pinned_hosts)
        created_at = try container.decode(String.self, forKey: .created_at)
        interval_days = try container.decodeIfPresent(Int.self, forKey: .interval_days) ?? 49
    }
}

// MARK: - Notifications

struct AppNotification: Codable, Identifiable, Equatable {
    let id: Int
    let comparison_id: Int?
    let type: String
    let message: String
    let read: Bool
    let created_at: String

    static func == (lhs: AppNotification, rhs: AppNotification) -> Bool {
        lhs.id == rhs.id && lhs.read == rhs.read
    }

    enum CodingKeys: String, CodingKey {
        case id, comparison_id, type, message, read, created_at
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(Int.self, forKey: .id)
        comparison_id = try container.decodeIfPresent(Int.self, forKey: .comparison_id)
        type = try container.decode(String.self, forKey: .type)
        message = try container.decode(String.self, forKey: .message)
        read = try container.decodeIfPresent(Bool.self, forKey: .read) ?? false
        created_at = try container.decode(String.self, forKey: .created_at)
    }
}

// MARK: - Discovery

struct DiscoveryStatus: Codable, Equatable {
    let solr_hosts: Int
    let known_sites: Int
    let site_cap: Int
    let new_in_solr: Int
    let queue_pending: Int

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        solr_hosts = try container.decodeIfPresent(Int.self, forKey: .solr_hosts) ?? 0
        known_sites = try container.decodeIfPresent(Int.self, forKey: .known_sites) ?? 0
        site_cap = try container.decodeIfPresent(Int.self, forKey: .site_cap) ?? 20000
        new_in_solr = try container.decodeIfPresent(Int.self, forKey: .new_in_solr) ?? 0
        queue_pending = try container.decodeIfPresent(Int.self, forKey: .queue_pending) ?? 0
    }
}

// MARK: - Finance

struct FinanceQuote: Codable, Identifiable, Equatable {
    var id: String { symbol }
    let symbol: String
    let name: String
    let price: Double
    let change: Double
    let changePct: Double
    let volume: Int64
    let high52: Double
    let low52: Double
    let exchange: String
    let currency: String

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        symbol = try container.decodeIfPresent(String.self, forKey: .symbol) ?? ""
        name = try container.decodeIfPresent(String.self, forKey: .name) ?? ""
        price = try container.decodeIfPresent(Double.self, forKey: .price) ?? 0.0
        change = try container.decodeIfPresent(Double.self, forKey: .change) ?? 0.0
        changePct = try container.decodeIfPresent(Double.self, forKey: .changePct) ?? 0.0
        volume = try container.decodeIfPresent(Int64.self, forKey: .volume) ?? 0
        high52 = try container.decodeIfPresent(Double.self, forKey: .high52) ?? 0.0
        low52 = try container.decodeIfPresent(Double.self, forKey: .low52) ?? 0.0
        exchange = try container.decodeIfPresent(String.self, forKey: .exchange) ?? ""
        currency = try container.decodeIfPresent(String.self, forKey: .currency) ?? "USD"
    }

    init(symbol: String, name: String, price: Double = 0, change: Double = 0,
         changePct: Double = 0, volume: Int64 = 0, high52: Double = 0,
         low52: Double = 0, exchange: String = "", currency: String = "USD") {
        self.symbol = symbol
        self.name = name
        self.price = price
        self.change = change
        self.changePct = changePct
        self.volume = volume
        self.high52 = high52
        self.low52 = low52
        self.exchange = exchange
        self.currency = currency
    }
}

struct ChartPoint: Codable, Identifiable, Equatable {
    var id: Int64 { t }
    let t: Int64
    let c: Double
    let v: Int64

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        t = try container.decodeIfPresent(Int64.self, forKey: .t) ?? 0
        c = try container.decodeIfPresent(Double.self, forKey: .c) ?? 0.0
        v = try container.decodeIfPresent(Int64.self, forKey: .v) ?? 0
    }

    init(t: Int64, c: Double, v: Int64 = 0) {
        self.t = t
        self.c = c
        self.v = v
    }
}

// MARK: - Profile

struct UserProfile: Codable, Equatable {
    let user_id: Int
    let username: String
    let role: String
    let email: String
    let interests: [String]
    let email_freq: String
    let recommendations: [String: [DirectoryEntry]]

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        user_id = try container.decodeIfPresent(Int.self, forKey: .user_id) ?? 0
        username = try container.decodeIfPresent(String.self, forKey: .username) ?? ""
        role = try container.decodeIfPresent(String.self, forKey: .role) ?? ""
        email = try container.decodeIfPresent(String.self, forKey: .email) ?? ""
        interests = try container.decodeIfPresent([String].self, forKey: .interests) ?? []
        email_freq = try container.decodeIfPresent(String.self, forKey: .email_freq) ?? "weekly"
        recommendations = try container.decodeIfPresent([String: [DirectoryEntry]].self, forKey: .recommendations) ?? [:]
    }

    init(user_id: Int = 0, username: String = "", role: String = "",
         email: String = "", interests: [String] = [],
         email_freq: String = "weekly",
         recommendations: [String: [DirectoryEntry]] = [:]) {
        self.user_id = user_id
        self.username = username
        self.role = role
        self.email = email
        self.interests = interests
        self.email_freq = email_freq
        self.recommendations = recommendations
    }
}

// MARK: - Registration

struct SendCodeRequest: Codable {
    let username: String
    let password: String
    let email: String
    let interests: [String]
    let email_freq: String
}

struct VerifyCodeRequest: Codable {
    let email: String
    let code: String
}

struct ProfileUpdateRequest: Codable {
    let email: String
    let interests: [String]
    let email_freq: String
}

// MARK: - Discover

struct DiscoverSearchResult: Codable, Identifiable, Equatable {
    var id: String { url }
    let url: String
    let title: String
    let description: String
    let category: String

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        url = try container.decodeIfPresent(String.self, forKey: .url) ?? ""
        title = try container.decodeIfPresent(String.self, forKey: .title) ?? ""
        description = try container.decodeIfPresent(String.self, forKey: .description) ?? ""
        category = try container.decodeIfPresent(String.self, forKey: .category) ?? ""
    }
}
