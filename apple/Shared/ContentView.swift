import SwiftUI

struct ContentView: View {
    @EnvironmentObject var vm: AppViewModel

    var body: some View {
        Group {
            if vm.instanceUrl.isEmpty {
                SetupView()
            } else if !vm.isLoggedIn {
                LoginView()
            } else {
                MainAppView()
            }
        }
        #if os(macOS)
        .frame(minWidth: 800, minHeight: 600)
        #endif
    }
}

// MARK: - Main App View (post-login)

struct MainAppView: View {
    @EnvironmentObject var vm: AppViewModel

    var body: some View {
        #if os(macOS)
        macOSLayout
        #elseif os(tvOS)
        tvOSLayout
        #else
        iosLayout
        #endif
    }

    // MARK: - iOS / iPadOS

    #if os(iOS)
    @ViewBuilder
    private var iosLayout: some View {
        if UIDevice.current.userInterfaceIdiom == .pad {
            iPadLayout
        } else {
            iPhoneLayout
        }
    }

    private var iPhoneLayout: some View {
        TabView {
            NavigationStack {
                DirectoryView()
                    .navigationTitle("Directory")
            }
            .tabItem {
                Label("Directory", systemImage: "list.bullet")
            }

            NavigationStack {
                SearchView()
                    .navigationTitle("Search")
            }
            .tabItem {
                Label("Search", systemImage: "magnifyingglass")
            }

            NavigationStack {
                TerminalView()
            }
            .tabItem {
                Label("Terminal", systemImage: "chart.bar")
            }

            NavigationStack {
                NewsView()
                    .navigationTitle("News")
            }
            .tabItem {
                Label("News", systemImage: "newspaper")
            }

            NavigationStack {
                ProfileView()
                    .navigationTitle("Profile")
            }
            .tabItem {
                Label("Profile", systemImage: "person.circle")
            }
        }
        .tint(Color.condoAccent)
    }

    private var iPadLayout: some View {
        NavigationSplitView {
            iPadSidebar
        } detail: {
            DirectoryView()
        }
        .tint(Color.condoAccent)
    }

    private var iPadSidebar: some View {
        List {
            NavigationLink {
                DirectoryView()
            } label: {
                Label("Directory", systemImage: "list.bullet")
            }

            NavigationLink {
                SearchView()
            } label: {
                Label("Search", systemImage: "magnifyingglass")
            }

            NavigationLink {
                TerminalView()
            } label: {
                Label("Terminal", systemImage: "chart.bar")
            }

            NavigationLink {
                NewsView()
            } label: {
                Label("News", systemImage: "newspaper")
            }

            NavigationLink {
                CompareView()
            } label: {
                Label("Compare", systemImage: "arrow.left.arrow.right")
            }

            NavigationLink {
                HeatMapView()
            } label: {
                Label("Heat Map", systemImage: "square.grid.3x3")
            }

            NavigationLink {
                SavedView()
            } label: {
                Label {
                    Text("Saved")
                } icon: {
                    Image(systemName: "bookmark")
                }
            }

            NavigationLink {
                NotificationsView()
            } label: {
                Label {
                    HStack {
                        Text("Alerts")
                        if vm.unreadCount > 0 {
                            Text("\(vm.unreadCount)")
                                .font(.caption2)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2)
                                .background(Color.red)
                                .foregroundColor(.white)
                                .clipShape(Capsule())
                        }
                    }
                } icon: {
                    Image(systemName: "bell")
                }
            }

            NavigationLink {
                ProfileView()
            } label: {
                Label("Profile", systemImage: "person.circle")
            }

            if vm.isAdmin {
                NavigationLink {
                    AdminView()
                } label: {
                    Label("Admin", systemImage: "gearshape.2")
                }
            }
        }
        .navigationTitle(".condo")
        .listStyle(.sidebar)
    }
    #endif

    // MARK: - macOS

    #if os(macOS)
    @State private var selectedTab: SidebarTab = .directory

    private var macOSLayout: some View {
        NavigationSplitView {
            List(selection: $selectedTab) {
                Section("Browse") {
                    Label("Directory", systemImage: "list.bullet")
                        .tag(SidebarTab.directory)
                    Label("Search", systemImage: "magnifyingglass")
                        .tag(SidebarTab.search)
                    Label("Compare", systemImage: "arrow.left.arrow.right")
                        .tag(SidebarTab.compare)
                    Label("Heat Map", systemImage: "square.grid.3x3")
                        .tag(SidebarTab.heatmap)
                }

                Section("Finance") {
                    Label("Terminal", systemImage: "chart.bar")
                        .tag(SidebarTab.terminal)
                    Label("News", systemImage: "newspaper")
                        .tag(SidebarTab.news)
                }

                Section("Account") {
                    Label("Saved", systemImage: "bookmark")
                        .tag(SidebarTab.saved)
                    Label {
                        HStack {
                            Text("Alerts")
                            if vm.unreadCount > 0 {
                                Text("\(vm.unreadCount)")
                                    .font(.caption2)
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 2)
                                    .background(Color.red)
                                    .foregroundColor(.white)
                                    .clipShape(Capsule())
                            }
                        }
                    } icon: {
                        Image(systemName: "bell")
                    }
                    .tag(SidebarTab.notifications)
                    Label("Profile", systemImage: "person.circle")
                        .tag(SidebarTab.profile)
                }

                if vm.isAdmin {
                    Section("Admin") {
                        Label("Admin Panel", systemImage: "gearshape.2")
                            .tag(SidebarTab.admin)
                    }
                }
            }
            .navigationTitle(".condo")
            .listStyle(.sidebar)
        } detail: {
            macOSDetail
        }
        .tint(Color.condoAccent)
    }

    @ViewBuilder
    private var macOSDetail: some View {
        switch selectedTab {
        case .directory:
            DirectoryView()
        case .search:
            SearchView()
        case .terminal:
            TerminalView()
        case .news:
            NewsView()
        case .compare:
            CompareView()
        case .heatmap:
            HeatMapView()
        case .saved:
            SavedView()
        case .notifications:
            NotificationsView()
        case .profile:
            ProfileView()
        case .admin:
            AdminView()
        }
    }
    #endif

    // MARK: - tvOS

    #if os(tvOS)
    private var tvOSLayout: some View {
        TabView {
            NavigationStack {
                DirectoryView()
                    .navigationTitle("Directory")
            }
            .tabItem {
                Label("Directory", systemImage: "list.bullet")
            }

            NavigationStack {
                SearchView()
                    .navigationTitle("Search")
            }
            .tabItem {
                Label("Search", systemImage: "magnifyingglass")
            }

            NavigationStack {
                TerminalView()
            }
            .tabItem {
                Label("Terminal", systemImage: "chart.bar")
            }

            NavigationStack {
                NewsView()
                    .navigationTitle("News")
            }
            .tabItem {
                Label("News", systemImage: "newspaper")
            }

            NavigationStack {
                ProfileView()
                    .navigationTitle("Profile")
            }
            .tabItem {
                Label("Profile", systemImage: "person.circle")
            }
        }
    }
    #endif
}

// MARK: - Sidebar Tab

enum SidebarTab: String, Hashable {
    case directory, search, terminal, news, compare, heatmap, saved, notifications, profile, admin
}

// MARK: - Color Extensions

extension Color {
    static let condoPrimary = Color(red: 0.09, green: 0.09, blue: 0.09) // #171717
    static let condoAccent = Color(red: 1.0, green: 0.55, blue: 0.0) // #ff8c00
    static let condoPurple = Color(red: 0.357, green: 0.129, blue: 0.714) // #5B21B6
    static let condoPurple600 = Color(red: 0.427, green: 0.157, blue: 0.851)
    static let condoPurple500 = Color(red: 0.486, green: 0.227, blue: 0.929)
    static let condoPurple100 = Color(red: 0.929, green: 0.914, blue: 0.996)
    static let condoPurple50 = Color(red: 0.961, green: 0.953, blue: 1.0)
    static let scoreGreen = Color(red: 0.133, green: 0.773, blue: 0.369)
    static let scoreYellow = Color(red: 0.984, green: 0.749, blue: 0.141)
    static let errorRed = Color(red: 0.937, green: 0.267, blue: 0.267)

    static let termBg = Color(red: 0.039, green: 0.039, blue: 0.039)
    static let termSurface = Color(red: 0.078, green: 0.078, blue: 0.078)
    static let termBorder = Color(red: 0.165, green: 0.165, blue: 0.165)
    static let termGreen = Color(red: 0.0, green: 0.784, blue: 0.325)
    static let termRed = Color(red: 1.0, green: 0.09, blue: 0.267)
    static let termText = Color(red: 0.878, green: 0.878, blue: 0.878)
    static let termDimText = Color(red: 0.502, green: 0.502, blue: 0.502)
}

// MARK: - Pill Colors

let pillColors: [Color] = [
    Color(red: 0.486, green: 0.227, blue: 0.929),
    Color(red: 0.145, green: 0.388, blue: 0.922),
    Color(red: 0.020, green: 0.588, blue: 0.412),
    Color(red: 0.851, green: 0.467, blue: 0.024),
    Color(red: 0.863, green: 0.149, blue: 0.149),
    Color(red: 0.486, green: 0.227, blue: 0.929),
    Color(red: 0.033, green: 0.569, blue: 0.698),
    Color(red: 0.882, green: 0.114, blue: 0.282),
    Color(red: 0.310, green: 0.275, blue: 0.898),
    Color(red: 0.082, green: 0.502, blue: 0.235),
    Color(red: 0.706, green: 0.325, blue: 0.035),
    Color(red: 0.576, green: 0.200, blue: 0.918)
]
