import SwiftUI

struct SavedView: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var showSaveDialog = false
    @State private var deleteTarget: SavedComparison? = nil
    @State private var saveName = ""
    @State private var saveInterval = 49

    private let intervalOptions = [7, 14, 30, 49, 90]

    var body: some View {
        Group {
            if vm.savedComparisons.isEmpty {
                emptyState
            } else {
                comparisonList
            }
        }
        .task {
            await vm.loadComparisons()
        }
        .onChange(of: vm.showSaveDialog) { _, newValue in
            if newValue { showSaveDialog = true }
        }
        .sheet(isPresented: $showSaveDialog, onDismiss: {
            vm.showSaveDialog = false
        }) {
            saveComparisonSheet
        }
        .alert("Delete comparison?", isPresented: Binding(
            get: { deleteTarget != nil },
            set: { if !$0 { deleteTarget = nil } }
        )) {
            Button("Delete", role: .destructive) {
                if let target = deleteTarget {
                    Task { await vm.deleteComparison(id: target.id) }
                }
                deleteTarget = nil
            }
            Button("Cancel", role: .cancel) { deleteTarget = nil }
        } message: {
            Text("Remove \"\(deleteTarget?.name ?? "")\"? This action cannot be undone.")
        }
    }

    // MARK: - Empty State

    private var emptyState: some View {
        ContentUnavailableView {
            Label("No saved comparisons yet", systemImage: "bookmark")
        } description: {
            Text("Pin sites and save a comparison to track changes")
        }
    }

    // MARK: - List

    private var comparisonList: some View {
        List {
            ForEach(vm.savedComparisons) { comparison in
                comparisonCard(comparison)
                    .listRowSeparator(.hidden)
                    .listRowInsets(EdgeInsets(top: 6, leading: 16, bottom: 6, trailing: 16))
            }
        }
        .listStyle(.plain)
    }

    private func comparisonCard(_ comparison: SavedComparison) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            // Header
            HStack {
                Text(comparison.name)
                    .font(.headline)
                Spacer()
                Text(String(comparison.created_at.prefix(10)))
                    .font(.caption)
                    .foregroundColor(.secondary)
            }

            Text("Interval: \(comparison.interval_days) days")
                .font(.caption)
                .foregroundColor(.secondary)

            // Pinned hosts
            if !comparison.pinned_hosts.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(comparison.pinned_hosts, id: \.self) { host in
                            Text(host)
                                .font(.caption2)
                                .padding(.horizontal, 8)
                                .padding(.vertical, 4)
                                .background(Color.condoPurple50)
                                .foregroundColor(.condoPurple)
                                .clipShape(Capsule())
                        }
                    }
                }
            }

            // Actions
            HStack(spacing: 8) {
                Button {
                    vm.clearPins()
                    for host in comparison.pinned_hosts {
                        vm.togglePin(host)
                    }
                } label: {
                    Label("Load", systemImage: "arrow.down.circle")
                        .font(.caption)
                }
                .buttonStyle(.bordered)
                .tint(.condoPurple)

                Button {
                    Task { await vm.takeSnapshot(id: comparison.id) }
                } label: {
                    Label("Snapshot", systemImage: "camera")
                        .font(.caption)
                }
                .buttonStyle(.bordered)
                .tint(.condoPurple)

                Spacer()

                Button {
                    deleteTarget = comparison
                } label: {
                    Image(systemName: "trash")
                        .foregroundColor(.errorRed)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(16)
        .background(Color.systemBackground)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .shadow(color: .black.opacity(0.05), radius: 2)
    }

    // MARK: - Save Sheet

    private var saveComparisonSheet: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Comparison name", text: $saveName)

                    Picker("Check interval", selection: $saveInterval) {
                        ForEach(intervalOptions, id: \.self) { days in
                            Text("\(days) days").tag(days)
                        }
                    }
                }

                Section {
                    Text("Pinned sites: \(vm.pinnedHosts.count)")
                        .foregroundColor(.secondary)
                    ForEach(Array(vm.pinnedHosts.sorted()), id: \.self) { host in
                        Text(host)
                            .font(.callout)
                    }
                }
            }
            .navigationTitle("Save Comparison")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") {
                        showSaveDialog = false
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        guard !saveName.isEmpty else { return }
                        Task {
                            await vm.saveComparison(name: saveName, intervalDays: saveInterval)
                            showSaveDialog = false
                            saveName = ""
                            saveInterval = 49
                        }
                    }
                    .disabled(saveName.isEmpty)
                }
            }
        }
        #if os(macOS)
        .frame(minWidth: 400, minHeight: 300)
        #endif
    }
}
