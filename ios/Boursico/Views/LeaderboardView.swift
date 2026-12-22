import SwiftUI

struct LeaderboardView: View {
    @State private var view = "overall"
    @State private var board: Leaderboard?
    @State private var error: String?

    var body: some View {
        List {
            Section {
                Picker("", selection: $view) {
                    Text(tr("Global", "Overall")).tag("overall"); Text(tr("Jour", "Day")).tag("daily")
                    Text(tr("Semaine", "Week")).tag("week"); Text(tr("Mois", "Month")).tag("month")
                }.pickerStyle(.segmented)
            }.listRowBackground(Color.clear).listRowInsets(EdgeInsets())
            if let board {
                ForEach(board.items) { r in
                    NavigationLink(value: r.handle ?? "") {
                        HStack(spacing: 12) {
                            Text(r.rank <= 3 ? ["🥇", "🥈", "🥉"][r.rank - 1] : "\(r.rank)").font(.headline).frame(width: 34)
                            Text(r.name).font(.subheadline.weight(r.me ? .bold : .regular)).lineLimit(1)
                            if r.me { Text(tr("moi", "me")).font(.caption2.bold()).padding(.horizontal, 6).padding(.vertical, 2).background(Color.brand, in: Capsule()).foregroundStyle(.white) }
                            Spacer()
                            VStack(alignment: .trailing, spacing: 2) {
                                Text(pct(r.pnlPct)).font(.subheadline.weight(.semibold)).foregroundStyle(trend(r.pnlPct))
                                Text(eur(r.total, 0)).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }.listRowBackground(r.me ? Color.brand.opacity(0.12) : nil)
                }
                if board.items.isEmpty { ContentUnavailableView(tr("Pas encore de classement", "No ranking yet"), systemImage: "trophy") }
            }
        }
        .navigationTitle(tr("Classement", "Ranking"))
        .navigationDestination(for: String.self) { PlayerView(handle: $0) }
        .refreshable { await load() }
        .task(id: view) { await load() }
        .errorAlert($error)
    }

    private func load() async {
        do { board = try await APIClient.shared.get("/leaderboard", ["view": view]) } catch { if !(error is CancellationError) { self.error = message(error) } }
    }
}

struct PlayerView: View {
    let handle: String
    @State private var p: PlayerInfo?
    @State private var error: String?
    var body: some View {
        List {
            if let p {
                Section {
                    HStack { Stat(title: tr("Valeur", "Value"), value: eur(p.total)); Stat(title: tr("Perf.", "Perf."), value: pct(p.pnlPct), color: trend(p.pnlPct)); Stat(title: tr("Ordres", "Orders"), value: "\(p.nOrders)") }
                }
                if !p.badges.earned.isEmpty {
                    Section("\(tr("Badges", "Badges")) (\(p.badges.earned.count)/\(p.badges.total))") {
                        ForEach(p.badges.earned) { b in Label { VStack(alignment: .leading) { Text(b.name); Text(b.description).font(.caption).foregroundStyle(.secondary) } } icon: { Image(systemName: badgeIcon(b.key)).foregroundStyle(.orange) } }
                    }
                }
                Section(tr("Positions", "Positions")) {
                    ForEach(p.positions) { x in
                        HStack { LogoView(symbol: x.symbol, size: 30); Text(x.symbol).font(.headline); Spacer()
                            VStack(alignment: .trailing) { Text(eur(x.value, 0)); Text(pct(x.pnlPct)).font(.caption).foregroundStyle(trend(x.pnlPct)) } }
                    }
                }
            }
        }
        .navigationTitle(p?.name ?? "")
        .navigationBarTitleDisplayMode(.inline)
        .task { do { p = try await APIClient.shared.get("/players/\(handle)") } catch { self.error = message(error) } }
        .errorAlert($error)
    }
}

func badgeIcon(_ key: String) -> String {
    switch key {
    case "first_trade": "leaf.fill"; case "trader": "bolt.fill"; case "diversified": "square.stack.3d.up.fill"; case "globetrotter": "globe.europe.africa.fill"
    case "champion": "crown.fill"; case "hall": "building.columns.fill"; case "challenger", "challenge10": "flag.checkered"
    default: "rosette"
    }
}
