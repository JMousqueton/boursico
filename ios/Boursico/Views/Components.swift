import SwiftUI
import Charts

struct LogoView: View {
    let symbol: String
    var size: CGFloat = 36
    var body: some View {
        AsyncImage(url: Config.baseURL.appendingPathComponent("logo/\(symbol)")) { phase in
            if let img = phase.image {
                img.resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius: size * 0.22))
            } else {
                // le serveur renvoie un SVG de pastille quand il n'a pas de logo : on dessine les initiales nous-mêmes
                RoundedRectangle(cornerRadius: size * 0.22).fill(Color.brand.opacity(0.18))
                    .overlay(Text(String(symbol.prefix(2))).font(.system(size: size * 0.38, weight: .bold)).foregroundStyle(Color.brand))
            }
        }
        .frame(width: size, height: size)
    }
}

struct Card<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        content.padding(14).frame(maxWidth: .infinity, alignment: .leading)
            .background(.background.secondary, in: RoundedRectangle(cornerRadius: 16))
    }
}

struct Stat: View {
    let title: String
    let value: String
    var color: Color = .primary
    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.headline).foregroundStyle(color).minimumScaleFactor(0.7).lineLimit(1)
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct ChartRange: View {
    @Binding var range: String
    let ranges: [(String, String)]
    var body: some View {
        Picker("", selection: $range) { ForEach(ranges, id: \.0) { Text($0.1).tag($0.0) } }.pickerStyle(.segmented)
    }
}

struct Candle: Identifiable { let id: Double; let t: Date; let o, h, l, c: Double }

struct PriceChart: View {
    let points: [(date: Date, value: Double)]
    var candles: [Candle] = []
    var color: Color = .brand
    var body: some View {
        if candles.count > 1 {
            Chart(candles) { c in
                RuleMark(x: .value("t", c.t), yStart: .value("l", c.l), yEnd: .value("h", c.h)).foregroundStyle(c.c >= c.o ? .green : .red)
                BarMark(x: .value("t", c.t), yStart: .value("o", c.o), yEnd: .value("c", c.c), width: 5).foregroundStyle(c.c >= c.o ? .green : .red)
            }.chartYScale(domain: .automatic(includesZero: false)).frame(height: 220)
        } else if points.count > 1 {
            let lo = points.map(\.value).min() ?? 0, hi = points.map(\.value).max() ?? 1
            let pad = max((hi - lo) * 0.08, hi * 0.0005)
            Chart {
                ForEach(Array(points.enumerated()), id: \.offset) { _, p in
                    LineMark(x: .value("t", p.date), y: .value("v", p.value)).foregroundStyle(color).interpolationMethod(.monotone)
                    AreaMark(x: .value("t", p.date), yStart: .value("lo", lo - pad), yEnd: .value("v", p.value))
                        .foregroundStyle(LinearGradient(colors: [color.opacity(0.3), .clear], startPoint: .top, endPoint: .bottom))
                        .interpolationMethod(.monotone)
                }
            }.chartYScale(domain: (lo - pad)...(hi + pad)).frame(height: 220)
        } else {
            ContentUnavailableView(tr("Pas encore de données", "No data yet"), systemImage: "chart.xyaxis.line").frame(height: 220)
        }
    }
}

extension View {
    func errorAlert(_ error: Binding<String?>) -> some View {
        alert(tr("Erreur", "Error"), isPresented: Binding(get: { error.wrappedValue != nil }, set: { if !$0 { error.wrappedValue = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(error.wrappedValue ?? "") }
    }
}

func message(_ e: Error) -> String { (e as? APIError)?.message ?? e.localizedDescription }
