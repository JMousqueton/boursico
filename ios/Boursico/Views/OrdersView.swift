import SwiftUI

struct OrdersView: View {
    @State private var tab = 0
    @State private var history: [Transaction] = []
    @State private var auto: [AutoOrder] = []
    @State private var error: String?

    var body: some View {
        List {
            Section { Picker("", selection: $tab) { Text(tr("Historique", "History")).tag(0); Text(tr("Automatiques", "Automatic")).tag(1) }.pickerStyle(.segmented) }
                .listRowBackground(Color.clear).listRowInsets(EdgeInsets())
            if tab == 0 {
                ForEach(history) { t in
                    NavigationLink(value: t.id) {
                        HStack(spacing: 12) {
                            LogoView(symbol: t.symbol, size: 32)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("\(t.side == "buy" ? tr("Achat", "Buy") : tr("Vente", "Sell")) \(t.symbol)").font(.headline)
                                Text(date(t.ts)).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            VStack(alignment: .trailing, spacing: 2) {
                                Text(eur(t.quantity * t.priceEur)).font(.subheadline.weight(.semibold))
                                Text("\(qty(t.quantity)) @ \(eurAuto(t.priceEur))").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
                if history.isEmpty { ContentUnavailableView(tr("Aucun ordre", "No orders"), systemImage: "tray") }
            } else {
                ForEach(auto) { o in
                    HStack(spacing: 12) {
                        LogoView(symbol: o.symbol, size: 32)
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(autoKindName(o.kind)) · \(o.symbol)").font(.headline)
                            Text(autoDetail(o))
                                .font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text(statusName(o.status)).font(.caption.weight(.semibold)).padding(.horizontal, 8).padding(.vertical, 3)
                            .background(statusColor(o.status).opacity(0.18), in: Capsule()).foregroundStyle(statusColor(o.status))
                    }
                    .swipeActions {
                        if o.status == "pending" {
                            Button(tr("Annuler", "Cancel"), role: .destructive) { Task { await act("/orders/\(o.id)/cancel") } }
                        } else {
                            Button(tr("Retirer", "Remove"), role: .destructive) { Task { await remove(o.id) } }
                        }
                    }
                }
                if auto.isEmpty { ContentUnavailableView(tr("Aucun ordre automatique", "No automatic orders"), systemImage: "bolt.slash") }
            }
        }
        .navigationTitle(tr("Ordres", "Orders"))
        .navigationDestination(for: Int.self) { OrderDetailView(id: $0) }
        .refreshable { await load() }
        .task { await load() }
        .errorAlert($error)
    }

    private func statusName(_ s: String) -> String {
        switch s { case "pending": tr("En attente", "Pending"); case "executed": tr("Exécuté", "Executed"); case "cancelled": tr("Annulé", "Cancelled"); case "expired": tr("Expiré", "Expired"); default: s }
    }
    private func statusColor(_ s: String) -> Color { s == "pending" ? .orange : (s == "executed" ? .green : .secondary) }

    private func load() async {
        do {
            let h: TransactionList = try await APIClient.shared.get("/transactions", ["limit": "200"])
            let a: AutoOrderList = try await APIClient.shared.get("/orders/pending")
            history = h.items; auto = a.items
        } catch { self.error = message(error) }
    }
    private func act(_ path: String) async {
        do { let _: OkResponse = try await APIClient.shared.post(path); await load() } catch { self.error = message(error) }
    }
    private func remove(_ id: Int) async {
        do { let _: OkResponse = try await APIClient.shared.delete("/orders/\(id)"); await load() } catch { self.error = message(error) }
    }
}

struct OrderDetailView: View {
    let id: Int
    @State private var d: TransactionDetail?
    @State private var error: String?

    var body: some View {
        ScrollView {
            if let d {
                VStack(spacing: 14) {
                    Card {
                        VStack(alignment: .leading, spacing: 10) {
                            HStack { LogoView(symbol: d.symbol, size: 40)
                                VStack(alignment: .leading) {
                                    Text("\(d.side == "buy" ? tr("Achat", "Buy") : tr("Vente", "Sell")) · \(d.name)").font(.headline)
                                    Text(date(d.ts, .dateTime.day().month().year().hour().minute())).font(.caption).foregroundStyle(.secondary)
                                } }
                            Divider()
                            HStack { Stat(title: tr("Quantité", "Quantity"), value: qty(d.quantity)); Stat(title: tr("Prix", "Price"), value: eurAuto(d.price)); Stat(title: tr("Frais", "Fees"), value: eur(d.fee)) }
                            HStack { Stat(title: tr("Cours actuel", "Current price"), value: eurAuto(d.nowPrice))
                                Stat(title: tr("Variation", "Move"), value: pct(d.movePct), color: trend(d.movePct))
                                Stat(title: d.side == "buy" ? tr("Résultat latent", "Unrealised") : tr("Vs. conserver", "Vs. holding"), value: eur(d.result), color: trend(d.result)) }
                        }
                    }
                    Card { PriceChart(points: points(d.points), color: trend(d.movePct) == .secondary ? .brand : trend(d.movePct)) }
                }.padding()
            } else { ProgressView().padding(.top, 80) }
        }
        .navigationTitle("#\(id)").navigationBarTitleDisplayMode(.inline)
        .task { do { d = try await APIClient.shared.get("/transactions/\(id)") } catch { self.error = message(error) } }
        .errorAlert($error)
    }
}

/// Détail d'un ordre automatique : les ordres « à l'ouverture » n'ont ni seuil ni pourcentage (ils s'exécutent au premier cours).
func autoDetail(_ o: AutoOrder) -> String {
    if o.kind == "queued_buy" || o.kind == "queued_sell" {
        return tr("Au premier cours de l'ouverture", "At the opening price") + (o.quantity.map { " · \(qty($0))" } ?? "")
    }
    return "\(tr("Seuil", "Trigger")) \(eurAuto(o.triggerPriceEur))" + (o.percent.map { " · \($0) %" } ?? "") + (o.quantity.map { " · \(qty($0))" } ?? "")
}
