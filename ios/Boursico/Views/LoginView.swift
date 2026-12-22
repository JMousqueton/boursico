import SwiftUI

struct LoginView: View {
    @Environment(AppState.self) private var app
    @State private var email = ""
    @State private var code = ""
    @State private var requestId: String?
    @State private var busy = false
    @State private var error: String?
    @State private var server = Config.baseURL.absoluteString
    @FocusState private var focus: Bool

    var body: some View {
        ScrollView {
            VStack(spacing: 22) {
                Image(systemName: "chart.line.uptrend.xyaxis").font(.system(size: 54, weight: .bold)).foregroundStyle(Color.brand).padding(.top, 50)
                Text("Boursico").font(.largeTitle.bold())
                Text(tr("Investissez sans risque. Battez le marché.", "Invest without risk. Beat the market."))
                    .font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)

                if requestId == nil {
                    VStack(alignment: .leading, spacing: 10) {
                        Text(tr("Adresse e-mail", "Email address")).font(.caption).foregroundStyle(.secondary)
                        TextField("you@example.com", text: $email).textContentType(.emailAddress).keyboardType(.emailAddress)
                            .textInputAutocapitalization(.never).autocorrectionDisabled().focused($focus)
                            .padding(12).background(.background.secondary, in: RoundedRectangle(cornerRadius: 12))
                        Button { Task { await sendCode() } } label: {
                            Label(tr("Recevoir un code", "Get a code"), systemImage: "envelope").frame(maxWidth: .infinity)
                        }.buttonStyle(.borderedProminent).controlSize(.large).disabled(busy || !email.contains("@"))
                        Button { Task { await passkey() } } label: {
                            Label(tr("Se connecter avec une passkey", "Log in with a passkey"), systemImage: "person.badge.key").frame(maxWidth: .infinity)
                        }.buttonStyle(.bordered).controlSize(.large).disabled(busy)
                    }
                } else {
                    VStack(alignment: .leading, spacing: 10) {
                        Text(tr("Un code à 8 chiffres a été envoyé à \(email).", "An 8-digit code was sent to \(email).")).font(.callout)
                        TextField("0000 0000", text: $code).textContentType(.oneTimeCode).keyboardType(.numberPad).font(.title2.monospacedDigit())
                            .multilineTextAlignment(.center).focused($focus)
                            .padding(12).background(.background.secondary, in: RoundedRectangle(cornerRadius: 12))
                            .onChange(of: code) { _, v in
                                let d = v.filter(\.isNumber).prefix(8); if String(d) != v { code = String(d) }
                                if d.count == 8 { Task { await verify() } }
                            }
                        Button { Task { await verify() } } label: {
                            Label(tr("Se connecter", "Log in"), systemImage: "checkmark.circle").frame(maxWidth: .infinity)
                        }.buttonStyle(.borderedProminent).controlSize(.large).disabled(busy || code.count != 8)
                        Button(tr("Changer d'adresse", "Use another address")) { requestId = nil; code = "" }.font(.footnote)
                    }
                }
                if busy { ProgressView() }
                #if DEBUG
                VStack(alignment: .leading, spacing: 4) {
                    Text("Serveur (debug)").font(.caption2).foregroundStyle(.secondary)
                    TextField("http://127.0.0.1:5000", text: $server).font(.caption.monospaced()).textInputAutocapitalization(.never).autocorrectionDisabled()
                        .onChange(of: server) { _, v in UserDefaults.standard.set(v, forKey: Config.serverKey) }
                }.padding(.top, 20)
                #endif
            }.padding(24).frame(maxWidth: 480)
        }
        .scrollDismissesKeyboard(.interactively)
        .errorAlert($error)
    }

    private func sendCode() async {
        busy = true; defer { busy = false }
        do { requestId = try await app.requestCode(email: email.trimmingCharacters(in: .whitespaces).lowercased()).requestId; focus = true }
        catch { self.error = message(error) }
    }

    private func passkey() async {
        busy = true; defer { busy = false }
        do { try await app.loginWithPasskey() }
        catch { if !AppState.isCancel(error) { self.error = message(error) } }
    }

    private func verify() async {
        guard let rid = requestId, code.count == 8, !busy else { return }
        busy = true; defer { busy = false }
        do { try await app.verify(requestId: rid, code: code) }
        catch { self.error = message(error); code = "" }
    }
}
