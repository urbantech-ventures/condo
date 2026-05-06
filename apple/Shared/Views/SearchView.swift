import SwiftUI

struct SearchView: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var hasSearched = false
    @State private var localQuery = ""

    var body: some View {
        VStack(spacing: 0) {
            // Search bar
            HStack {
                Image(systemName: "magnifyingglass")
                    .foregroundColor(.condoPurple)

                TextField("Search sites...", text: $localQuery)
                    #if os(iOS)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    #endif
                    .onSubmit {
                        performSearch()
                    }

                if !localQuery.isEmpty {
                    Button {
                        localQuery = ""
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .foregroundColor(.secondary)
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(12)
            .background(Color.systemGray6)
            .clipShape(RoundedRectangle(cornerRadius: 10))
            .padding(.horizontal, 16)
            .padding(.top, 12)

            // Category filter
            #if !os(tvOS)
            categoryPicker
                .padding(.horizontal, 16)
                .padding(.top, 8)
            #endif

            // Results
            if !hasSearched && vm.directory.isEmpty {
                Spacer()
                VStack(spacing: 16) {
                    Image(systemName: "magnifyingglass")
                        .font(.system(size: 64))
                        .foregroundColor(.secondary.opacity(0.4))
                    Text("Search the directory")
                        .font(.title3)
                        .foregroundColor(.secondary)
                    Text("Enter a query and press search")
                        .font(.callout)
                        .foregroundColor(.secondary.opacity(0.6))
                }
                Spacer()
            } else if vm.isLoadingDirectory {
                Spacer()
                ProgressView()
                    .tint(.condoPurple)
                Spacer()
            } else if hasSearched && vm.directory.isEmpty {
                Spacer()
                Text("No results found")
                    .font(.title3)
                    .foregroundColor(.secondary)
                Spacer()
            } else {
                List {
                    ForEach(vm.directory) { entry in
                        SiteCard(
                            entry: entry,
                            isPinned: vm.pinnedHosts.contains(entry.hostname),
                            onTogglePin: { vm.togglePin(entry.hostname) }
                        )
                        .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
                        .listRowSeparator(.hidden)
                    }
                }
                .listStyle(.plain)
            }
        }
        .task {
            await vm.loadCategories()
        }
    }

    #if !os(tvOS)
    private var categoryPicker: some View {
        Menu {
            Button("All categories") {
                vm.selectedCategory = nil
                if hasSearched { performSearch() }
            }
            ForEach(vm.categoryList.keys.sorted(), id: \.self) { cat in
                Button(cat.capitalized) {
                    vm.selectedCategory = cat
                    if hasSearched { performSearch() }
                }
            }
        } label: {
            HStack {
                Text(vm.selectedCategory?.capitalized ?? "All categories")
                    .foregroundColor(.primary)
                Spacer()
                Image(systemName: "chevron.up.chevron.down")
                    .foregroundColor(.secondary)
            }
            .padding(12)
            .background(Color.systemGray6)
            .clipShape(RoundedRectangle(cornerRadius: 10))
        }
    }
    #endif

    private func performSearch() {
        vm.searchQuery = localQuery
        hasSearched = true
        Task {
            await vm.loadDirectory()
        }
    }
}
