import SwiftUI

struct ProfileView: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var categorySearchQuery = ""
    @State private var showCategoryDropdown = false
    @State private var selectedInterests: Set<String> = []
    @State private var emailFreq = "weekly"
    @State private var saveMessage: String? = nil

    private let freqOptions = ["daily", "weekly", "monthly"]

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                userHeader
                interestsSection
                emailFrequencySection
                recommendationsSection
            }
            .padding(16)
            #if os(macOS)
            .frame(maxWidth: 700)
            .frame(maxWidth: .infinity)
            #endif
        }
        .task {
            await vm.loadProfile()
            await vm.loadCategories()
        }
        .onChange(of: vm.userProfile) { _, profile in
            if let p = profile {
                selectedInterests = Set(p.interests)
                emailFreq = p.email_freq
            }
        }
    }

    // MARK: - User Header

    private var userHeader: some View {
        HStack(spacing: 16) {
            // Avatar
            ZStack {
                Circle()
                    .fill(Color.condoPurple)
                    .frame(width: 56, height: 56)
                Text((vm.userProfile?.username ?? vm.currentUser?.username ?? "?").prefix(1).uppercased())
                    .font(.system(size: 24, weight: .bold))
                    .foregroundColor(.white)
            }

            VStack(alignment: .leading, spacing: 2) {
                Text(vm.userProfile?.username ?? vm.currentUser?.username ?? "User")
                    .font(.title2)
                    .fontWeight(.bold)
                Text(vm.userProfile?.role ?? vm.currentUser?.role ?? "")
                    .font(.callout)
                    .foregroundColor(.secondary)
                if let email = vm.userProfile?.email, !email.isEmpty {
                    Text(email)
                        .font(.caption)
                        .foregroundColor(.secondary)
                }
            }

            Spacer()

            Button {
                Task { await vm.logout() }
            } label: {
                Image(systemName: "rectangle.portrait.and.arrow.right")
                    .foregroundColor(.errorRed)
                    .font(.title3)
            }
            .buttonStyle(.plain)
        }
        .padding(20)
        .background(Color.systemBackground)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .shadow(color: .black.opacity(0.08), radius: 4)
    }

    // MARK: - Interests

    private var interestsSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Your Interests")
                .font(.headline)

            if selectedInterests.isEmpty {
                Text("No interests selected yet")
                    .foregroundColor(.secondary)
            } else {
                FlowLayout(spacing: 8) {
                    ForEach(Array(selectedInterests.sorted().enumerated()), id: \.element) { index, slug in
                        let allSlugs = vm.categoryList.keys.sorted()
                        let colorIdx = allSlugs.firstIndex(of: slug) ?? index
                        let color = pillColors[colorIdx % pillColors.count]

                        Button {
                            selectedInterests.remove(slug)
                            autoSave()
                        } label: {
                            HStack(spacing: 6) {
                                Text(slug.replacingOccurrences(of: "-", with: " ").capitalized)
                                    .font(.caption)
                                    .fontWeight(.medium)
                                Image(systemName: "xmark")
                                    .font(.system(size: 10))
                                    .opacity(0.7)
                            }
                            .padding(.horizontal, 14)
                            .padding(.vertical, 6)
                            .background(color)
                            .foregroundColor(.white)
                            .clipShape(Capsule())
                        }
                        .buttonStyle(.plain)
                    }
                }
            }

            // Add interest
            HStack {
                Image(systemName: "plus")
                    .foregroundColor(.condoPurple)
                TextField("Add interest...", text: $categorySearchQuery)
                    #if os(iOS)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    #endif
                    .onChange(of: categorySearchQuery) { _, newValue in
                        showCategoryDropdown = !newValue.isEmpty
                    }
            }
            .padding(10)
            .background(Color.systemGray6)
            .clipShape(RoundedRectangle(cornerRadius: 10))

            if showCategoryDropdown {
                let allSlugs = vm.categoryList.keys.sorted()
                let filtered = categorySearchQuery.isEmpty
                    ? allSlugs.filter { !selectedInterests.contains($0) }
                    : allSlugs.filter {
                        $0.localizedCaseInsensitiveContains(categorySearchQuery) && !selectedInterests.contains($0)
                    }

                if !filtered.isEmpty {
                    VStack(spacing: 0) {
                        ForEach(filtered.prefix(6), id: \.self) { slug in
                            Button {
                                selectedInterests.insert(slug)
                                categorySearchQuery = ""
                                showCategoryDropdown = false
                                autoSave()
                            } label: {
                                Text(slug.replacingOccurrences(of: "-", with: " ").capitalized)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .padding(.horizontal, 12)
                                    .padding(.vertical, 10)
                            }
                            .buttonStyle(.plain)
                            Divider()
                        }
                    }
                    .background(Color.systemGray5)
                    .clipShape(RoundedRectangle(cornerRadius: 4))
                }
            }
        }
        .padding(20)
        .background(Color.systemBackground)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .shadow(color: .black.opacity(0.05), radius: 2)
    }

    // MARK: - Email Frequency

    private var emailFrequencySection: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Email Digest Frequency")
                .font(.headline)

            HStack(spacing: 8) {
                ForEach(freqOptions, id: \.self) { freq in
                    let isSelected = emailFreq == freq
                    Button {
                        emailFreq = freq
                        autoSave()
                    } label: {
                        Text(freq.capitalized)
                            .font(.callout)
                            .fontWeight(isSelected ? .semibold : .regular)
                            .padding(.horizontal, 16)
                            .padding(.vertical, 8)
                            .background(isSelected ? Color.condoPurple : Color.condoPurple100)
                            .foregroundColor(isSelected ? .white : .condoPurple)
                            .clipShape(Capsule())
                    }
                    .buttonStyle(.plain)
                }
            }

            if let msg = saveMessage {
                Text(msg)
                    .font(.caption)
                    .foregroundColor(msg.hasPrefix("Error") ? .errorRed : .scoreGreen)
            }
        }
        .padding(20)
        .background(Color.systemBackground)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .shadow(color: .black.opacity(0.05), radius: 2)
    }

    // MARK: - Recommendations

    @ViewBuilder
    private var recommendationsSection: some View {
        if let recs = vm.userProfile?.recommendations, !recs.isEmpty {
            VStack(alignment: .leading, spacing: 12) {
                Text("Recommendations")
                    .font(.title2)
                    .fontWeight(.bold)
                    .padding(.top, 8)

                ForEach(recs.keys.sorted(), id: \.self) { category in
                    if let entries = recs[category], !entries.isEmpty {
                        recommendationCategory(category: category, entries: Array(entries.prefix(5)))
                    }
                }
            }
        }
    }

    private func recommendationCategory(category: String, entries: [DirectoryEntry]) -> some View {
        let allSlugs = vm.categoryList.keys.sorted()
        let colorIdx = allSlugs.firstIndex(of: category) ?? 0
        let catColor = pillColors[colorIdx % pillColors.count]

        return VStack(alignment: .leading, spacing: 12) {
            // Category pill
            Text(category.replacingOccurrences(of: "-", with: " ").capitalized)
                .font(.caption)
                .fontWeight(.semibold)
                .padding(.horizontal, 12)
                .padding(.vertical, 4)
                .background(catColor.opacity(0.12))
                .foregroundColor(catColor)
                .clipShape(Capsule())

            ForEach(Array(entries.enumerated()), id: \.element.hostname) { index, entry in
                HStack {
                    Text("\(index + 1)")
                        .font(.system(size: 12, weight: .bold, design: .monospaced))
                        .foregroundColor(catColor)
                        .frame(width: 24)

                    VStack(alignment: .leading) {
                        Text(entry.title.isEmpty ? entry.hostname : entry.title)
                            .font(.callout)
                            .fontWeight(.medium)
                            .lineLimit(1)
                        Text(entry.hostname)
                            .font(.caption)
                            .foregroundColor(.secondary)
                            .lineLimit(1)
                    }

                    Spacer()

                    if entry.rating > 0 {
                        Text(String(format: "%.1f", entry.rating))
                            .font(.system(size: 12, weight: .bold, design: .monospaced))
                            .foregroundColor(ratingColor(entry.rating))
                    }
                }
                if index < entries.count - 1 {
                    Divider()
                }
            }
        }
        .padding(16)
        .background(Color.systemBackground)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .shadow(color: .black.opacity(0.05), radius: 2)
    }

    // MARK: - Helpers

    private func autoSave() {
        Task {
            let error = await vm.saveProfile(
                email: vm.userProfile?.email ?? "",
                interests: Array(selectedInterests),
                emailFreq: emailFreq
            )
            if let error {
                saveMessage = "Error: \(error)"
            } else {
                saveMessage = "Saved"
            }
        }
    }

    private func ratingColor(_ rating: Double) -> Color {
        if rating >= 7.0 { return .scoreGreen }
        if rating >= 4.0 { return .scoreYellow }
        return .errorRed
    }
}
