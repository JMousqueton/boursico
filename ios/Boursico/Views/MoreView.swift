import SwiftUI
import Charts

struct MoreView: View {
    @Environment(AppState.self) private var app
    var body: some View {
        List {
            Section {
                NavigationLink { NotificationsView() } label: {
                    Label(tr("Notifications", "Notifications"), systemImage: "bell.fill").badge(app.unread)
                }
                NavigationLink { TeamsView() } label: { Label(tr("Équipes", "Teams"), systemImage: "person.3.fill") }
                NavigationLink { ChallengesView() } label: { Label(tr("Défis et badges", "Challenges & badges"), systemImage: "flag.checkered") }
                NavigationLink { StatsView() } label: { Label(tr("Statistiques", "Statistics"), systemImage: "chart.pie.fill") }
            }
            Section {
                NavigationLink { ProfileView() } label: { Label(tr("Profil", "Profile"), systemImage: "person.crop.circle") }
            }
        }
        .navigationTitle(tr("Plus", "More"))
    }
}

// MARK: - Notifications
struct NotificationsView: View {
    @Environment(AppState.self) private var app
    @State private var items: [AppNotification] = []
    @State private var error: String?
    var body: some View {
        List {
            ForEach(items) { n in
                VStack(alignment: .leading, spacing: 4) {
                    Text(n.text).font(.subheadline).fontWeight(n.unread ? .semibold : .regular)
                    Text(date(n.ts)).font(.caption).foregroundStyle(.secondary)
                }
            }
            if items.isEmpty { ContentUnavailableView(tr("Aucune notification", "No notifications"), systemImage: "bell.slash") }
        }
        .navigationTitle("Notifications")
        .refreshable { await load() }
        .task { await load(); let _: OkResponse? = try? await APIClient.shared.post("/notifications/read"); app.unread = 0 }
        .errorAlert($error)
    }
    private func load() async {
        do { let r: NotificationList = try await APIClient.shared.get("/notifications"); items = r.items } catch { self.error = message(error) }
    }
}

// MARK: - Équipes
struct TeamsView: View {
    @State private var data: TeamsResponse?
    @State private var showNew = false
    @State private var showJoin = false
    @State private var error: String?
    var body: some View {
        List {
            if let mine = data?.mine {
                Section(tr("Mon équipe", "My team")) {
                    NavigationLink(value: mine.id) {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(mine.name).font(.headline)
                            Text("\(mine.members) \(tr(mine.members > 1 ? "membres" : "membre", mine.members > 1 ? "members" : "member"))").font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
            } else {
                Section {
                    Button { showNew = true } label: { Label(tr("Créer une équipe", "Create a team"), systemImage: "plus.circle.fill") }
                    Button { showJoin = true } label: { Label(tr("Rejoindre avec un code", "Join with a code"), systemImage: "key.fill") }
                }
            }
            Section(tr("Classement des équipes", "Team ranking")) {
                ForEach(data?.items ?? []) { t in
                    NavigationLink(value: t.id) {
                        HStack {
                            Text("\(t.rank ?? 0)").font(.headline).frame(width: 30)
                            VStack(alignment: .leading) { Text(t.name).font(.subheadline.weight(.semibold)); Text("\(t.members) \(tr(t.members > 1 ? "membres" : "membre", t.members > 1 ? "members" : "member"))").font(.caption).foregroundStyle(.secondary) }
                            Spacer()
                            Text(pct(t.pnlPct ?? 0)).font(.subheadline.weight(.semibold)).foregroundStyle(trend(t.pnlPct ?? 0))
                        }
                    }
                }
            }
        }
        .navigationTitle(tr("Équipes", "Teams"))
        .navigationDestination(for: Int.self) { TeamDetailView(id: $0, onChange: { Task { await load() } }) }
        .refreshable { await load() }
        .task { await load() }
        .alert(tr("Créer une équipe", "Create a team"), isPresented: $showNew) { NameAlert(path: "/teams", key: "name", onDone: { Task { await load() } }, error: $error) }
        .alert(tr("Code d'invitation", "Invite code"), isPresented: $showJoin) { NameAlert(path: "/teams/join", key: "code", onDone: { Task { await load() } }, error: $error) }
        .errorAlert($error)
    }
    private func load() async {
        do { data = try await APIClient.shared.get("/teams") } catch { self.error = message(error) }
    }
}

struct NameAlert: View {
    let path: String
    let key: String
    let onDone: () -> Void
    @Binding var error: String?
    @State private var text = ""
    var body: some View {
        TextField(key == "name" ? tr("Nom", "Name") : "Code", text: $text).textInputAutocapitalization(key == "code" ? .characters : .words)
        Button(tr("Valider", "OK")) {
            Task {
                do { let _: [String: Int?] = try await APIClient.shared.post(path, [key: text]); onDone() }
                catch { self.error = message(error) }
            }
        }
        Button(tr("Annuler", "Cancel"), role: .cancel) {}
    }
}

struct TeamDetailView: View {
    let id: Int
    let onChange: () -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var d: TeamDetail?
    @State private var confirm: String?
    @State private var error: String?
    var body: some View {
        List {
            if let d {
                if let code = d.code {
                    Section(tr("Code d'invitation", "Invite code")) {
                        HStack { Text(code).font(.title3.monospaced().bold()); Spacer(); ShareLink(item: tr("Rejoins mon équipe Boursico « \(d.team.name) » avec le code \(code)", "Join my Boursico team \"\(d.team.name)\" with code \(code)")) }
                    }
                }
                Section(tr("Membres", "Members")) {
                    ForEach(d.members) { m in
                        HStack { Text("\(m.rank)").frame(width: 28); Text(m.name); Spacer(); Text(pct(m.pnlPct)).foregroundStyle(trend(m.pnlPct)) }
                            .swipeActions { if d.team.leader && m.name != "" {
                                Button(tr("Retirer", "Kick"), role: .destructive) { Task { await post("/teams/\(id)/kick/\(m.userId)", refresh: true) } } } }
                    }
                }
                if d.member {
                    Section {
                        if d.team.leader { Button(tr("Dissoudre l'équipe", "Disband team"), role: .destructive) { confirm = "delete" } }
                        else { Button(tr("Quitter l'équipe", "Leave team"), role: .destructive) { confirm = "leave" } }
                    }
                }
            }
        }
        .navigationTitle(d?.team.name ?? tr("Équipe", "Team"))
        .task { await load() }
        .confirmationDialog(tr("Confirmer ?", "Are you sure?"), isPresented: Binding(get: { confirm != nil }, set: { if !$0 { confirm = nil } }), titleVisibility: .visible) {
            Button(confirm == "delete" ? tr("Dissoudre", "Disband") : tr("Quitter", "Leave"), role: .destructive) {
                Task { if confirm == "delete" { await delete() } else { await post("/teams/\(id)/leave", refresh: false) } }
            }
        }
        .errorAlert($error)
    }
    private func load() async { do { d = try await APIClient.shared.get("/teams/\(id)") } catch { self.error = message(error) } }
    private func post(_ path: String, refresh: Bool) async {
        do { let _: OkResponse = try await APIClient.shared.post(path); onChange(); if refresh { await load() } else { dismiss() } } catch { self.error = message(error) }
    }
    private func delete() async {
        do { let _: OkResponse = try await APIClient.shared.delete("/teams/\(id)"); onChange(); dismiss() } catch { self.error = message(error) }
    }
}

// MARK: - Défis
struct ChallengesView: View {
    @State private var data: ChallengesResponse?
    @State private var badges: BadgesResponse?
    @State private var error: String?
    var body: some View {
        List {
            if let data {
                Section {
                    ForEach(data.items) { c in
                        HStack(spacing: 12) {
                            Image(systemName: c.done == true ? "checkmark.circle.fill" : "circle").foregroundStyle(c.done == true ? .green : .secondary).font(.title3)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(c.name).font(.subheadline.weight(.semibold))
                                Text(progress(c)).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                } header: { Text("\(tr("Semaine", "Week")) \(data.week)") } footer: {
                    Text(tr("Fin : ", "Ends: ") + date(data.ends) + " · \(data.wins) \(tr("défis gagnés", "challenges won"))")
                }
            }
            if let badges {
                Section("\(tr("Badges", "Badges")) \(badges.earned.count)/\(badges.total)") {
                    ForEach(badges.earned) { b in
                        Label { VStack(alignment: .leading) { Text(b.name); Text(b.description).font(.caption).foregroundStyle(.secondary) } } icon: { Image(systemName: badgeIcon(b.key)).foregroundStyle(.orange) }
                    }
                }
            }
        }
        .navigationTitle(tr("Défis et badges", "Challenges & badges"))
        .refreshable { await load() }
        .task { await load() }
        .errorAlert($error)
    }
    private func progress(_ c: Challenge) -> String {
        if let n = c.n, let t = c.target { return "\(n)/\(t)" }
        if let me = c.me { return c.ref.map { "\(pct(me)) vs \(pct($0))" } ?? pct(me) }
        return c.description
    }
    private func load() async {
        do { data = try await APIClient.shared.get("/challenges"); badges = try await APIClient.shared.get("/badges") } catch { self.error = message(error) }
    }
}

// MARK: - Statistiques
struct StatsView: View {
    @State private var s: StatsResponse?
    @State private var byMarket = false
    @State private var error: String?
    var body: some View {
        ScrollView {
            if let s {
                VStack(spacing: 14) {
                    Card {
                        VStack(alignment: .leading, spacing: 10) {
                            Text(tr("Indicateurs de risque", "Risk indicators")).font(.headline)
                            if s.risk.ok {
                                HStack { Stat(title: tr("Baisse max", "Max drawdown"), value: pct(s.risk.maxDrawdown ?? 0), color: .red)
                                    Stat(title: tr("Volatilité", "Volatility"), value: String(format: "%.1f %%", s.risk.volatility ?? 0))
                                    Stat(title: "Sharpe", value: s.risk.sharpe.map { String(format: "%.2f", $0) } ?? "—") }
                                HStack { Stat(title: tr("Meilleur jour", "Best day"), value: pct(s.risk.bestDay ?? 0), color: .green); Stat(title: tr("Pire jour", "Worst day"), value: pct(s.risk.worstDay ?? 0), color: .red) }
                            } else {
                                Text(tr("Disponible après \(s.risk.need ?? 3) jours d'historique (\(s.risk.days) pour l'instant).", "Available after \(s.risk.need ?? 3) days of history (\(s.risk.days) so far).")).font(.callout).foregroundStyle(.secondary)
                            }
                        }
                    }
                    Card {
                        VStack(alignment: .leading) {
                            Text(tr("Répartition", "Allocation")).font(.headline)
                            Picker("", selection: $byMarket) { Text(tr("Par actif", "By asset")).tag(false); Text(tr("Par marché", "By market")).tag(true) }.pickerStyle(.segmented)
                            let items = (byMarket ? s.allocationMarkets : s.allocationAssets).filter { $0.value > 0 }
                            Chart(items) { SectorMark(angle: .value("v", $0.value), innerRadius: .ratio(0.55), angularInset: 1.5).foregroundStyle(by: .value("l", label($0.label))).cornerRadius(4) }
                                .frame(height: 260)
                        }
                    }
                }.padding()
            } else { ProgressView().padding(.top, 80) }
        }
        .navigationTitle(tr("Statistiques", "Statistics"))
        .task { do { s = try await APIClient.shared.get("/stats") } catch { self.error = message(error) } }
        .errorAlert($error)
    }
    private func label(_ l: String) -> String { l == "cash" ? tr("Liquidités", "Cash") : l }
}

// MARK: - Profil
struct ProfileView: View {
    @Environment(AppState.self) private var app
    @State private var name = ""
    @State private var isPublic = false
    @State private var notify = true
    @State private var zone = ""
    @State private var loaded = false
    @State private var error: String?
    @State private var showDelete = false
    @State private var passkeys: [PasskeyItem] = []
    private let zones = [""] + TimeZone.knownTimeZoneIdentifiers.sorted()

    var body: some View {
        Form {
            Section(tr("Compte", "Account")) { LabeledContent("Email", value: app.user?.email ?? "") }
            Section {
                TextField(tr("Pseudo", "Display name"), text: $name).textInputAutocapitalization(.never).autocorrectionDisabled()
                Toggle(tr("Profil public", "Public profile"), isOn: $isPublic)
                Toggle(tr("Notifications par e-mail", "Email notifications"), isOn: $notify)
                Picker(tr("Fuseau horaire", "Time zone"), selection: $zone) {
                    ForEach(zones, id: \.self) { Text($0.isEmpty ? tr("Serveur (par défaut)", "Server (default)") : $0).tag($0) }
                }
            } header: { Text(tr("Profil", "Profile")) } footer: {
                Text(tr("Un profil non public apparaît sous le nom \(app.user?.anonymousName ?? "User#xxxx").", "A non-public profile appears as \(app.user?.anonymousName ?? "User#xxxx")."))
            }
            if Biometrics.available {
                Section {
                    Toggle(isOn: Binding(get: { app.biometricLock }, set: { on in Task { await setLock(on) } })) {
                        Label(tr("Déverrouiller avec \(Biometrics.name)", "Unlock with \(Biometrics.name)"), systemImage: Biometrics.icon)
                    }
                } footer: { Text(tr("Demandé à l'ouverture de l'application et après 30 secondes en arrière-plan.", "Asked when opening the app and after 30 seconds in the background.")) }
            }
            Section {
                ForEach(passkeys) { p in
                    LabeledContent(p.name, value: Date(timeIntervalSince1970: p.createdAt).formatted(date: .abbreviated, time: .omitted))
                        .swipeActions { Button(tr("Supprimer", "Delete"), role: .destructive) { Task { await removePasskey(p.id) } } }
                }
                if passkeys.isEmpty {
                    Button { Task { await addPasskey() } } label: { Label(tr("Ajouter une passkey", "Add a passkey"), systemImage: "person.badge.key") }
                }
            } header: { Text("Passkey") } footer: {
                Text(tr("Connectez-vous sans code reçu par e-mail, avec \(Biometrics.name). La même passkey fonctionne sur le site.",
                        "Log in without an emailed code, using \(Biometrics.name). The same passkey works on the website."))
            }
            Section { Button(tr("Enregistrer", "Save")) { Task { await save() } } }
            Section { Button(tr("Se déconnecter", "Log out"), role: .destructive) { Task { await app.logout() } } }
            Section {
                Button(tr("Supprimer mon compte", "Delete my account"), role: .destructive) { showDelete = true }
            } footer: {
                Text(tr("Supprime définitivement votre compte et toutes vos données.", "Permanently deletes your account and all your data."))
            }
            #if DEBUG
            Section("Debug") { LabeledContent("Serveur", value: Config.baseURL.absoluteString) }
            #endif
        }
        .navigationTitle(tr("Profil", "Profile"))
        .task { passkeys = await app.passkeys() }
        .onAppear {
            guard !loaded, let u = app.user else { return }
            name = u.displayName ?? ""; isPublic = u.isPublic; notify = u.notifyEmail; zone = u.timezone ?? ""; loaded = true
        }
        .errorAlert($error)
        .sheet(isPresented: $showDelete) { DeleteAccountSheet() }
    }

    private func addPasskey() async {
        do { try await app.addPasskey(name: UIDevice.current.name); passkeys = await app.passkeys(); app.show(tr("Passkey ajoutée", "Passkey added")) }
        catch { if !AppState.isCancel(error) { self.error = message(error) } }
    }

    private func removePasskey(_ id: Int) async {
        do { try await app.deletePasskey(id); passkeys = await app.passkeys() } catch { self.error = message(error) }
    }

    private func setLock(_ on: Bool) async {
        if on, !(await Biometrics.authenticate(tr("Activer le déverrouillage", "Enable unlock"))) { return }
        app.biometricLock = on
    }

    private func save() async {
        do {
            let u: User = try await APIClient.shared.patch("/me", ["display_name": name, "is_public": isPublic, "notify_email": notify, "timezone": zone])
            app.user = u; app.show(tr("Profil mis à jour", "Profile updated"))
        } catch { self.error = message(error) }
    }
}


/// Confirmation de suppression de compte : il faut retaper l'adresse e-mail.
struct DeleteAccountSheet: View {
    @Environment(AppState.self) private var app
    @Environment(\.dismiss) private var dismiss
    @State private var typed = ""
    @State private var busy = false
    @State private var error: String?
    private var email: String { app.user?.email ?? "" }
    private var matches: Bool { !email.isEmpty && typed.trimmingCharacters(in: .whitespaces).lowercased() == email.lowercased() }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text(tr("Cette action est définitive. Votre portefeuille, vos ordres, vos alertes, vos appareils et votre classement seront supprimés. Vos équipes et ligues passent à leur plus ancien membre.",
                            "This cannot be undone. Your portfolio, orders, alerts, devices and ranking will be deleted. Your teams and leagues pass to their longest-standing member."))
                }
                Section(tr("Saisissez \(email) pour confirmer", "Type \(email) to confirm")) {
                    TextField(email, text: $typed).textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.emailAddress)
                }
                Section {
                    Button(role: .destructive) { Task { await delete() } } label: {
                        HStack { if busy { ProgressView() }; Text(tr("Supprimer définitivement", "Delete permanently")) }.frame(maxWidth: .infinity)
                    }.disabled(!matches || busy)
                }
            }
            .navigationTitle(tr("Supprimer mon compte", "Delete my account"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button(tr("Annuler", "Cancel")) { dismiss() } } }
            .errorAlert($error)
        }
    }

    private func delete() async {
        busy = true; defer { busy = false }
        do { try await app.deleteAccount(confirm: typed) }
        catch { self.error = message(error) }
    }
}
