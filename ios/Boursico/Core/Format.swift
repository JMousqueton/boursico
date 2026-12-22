import SwiftUI

func eur(_ v: Double, _ digits: Int = 2) -> String {
    v.formatted(.currency(code: "EUR").precision(.fractionLength(digits)))
}
func eurAuto(_ v: Double) -> String { eur(v, abs(v) < 1 ? 4 : 2) }
func pct(_ v: Double) -> String { v.formatted(.number.precision(.fractionLength(2)).sign(strategy: .always())) + " %" }
func qty(_ v: Double) -> String { v.formatted(.number.precision(.fractionLength(0...8))) }
func date(_ ts: Double, _ style: Date.FormatStyle = .dateTime.day().month().hour().minute()) -> String {
    Date(timeIntervalSince1970: ts).formatted(style)
}
func trend(_ v: Double) -> Color { v > 0 ? .green : (v < 0 ? .red : .secondary) }

extension Color {
    static let brand = Color(red: 0.39, green: 0.40, blue: 0.95)
}

let marketNames: [String: String] = ["FR": "🇫🇷 France", "US": "🇺🇸 USA", "DE": "🇩🇪 Deutschland", "UK": "🇬🇧 UK", "CRYPTO": "₿ Crypto"]

func points(_ raw: [[Double]]) -> [(date: Date, value: Double)] {
    raw.compactMap { $0.count >= 2 ? (Date(timeIntervalSince1970: $0[0]), $0[1]) : nil }
}
