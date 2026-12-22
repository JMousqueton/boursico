import Foundation

struct User: Codable, Identifiable {
    let id: Int
    let email: String
    let handle: String
    let anonymousName: String
    var displayName: String?
    var isPublic: Bool
    var timezone: String?
    var notifyEmail: Bool
    let cash: Double
    let initialCash: Double
    let isAdmin: Bool
    var shownName: String { (isPublic ? displayName : nil) ?? anonymousName }
}

struct AuthCode: Codable { let requestId: String; let digits: Int; let expiresIn: Int }
struct AuthToken: Codable { let token: String; let expiresIn: Int; let user: User }

struct Position: Codable, Identifiable, Hashable {
    let assetId: Int
    let symbol: String
    let name: String
    let market: String
    let kind: String
    let quantity: Double
    let avgCostEur: Double
    let price: Double?
    let value: Double
    let pnl: Double
    let pnlPct: Double
    let weight: Double
    let stale: Bool?
    let open: Bool?
    var id: Int { assetId }
}

struct Portfolio: Codable {
    let total: Double
    let cash: Double
    let available: Double
    let reserved: Double
    let positionsValue: Double
    let pnl: Double
    let pnlPct: Double
    let initialCash: Double
    let rank: Int?
    let positions: [Position]
}

struct History: Codable {
    let points: [[Double]]
    let last: Double?
    let candles: [[Double]]?
    let step: Double?
}

struct Asset: Codable, Identifiable, Hashable {
    let id: Int
    let symbol: String
    let name: String
    let market: String
    let kind: String
    let currency: String?
    let price: Double?
    let updated: Double?
    let open: Bool?
    let stale: Bool?
    let change24h: Double?
    let watched: Bool?
}
struct AssetList: Codable { let items: [Asset]; let markets: [String] }
struct RemoteAsset: Codable, Identifiable { let symbol: String; let name: String; let market: String; let marketLabel: String?; var id: String { symbol } }
struct RemoteAssetList: Codable { let results: [RemoteAsset] }
struct AddedAsset: Codable { let symbol: String }

struct PositionLite: Codable { let quantity: Double; let avgCostEur: Double }
struct PendingOrder: Codable, Identifiable {
    let id: Int
    let kind: String
    let triggerPriceEur: Double
    let percent: Int?
    let quantity: Double?
    let status: String
    let createdAt: Double
}
struct PriceAlert: Codable, Identifiable {
    let id: Int
    let direction: String
    let priceEur: Double
    let status: String
    let createdAt: Double
}
struct AssetDetail: Codable {
    let asset: Asset
    let position: PositionLite?
    let watched: Bool
    let pendingOrders: [PendingOrder]
    let alerts: [PriceAlert]
    let blocked: String?
    let canQueue: Bool
    let available: Double
    let spreadPct: Double
    let feePct: Double
}

struct OrderResult: Codable { let id: Int; let symbol: String; let side: String; let quantity: Double; let price: Double; let fee: Double; let total: Double }
struct Transaction: Codable, Identifiable {
    let id: Int
    let ts: Double
    let side: String
    let quantity: Double
    let priceEur: Double
    let feeEur: Double
    let symbol: String
    let name: String
}
struct TransactionList: Codable { let items: [Transaction] }
struct TransactionDetail: Codable {
    let id: Int
    let ts: Double
    let side: String
    let symbol: String
    let name: String
    let quantity: Double
    let price: Double
    let fee: Double
    let nowPrice: Double
    let movePct: Double
    let result: Double
    let points: [[Double]]
}
struct AutoOrder: Codable, Identifiable {
    let id: Int
    let assetId: Int
    let kind: String
    let triggerPriceEur: Double
    let percent: Int?
    let quantity: Double?
    let status: String
    let createdAt: Double
    let doneAt: Double?
    let donePriceEur: Double?
    let doneQty: Double?
    let symbol: String
    let name: String
    let price: Double?
}
struct AutoOrderList: Codable { let items: [AutoOrder] }

struct LeaderRow: Codable, Identifiable {
    let rank: Int
    let name: String
    let total: Double
    let pnlPct: Double
    let dayPct: Double?
    let handle: String?
    let me: Bool
    var id: Int { rank }
}
struct Leaderboard: Codable { let view: String; let day: String?; let items: [LeaderRow] }

struct AppNotification: Codable, Identifiable { let id: Int; let ts: Double; let text: String; let url: String?; let unread: Bool }
struct NotificationList: Codable { let items: [AppNotification]; let unread: Int }

struct Challenge: Codable, Identifiable {
    let key: String
    let icon: String
    let name: String
    let description: String
    let done: Bool?
    let me: Double?
    let ref: Double?
    let n: Int?
    let target: Int?
    var id: String { key }
}
struct WonChallenge: Codable, Hashable { let week: String; let key: String }
struct ChallengesResponse: Codable { let week: String; let ends: Double; let items: [Challenge]; let wins: Int; let history: [WonChallenge] }

struct Badge: Codable, Identifiable { let key: String; let icon: String; let name: String; let description: String; var id: String { key } }
struct BadgesResponse: Codable { let earned: [Badge]; let total: Int }

struct Risk: Codable {
    let ok: Bool
    let days: Int
    let need: Int?
    let maxDrawdown: Double?
    let volatility: Double?
    let sharpe: Double?
    let bestDay: Double?
    let worstDay: Double?
}
struct AllocItem: Codable, Identifiable { let label: String; let value: Double; var id: String { label } }
struct StatsResponse: Codable { let risk: Risk; let allocationAssets: [AllocItem]; let allocationMarkets: [AllocItem] }

struct TeamRow: Codable, Identifiable {
    let id: Int
    let name: String
    let members: Int
    let leader: Bool
    let rank: Int?
    let pnlPct: Double?
    let total: Double?
    let best: String?
    let code: String?
}
struct TeamsResponse: Codable { let items: [TeamRow]; let mine: TeamRow? }
struct TeamMember: Codable, Identifiable { let rank: Int; let name: String; let pnlPct: Double; let total: Double; let userId: Int; var id: Int { userId } }
struct TeamDetail: Codable { let team: TeamRow; let code: String?; let member: Bool; let members: [TeamMember] }
struct IdResponse: Codable { let id: Int }

struct PlayerPosition: Codable, Identifiable { let symbol: String; let name: String; let market: String; let value: Double; let pnlPct: Double; let weight: Double; var id: String { symbol } }
struct PlayerInfo: Codable {
    let name: String
    let me: Bool
    let total: Double
    let pnlPct: Double
    let badges: BadgesResponse
    let positions: [PlayerPosition]
    let nOrders: Int
}
struct OkResponse: Codable { let ok: Bool? }
