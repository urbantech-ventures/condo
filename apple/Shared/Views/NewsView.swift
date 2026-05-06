import SwiftUI

struct NewsView: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var briefingText: String? = nil
    @State private var isLoadingBriefing = false
    @State private var tickerOffset: CGFloat = 0

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                // Scrolling ticker
                if !vm.watchlist.isEmpty {
                    tickerBar
                }

                // AI Briefing card
                briefingCard

                // Company cards from watchlist
                if !vm.watchlist.isEmpty {
                    Text("Watchlist")
                        .font(.headline)
                        .padding(.horizontal, 16)

                    ForEach(vm.watchlist, id: \.self) { symbol in
                        watchlistNewsCard(symbol: symbol)
                    }
                }

                // Directory highlights
                if !vm.directory.isEmpty {
                    Text("Top Directory Sites")
                        .font(.headline)
                        .padding(.horizontal, 16)
                        .padding(.top, 8)

                    ForEach(vm.directory.prefix(5)) { entry in
                        directoryHighlightCard(entry)
                    }
                }
            }
            .padding(.vertical, 16)
        }
        .task {
            if vm.directory.isEmpty {
                await vm.loadDirectory()
            }
        }
    }

    // MARK: - Ticker Bar

    private var tickerBar: some View {
        VStack(spacing: 0) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 24) {
                    ForEach(vm.watchlist, id: \.self) { symbol in
                        HStack(spacing: 8) {
                            Text(symbol)
                                .font(.system(size: 14, weight: .bold, design: .monospaced))
                                .foregroundColor(.condoAccent)

                            if let quote = vm.currentQuote, quote.symbol == symbol {
                                Text(String(format: "%.2f", quote.price))
                                    .font(.system(size: 13, design: .monospaced))
                                    .foregroundColor(.termText)

                                Text(String(format: "%+.2f%%", quote.changePct))
                                    .font(.system(size: 12, design: .monospaced))
                                    .foregroundColor(quote.changePct >= 0 ? .termGreen : .termRed)
                            }
                        }
                    }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
            }
            .background(Color.termSurface)
        }
    }

    // MARK: - Briefing Card

    private var briefingCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Image(systemName: "sparkles")
                    .foregroundColor(.condoAccent)
                Text("AI Briefing")
                    .font(.headline)
                Spacer()
                Button {
                    loadBriefing()
                } label: {
                    if isLoadingBriefing {
                        ProgressView()
                            .controlSize(.small)
                    } else {
                        Image(systemName: "arrow.clockwise")
                            .foregroundColor(.condoPurple)
                    }
                }
                .buttonStyle(.plain)
                .disabled(isLoadingBriefing)
            }

            if let briefing = briefingText {
                Text(briefing)
                    .font(.callout)
                    .foregroundColor(.primary)
                    .lineSpacing(4)
            } else if isLoadingBriefing {
                HStack {
                    Spacer()
                    ProgressView("Generating briefing...")
                        .tint(.condoPurple)
                    Spacer()
                }
                .padding(.vertical, 20)
            } else {
                Text("Tap refresh to generate an AI-powered market briefing based on your watchlist.")
                    .font(.callout)
                    .foregroundColor(.secondary)
            }
        }
        .padding(16)
        .background(Color.systemBackground)
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .shadow(color: .black.opacity(0.08), radius: 4)
        .padding(.horizontal, 16)
    }

    // MARK: - Watchlist News Card

    private func watchlistNewsCard(symbol: String) -> some View {
        Button {
            Task {
                await vm.loadQuote(symbol: symbol)
                await vm.loadChart(symbol: symbol)
            }
        } label: {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(symbol)
                        .font(.system(size: 16, weight: .bold, design: .monospaced))
                        .foregroundColor(.condoAccent)

                    Text("Tap to view in Terminal")
                        .font(.caption)
                        .foregroundColor(.secondary)
                }

                Spacer()

                Image(systemName: "chevron.right")
                    .foregroundColor(.secondary)
            }
            .padding(16)
            .background(Color.systemBackground)
            .clipShape(RoundedRectangle(cornerRadius: 12))
            .shadow(color: .black.opacity(0.05), radius: 2)
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 16)
    }

    // MARK: - Directory Highlight

    private func directoryHighlightCard(_ entry: DirectoryEntry) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(entry.title.isEmpty ? entry.hostname : entry.title)
                    .font(.callout)
                    .fontWeight(.medium)
                    .lineLimit(1)

                Text(entry.hostname)
                    .font(.caption)
                    .foregroundColor(.secondary)
                    .lineLimit(1)

                if !entry.categories.isEmpty {
                    HStack(spacing: 4) {
                        ForEach(entry.categories.prefix(3), id: \.self) { cat in
                            Text(cat)
                                .font(.caption2)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2)
                                .background(Color.condoPurple100)
                                .foregroundColor(.condoPurple)
                                .clipShape(Capsule())
                        }
                    }
                }
            }

            Spacer()

            if entry.rating > 0 {
                Text(String(format: "%.1f", entry.rating))
                    .font(.system(size: 13, weight: .bold))
                    .foregroundColor(.white)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .background(entry.rating >= 7 ? Color.scoreGreen : (entry.rating >= 4 ? Color.scoreYellow : Color.errorRed))
                    .clipShape(RoundedRectangle(cornerRadius: 4))
            }
        }
        .padding(12)
        .background(Color.systemBackground)
        .clipShape(RoundedRectangle(cornerRadius: 10))
        .shadow(color: .black.opacity(0.05), radius: 2)
        .padding(.horizontal, 16)
    }

    // MARK: - Actions

    private func loadBriefing() {
        isLoadingBriefing = true
        Task {
            do {
                let result = try await vm.api.newsBriefing(symbols: vm.watchlist)
                if let text = result["briefing"]?.stringValue {
                    briefingText = text
                } else {
                    briefingText = "No briefing available. Add tickers to your watchlist in the Terminal."
                }
            } catch {
                briefingText = "Failed to load briefing: \(error.localizedDescription)"
            }
            isLoadingBriefing = false
        }
    }
}
