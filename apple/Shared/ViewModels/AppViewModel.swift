import Foundation
import SwiftUI

@MainActor
class AppViewModel: ObservableObject {
    let api = CondoAPI()

    // Connection state
    @Published var instanceUrl: String = ""
    @Published var isConnected: Bool = false
    @Published var isLoggedIn: Bool = false
    @Published var currentUser: User? = nil
    var isAdmin: Bool { currentUser?.role == "admin" }

    // Directory
    @Published var directory: [DirectoryEntry] = []
    @Published var categoryList: [String: CategoryData] = [:]
    @Published var isLoadingDirectory: Bool = false
    @Published var searchQuery: String = ""
    @Published var selectedCategory: String? = nil

    // Pinning / Compare
    @Published var pinnedHosts: Set<String> = []

    // Saved comparisons
    @Published var savedComparisons: [SavedComparison] = []

    // Notifications
    @Published var notifications: [AppNotification] = []
    @Published var unreadCount: Int = 0

    // Discovery (admin)
    @Published var discoveryStatus: DiscoveryStatus? = nil

    // Users (admin)
    @Published var users: [User] = []

    // Profile
    @Published var userProfile: UserProfile? = nil

    // Finance
    @Published var financeSearchResults: [FinanceQuote] = []
    @Published var currentQuote: FinanceQuote? = nil
    @Published var chartData: [ChartPoint] = []
    @Published var watchlist: [String] = []

    // i18n
    @Published var currentLang: String = "en"
    @Published var localeStrings: [String: [String: String]] = [:]

    // UI state
    @Published var error: String? = nil
    @Published var loading: Bool = false
    @Published var showSaveDialog: Bool = false

    private let defaults = UserDefaults.standard

    // MARK: - Init

    func initialize() async {
        let savedUrl = defaults.string(forKey: "instance_url") ?? ""
        let savedLang = defaults.string(forKey: "current_lang") ?? defaultLanguage()
        let savedWatchlist = defaults.stringArray(forKey: "terminal_watchlist") ?? []

        instanceUrl = savedUrl
        currentLang = savedLang
        watchlist = savedWatchlist.sorted()

        if !savedUrl.isEmpty {
            await api.setBaseURL(savedUrl)
            await checkConnection()
        }
    }

    private func defaultLanguage() -> String {
        let preferred = Locale.current.language.languageCode?.identifier ?? "en"
        let supported = ["en", "ja", "zh", "fr", "it", "de"]
        return supported.contains(preferred) ? preferred : "en"
    }

    // MARK: - i18n

    func t(_ key: String) -> String {
        return localeStrings[currentLang]?[key] ?? localeStrings["en"]?[key] ?? key
    }

    func loadLocales() async {
        do {
            let locales = try await api.locales()
            self.localeStrings = locales
        } catch { }
    }

    func setLanguage(_ lang: String) {
        currentLang = lang
        defaults.set(lang, forKey: "current_lang")
    }

    // MARK: - Connection

    func setInstance(_ url: String) {
        let cleanUrl = url.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        instanceUrl = cleanUrl
        defaults.set(cleanUrl, forKey: "instance_url")
        Task {
            await api.setBaseURL(cleanUrl)
        }
    }

    func checkConnection() async {
        let connected = await api.testConnection()
        isConnected = connected
        if connected {
            do {
                let user = try await api.me()
                currentUser = user
                isLoggedIn = true
            } catch {
                // Not logged in, but connected
            }
        }
    }

    // MARK: - Auth

    func login(username: String, password: String, remember: Bool) async -> String? {
        do {
            let resp = try await api.login(username: username, password: password, remember: remember)
            if resp.ok == true, let user = resp.user {
                currentUser = user
                isLoggedIn = true
                return nil
            } else {
                return resp.error ?? "Login failed"
            }
        } catch {
            return error.localizedDescription
        }
    }

    func register(username: String, password: String) async -> String? {
        do {
            let resp = try await api.register(username: username, password: password)
            if resp.ok == true, let user = resp.user {
                currentUser = user
                isLoggedIn = true
                return nil
            } else {
                return resp.error ?? "Registration failed"
            }
        } catch {
            return error.localizedDescription
        }
    }

    func sendVerificationCode(username: String, password: String, email: String,
                              interests: [String], emailFreq: String) async -> String? {
        do {
            _ = try await api.sendCode(username: username, password: password,
                                        email: email, interests: interests, emailFreq: emailFreq)
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    func verifyCode(email: String, code: String) async -> String? {
        do {
            let resp = try await api.verifyCode(email: email, code: code)
            if resp.ok == true, let user = resp.user {
                currentUser = user
                isLoggedIn = true
                return nil
            } else {
                return resp.error ?? "Verification failed"
            }
        } catch {
            return error.localizedDescription
        }
    }

    func logout() async {
        await api.logout()
        isLoggedIn = false
        currentUser = nil
    }

    // MARK: - Directory

    func loadDirectory() async {
        isLoadingDirectory = true
        do {
            let q = searchQuery.isEmpty ? nil : searchQuery
            let entries = try await api.directory(query: q, category: selectedCategory)
            directory = entries
        } catch {
            self.error = "Failed to load directory: \(error.localizedDescription)"
        }
        isLoadingDirectory = false
    }

    func loadCategories() async {
        do {
            let cats = try await api.categories()
            categoryList = cats
        } catch { }
    }

    func togglePin(_ hostname: String) {
        if pinnedHosts.contains(hostname) {
            pinnedHosts.remove(hostname)
        } else {
            pinnedHosts.insert(hostname)
        }
    }

    func clearPins() {
        pinnedHosts.removeAll()
    }

    // MARK: - Comparisons

    func loadComparisons() async {
        do {
            savedComparisons = try await api.listComparisons()
        } catch { }
    }

    func saveComparison(name: String, intervalDays: Int = 49) async {
        do {
            _ = try await api.saveComparison(name: name, pinnedHosts: Array(pinnedHosts), intervalDays: intervalDays)
            await loadComparisons()
        } catch {
            self.error = error.localizedDescription
        }
    }

    func deleteComparison(id: Int) async {
        do {
            _ = try await api.deleteComparison(id: id)
            await loadComparisons()
        } catch { }
    }

    func takeSnapshot(id: Int) async {
        do {
            _ = try await api.takeSnapshot(id: id)
        } catch { }
    }

    // MARK: - Notifications

    func loadNotifications() async {
        do {
            notifications = try await api.notifications()
            unreadCount = notifications.filter { !$0.read }.count
        } catch { }
    }

    func refreshUnreadCount() async {
        do {
            unreadCount = try await api.unreadCount()
        } catch { }
    }

    func markRead(id: Int) async {
        do {
            try await api.markNotificationRead(id: id)
            await loadNotifications()
        } catch { }
    }

    func markAllRead() async {
        do {
            try await api.markAllNotificationsRead()
            await loadNotifications()
        } catch { }
    }

    // MARK: - Admin: Discovery

    func loadDiscoveryStatus() async {
        do {
            discoveryStatus = try await api.discoveryStatus()
        } catch {
            self.error = error.localizedDescription
        }
    }

    func submitSeed(url: String, depth: Int) async -> String? {
        do {
            _ = try await api.submitSeed(url: url, depth: depth)
            await loadDiscoveryStatus()
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    func triggerDiscovery() async -> String {
        do {
            let result = try await api.runDiscovery()
            let added = result["added"]?.intValue ?? 0
            await loadDiscoveryStatus()
            return "Discovery complete: \(added) new sites"
        } catch {
            return "Error: \(error.localizedDescription)"
        }
    }

    func triggerBatch() async -> String {
        do {
            let result = try await api.runBatch()
            let applied = result["applied"]?.intValue ?? 0
            await loadDiscoveryStatus()
            return "Batch complete: \(applied) sites categorized"
        } catch {
            return "Error: \(error.localizedDescription)"
        }
    }

    // MARK: - Admin: Users

    func loadUsers() async {
        do {
            users = try await api.listUsers()
        } catch { }
    }

    func addUser(username: String, password: String, role: String) async -> String? {
        do {
            _ = try await api.addUser(username: username, password: password, role: role)
            await loadUsers()
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    func deleteUser(id: Int) async {
        do {
            _ = try await api.deleteUser(id: id)
            await loadUsers()
        } catch { }
    }

    // MARK: - Admin: Sites

    func addSite(url: String, title: String, keywords: [String],
                 categories: [String], priority: Int) async -> String? {
        do {
            _ = try await api.addSite(url: url, title: title, keywords: keywords,
                                       categories: categories, priority: priority)
            await loadDirectory()
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    func deleteSite(url: String) async {
        do {
            _ = try await api.deleteSite(url: url)
            await loadDirectory()
        } catch { }
    }

    // MARK: - Profile

    func loadProfile() async {
        do {
            userProfile = try await api.getProfile()
        } catch {
            self.error = "Failed to load profile: \(error.localizedDescription)"
        }
    }

    func saveProfile(email: String, interests: [String], emailFreq: String) async -> String? {
        do {
            _ = try await api.saveProfile(email: email, interests: interests, emailFreq: emailFreq)
            await loadProfile()
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    // MARK: - Finance

    func searchFinance(query: String) async {
        do {
            financeSearchResults = try await api.financeSearch(query: query)
        } catch {
            financeSearchResults = []
        }
    }

    func loadQuote(symbol: String) async {
        do {
            currentQuote = try await api.financeQuote(symbol: symbol)
        } catch {
            self.error = "Failed to load quote: \(error.localizedDescription)"
        }
    }

    func loadChart(symbol: String, period: String = "6mo", interval: String = "1d") async {
        do {
            chartData = try await api.financeChart(symbol: symbol, period: period, interval: interval)
        } catch {
            chartData = []
        }
    }

    // MARK: - Watchlist

    func addToWatchlist(_ symbol: String) {
        if !watchlist.contains(symbol) {
            watchlist.append(symbol)
            watchlist.sort()
            defaults.set(watchlist, forKey: "terminal_watchlist")
        }
    }

    func removeFromWatchlist(_ symbol: String) {
        watchlist.removeAll { $0 == symbol }
        defaults.set(watchlist, forKey: "terminal_watchlist")
    }

    func isInWatchlist(_ symbol: String) -> Bool {
        watchlist.contains(symbol)
    }
}
