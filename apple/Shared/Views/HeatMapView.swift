import SwiftUI

struct HeatMapView: View {
    @EnvironmentObject var vm: AppViewModel

    #if os(tvOS)
    private let columns = [
        GridItem(.adaptive(minimum: 200, maximum: 300), spacing: 16)
    ]
    #elseif os(macOS)
    private let columns = [
        GridItem(.adaptive(minimum: 140, maximum: 200), spacing: 12)
    ]
    #else
    private let columns = [
        GridItem(.adaptive(minimum: 100, maximum: 160), spacing: 10)
    ]
    #endif

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("Category Heat Map")
                    .font(.title2)
                    .fontWeight(.bold)
                    .padding(.horizontal, 16)
                    .padding(.top, 12)

                Text("Tile intensity represents site count per category")
                    .font(.caption)
                    .foregroundColor(.secondary)
                    .padding(.horizontal, 16)

                if vm.categoryList.isEmpty && vm.directory.isEmpty {
                    ProgressView()
                        .tint(.condoPurple)
                        .frame(maxWidth: .infinity)
                        .padding(40)
                } else {
                    heatMapGrid
                }
            }
            .padding(.bottom, 16)
        }
        .task {
            await vm.loadCategories()
            await vm.loadDirectory()
        }
    }

    private var heatMapGrid: some View {
        let categoryCounts = computeCategoryCounts()
        let maxCount = categoryCounts.values.max() ?? 1

        return LazyVGrid(columns: columns, spacing: 10) {
            ForEach(categoryCounts.keys.sorted(), id: \.self) { category in
                let count = categoryCounts[category] ?? 0
                let intensity = maxCount > 0 ? Double(count) / Double(maxCount) : 0

                VStack(spacing: 6) {
                    Text(category.replacingOccurrences(of: "-", with: " ").capitalized)
                        .font(.caption)
                        .fontWeight(.semibold)
                        .foregroundColor(.white)
                        .lineLimit(2)
                        .multilineTextAlignment(.center)

                    Text("\(count)")
                        .font(.system(size: 24, weight: .bold, design: .monospaced))
                        .foregroundColor(.white)

                    Text("sites")
                        .font(.caption2)
                        .foregroundColor(.white.opacity(0.8))
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 16)
                .background(
                    RoundedRectangle(cornerRadius: 10)
                        .fill(heatColor(intensity: intensity))
                )
            }
        }
        .padding(.horizontal, 16)
    }

    private func computeCategoryCounts() -> [String: Int] {
        var counts: [String: Int] = [:]
        // Initialize from category list
        for key in vm.categoryList.keys {
            counts[key] = 0
        }
        // Count from directory
        for entry in vm.directory {
            for cat in entry.categories {
                counts[cat, default: 0] += 1
            }
        }
        return counts
    }

    private func heatColor(intensity: Double) -> Color {
        // Gradient from cool purple to hot orange
        let clamped = min(max(intensity, 0), 1)
        if clamped < 0.25 {
            return Color.condoPurple.opacity(0.4 + clamped * 2)
        } else if clamped < 0.5 {
            return Color.condoPurple600.opacity(0.6 + clamped)
        } else if clamped < 0.75 {
            let t = (clamped - 0.5) / 0.25
            return Color(
                red: 0.357 + t * 0.643,
                green: 0.129 + t * 0.421,
                blue: 0.714 - t * 0.714
            )
        } else {
            return .condoAccent
        }
    }
}
