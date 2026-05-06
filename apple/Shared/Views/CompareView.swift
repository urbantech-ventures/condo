import SwiftUI

struct CompareView: View {
    @EnvironmentObject var vm: AppViewModel

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                // Header
                HStack {
                    Text("Compare Sites")
                        .font(.title2)
                        .fontWeight(.bold)

                    Spacer()

                    if !vm.pinnedHosts.isEmpty {
                        Button {
                            vm.clearPins()
                        } label: {
                            Label("Clear all", systemImage: "xmark.circle")
                                .font(.callout)
                        }
                        .foregroundColor(.condoPurple)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 12)

                if vm.pinnedHosts.isEmpty {
                    ContentUnavailableView {
                        Label("No sites pinned", systemImage: "pin")
                    } description: {
                        Text("Pin sites from the Directory tab to compare them here")
                    }
                    .padding(.top, 40)
                } else {
                    let pinnedEntries = vm.directory.filter { vm.pinnedHosts.contains($0.hostname) }

                    if pinnedEntries.count >= 2 {
                        // Radar chart comparing pinned sites
                        radarChartSection(entries: pinnedEntries)
                    }

                    // Comparison cards side by side
                    #if os(macOS)
                    let gridColumns = [GridItem(.adaptive(minimum: 280, maximum: 400), spacing: 12)]
                    #else
                    let gridColumns = [GridItem(.adaptive(minimum: 280, maximum: 400), spacing: 12)]
                    #endif

                    LazyVGrid(columns: gridColumns, spacing: 12) {
                        ForEach(pinnedEntries) { entry in
                            comparisonCard(entry)
                        }
                    }
                    .padding(.horizontal, 16)

                    // Save button
                    if !vm.pinnedHosts.isEmpty {
                        Button {
                            vm.showSaveDialog = true
                        } label: {
                            Label("Save Comparison", systemImage: "bookmark")
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 12)
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(.condoPurple)
                        .padding(.horizontal, 16)
                        .padding(.top, 8)
                    }
                }
            }
            .padding(.bottom, 16)
        }
    }

    // MARK: - Radar Chart Section

    private func radarChartSection(entries: [DirectoryEntry]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Category Scores")
                .font(.headline)
                .padding(.horizontal, 16)

            let allCats = Array(Set(entries.flatMap { $0.cat_scores.keys })).sorted()

            if allCats.count >= 3 {
                RadarChart(
                    categories: allCats,
                    dataSets: entries.map { entry in
                        RadarDataSet(
                            label: entry.hostname,
                            values: allCats.map { entry.cat_scores[$0] ?? 0 },
                            color: pillColors[entries.firstIndex(of: entry)! % pillColors.count]
                        )
                    }
                )
                .frame(height: 300)
                .padding(.horizontal, 16)
            }
        }
    }

    // MARK: - Comparison Card

    private func comparisonCard(_ entry: DirectoryEntry) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(entry.hostname)
                    .font(.headline)
                    .lineLimit(1)
                Spacer()
                ratingBadge(entry.rating)
            }

            if !entry.title.isEmpty && entry.title != entry.hostname {
                Text(entry.title)
                    .font(.caption)
                    .foregroundColor(.secondary)
                    .lineLimit(1)
            }

            // Category scores
            if !entry.cat_scores.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Scores")
                        .font(.caption)
                        .fontWeight(.semibold)
                        .foregroundColor(.secondary)

                    ForEach(entry.cat_scores.keys.sorted(), id: \.self) { cat in
                        HStack {
                            Text(cat.capitalized)
                                .font(.caption2)
                                .frame(width: 80, alignment: .leading)

                            GeometryReader { geo in
                                let value = entry.cat_scores[cat] ?? 0
                                let width = geo.size.width * min(value / 10.0, 1.0)

                                ZStack(alignment: .leading) {
                                    RoundedRectangle(cornerRadius: 2)
                                        .fill(Color.systemGray5)
                                        .frame(height: 6)

                                    RoundedRectangle(cornerRadius: 2)
                                        .fill(Color.condoPurple)
                                        .frame(width: width, height: 6)
                                }
                            }
                            .frame(height: 6)

                            Text(String(format: "%.1f", entry.cat_scores[cat] ?? 0))
                                .font(.system(size: 10, design: .monospaced))
                                .frame(width: 30, alignment: .trailing)
                        }
                    }
                }
            }

            // Keywords
            if !entry.keywords.isEmpty {
                FlowLayout(spacing: 4) {
                    ForEach(entry.keywords.prefix(5), id: \.self) { kw in
                        Text(kw)
                            .font(.caption2)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 3)
                            .background(Color.systemGray6)
                            .clipShape(Capsule())
                    }
                }
            }

            // Unpin button
            Button {
                vm.togglePin(entry.hostname)
            } label: {
                Label("Unpin", systemImage: "pin.slash")
                    .font(.caption)
            }
            .foregroundColor(.errorRed)
            .buttonStyle(.plain)
        }
        .padding(16)
        .background(Color.systemBackground)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .shadow(color: .black.opacity(0.08), radius: 4)
    }

    private func ratingBadge(_ rating: Double) -> some View {
        let bgColor: Color = rating >= 7.0 ? .scoreGreen : (rating >= 4.0 ? .scoreYellow : .errorRed)
        return Text(String(format: "%.1f", rating))
            .font(.system(size: 13, weight: .bold))
            .foregroundColor(.white)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(bgColor)
            .clipShape(RoundedRectangle(cornerRadius: 4))
    }
}
