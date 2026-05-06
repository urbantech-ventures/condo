import SwiftUI

struct TerminalView: View {
    @EnvironmentObject var vm: AppViewModel

    @State private var searchQuery = ""
    @State private var selectedSymbol: String? = nil
    @State private var showSearchResults = false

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
            // Header
            HStack {
                Text("TERMINAL")
                    .font(.system(size: 18, weight: .bold, design: .monospaced))
                    .foregroundColor(.condoAccent)
                Spacer()
                Text(".condo")
                    .font(.system(size: 14, design: .monospaced))
                    .foregroundColor(.termDimText)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
            .background(Color.termSurface)

            // Search bar
            ZStack(alignment: .top) {
                VStack(spacing: 0) {
                    searchBar
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)

                    // Dropdown
                    if showSearchResults && !vm.financeSearchResults.isEmpty {
                        searchDropdown
                            .padding(.horizontal, 12)
                            .zIndex(10)
                    }

                    // Main content
                    ScrollView {
                        VStack(spacing: 8) {
                            // Quote card
                            if let quote = vm.currentQuote {
                                quoteCard(quote)
                            }

                            // Chart
                            if !vm.chartData.isEmpty {
                                ChartView(data: vm.chartData)
                                    .frame(height: 180)
                                    .padding(.horizontal, 4)
                            }

                            // Watchlist
                            if !vm.watchlist.isEmpty {
                                watchlistSection
                            }

                            // Rising from 52-week low
                            risingSection
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                    }
                }
            }
        }
        .background(Color.termBg)
        .onAppear {
            if selectedSymbol == nil, let first = vm.watchlist.first {
                selectedSymbol = first
            }
        }
        .onChange(of: selectedSymbol) { _, newSymbol in
            if let sym = newSymbol {
                Task {
                    await vm.loadQuote(symbol: sym)
                    await vm.loadChart(symbol: sym)
                }
            }
        }
    }

    // MARK: - Search Bar

    private var searchBar: some View {
        HStack {
            Image(systemName: "magnifyingglass")
                .foregroundColor(.condoAccent)

            TextField("", text: $searchQuery, prompt: Text("Search ticker or company...")
                .font(.system(size: 14, design: .monospaced))
                .foregroundColor(.termDimText))
                .font(.system(size: 14, design: .monospaced))
                .foregroundColor(.termText)
                #if os(iOS)
                .textInputAutocapitalization(.characters)
                .autocorrectionDisabled()
                #endif
                .onSubmit {
                    if !searchQuery.isEmpty {
                        Task { await vm.searchFinance(query: searchQuery) }
                        showSearchResults = true
                    }
                }
                .onChange(of: searchQuery) { _, newValue in
                    if newValue.count >= 1 {
                        Task { await vm.searchFinance(query: newValue) }
                        showSearchResults = true
                    } else {
                        showSearchResults = false
                    }
                }

            if !searchQuery.isEmpty {
                Button {
                    searchQuery = ""
                    showSearchResults = false
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .foregroundColor(.termDimText)
                }
                .buttonStyle(.plain)
            }
        }
        .padding(10)
        .background(Color.termSurface)
        .clipShape(RoundedRectangle(cornerRadius: 6))
        .overlay(
            RoundedRectangle(cornerRadius: 6)
                .stroke(Color.termBorder, lineWidth: 1)
        )
    }

    // MARK: - Search Dropdown

    private var searchDropdown: some View {
        VStack(spacing: 0) {
            ForEach(Array(vm.financeSearchResults.prefix(8).enumerated()), id: \.element.symbol) { _, quote in
                Button {
                    selectedSymbol = quote.symbol
                    searchQuery = ""
                    showSearchResults = false
                } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(quote.symbol)
                                .font(.system(size: 14, weight: .bold, design: .monospaced))
                                .foregroundColor(.condoAccent)
                            Text(quote.name)
                                .font(.system(size: 11, design: .monospaced))
                                .foregroundColor(.termDimText)
                                .lineLimit(1)
                        }
                        Spacer()
                        if quote.price > 0 {
                            Text(String(format: "%.2f", quote.price))
                                .font(.system(size: 13, design: .monospaced))
                                .foregroundColor(.termText)
                        }
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                }
                .buttonStyle(.plain)

                Divider().overlay(Color.termBorder)
            }
        }
        .background(Color.termSurface)
        .clipShape(RoundedRectangle(cornerRadius: 4))
    }

    // MARK: - Quote Card

    private func quoteCard(_ quote: FinanceQuote) -> some View {
        let changeColor: Color = quote.change >= 0 ? .termGreen : .termRed
        let changeSign = quote.change >= 0 ? "+" : ""

        return VStack(alignment: .leading, spacing: 12) {
            // Symbol row
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text(quote.symbol)
                        .font(.system(size: 22, weight: .bold, design: .monospaced))
                        .foregroundColor(.condoAccent)
                    Text(quote.name)
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundColor(.termDimText)
                        .lineLimit(1)
                }
                Spacer()

                Button {
                    if vm.isInWatchlist(quote.symbol) {
                        vm.removeFromWatchlist(quote.symbol)
                    } else {
                        vm.addToWatchlist(quote.symbol)
                    }
                } label: {
                    Image(systemName: vm.isInWatchlist(quote.symbol) ? "star.fill" : "star")
                        .foregroundColor(vm.isInWatchlist(quote.symbol) ? .condoAccent : .termDimText)
                }
                .buttonStyle(.plain)
            }

            // Price
            Text(String(format: "%.2f", quote.price))
                .font(.system(size: 32, weight: .bold, design: .monospaced))
                .foregroundColor(.termText)

            // Change
            HStack(spacing: 12) {
                Text(String(format: "\(changeSign)%.2f", quote.change))
                    .font(.system(size: 16, design: .monospaced))
                    .foregroundColor(changeColor)
                Text(String(format: "(\(changeSign)%.2f%%)", quote.changePct))
                    .font(.system(size: 16, design: .monospaced))
                    .foregroundColor(changeColor)
                Text(quote.currency)
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundColor(.termDimText)
            }

            Divider().overlay(Color.termBorder)

            // Details grid
            HStack {
                detailItem("Volume", formatVolume(quote.volume))
                Spacer()
                detailItem("52w High", String(format: "%.2f", quote.high52))
                Spacer()
                detailItem("52w Low", String(format: "%.2f", quote.low52))
                Spacer()
                detailItem("Exchange", quote.exchange)
            }
        }
        .padding(16)
        .background(Color.termSurface)
        .clipShape(RoundedRectangle(cornerRadius: 4))
    }

    private func detailItem(_ label: String, _ value: String) -> some View {
        VStack(spacing: 2) {
            Text(label.uppercased())
                .font(.system(size: 10, design: .monospaced))
                .foregroundColor(.termDimText)
            Text(value)
                .font(.system(size: 13, weight: .medium, design: .monospaced))
                .foregroundColor(.termText)
        }
    }

    // MARK: - Watchlist Section

    private var watchlistSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("WATCHLIST")
                .font(.system(size: 12, weight: .bold, design: .monospaced))
                .foregroundColor(.condoAccent)
                .tracking(2)
                .padding(.top, 8)

            ForEach(vm.watchlist, id: \.self) { sym in
                HStack {
                    Button {
                        selectedSymbol = sym
                    } label: {
                        Text(sym)
                            .font(.system(size: 14, weight: .bold, design: .monospaced))
                            .foregroundColor(selectedSymbol == sym ? .condoAccent : .termText)
                    }
                    .buttonStyle(.plain)

                    Spacer()

                    Button {
                        vm.removeFromWatchlist(sym)
                        if selectedSymbol == sym {
                            selectedSymbol = nil
                            vm.currentQuote = nil
                            vm.chartData = []
                        }
                    } label: {
                        Image(systemName: "xmark")
                            .font(.system(size: 12))
                            .foregroundColor(.termDimText)
                    }
                    .buttonStyle(.plain)
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 10)
                .background(Color.termSurface)
                .clipShape(RoundedRectangle(cornerRadius: 4))
            }
        }
    }

    // MARK: - Rising Section

    private var risingSection: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("RISING FROM 52-WEEK LOW")
                .font(.system(size: 12, weight: .bold, design: .monospaced))
                .foregroundColor(.condoAccent)
                .tracking(2)
                .padding(.top, 12)

            Text("Stocks recovering from their 52-week lows")
                .font(.system(size: 11, design: .monospaced))
                .foregroundColor(.termDimText)

            if let q = vm.currentQuote, q.low52 > 0 && q.price > 0 {
                let pctAboveLow = ((q.price - q.low52) / q.low52) * 100
                if pctAboveLow >= 0 && pctAboveLow <= 20 {
                    risingCard(q, pctAboveLow: pctAboveLow)
                }
            }

            if vm.currentQuote == nil || (vm.currentQuote?.low52 ?? 0) <= 0 {
                Text("Search for tickers to discover stocks rising from lows")
                    .font(.system(size: 12, design: .monospaced))
                    .foregroundColor(.termDimText)
                    .padding(.vertical, 8)
            }
        }
    }

    private func risingCard(_ quote: FinanceQuote, pctAboveLow: Double) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(quote.symbol)
                    .font(.system(size: 14, weight: .bold, design: .monospaced))
                    .foregroundColor(.condoAccent)
                Text(quote.name)
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundColor(.termDimText)
                    .lineLimit(1)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 2) {
                Text(String(format: "%.2f", quote.price))
                    .font(.system(size: 14, weight: .bold, design: .monospaced))
                    .foregroundColor(.termText)
                Text(String(format: "+%.1f%% from low", pctAboveLow))
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundColor(.termGreen)
            }
        }
        .padding(12)
        .background(Color.termSurface)
        .clipShape(RoundedRectangle(cornerRadius: 4))
    }

    // MARK: - tvOS

    #if os(tvOS)
    private var tvOSBody: some View {
        HStack(spacing: 40) {
            // Left panel: watchlist
            VStack(alignment: .leading, spacing: 16) {
                Text("TERMINAL")
                    .font(.system(size: 32, weight: .bold, design: .monospaced))
                    .foregroundColor(.condoAccent)

                Text("WATCHLIST")
                    .font(.system(size: 16, weight: .bold, design: .monospaced))
                    .foregroundColor(.condoAccent)
                    .tracking(2)

                ForEach(vm.watchlist, id: \.self) { sym in
                    Button {
                        selectedSymbol = sym
                    } label: {
                        Text(sym)
                            .font(.system(size: 24, weight: .bold, design: .monospaced))
                            .foregroundColor(selectedSymbol == sym ? .condoAccent : .termText)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(16)
                            .background(Color.termSurface)
                            .clipShape(RoundedRectangle(cornerRadius: 8))
                    }
                }

                Spacer()
            }
            .frame(width: 300)

            // Right panel: quote + chart
            VStack(spacing: 20) {
                if let quote = vm.currentQuote {
                    quoteCard(quote)
                }

                if !vm.chartData.isEmpty {
                    ChartView(data: vm.chartData)
                        .frame(height: 300)
                }

                Spacer()
            }
        }
        .padding(48)
        .background(Color.termBg)
        .onAppear {
            if selectedSymbol == nil, let first = vm.watchlist.first {
                selectedSymbol = first
            }
        }
        .onChange(of: selectedSymbol) { _, newSymbol in
            if let sym = newSymbol {
                Task {
                    await vm.loadQuote(symbol: sym)
                    await vm.loadChart(symbol: sym)
                }
            }
        }
    }
    #endif

    // MARK: - Helpers

    private func formatVolume(_ volume: Int64) -> String {
        if volume >= 1_000_000_000 {
            return String(format: "%.1fB", Double(volume) / 1_000_000_000.0)
        } else if volume >= 1_000_000 {
            return String(format: "%.1fM", Double(volume) / 1_000_000.0)
        } else if volume >= 1_000 {
            return String(format: "%.1fK", Double(volume) / 1_000.0)
        }
        return "\(volume)"
    }
}
