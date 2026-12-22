import SwiftUI

struct MarketsView: View {
    @State private var items: [Asset] = []
    @State private var markets: [String] = []
    @State private var market: String?
    @State private var query = ""
    @State private var favorites = false
    @State private var loading = true
    @State private var error: String?

    var body: some View {
        List {
            Section {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack {
                        chip(tr("Tous", "All"), market == nil && !favorites) { market = nil; favorites = false }
                        chip("★", favorites) { favorites.toggle(); market = nil }
                        ForEach(markets, id: \.self) { m in chip(marketNames[m] ?? m, market == m) { market = m; favorites = false } }
                    }
                }.listRowInsets(EdgeInsets()).listRowBackground(Color.clear)
            }
            Section {
                ForEach(items) { a in
                    NavigationLink(value: a.symbol) { AssetRow(a: a) }
                }
                if items.isEmpty && !loading {
                    ContentUnavailableView(tr("Aucun résultat", "No results"), systemImage: "magnifyingglass")
                }
            }
        }
        .listStyle(.insetGrouped)
        .navigationTitle(tr("Marchés", "Markets"))
        .navigationDestination(for: String.self) { AssetDetailView(symbol: $0) }
        .searchable(text: $query, prompt: tr("Rechercher un actif", "Search assets"))
        .refreshable { await load() }
        .task(id: "\(market ?? "")|\(favorites)|\(query)") {
            if !query.isEmpty { try? await Task.sleep(for: .milliseconds(300)) }
            await load()
        }
        .errorAlert($error)
    }

    private func chip(_ title: String, _ on: Bool, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title).font(.subheadline.weight(.medium)).padding(.horizontal, 12).padding(.vertical, 6)
                .background(on ? Color.brand : Color.secondary.opacity(0.15), in: Capsule()).foregroundStyle(on ? .white : .primary)
        }.buttonStyle(.plain)
    }

    private func load() async {
        var q: [String: String] = [:]
        if let market { q["market"] = market }
        if favorites { q["watchlist"] = "1" }
        if !query.isEmpty { q["q"] = query }
        do {
            let r: AssetList = try await APIClient.shared.get("/assets", q)
            items = r.items; markets = r.markets; loading = false
        } catch { if !(error is CancellationError) { self.error = message(error) } }
    }
}

struct AssetRow: View {
    let a: Asset
    var body: some View {
        HStack(spacing: 12) {
            LogoView(symbol: a.symbol, size: 34)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(a.symbol).font(.headline)
                    if a.open == false { Image(systemName: "moon.zzz.fill").font(.caption2).foregroundStyle(.secondary) }
                    if a.stale == true { Image(systemName: "exclamationmark.triangle.fill").font(.caption2).foregroundStyle(.orange) }
                }
                Text(a.name).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 2) {
                Text(a.price.map(eurAuto) ?? "—").font(.subheadline.weight(.semibold))
                if let c = a.change24h { Text(pct(c)).font(.caption.weight(.semibold)).foregroundStyle(trend(c)) }
            }
        }
    }
}
