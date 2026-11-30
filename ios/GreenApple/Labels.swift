import GreenAppleCore

// Plain-language names for API values; the app never shows raw enum strings.

extension TransactionKind {
    var label: String {
        switch self {
        case .purchase: "Purchase"
        case .income: "Income"
        case .refund: "Refund"
        case .reimbursement: "Reimbursement"
        case .transfer: "Transfer"
        case .adjustment: "Adjustment"
        }
    }
}

extension QuickAddKind {
    var label: String { transactionKind.label }
}

extension Ledger.Role {
    var label: String {
        switch self {
        case .owner: "Owner"
        case .editor: "Editor"
        case .viewer: "Viewer"
        }
    }
}
