import SwiftUI

struct DirectoryView: View {
    @EnvironmentObject var vm: AppViewModel

    var body: some View {
        #if os(tvOS)
        tvOSBody
        #else
        standardBody
        #endif
    }

    // MARK: - Standard

    private var standardBody: some View {
        VStack(spacing: 0) {
            // Category filter chips
            if !vm.categoryList.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        chipButton(label: "All", isSelected: vm.selectedCategory == nil) {
                            vm.selectedCategory = nil
                            Task { await vm.loadDirectory() }
                        }

                        ForEach(vm.categoryList.keys.sorted(), id: \.self) { cat in
                            chipButton(label: cat.capitalized, isSelected: vm.selectedCategory == cat) {
                                vm.selectedCategory = (vm.selectedCategory == cat) ? nil : cat
                                Task { await vm.loadDirectory() }
                            }
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
                }
            }

            if vm.directory.isEmpty && !vm.isLoadingDirectory {
                ContentUnavailableView {
                    Label("No sites found", systemImage: "globe")
                } description: {
                    Text("Pull to refresh or change filters")
                }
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
                .refreshable {
                    await vm.loadDirectory()
                }
            }
        }
        .overlay(alignment: .bottomTrailing) {
            if !vm.pinnedHosts.isEmpty {
                Button {
                    vm.showSaveDialog = true
                } label: {
                    HStack {
                        Image(systemName: "arrow.left.arrow.right")
                        Text("Compare (\(vm.pinnedHosts.count))")
                    }
                    .padding(.horizontal, 16)
                    .padding(.vertical, 12)
                    .background(Color.condoPurple)
                    .foregroundColor(.white)
                    .clipShape(Capsule())
                    .shadow(radius: 4)
                }
                .padding(16)
            }
        }
        .task {
            await vm.loadCategories()
            await vm.loadDirectory()
        }
    }

    // MARK: - tvOS

    #if os(tvOS)
    private var tvOSBody: some View {
        VStack(spacing: 0) {
            // Category filter
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 16) {
                    Button("All") {
                        vm.selectedCategory = nil
                        Task { await vm.loadDirectory() }
                    }

                    ForEach(vm.categoryList.keys.sorted(), id: \.self) { cat in
                        Button(cat.capitalized) {
                            vm.selectedCategory = (vm.selectedCategory == cat) ? nil : cat
                            Task { await vm.loadDirectory() }
                        }
                    }
                }
                .padding(.horizontal, 48)
                .padding(.vertical, 20)
            }

            ScrollView {
                LazyVStack(spacing: 20) {
                    ForEach(vm.directory) { entry in
                        SiteCard(
                            entry: entry,
                            isPinned: vm.pinnedHosts.contains(entry.hostname),
                            onTogglePin: { vm.togglePin(entry.hostname) }
                        )
                        .padding(.horizontal, 48)
                    }
                }
                .padding(.vertical, 20)
            }
        }
        .task {
            await vm.loadCategories()
            await vm.loadDirectory()
        }
    }
    #endif

    // MARK: - Chip Button

    private func chipButton(label: String, isSelected: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(label)
                .font(.callout)
                .fontWeight(isSelected ? .semibold : .regular)
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .background(isSelected ? Color.condoPurple100 : Color.systemGray6)
                .foregroundColor(isSelected ? .condoPurple : .primary)
                .clipShape(Capsule())
        }
        .buttonStyle(.plain)
    }
}
