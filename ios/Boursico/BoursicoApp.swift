import SwiftUI

@main
struct BoursicoApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @State private var app = AppState()
    @Environment(\.scenePhase) private var scenePhase
    var body: some Scene {
        WindowGroup {
            RootView().environment(app).tint(.brand).task { await app.restore() }
                .onChange(of: scenePhase) { _, p in app.scenePhaseChanged(p) }
        }
    }
}

struct RootView: View {
    @Environment(AppState.self) private var app
    var body: some View {
        Group {
            if app.locked { LockView() }
            else if app.isAuthenticated { MainTabs() }
            else { LoginView() }
        }
        .alert(tr("Activer \(Biometrics.name) ?", "Enable \(Biometrics.name)?"), isPresented: Binding(get: { app.offerBiometric }, set: { _ in })) {
            Button(tr("Activer", "Enable")) { Task { await app.enableBiometric() } }
            Button(tr("Plus tard", "Not now"), role: .cancel) { app.declineBiometric() }
        } message: {
            Text(tr("Ouvrez Boursico sans retaper de code reçu par e-mail. Vous pourrez le désactiver dans Profil.",
                    "Open Boursico without typing an emailed code again. You can turn it off in Profile."))
        }
        .overlay(alignment: .top) {
            if let t = app.toast {
                Label(t, systemImage: "checkmark.circle.fill").font(.subheadline).padding(.horizontal, 14).padding(.vertical, 10)
                    .background(.regularMaterial, in: Capsule()).shadow(radius: 8).padding(.top, 8)
                    .transition(.move(edge: .top).combined(with: .opacity))
            }
        }
        .animation(.spring, value: app.toast)
    }
}

struct MainTabs: View {
    @Environment(AppState.self) private var app
    var body: some View {
        TabView {
            NavigationStack { PortfolioView() }.tabItem { Label(tr("Portefeuille", "Portfolio"), systemImage: "briefcase.fill") }
            NavigationStack { MarketsView() }.tabItem { Label(tr("Marchés", "Markets"), systemImage: "chart.bar.xaxis") }
            NavigationStack { OrdersView() }.tabItem { Label(tr("Ordres", "Orders"), systemImage: "list.bullet.rectangle") }
            NavigationStack { LeaderboardView() }.tabItem { Label(tr("Classement", "Ranking"), systemImage: "trophy.fill") }
            NavigationStack { MoreView() }.tabItem { Label(tr("Plus", "More"), systemImage: "ellipsis.circle") }
                .badge(app.unread)
        }
        .task { await app.refreshUnread() }
    }
}

struct LockView: View {
    @Environment(AppState.self) private var app
    var body: some View {
        VStack(spacing: 22) {
            Spacer()
            Image(systemName: "chart.line.uptrend.xyaxis").font(.system(size: 54, weight: .bold)).foregroundStyle(Color.brand)
            Text("Boursico").font(.largeTitle.bold())
            Button { Task { await app.unlock() } } label: {
                Label(tr("Déverrouiller avec \(Biometrics.name)", "Unlock with \(Biometrics.name)"), systemImage: Biometrics.icon).frame(maxWidth: 320)
            }.buttonStyle(.borderedProminent).controlSize(.large)
            Spacer()
            Button(tr("Se connecter avec un autre compte", "Log in with another account"), role: .destructive) { app.clearSession() }
                .font(.footnote).padding(.bottom, 24)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .task { await app.unlock() }
    }
}
