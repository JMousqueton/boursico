import SwiftUI

enum SheetKind: Identifiable {
    case trade(String), auto, alert, queued
    var id: String {
        switch self { case .trade(let s): "trade-\(s)"; case .auto: "auto"; case .alert: "alert"; case .queued: "queued" }
    }
}

struct AssetDetailView: View {
    let symbol: String
    @Environment(AppState.self) private var app
    @State private var d: AssetDetail?
    @State private var points: [(date: Date, value: Double)] = []
    @State private var candles: [Candle] = []
    @State private var range = "7d"
    @State private var showCandles = false
    @State private var sheet: SheetKind?
    @State private var error: String?

    var body: some View {
        ScrollView {
            if let d {
                VStack(spacing: 14) {
                    header(d)
                    Card {
                        VStack {
                            PriceChart(points: points, candles: showCandles ? candles : [], color: .brand)
                            ChartRange(range: $range, ranges: chartRanges)
                            Toggle(tr("Bougies", "Candlesticks"), isOn: $showCandles).font(.subheadline)
                        }
                    }
                    if let pos = d.position {
                        Card {
                            HStack {
                                Stat(title: tr("Quantité", "Quantity"), value: qty(pos.quantity))
                                Stat(title: tr("Prix moyen", "Avg cost"), value: eurAuto(pos.avgCostEur))
                                if let p = d.asset.price {
                                    let pnl = (p - pos.avgCostEur) * pos.quantity
                                    Stat(title: tr("+/- latent", "Unrealised"), value: eur(pnl), color: trend(pnl))
                                }
                            }
                        }
                    }
                    if let b = d.blocked {
                        Label(b, systemImage: "lock.fill").font(.callout).padding(12).frame(maxWidth: .infinity, alignment: .leading)
                            .background(Color.orange.opacity(0.15), in: RoundedRectangle(cornerRadius: 12))
                    }
                    HStack(spacing: 12) {
                        Button { sheet = .trade("buy") } label: { Text(tr("Acheter", "Buy")).frame(maxWidth: .infinity) }
                            .buttonStyle(.borderedProminent).tint(.green).disabled(d.blocked != nil)
                        Button { sheet = .trade("sell") } label: { Text(tr("Vendre", "Sell")).frame(maxWidth: .infinity) }
                            .buttonStyle(.borderedProminent).tint(.red).disabled(d.blocked != nil || d.position == nil)
                    }.controlSize(.large)
                    HStack(spacing: 12) {
                        Button { sheet = .auto } label: { Label(tr("Ordre auto", "Auto order"), systemImage: "bolt.fill").frame(maxWidth: .infinity) }
                        Button { sheet = .alert } label: { Label(tr("Alerte", "Alert"), systemImage: "bell.fill").frame(maxWidth: .infinity) }
                        if d.canQueue { Button { sheet = .queued } label: { Label(tr("À l'ouverture", "At open"), systemImage: "clock.fill").frame(maxWidth: .infinity) } }
                    }.buttonStyle(.bordered)
                    pending(d)
                }.padding()
            } else { ProgressView().padding(.top, 80) }
        }
        .navigationTitle(symbol)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                if let d {
                    Button { Task { await toggleWatch(d) } } label: { Image(systemName: d.watched ? "star.fill" : "star").foregroundStyle(.yellow) }
                }
            }
        }
        .refreshable { await load() }
        .task { await load() }
        .onChange(of: range) { _, _ in Task { await loadHistory() } }
        .sheet(item: $sheet, onDismiss: { Task { await load() } }) { s in
            switch s {
            case .trade(let side): TradeSheet(detail: d!, side: side)
            case .auto: AutoOrderSheet(detail: d!)
            case .alert: AlertSheet(detail: d!)
            case .queued: QueuedSheet(detail: d!)
            }
        }
        .errorAlert($error)
    }

    private func header(_ d: AssetDetail) -> some View {
        HStack(spacing: 12) {
            LogoView(symbol: d.asset.symbol, size: 52)
            VStack(alignment: .leading, spacing: 2) {
                Text(d.asset.name).font(.headline)
                Text("\(marketNames[d.asset.market] ?? d.asset.market) · \(d.asset.open == false ? tr("Fermé", "Closed") : tr("Ouvert", "Open"))")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            Text(d.asset.price.map(eurAuto) ?? "—").font(.title2.bold())
        }
    }

    @ViewBuilder private func pending(_ d: AssetDetail) -> some View {
        if !d.pendingOrders.isEmpty || !d.alerts.isEmpty {
            Card {
                VStack(alignment: .leading, spacing: 10) {
                    Text(tr("En attente", "Pending")).font(.headline)
                    ForEach(d.pendingOrders) { o in
                        HStack {
                            Text(pendingDetail(o)).font(.subheadline)
                            Spacer()
                            Button(role: .destructive) { Task { await cancel("/orders/\(o.id)/cancel") } } label: { Image(systemName: "xmark.circle.fill") }
                        }
                    }
                    ForEach(d.alerts) { a in
                        HStack {
                            Label("\(a.direction == "above" ? "≥" : "≤") \(eurAuto(a.priceEur))", systemImage: "bell").font(.subheadline)
                            Spacer()
                            Button(role: .destructive) { Task { await cancel("/alerts/\(a.id)/cancel") } } label: { Image(systemName: "xmark.circle.fill") }
                        }
                    }
                }
            }
        }
    }

    private func cancel(_ path: String) async {
        do { let _: OkResponse = try await APIClient.shared.post(path); await load() } catch { self.error = message(error) }
    }
    private func toggleWatch(_ d: AssetDetail) async {
        do { let _: [String: Bool] = try await APIClient.shared.post("/assets/\(symbol)/watch", ["watched": !d.watched]); await load() }
        catch { self.error = message(error) }
    }
    private func load() async {
        do { d = try await APIClient.shared.get("/assets/\(symbol)"); await loadHistory() } catch { self.error = message(error) }
    }
    private func loadHistory() async {
        guard let h: History = try? await APIClient.shared.get("/assets/\(symbol)/history", ["range": range, "candles": "1"]) else { return }
        points = Boursico.points(h.points)
        candles = (h.candles ?? []).compactMap { $0.count >= 5 ? Candle(id: $0[0], t: Date(timeIntervalSince1970: $0[0]), o: $0[1], h: $0[2], l: $0[3], c: $0[4]) : nil }
    }
}

func autoKindName(_ k: String) -> String {
    switch k {
    case "stop_loss": tr("Stop-loss", "Stop-loss")
    case "take_profit": tr("Vente auto", "Auto-sell")
    case "limit_buy": tr("Achat limite", "Limit buy")
    case "queued_buy": tr("Achat à l'ouverture", "Buy at open")
    case "queued_sell": tr("Vente à l'ouverture", "Sell at open")
    default: k
    }
}

// MARK: - Feuilles de saisie

struct SheetShell<Content: View>: View {
    let title: String
    let action: String
    let busy: Bool
    let enabled: Bool
    let submit: () -> Void
    @ViewBuilder var content: Content
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        NavigationStack {
            Form { content }
                .navigationTitle(title).navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button(tr("Annuler", "Cancel")) { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) { Button(action, action: submit).disabled(busy || !enabled).bold() }
                }
        }.presentationDetents([.medium, .large])
    }
}

struct TradeSheet: View {
    let detail: AssetDetail
    let side: String
    @Environment(AppState.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @State private var busy = false
    @State private var error: String?
    private var buy: Bool { side == "buy" }
    private var q: Double { Double(text.replacingOccurrences(of: ",", with: ".")) ?? 0 }
    private var est: Double {
        let p = detail.asset.price ?? 0
        let half = detail.spreadPct / 200
        let px = p * (buy ? 1 + half : 1 - half)
        return q * px * (buy ? 1 + detail.feePct / 100 : 1 - detail.feePct / 100)
    }

    var body: some View {
        SheetShell(title: "\(buy ? tr("Acheter", "Buy") : tr("Vendre", "Sell")) \(detail.asset.symbol)", action: buy ? tr("Acheter", "Buy") : tr("Vendre", "Sell"),
                   busy: busy, enabled: q > 0, submit: { Task { await send() } }) {
            Section(tr("Quantité", "Quantity")) {
                TextField("0", text: $text).keyboardType(.decimalPad)
                if !buy, let pos = detail.position {
                    Button(tr("Tout vendre (\(qty(pos.quantity)))", "Sell all (\(qty(pos.quantity)))")) { text = qty(pos.quantity).replacingOccurrences(of: ",", with: ".") }
                }
            }
            Section {
                LabeledContent(tr("Cours", "Price"), value: detail.asset.price.map(eurAuto) ?? "—")
                LabeledContent(buy ? tr("Coût estimé (frais inclus)", "Estimated cost (fees incl.)") : tr("Produit estimé (frais déduits)", "Estimated proceeds (net of fees)"), value: eur(est))
                if buy { LabeledContent(tr("Disponible", "Available"), value: eur(detail.available)) }
            } footer: { Text(tr("Cours d'exécution = dernier cours ± demi-écart ; frais de courtage \(detail.feePct.formatted()) %.", "Execution = last price ± half spread; brokerage fee \(detail.feePct.formatted()) %.")) }
        }.errorAlert($error)
    }

    private func send() async {
        busy = true; defer { busy = false }
        do {
            let r: OrderResult = try await APIClient.shared.post("/orders", ["symbol": detail.asset.symbol, "side": side, "quantity": text.replacingOccurrences(of: ",", with: ".")])
            app.show("\(buy ? tr("Achat", "Bought") : tr("Vente", "Sold")) \(qty(r.quantity)) \(r.symbol) @ \(eurAuto(r.price))")
            await app.refreshUnread()
            dismiss()
        } catch { self.error = message(error) }
    }
}

struct AutoOrderSheet: View {
    let detail: AssetDetail
    @Environment(AppState.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var kind = "stop_loss"
    @State private var trigger = ""
    @State private var percent = "100"
    @State private var quantity = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        SheetShell(title: tr("Ordre automatique", "Automatic order"), action: tr("Programmer", "Schedule"), busy: busy, enabled: !trigger.isEmpty, submit: { Task { await send() } }) {
            Section {
                Picker(tr("Type", "Type"), selection: $kind) {
                    Text(tr("Stop-loss (vendre si le cours baisse)", "Stop-loss (sell if price falls)")).tag("stop_loss")
                    Text(tr("Vente auto (vendre si le cours monte)", "Auto-sell (sell if price rises)")).tag("take_profit")
                    Text(tr("Achat limite (acheter si le cours baisse)", "Limit buy (buy if price falls)")).tag("limit_buy")
                }.pickerStyle(.inline).labelsHidden()
            }
            Section(tr("Seuil (€)", "Trigger (€)")) { TextField(detail.asset.price.map { String($0) } ?? "", text: $trigger).keyboardType(.decimalPad) }
            if kind == "limit_buy" {
                Section(tr("Quantité", "Quantity")) { TextField("0", text: $quantity).keyboardType(.decimalPad) }
            } else {
                Section(tr("% de la position à vendre", "% of position to sell")) { TextField("100", text: $percent).keyboardType(.numberPad) }
            }
        }.errorAlert($error)
    }

    private func send() async {
        busy = true; defer { busy = false }
        var body: [String: Any] = ["symbol": detail.asset.symbol, "kind": kind, "trigger": trigger.replacingOccurrences(of: ",", with: ".")]
        if kind == "limit_buy" { body["quantity"] = quantity.replacingOccurrences(of: ",", with: ".") } else { body["percent"] = percent }
        do { let _: OkResponse = try await APIClient.shared.post("/orders/conditional", body); app.show(tr("Ordre programmé", "Order scheduled")); dismiss() }
        catch { self.error = message(error) }
    }
}

struct QueuedSheet: View {
    let detail: AssetDetail
    @Environment(AppState.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var side = "buy"
    @State private var quantity = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        SheetShell(title: tr("Ordre à l'ouverture", "Order at open"), action: tr("Programmer", "Schedule"), busy: busy, enabled: !quantity.isEmpty, submit: { Task { await send() } }) {
            Section {
                Picker("", selection: $side) { Text(tr("Achat", "Buy")).tag("buy"); Text(tr("Vente", "Sell")).tag("sell") }.pickerStyle(.segmented)
                TextField(tr("Quantité", "Quantity"), text: $quantity).keyboardType(.decimalPad)
            } footer: { Text(tr("Exécuté à la première mise à jour des cours après l'ouverture du marché.", "Executed at the first price update after the market opens.")) }
        }.errorAlert($error)
    }

    private func send() async {
        busy = true; defer { busy = false }
        do { let _: OkResponse = try await APIClient.shared.post("/orders/queued", ["symbol": detail.asset.symbol, "side": side, "quantity": quantity.replacingOccurrences(of: ",", with: ".")])
            app.show(tr("Ordre mis en file", "Order queued")); dismiss() }
        catch { self.error = message(error) }
    }
}

struct AlertSheet: View {
    let detail: AssetDetail
    @Environment(AppState.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var price = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        SheetShell(title: tr("Alerte de prix", "Price alert"), action: tr("Créer", "Create"), busy: busy, enabled: !price.isEmpty, submit: { Task { await send() } }) {
            Section {
                TextField(tr("Prix (€)", "Price (€)"), text: $price).keyboardType(.decimalPad)
            } footer: { Text(tr("Vous serez notifié quand le cours franchira ce niveau.", "You'll be notified when the price crosses this level.")) }
        }.errorAlert($error)
    }

    private func send() async {
        busy = true; defer { busy = false }
        do { let _: OkResponse = try await APIClient.shared.post("/alerts", ["symbol": detail.asset.symbol, "price": price.replacingOccurrences(of: ",", with: ".")])
            app.show(tr("Alerte enregistrée", "Alert saved")); dismiss() }
        catch { self.error = message(error) }
    }
}

/// Les ordres « à l'ouverture » n'ont pas de seuil (ils s'exécutent au premier cours) : on n'affiche que la quantité ou le pourcentage.
func pendingDetail(_ o: PendingOrder) -> String {
    if o.kind == "queued_buy" || o.kind == "queued_sell" {
        let size = o.quantity.map { qty($0) } ?? o.percent.map { "\($0)%" } ?? ""
        return autoKindName(o.kind) + (size.isEmpty ? "" : " · " + size)
    }
    return "\(autoKindName(o.kind)) @ \(eurAuto(o.triggerPriceEur))" + (o.percent.map { " · \($0)%" } ?? "")
}
