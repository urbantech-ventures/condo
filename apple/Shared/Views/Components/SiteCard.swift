import SwiftUI

struct SiteCard: View {
    let entry: DirectoryEntry
    let isPinned: Bool
    let onTogglePin: () -> Void

    var body: some View {
        #if os(tvOS)
        tvOSCard
        #else
        standardCard
        #endif
    }

    // MARK: - Standard Card

    private var standardCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            // Header: hostname + rating + pin
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(entry.hostname)
                        .font(.callout)
                        .fontWeight(.bold)
                        .lineLimit(1)

                    if !entry.title.isEmpty && entry.title != entry.hostname {
                        Text(entry.title)
                            .font(.caption)
                            .foregroundColor(.secondary)
                            .lineLimit(1)
                    }
                }

                Spacer()

                ratingBadge

                Button(action: onTogglePin) {
                    Image(systemName: isPinned ? "pin.fill" : "pin")
                        .foregroundColor(isPinned ? .condoPurple : .secondary)
                        .font(.system(size: 16))
                }
                .buttonStyle(.plain)
            }

            // Category chips
            if !entry.categories.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(entry.categories, id: \.self) { cat in
                            CategoryChip(text: cat, style: .category)
                        }
                    }
                }
            }

            // Keyword chips (top 5)
            if !entry.keywords.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(entry.keywords.prefix(5), id: \.self) { kw in
                            CategoryChip(text: kw, style: .keyword)
                        }
                    }
                }
            }

            // Match percentage
            if let pct = entry.match_pct {
                Text("\(pct)% match")
                    .font(.caption)
                    .fontWeight(.medium)
                    .foregroundColor(.condoPurple600)
            }
        }
        .padding(16)
        .background(Color.systemBackground)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .shadow(color: .black.opacity(0.06), radius: 3, y: 1)
    }

    // MARK: - Rating Badge

    private var ratingBadge: some View {
        let bgColor: Color = {
            if entry.rating >= 7.0 { return .scoreGreen }
            if entry.rating >= 4.0 { return .scoreYellow }
            return .errorRed
        }()

        return Text(String(format: "%.1f", entry.rating))
            .font(.system(size: 13, weight: .bold))
            .foregroundColor(.white)
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(bgColor)
            .clipShape(RoundedRectangle(cornerRadius: 4))
    }

    // MARK: - tvOS Card

    #if os(tvOS)
    private var tvOSCard: some View {
        Button(action: onTogglePin) {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text(entry.hostname)
                        .font(.title3)
                        .fontWeight(.bold)
                        .lineLimit(1)
                    Spacer()
                    ratingBadge

                    if isPinned {
                        Image(systemName: "pin.fill")
                            .foregroundColor(.condoPurple)
                    }
                }

                if !entry.title.isEmpty && entry.title != entry.hostname {
                    Text(entry.title)
                        .font(.callout)
                        .foregroundColor(.secondary)
                        .lineLimit(1)
                }

                if !entry.categories.isEmpty {
                    HStack(spacing: 8) {
                        ForEach(entry.categories.prefix(3), id: \.self) { cat in
                            Text(cat.capitalized)
                                .font(.caption)
                                .padding(.horizontal, 12)
                                .padding(.vertical, 6)
                                .background(Color.condoPurple100)
                                .foregroundColor(.condoPurple)
                                .clipShape(Capsule())
                        }
                    }
                }

                if let pct = entry.match_pct {
                    Text("\(pct)% match")
                        .font(.callout)
                        .foregroundColor(.condoPurple600)
                }
            }
            .padding(24)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .buttonStyle(.card)
    }
    #endif
}
