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
                        OnboardingCard(cash: pf.cash)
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


/// Première visite : explique le jeu en trois étapes et propose quelques actifs pour démarrer.
struct OnboardingCard: View {
    let cash: Double
    private let starters = [("AAPL", "Apple"), ("MC.PA", "LVMH"), ("BTC-USD", "Bitcoin"), ("NVDA", "NVIDIA")]

    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 14) {
                Label(tr("Bienvenue sur Boursico !", "Welcome to Boursico!"), systemImage: "sparkles").font(.headline)
                step(1, tr("Vous avez \(eur(cash, 0)) de capital virtuel : aucun argent réel n'est en jeu.",
                           "You have \(eur(cash, 0)) of virtual cash: no real money is involved."))
                step(2, tr("Achetez votre premier actif : touchez-en un ci-dessous, ou parcourez l'onglet Marchés.",
                           "Buy your first asset: tap one below, or browse the Markets tab."))
                step(3, tr("Rejoignez une équipe ou une ligue (onglet Plus) pour vous mesurer à vos amis.",
                           "Join a team or a league (More tab) to compete with friends."))
                Text(tr("Pour commencer", "Suggested to start")).font(.caption).foregroundStyle(.secondary)
                FlowRow(spacing: 8) {
                    ForEach(starters, id: \.0) { s in
                        NavigationLink(value: s.0) {
                            Text("\(s.0) · \(s.1)").font(.subheadline.weight(.semibold)).padding(.horizontal, 12).padding(.vertical, 7)
                                .background(.background.secondary, in: Capsule())
                        }.buttonStyle(.plain)
                    }
                }
            }.frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func step(_ n: Int, _ text: String) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Text("\(n)").font(.caption.bold()).foregroundStyle(.white).frame(width: 22, height: 22).background(Color.brand, in: Circle())
            Text(text).font(.subheadline)
        }
    }
}

/// Retour à la ligne automatique pour des pastilles.
struct FlowRow: Layout {
    var spacing: CGFloat = 8
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        layout(in: proposal.width ?? 320, subviews: subviews).size
    }
    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (i, f) in layout(in: bounds.width, subviews: subviews).frames.enumerated() {
            subviews[i].place(at: CGPoint(x: bounds.minX + f.minX, y: bounds.minY + f.minY), proposal: ProposedViewSize(f.size))
        }
    }
    private func layout(in width: CGFloat, subviews: Subviews) -> (frames: [CGRect], size: CGSize) {
        var x: CGFloat = 0, y: CGFloat = 0, rowH: CGFloat = 0, frames: [CGRect] = [], maxW: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > 0, x + s.width > width { x = 0; y += rowH + spacing; rowH = 0 }
            frames.append(CGRect(origin: CGPoint(x: x, y: y), size: s))
            x += s.width + spacing; rowH = max(rowH, s.height); maxW = max(maxW, x - spacing)
        }
        return (frames, CGSize(width: maxW, height: y + rowH))
    }
}
