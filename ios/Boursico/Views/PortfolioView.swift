import SwiftUI

let chartRanges = [("1d", "24 h"), ("7d", tr("7 j", "7 d")), ("30d", tr("30 j", "30 d")), ("all", tr("Tout", "All"))]

struct PortfolioView: View {
    @State private var pf: Portfolio?
    @State private var points: [(date: Date, value: Double)] = []
    @State private var range = "30d"
    @State private var error: String?

    var body: some View {
        ScrollView {
            if let pf {
                VStack(spacing: 14) {
                    Card {
                        VStack(alignment: .leading, spacing: 10) {
                            Text(tr("Valeur totale", "Total value")).font(.caption).foregroundStyle(.secondary)
                            Text(eur(pf.total)).font(.system(size: 34, weight: .bold)).minimumScaleFactor(0.6).lineLimit(1)
                            HStack {
                                Text("\(eur(pf.pnl)) (\(pct(pf.pnlPct)))").foregroundStyle(trend(pf.pnl)).font(.subheadline.weight(.semibold))
                                Spacer()
                                if let r = pf.rank { Label("#\(r)", systemImage: "trophy.fill").font(.subheadline.weight(.semibold)).foregroundStyle(.orange) }
                            }
                            Divider()
                            HStack {
                                Stat(title: tr("Disponible", "Available"), value: eur(pf.available))
                                Stat(title: tr("Investi", "Invested"), value: eur(pf.positionsValue))
                                if pf.reserved > 0 { Stat(title: tr("Réservé", "Reserved"), value: eur(pf.reserved), color: .orange) }
                            }
                        }
                    }
                    Card {
                        VStack { PriceChart(points: points, color: trend(pf.pnl) == .secondary ? .brand : trend(pf.pnl))
                            ChartRange(range: $range, ranges: chartRanges) }
                    }
                    if pf.positions.isEmpty {
                        ContentUnavailableView(tr("Aucune position", "No positions"), systemImage: "tray",
                                               description: Text(tr("Achetez votre premier actif depuis l'onglet Marchés.", "Buy your first asset from the Markets tab.")))
                    } else {
                        Card {
                            VStack(spacing: 0) {
                                ForEach(pf.positions) { p in
                                    NavigationLink(value: p.symbol) { PositionRow(p: p) }.buttonStyle(.plain)
                                    if p.id != pf.positions.last?.id { Divider() }
                                }
                            }
                        }
                    }
                }.padding()
            } else {
                ProgressView().padding(.top, 80)
            }
        }
        .navigationTitle(tr("Portefeuille", "Portfolio"))
        .navigationDestination(for: String.self) { AssetDetailView(symbol: $0) }
        .refreshable { await load() }
        .task { await load() }
        .onChange(of: range) { _, _ in Task { await loadHistory() } }
        .errorAlert($error)
    }

    private func load() async {
        do { pf = try await APIClient.shared.get("/portfolio"); await loadHistory() }
        catch { self.error = message(error) }
    }
    private func loadHistory() async {
        if let h: History = try? await APIClient.shared.get("/portfolio/history", ["range": range]) { points = Boursico.points(h.points) }
    }
}

struct PositionRow: View {
    let p: Position
    var body: some View {
        HStack(spacing: 12) {
            LogoView(symbol: p.symbol)
            VStack(alignment: .leading, spacing: 2) {
                Text(p.symbol).font(.headline)
                Text("\(qty(p.quantity)) × \(p.price.map(eurAuto) ?? "—")").font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 2) {
                Text(eur(p.value)).font(.headline)
                Text(pct(p.pnlPct)).font(.caption.weight(.semibold)).foregroundStyle(trend(p.pnl))
            }
        }.padding(.vertical, 8).contentShape(Rectangle())
    }
}
