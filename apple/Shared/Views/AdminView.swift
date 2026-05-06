import SwiftUI

struct AdminView: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var selectedTab = 0

    var body: some View {
        VStack(spacing: 0) {
            // Tab selector
            Picker("Section", selection: $selectedTab) {
                Text("Discovery").tag(0)
                Text("Sites").tag(1)
                Text("Users").tag(2)
                Text("Settings").tag(3)
            }
            .pickerStyle(.segmented)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)

            switch selectedTab {
            case 0: DiscoveryTab()
            case 1: SitesTab()
            case 2: UsersTab()
            case 3: SettingsTab()
            default: EmptyView()
            }
        }
    }
}

// MARK: - Discovery Tab

private struct DiscoveryTab: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var seedUrl = ""
    @State private var seedDepth = "2"
    @State private var seedError: String? = nil
    @State private var statusMessage: String? = nil
    @State private var isRunning = false

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                // Status card
                if let status = vm.discoveryStatus {
                    statusCard(status)
                } else {
                    ProgressView()
                        .tint(.condoPurple)
                        .padding(24)
                }

                // Seed form
                VStack(alignment: .leading, spacing: 12) {
                    Text("Submit Seed URL")
                        .font(.headline)

                    TextField("https://example.com", text: $seedUrl)
                        .textFieldStyle(.roundedBorder)

                    TextField("Crawl depth", text: $seedDepth)
                        .textFieldStyle(.roundedBorder)
                        #if os(iOS)
                        .keyboardType(.numberPad)
                        #endif

                    if let err = seedError {
                        Text(err)
                            .font(.caption)
                            .foregroundColor(.errorRed)
                    }

                    Button("Submit Seed") {
                        Task {
                            let err = await vm.submitSeed(url: seedUrl, depth: Int(seedDepth) ?? 2)
                            if let err {
                                seedError = err
                            } else {
                                seedUrl = ""
                                seedDepth = "2"
                                statusMessage = "Seed submitted"
                            }
                        }
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.condoPurple)
                    .disabled(seedUrl.isEmpty)
                }
                .padding(16)
                .background(Color.systemBackground)
                .clipShape(RoundedRectangle(cornerRadius: 12))
                .shadow(color: .black.opacity(0.05), radius: 2)

                // Actions
                VStack(alignment: .leading, spacing: 12) {
                    Text("Actions")
                        .font(.headline)

                    Button {
                        isRunning = true
                        Task {
                            statusMessage = await vm.triggerDiscovery()
                            isRunning = false
                        }
                    } label: {
                        Label("Run Discovery", systemImage: "safari")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.condoPurple600)
                    .disabled(isRunning)

                    Button {
                        isRunning = true
                        Task {
                            statusMessage = await vm.triggerBatch()
                            isRunning = false
                        }
                    } label: {
                        Label("Run Batch Categorization", systemImage: "square.grid.2x2")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.condoPurple500)
                    .disabled(isRunning)

                    if isRunning {
                        ProgressView()
                            .tint(.condoPurple)
                            .frame(maxWidth: .infinity)
                    }

                    if let msg = statusMessage {
                        Text(msg)
                            .font(.caption)
                            .foregroundColor(.condoPurple600)
                    }
                }
                .padding(16)
                .background(Color.systemBackground)
                .clipShape(RoundedRectangle(cornerRadius: 12))
                .shadow(color: .black.opacity(0.05), radius: 2)
            }
            .padding(16)
        }
        .task {
            await vm.loadDiscoveryStatus()
        }
    }

    private func statusCard(_ status: DiscoveryStatus) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Discovery Status")
                .font(.headline)
                .foregroundColor(.condoPurple)

            statusRow("Solr hosts", "\(status.solr_hosts)")
            statusRow("Known sites", "\(status.known_sites) / \(status.site_cap)")
            statusRow("New in Solr", "\(status.new_in_solr)")
            statusRow("Queue pending", "\(status.queue_pending)")
        }
        .padding(16)
        .background(Color.condoPurple50)
        .clipShape(RoundedRectangle(cornerRadius: 12))
    }

    private func statusRow(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label)
                .foregroundColor(.secondary)
            Spacer()
            Text(value)
                .fontWeight(.medium)
        }
    }
}

// MARK: - Sites Tab

private struct SitesTab: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var showAddForm = false
    @State private var addUrl = ""
    @State private var addTitle = ""
    @State private var addKeywords = ""
    @State private var addCategories = ""
    @State private var addPriority = "5"
    @State private var addError: String? = nil
    @State private var deleteTarget: String? = nil

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Spacer()
                Button {
                    showAddForm.toggle()
                } label: {
                    Label(showAddForm ? "Cancel" : "Add Site",
                          systemImage: showAddForm ? "xmark" : "plus")
                }
                .foregroundColor(.condoPurple)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 8)

            if showAddForm {
                addSiteForm
            }

            List {
                ForEach(vm.directory) { entry in
                    HStack {
                        VStack(alignment: .leading) {
                            Text(entry.hostname)
                                .font(.callout)
                                .fontWeight(.medium)
                            if !entry.title.isEmpty {
                                Text(entry.title)
                                    .font(.caption)
                                    .foregroundColor(.secondary)
                            }
                        }
                        Spacer()
                        Button {
                            deleteTarget = entry.url
                        } label: {
                            Image(systemName: "trash")
                                .foregroundColor(.errorRed)
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            .listStyle(.plain)
        }
        .task {
            await vm.loadDirectory()
        }
        .alert("Delete site?", isPresented: Binding(
            get: { deleteTarget != nil },
            set: { if !$0 { deleteTarget = nil } }
        )) {
            Button("Delete", role: .destructive) {
                if let url = deleteTarget {
                    Task { await vm.deleteSite(url: url) }
                }
                deleteTarget = nil
            }
            Button("Cancel", role: .cancel) { deleteTarget = nil }
        } message: {
            Text("Remove \"\(deleteTarget ?? "")\" from the directory?")
        }
    }

    private var addSiteForm: some View {
        VStack(spacing: 8) {
            TextField("URL", text: $addUrl)
                .textFieldStyle(.roundedBorder)
            TextField("Title", text: $addTitle)
                .textFieldStyle(.roundedBorder)
            TextField("Keywords (comma-separated)", text: $addKeywords)
                .textFieldStyle(.roundedBorder)
            TextField("Categories (comma-separated)", text: $addCategories)
                .textFieldStyle(.roundedBorder)
            TextField("Priority (1-10)", text: $addPriority)
                .textFieldStyle(.roundedBorder)
                #if os(iOS)
                .keyboardType(.numberPad)
                #endif

            if let err = addError {
                Text(err)
                    .font(.caption)
                    .foregroundColor(.errorRed)
            }

            Button("Add Site") {
                let kws = addKeywords.split(separator: ",").map { String($0).trimmingCharacters(in: .whitespaces) }
                let cats = addCategories.split(separator: ",").map { String($0).trimmingCharacters(in: .whitespaces) }

                Task {
                    let err = await vm.addSite(
                        url: addUrl, title: addTitle,
                        keywords: kws, categories: cats,
                        priority: Int(addPriority) ?? 5
                    )
                    if let err {
                        addError = err
                    } else {
                        addUrl = ""
                        addTitle = ""
                        addKeywords = ""
                        addCategories = ""
                        addPriority = "5"
                        showAddForm = false
                    }
                }
            }
            .buttonStyle(.borderedProminent)
            .tint(.condoPurple)
            .disabled(addUrl.isEmpty)
        }
        .padding(16)
    }
}

// MARK: - Users Tab

private struct UsersTab: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var showAddForm = false
    @State private var newUsername = ""
    @State private var newPassword = ""
    @State private var newRole = "viewer"
    @State private var addError: String? = nil
    @State private var deleteTarget: Int? = nil

    private let roles = ["viewer", "editor", "admin"]

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Spacer()
                Button {
                    showAddForm.toggle()
                } label: {
                    Label(showAddForm ? "Cancel" : "Add User",
                          systemImage: showAddForm ? "xmark" : "person.badge.plus")
                }
                .foregroundColor(.condoPurple)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 8)

            if showAddForm {
                addUserForm
            }

            List {
                ForEach(vm.users) { user in
                    HStack {
                        Image(systemName: userIcon(user.role))
                            .foregroundColor(userColor(user.role))
                        VStack(alignment: .leading) {
                            Text(user.username)
                                .font(.callout)
                                .fontWeight(.medium)
                            Text(user.role)
                                .font(.caption)
                                .foregroundColor(.secondary)
                        }
                        Spacer()
                        Button {
                            deleteTarget = user.id
                        } label: {
                            Image(systemName: "trash")
                                .foregroundColor(.errorRed)
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            .listStyle(.plain)
        }
        .task {
            await vm.loadUsers()
        }
        .alert("Delete user?", isPresented: Binding(
            get: { deleteTarget != nil },
            set: { if !$0 { deleteTarget = nil } }
        )) {
            Button("Delete", role: .destructive) {
                if let id = deleteTarget {
                    Task { await vm.deleteUser(id: id) }
                }
                deleteTarget = nil
            }
            Button("Cancel", role: .cancel) { deleteTarget = nil }
        } message: {
            let user = vm.users.first { $0.id == deleteTarget }
            Text("Remove user \"\(user?.username ?? "")\"?")
        }
    }

    private var addUserForm: some View {
        VStack(spacing: 8) {
            TextField("Username", text: $newUsername)
                .textFieldStyle(.roundedBorder)
            SecureField("Password", text: $newPassword)
                .textFieldStyle(.roundedBorder)

            Picker("Role", selection: $newRole) {
                ForEach(roles, id: \.self) { role in
                    Text(role.capitalized).tag(role)
                }
            }
            .pickerStyle(.segmented)

            if let err = addError {
                Text(err)
                    .font(.caption)
                    .foregroundColor(.errorRed)
            }

            Button("Add User") {
                Task {
                    let err = await vm.addUser(username: newUsername, password: newPassword, role: newRole)
                    if let err {
                        addError = err
                    } else {
                        newUsername = ""
                        newPassword = ""
                        newRole = "viewer"
                        showAddForm = false
                    }
                }
            }
            .buttonStyle(.borderedProminent)
            .tint(.condoPurple)
            .disabled(newUsername.isEmpty || newPassword.isEmpty)
        }
        .padding(16)
    }

    private func userIcon(_ role: String) -> String {
        switch role {
        case "admin": return "person.badge.shield.checkmark"
        case "editor": return "pencil.circle"
        default: return "person"
        }
    }

    private func userColor(_ role: String) -> Color {
        switch role {
        case "admin": return .condoPurple
        case "editor": return .condoPurple500
        default: return .secondary
        }
    }
}

// MARK: - Settings Tab

private struct SettingsTab: View {
    @EnvironmentObject var vm: AppViewModel

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                // Current user
                VStack(alignment: .leading, spacing: 12) {
                    Text("Current User")
                        .font(.headline)

                    if let user = vm.currentUser {
                        HStack {
                            Image(systemName: "person.circle.fill")
                                .font(.system(size: 40))
                                .foregroundColor(.condoPurple)
                            VStack(alignment: .leading) {
                                Text(user.username)
                                    .font(.callout)
                                    .fontWeight(.medium)
                                Text(user.role.capitalized)
                                    .font(.caption)
                                    .foregroundColor(.secondary)
                            }
                        }
                    } else {
                        Text("Not logged in")
                            .foregroundColor(.secondary)
                    }
                }
                .padding(16)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.systemBackground)
                .clipShape(RoundedRectangle(cornerRadius: 12))
                .shadow(color: .black.opacity(0.05), radius: 2)

                // Instance info
                VStack(alignment: .leading, spacing: 12) {
                    Text("Instance")
                        .font(.headline)

                    HStack {
                        Image(systemName: "cloud")
                            .foregroundColor(.condoPurple600)
                        Text(vm.instanceUrl.isEmpty ? "Not configured" : vm.instanceUrl)
                            .foregroundColor(vm.instanceUrl.isEmpty ? .secondary : .primary)
                    }
                }
                .padding(16)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.systemBackground)
                .clipShape(RoundedRectangle(cornerRadius: 12))
                .shadow(color: .black.opacity(0.05), radius: 2)

                // Logout
                Button {
                    Task { await vm.logout() }
                } label: {
                    Label("Log Out", systemImage: "rectangle.portrait.and.arrow.right")
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                }
                .buttonStyle(.borderedProminent)
                .tint(.errorRed)
            }
            .padding(16)
        }
    }
}
