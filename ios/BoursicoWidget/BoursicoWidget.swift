import Charts
import SwiftUI
import WidgetKit

/// Widget écran d'accueil : valeur du portefeuille, gain du jour/de la période et rang. Il appelle l'API avec le jeton partagé
/// par l'app dans le trousseau (groupe app.boursico.shared) ; rafraîchi toutes les 30 minutes environ.
private let brand = Color(red: 0.39, green: 0.40, blue: 0.95)

struct WPortfolio: Decodable { let total: Double; let pnl: Double; let pnlPct: Double; let rank: Int? }
struct WHistory: Decodable { let points: [[Double]] }

struct PortfolioEntry: TimelineEntry {
    enum State { case signedOut, offline, data(total: Double, pnl: Double, pnlPct: Double, rank: Int?, points: [Double]) }
    let date: Date
    let state: State
}

struct Provider: TimelineProvider {
    private static let sample = PortfolioEntry(date: .now, state: .data(total: 10_842, pnl: 842, pnlPct: 8.42, rank: 3,
                                                                       points: [10000, 10080, 10040, 10210, 10180, 10420, 10390, 10640, 10842]))

    func placeholder(in context: Context) -> PortfolioEntry { Self.sample }

    func getSnapshot(in context: Context, completion: @escaping (PortfolioEntry) -> Void) {
        if context.isPreview { completion(Self.sample); return }
        Task { completion(await load()) }
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<PortfolioEntry>) -> Void) {
        Task {
            let e = await load()
            var next = Date().addingTimeInterval(30 * 60)
            if case .offline = e.state { next = Date().addingTimeInterval(10 * 60) }
            completion(Timeline(entries: [e], policy: .after(next)))
        }
    }

    private func load() async -> PortfolioEntry {
        guard let token = Keychain.getShared("widgetToken") else { return PortfolioEntry(date: .now, state: .signedOut) }
        let base = Keychain.getShared("widgetServer").flatMap(URL.init(string:)) ?? Config.baseURL
        let dec = JSONDecoder(); dec.keyDecodingStrategy = .convertFromSnakeCase
        func get<T: Decodable>(_ path: String) async throws -> T {
            var r = URLRequest(url: base.appendingPathComponent("api/v1" + path), timeoutInterval: 15)
            r.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            r.setValue(Config.isFrench ? "fr" : "en", forHTTPHeaderField: "Accept-Language")
            let (data, resp) = try await URLSession.shared.data(for: r)
            if (resp as? HTTPURLResponse)?.statusCode == 401 { throw URLError(.userAuthenticationRequired) }
            return try dec.decode(T.self, from: data)
        }
        do {
            let p: WPortfolio = try await get("/portfolio")
            let pts = (try? await get("/portfolio/history?range=7d") as WHistory)?.points.compactMap { $0.count == 2 ? $0[1] : nil } ?? []
            return PortfolioEntry(date: .now, state: .data(total: p.total, pnl: p.pnl, pnlPct: p.pnlPct, rank: p.rank, points: pts))
        } catch let e as URLError where e.code == .userAuthenticationRequired {
            return PortfolioEntry(date: .now, state: .signedOut)
        } catch {
            return PortfolioEntry(date: .now, state: .offline)
        }
    }
}

struct WidgetView: View {
    let entry: PortfolioEntry
    @Environment(\.widgetFamily) private var family

    var body: some View {
        switch entry.state {
        case .signedOut: message(tr("Connectez-vous dans l'app Boursico.", "Log in in the Boursico app."), "person.crop.circle.badge.questionmark")
        case .offline: message(tr("Données indisponibles. Nouvel essai bientôt.", "Data unavailable. Retrying soon."), "wifi.slash")
        case let .data(total, pnl, pct, rank, points):
            let color: Color = pnl >= 0 ? .green : .red
            if family == .systemMedium {
                HStack(alignment: .center, spacing: 14) {
                    numbers(total, pnl, pct, rank, color)
                    chart(points, color)
                }
            } else {
                numbers(total, pnl, pct, rank, color)
            }
        }
    }

    private func numbers(_ total: Double, _ pnl: Double, _ pct: Double, _ rank: Int?, _ color: Color) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack {
                Label("Boursico", systemImage: "chart.line.uptrend.xyaxis").font(.caption.bold()).foregroundStyle(brand)
                Spacer(minLength: 0)
                if let rank { Label("#\(rank)", systemImage: "trophy.fill").font(.caption.bold()).foregroundStyle(.orange) }
            }
            Spacer(minLength: 0)
            Text(eur(total, 0)).font(.title2.bold()).minimumScaleFactor(0.6).lineLimit(1)
            Text("\(pnl >= 0 ? "▲" : "▼") \(pct.formatted(.number.precision(.fractionLength(2)).sign(strategy: .always()))) %")
                .font(.subheadline.weight(.semibold)).foregroundStyle(color)
            Text(eur(pnl, 0)).font(.caption).foregroundStyle(.secondary)
        }
    }

    @ViewBuilder private func chart(_ points: [Double], _ color: Color) -> some View {
        if points.count > 1, let lo = points.min(), let hi = points.max() {
            let pad = max((hi - lo) * 0.15, 1)
            Chart(Array(points.enumerated()), id: \.offset) { i, v in
                LineMark(x: .value("t", i), y: .value("v", v)).foregroundStyle(color).interpolationMethod(.monotone)
                AreaMark(x: .value("t", i), yStart: .value("lo", lo - pad), yEnd: .value("v", v)).foregroundStyle(color.opacity(0.15)).interpolationMethod(.monotone)
            }
            .chartXAxis(.hidden).chartYAxis(.hidden).chartYScale(domain: (lo - pad)...(hi + pad))
        }
    }

    private func message(_ text: String, _ icon: String) -> some View {
        VStack(spacing: 6) {
            Image(systemName: icon).font(.title2).foregroundStyle(brand)
            Text(text).font(.caption).multilineTextAlignment(.center).foregroundStyle(.secondary)
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

struct BoursicoPortfolioWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "BoursicoPortfolio", provider: Provider()) { entry in
            WidgetView(entry: entry).containerBackground(.fill.tertiary, for: .widget)
        }
        .configurationDisplayName(tr("Portefeuille", "Portfolio"))
        .description(tr("Valeur de votre portefeuille, gain et rang.", "Your portfolio value, gain and rank."))
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

@main
struct BoursicoWidgets: WidgetBundle {
    var body: some Widget { BoursicoPortfolioWidget() }
}
