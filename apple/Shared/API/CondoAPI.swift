import Foundation

actor CondoAPI {
    private var baseURL: String = ""
    private let session: URLSession
    private let decoder: JSONDecoder
    private let encoder: JSONEncoder

    init() {
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 15
        config.timeoutIntervalForResource = 30
        config.httpCookieAcceptPolicy = .always
        config.httpShouldSetCookies = true
        config.httpCookieStorage = HTTPCookieStorage.shared
        session = URLSession(configuration: config)

        decoder = JSONDecoder()
        encoder = JSONEncoder()
    }

    func setBaseURL(_ url: String) {
        baseURL = url.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
    }

    func getBaseURL() -> String {
        return baseURL
    }

    // MARK: - HTTP Primitives

    private func makeURL(_ path: String) throws -> URL {
        guard let url = URL(string: "\(baseURL)\(path)") else {
            throw APIError.invalidURL
        }
        return url
    }

    private func get<T: Decodable>(_ path: String) async throws -> T {
        let url = try makeURL(path)
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.setValue("application/json", forHTTPHeaderField: "Accept")

        let (data, response) = try await session.data(for: request)

        guard let httpResponse = response as? HTTPURLResponse else {
            throw APIError.networkError(URLError(.badServerResponse))
        }

        guard httpResponse.statusCode >= 200 && httpResponse.statusCode < 300 else {
            let body = String(data: data, encoding: .utf8) ?? ""
            throw APIError.httpError(httpResponse.statusCode, body)
        }

        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError.decodingError(error)
        }
    }

    private func getRaw(_ path: String) async throws -> Data {
        let url = try makeURL(path)
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.setValue("application/json", forHTTPHeaderField: "Accept")

        let (data, response) = try await session.data(for: request)

        guard let httpResponse = response as? HTTPURLResponse else {
            throw APIError.networkError(URLError(.badServerResponse))
        }

        guard httpResponse.statusCode >= 200 && httpResponse.statusCode < 300 else {
            let body = String(data: data, encoding: .utf8) ?? ""
            throw APIError.httpError(httpResponse.statusCode, body)
        }

        return data
    }

    private func post<T: Decodable>(_ path: String, body: Any) async throws -> T {
        let url = try makeURL(path)
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")

        if let encodable = body as? Encodable {
            request.httpBody = try encoder.encode(AnyEncodable(encodable))
        } else {
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
        }

        let (data, response) = try await session.data(for: request)

        guard let httpResponse = response as? HTTPURLResponse else {
            throw APIError.networkError(URLError(.badServerResponse))
        }

        guard (httpResponse.statusCode >= 200 && httpResponse.statusCode < 300)
              || httpResponse.statusCode == 401 else {
            let bodyStr = String(data: data, encoding: .utf8) ?? ""
            throw APIError.httpError(httpResponse.statusCode, bodyStr)
        }

        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError.decodingError(error)
        }
    }

    private func postDict(_ path: String, body: [String: Any]) async throws -> [String: AnyCodable] {
        let url = try makeURL(path)
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)

        let (data, response) = try await session.data(for: request)

        guard let httpResponse = response as? HTTPURLResponse else {
            throw APIError.networkError(URLError(.badServerResponse))
        }

        guard (httpResponse.statusCode >= 200 && httpResponse.statusCode < 300)
              || httpResponse.statusCode == 401 else {
            let bodyStr = String(data: data, encoding: .utf8) ?? ""
            throw APIError.httpError(httpResponse.statusCode, bodyStr)
        }

        return try decoder.decode([String: AnyCodable].self, from: data)
    }

    private func postRaw(_ path: String, body: [String: Any]) async throws {
        let url = try makeURL(path)
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)

        let (_, response) = try await session.data(for: request)
        guard let httpResponse = response as? HTTPURLResponse else { return }
        _ = httpResponse.statusCode
    }

    // MARK: - Connection

    func testConnection() async -> Bool {
        do {
            let _: SitesData = try await get("/api/sites")
            return true
        } catch {
            return false
        }
    }

    // MARK: - Auth

    func login(username: String, password: String, remember: Bool = false) async throws -> LoginResponse {
        let body: [String: Any] = [
            "username": username,
            "password": password,
            "remember": remember
        ]
        return try await post("/api/auth/login", body: body)
    }

    func register(username: String, password: String) async throws -> LoginResponse {
        let body: [String: Any] = ["username": username, "password": password]
        return try await post("/api/auth/register", body: body)
    }

    func sendCode(username: String, password: String, email: String,
                  interests: [String], emailFreq: String) async throws -> [String: AnyCodable] {
        let body: [String: Any] = [
            "username": username,
            "password": password,
            "email": email,
            "interests": interests,
            "email_freq": emailFreq
        ]
        return try await postDict("/api/auth/send-code", body: body)
    }

    func verifyCode(email: String, code: String) async throws -> LoginResponse {
        let body: [String: Any] = ["email": email, "code": code]
        return try await post("/api/auth/register", body: body)
    }

    func me() async throws -> User {
        return try await get("/api/auth/me")
    }

    func logout() async {
        do {
            try await postRaw("/api/auth/logout", body: [:])
        } catch { }
        // Clear cookies for the base URL
        if let url = URL(string: baseURL) {
            let cookies = HTTPCookieStorage.shared.cookies(for: url) ?? []
            for cookie in cookies {
                HTTPCookieStorage.shared.deleteCookie(cookie)
            }
        }
    }

    // MARK: - Directory

    func directory(query: String? = nil, category: String? = nil) async throws -> [DirectoryEntry] {
        var params: [String] = []
        if let q = query, !q.isEmpty {
            params.append("q=\(q.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? q)")
        }
        if let cat = category {
            params.append("category=\(cat.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? cat)")
        }
        let qs = params.isEmpty ? "" : "?" + params.joined(separator: "&")
        return try await get("/api/directory\(qs)")
    }

    func sites() async throws -> SitesData {
        return try await get("/api/sites")
    }

    func categories() async throws -> [String: CategoryData] {
        return try await get("/api/categories")
    }

    // MARK: - Search

    func search(query: String, category: String? = nil) async throws -> [DirectoryEntry] {
        var params = ["q=\(query.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? query)"]
        if let cat = category {
            params.append("category=\(cat.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? cat)")
        }
        return try await get("/api/directory?" + params.joined(separator: "&"))
    }

    // MARK: - Comparisons

    func listComparisons() async throws -> [SavedComparison] {
        return try await get("/api/comparisons")
    }

    func saveComparison(name: String, pinnedHosts: [String], intervalDays: Int = 49) async throws -> [String: AnyCodable] {
        let body: [String: Any] = [
            "name": name,
            "pinned_hosts": pinnedHosts,
            "interval_days": intervalDays
        ]
        return try await postDict("/api/comparisons/save", body: body)
    }

    func deleteComparison(id: Int) async throws -> [String: AnyCodable] {
        return try await postDict("/api/comparisons/delete", body: ["id": id])
    }

    func takeSnapshot(id: Int) async throws -> [String: AnyCodable] {
        return try await postDict("/api/comparisons/snapshot", body: ["id": id])
    }

    // MARK: - Notifications

    func notifications() async throws -> [AppNotification] {
        return try await get("/api/notifications")
    }

    func unreadCount() async throws -> Int {
        let data = try await getRaw("/api/notifications/count")
        let dict = try decoder.decode([String: AnyCodable].self, from: data)
        return dict["unread"]?.intValue ?? 0
    }

    func markNotificationRead(id: Int) async throws {
        try await postRaw("/api/notifications/read", body: ["id": id])
    }

    func markAllNotificationsRead() async throws {
        try await postRaw("/api/notifications/read", body: ["all": true])
    }

    // MARK: - Admin: Users

    func listUsers() async throws -> [User] {
        return try await get("/api/users")
    }

    func addUser(username: String, password: String, role: String) async throws -> [String: AnyCodable] {
        let body: [String: Any] = ["username": username, "password": password, "role": role]
        return try await postDict("/api/users/add", body: body)
    }

    func deleteUser(id: Int) async throws -> [String: AnyCodable] {
        return try await postDict("/api/users/delete", body: ["id": id])
    }

    // MARK: - Admin: Discovery

    func discoveryStatus() async throws -> DiscoveryStatus {
        return try await get("/api/discovery/status")
    }

    func submitSeed(url: String, depth: Int = 3) async throws -> [String: AnyCodable] {
        return try await postDict("/api/discovery/seed", body: ["url": url, "depth": depth])
    }

    func runDiscovery() async throws -> [String: AnyCodable] {
        return try await postDict("/api/discovery/run", body: [:])
    }

    func runBatch() async throws -> [String: AnyCodable] {
        return try await postDict("/api/discovery/batch", body: [:])
    }

    // MARK: - Admin: Sites

    func addSite(url: String, title: String, keywords: [String],
                 categories: [String], priority: Int) async throws -> [String: AnyCodable] {
        let body: [String: Any] = [
            "url": url, "title": title,
            "keywords": keywords, "categories": categories,
            "priority": priority
        ]
        return try await postDict("/api/sites/add", body: body)
    }

    func deleteSite(url: String) async throws -> [String: AnyCodable] {
        return try await postDict("/api/sites/delete", body: ["url": url])
    }

    // MARK: - Admin: Categories

    func addCategory(slug: String, description: String, keywords: [String]) async throws -> [String: AnyCodable] {
        let body: [String: Any] = ["slug": slug, "description": description, "keywords": keywords]
        return try await postDict("/api/categories/add", body: body)
    }

    func deleteCategory(slug: String) async throws -> [String: AnyCodable] {
        return try await postDict("/api/categories/delete", body: ["slug": slug])
    }

    // MARK: - Profile

    func getProfile() async throws -> UserProfile {
        return try await get("/api/profile")
    }

    func saveProfile(email: String, interests: [String], emailFreq: String) async throws -> [String: AnyCodable] {
        let body: [String: Any] = [
            "email": email,
            "interests": interests,
            "email_freq": emailFreq
        ]
        return try await postDict("/api/profile", body: body)
    }

    // MARK: - Finance

    func financeSearch(query: String) async throws -> [FinanceQuote] {
        let q = query.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? query
        return try await get("/api/finance/search?q=\(q)")
    }

    func financeQuote(symbol: String) async throws -> FinanceQuote {
        let s = symbol.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? symbol
        return try await get("/api/finance/quote?symbol=\(s)")
    }

    func financeChart(symbol: String, period: String = "6mo", interval: String = "1d") async throws -> [ChartPoint] {
        let s = symbol.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? symbol
        return try await get("/api/finance/chart?symbol=\(s)&period=\(period)&interval=\(interval)")
    }

    func financeMatchSites(hosts: [String] = []) async throws -> [FinanceQuote] {
        let qs = hosts.isEmpty ? "" : "?hosts=\(hosts.joined(separator: ","))"
        return try await get("/api/finance/match-sites\(qs)")
    }

    // MARK: - News

    func newsBriefing(symbols: [String]) async throws -> [String: AnyCodable] {
        let qs = symbols.isEmpty ? "" : "?symbols=\(symbols.joined(separator: ","))"
        return try await postDict("/api/news/briefing\(qs)", body: [:])
    }

    // MARK: - Locales

    func locales() async throws -> [String: [String: String]] {
        return try await get("/api/locales")
    }

    // MARK: - Discover

    func discoverSearch(query: String? = nil, category: String? = nil) async throws -> [DiscoverSearchResult] {
        var params: [String] = []
        if let q = query, !q.isEmpty {
            params.append("q=\(q.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? q)")
        }
        if let cat = category {
            params.append("category=\(cat.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? cat)")
        }
        let qs = params.isEmpty ? "" : "?" + params.joined(separator: "&")
        return try await get("/api/discover/search\(qs)")
    }

    func discoverAuto() async throws -> [String: AnyCodable] {
        return try await postDict("/api/discover/auto", body: [:])
    }
}

// MARK: - AnyEncodable wrapper

private struct AnyEncodable: Encodable {
    private let _encode: (Encoder) throws -> Void

    init(_ value: Encodable) {
        _encode = { encoder in
            try value.encode(to: encoder)
        }
    }

    func encode(to encoder: Encoder) throws {
        try _encode(encoder)
    }
}
