import GreenAppleCore
import SwiftUI
import UIKit

/// A History slip, opened: the payment unrolled as a paper receipt. A folded corner flips
/// it over to the saved photo. The same sheet as the web's History at phone width.
struct ReceiptSheet: View {
    let api: APIClient
    let ledger: Ledger
    let summary: TransactionSummary
    let categories: [GreenAppleCore.Category]

    @State private var detail: TransactionDetail?
    @State private var failed = false
    @State private var receipts: [AttachedReceipt] = []
    @State private var flipped = false
    @AccessibilityFocusState private var focusedCorner: FlipCorner.Side?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// The receipt whose photos are on the back: the first one with any files.
    private var receipt: AttachedReceipt? { receipts.first { $0.fileCount > 0 } }

    var body: some View {
        ScrollViewReader { scroll in
            ScrollView {
                Flip(angle: flipped ? 180 : 0, rotates: !reduceMotion) {
                    Paper(corner: corner(label: "Show photo", side: .front)) { front }
                        .frame(minHeight: 420, alignment: .top)
                } back: {
                    Paper(corner: corner(label: "Show details", side: .back)) {
                        if let receipt { PhotoSide(api: api, ledger: ledger, receipt: receipt) }
                    }
                }
                .padding(16)
                .animation(reduceMotion ? .easeInOut(duration: 0.25) : .easeInOut(duration: 0.4), value: flipped)
                .id("receipt")
            }
            // Either side starts at its top, so the photo is in view after turning over.
            .onChange(of: flipped) { withAnimation { scroll.scrollTo("receipt", anchor: .top) } }
        }
        .background(Palette.canvas)
        .presentationDetents([.large])  // Opens full, every item shown; swipe down to close.
        .presentationDragIndicator(.visible)
        .presentationBackground(Palette.canvas)
        .task {
            await load()
            // Titles and counts only: the photo itself waits for the flip.
            receipts = (try? await api.receipts(for: summary.id, ledger: ledger.id)) ?? []
        }
    }

    private func load() async {
        failed = false
        do { detail = try await api.transaction(summary.id, ledger: ledger.id) } catch { failed = true }
    }

    /// No saved photo, no corner.
    private func corner(label: String, side: FlipCorner.Side) -> FlipCorner? {
        guard receipt != nil else { return nil }
        return FlipCorner(label: label, side: side, focus: $focusedCorner) {
            flipped.toggle()
            // The side turned away is hidden, so VoiceOver follows to the other corner.
            focusedCorner = flipped ? .back : .front
        }
    }

    // MARK: Front

    @ViewBuilder private var front: some View {
        let inflow = summary.direction == .inflow && summary.transactionKind != .transfer
        VStack(spacing: 6) {
            Text((detail?.counterparty ?? counterparty(summary)) ?? summary.transactionKind.label)
                .font(.title3.weight(.semibold))
                .foregroundStyle(Palette.ink)
                .accessibilityAddTraits(.isHeader)
            Text(ReceiptDate.text(summary.occurredOn)).font(Typography.body).foregroundStyle(Palette.inkMuted)
            if summary.transactionKind != .purchase {
                Text(summary.transactionKind.label)
                    .font(Typography.tag.weight(.semibold)).foregroundStyle(Palette.inflow)
            }
            FigureText(text: (inflow ? "+" : "") + Money.display(summary.amount, currency: summary.currency))
                .foregroundStyle(inflow ? Palette.inflow : Palette.ink)
                .minimumScaleFactor(0.5).lineLimit(1)
                .padding(.top, 4)
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)

        if let detail {
            ReceiptSection(title: "Categories") {
                if detail.allocations.isEmpty {
                    Text("No categories recorded.").font(Typography.body).foregroundStyle(Palette.inkMuted)
                }
                ForEach(Array(detail.allocations.enumerated()), id: \.offset) { _, row in
                    let category = categories.first { $0.id == row.categoryId }
                    ReceiptLine(
                        name: category.map { $0.name + ($0.isActive ? "" : ", Inactive") } ?? "Category unavailable",
                        amount: Money.display(row.amount, currency: detail.currency),
                        muted: category?.name == "Unclassified"
                    )
                }
            }
            items(detail)
            if detail.notes != nil || detail.otherParty != nil {
                ReceiptSection(title: detail.notes == nil ? detail.otherParty!.label : "Notes") {
                    if let notes = detail.notes { Text(notes).font(Typography.body).foregroundStyle(Palette.ink) }
                    if let other = detail.otherParty {
                        Text(detail.notes == nil ? other.name : "\(other.label): \(other.name)")
                            .font(Typography.body).foregroundStyle(detail.notes == nil ? Palette.ink : Palette.inkMuted)
                    }
                }
            }
            actions(detail)
        } else if failed {
            Notice(kind: .danger, text: "Couldn’t load this payment.")
            Button("Try again") { Task { await load() } }.buttonStyle(.pill(.secondary, fullWidth: true))
        } else {
            ProgressView().tint(Palette.inkMuted).frame(maxWidth: .infinity).padding(.vertical, 24)
        }
    }

    private func counterparty(_ row: TransactionSummary) -> String? {
        row.direction == .outflow ? row.merchantDisplayName : row.sourceName
    }

    @ViewBuilder private func items(_ detail: TransactionDetail) -> some View {
        ReceiptSection(title: "Items") {
            if detail.items.isEmpty {
                Text("No items read from this receipt").font(Typography.body).foregroundStyle(Palette.inkMuted)
            }
            ForEach(detail.items) { item in
                ReceiptLine(
                    name: item.quantity.flatMap(Self.quantity).map { "\($0) × \(item.name)" } ?? item.name,
                    amount: item.totalAmount.map { Money.display($0, currency: detail.currency) }
                )
            }
        }
    }

    /// A quantity worth showing: known and not one.
    private static func quantity(_ raw: String) -> String? {
        guard let value = Decimal(string: raw, locale: Locale(identifier: "en_US_POSIX")), value != 1 else { return nil }
        return value.formatted()
    }

    /// The web detail's actions. Editing, voiding and claims happen in the web app, so
    /// each opens the web's own page rather than a second copy of the flow.
    @ViewBuilder private func actions(_ detail: TransactionDetail) -> some View {
        VStack(spacing: 10) {
            if ledger.canEdit && detail.status == .confirmed {
                Link(destination: page("transactions/\(detail.id.uuidString.lowercased())/edit")) {
                    Text("Edit transaction").frame(maxWidth: .infinity)
                }
                .buttonStyle(.pill(.primary, fullWidth: true))
            }
            Link(destination: page("transactions/\(detail.id.uuidString.lowercased())")) {
                Text("All details").frame(maxWidth: .infinity)
            }
            .buttonStyle(.pill(.secondary, fullWidth: true))
            .accessibilityHint("Opens the web app, to void it or add it to a claim.")
        }
        .padding(.top, 8)
    }

    private func page(_ path: String) -> URL { api.origin.appending(path: path) }
}

/// The web detail's date: "Nov 28, 2026".
enum ReceiptDate {
    static func text(_ day: String) -> String {
        guard let date = BusinessDate.date(from: day, timeZone: "UTC") else { return day }
        return date.formatted(
            Date.FormatStyle(timeZone: .gmt).month(.abbreviated).day().year().locale(Locale(identifier: "en_US"))
        )
    }
}

/// A dashed rule, then a small label over the section's lines.
private struct ReceiptSection<Content: View>: View {
    let title: String
    @ViewBuilder var content: Content

    var body: some View {
        DashedDivider().padding(.top, 8)
        VStack(alignment: .leading, spacing: 8) {
            Text(title).legend()
                .foregroundStyle(Palette.inkMuted)
                .accessibilityAddTraits(.isHeader)
            content
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Name on the left, the API's amount on the right; an unknown amount stays blank.
private struct ReceiptLine: View {
    let name: String
    let amount: String?
    var muted = false
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2))
            : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 12))
        layout {
            Text(name).foregroundStyle(muted ? Palette.inkMuted : Palette.ink)
            if !typeSize.isAccessibilitySize { Spacer(minLength: 0) }
            if let amount { Text(amount).monospacedDigit().foregroundStyle(Palette.ink).fixedSize() }
        }
        .font(Typography.body)
        .accessibilityElement(children: .combine)
    }
}

/// One side of the receipt: card paper with a hairline, torn along the bottom, and the
/// folded corner in its bottom right.
private struct Paper<Content: View>: View {
    let corner: FlipCorner?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            content
            Spacer(minLength: 0)
            if let corner { corner.frame(maxWidth: .infinity, alignment: .trailing) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .padding(.horizontal, 20)
        .padding(.top, 24)
        .padding(.bottom, (corner == nil ? 20 : 4) + TornEdge.depth)
        .background(Palette.card, in: TornEdge())
        .overlay(TornEdge().stroke(Palette.line))
    }
}

/// The dog-ear that turns the receipt over: a folded triangle in a 44pt target.
private struct FlipCorner: View {
    enum Side: Hashable { case front, back }
    let label: String
    let side: Side
    let focus: AccessibilityFocusState<Side?>.Binding
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack(alignment: .bottomTrailing) {
                Fold().fill(Palette.sunken)
                Fold().stroke(Palette.controlLine, lineWidth: 1)
            }
            .frame(width: 26, height: 26)
            .frame(width: 44, height: 44, alignment: .bottomTrailing)
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
        .accessibilityFocused(focus, equals: side)
    }

    /// The turned-up flap: the lower right half of a square.
    private struct Fold: Shape {
        func path(in rect: CGRect) -> Path {
            Path {
                $0.move(to: CGPoint(x: rect.maxX, y: rect.minY))
                $0.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
                $0.addLine(to: CGPoint(x: rect.minX, y: rect.maxY))
                $0.closeSubpath()
            }
        }
    }
}

/// Front and back of a card. The angle animates; past halfway the back shows, already
/// turned so it reads the right way round. Without rotation it is a crossfade.
private struct Flip<Front: View, Back: View>: View, @preconcurrency Animatable {
    var angle: Double
    let rotates: Bool
    @ViewBuilder var front: Front
    @ViewBuilder var back: Back

    var animatableData: Double {
        get { angle }
        set { angle = newValue }
    }

    var body: some View {
        let progress = angle / 180
        let backShowing = progress >= 0.5
        front
            .opacity(rotates ? (backShowing ? 0 : 1) : 1 - progress)
            .allowsHitTesting(!backShowing)
            .accessibilityHidden(backShowing)
            .overlay {
                back
                    .rotation3DEffect(.degrees(rotates ? 180 : 0), axis: (x: 0, y: 1, z: 0))
                    .opacity(rotates ? (backShowing ? 1 : 0) : progress)
                    .allowsHitTesting(backShowing)
                    .accessibilityHidden(!backShowing)
            }
            .rotation3DEffect(.degrees(rotates ? angle : 0), axis: (x: 0, y: 1, z: 0), perspective: 0.4)
    }
}

// MARK: - Back

/// The back of the receipt: its saved photos, one page each. Nothing is fetched until
/// the receipt is first turned over, since this view only exists from then on.
private struct PhotoSide: View {
    let api: APIClient
    let ledger: Ledger
    let receipt: AttachedReceipt

    @State private var files: [ReceiptFile]?
    @State private var failed = false
    @State private var page = 0
    @State private var fullScreen: ReceiptFile?

    var body: some View {
        Group {
            if let files {
                VStack(spacing: 12) {
                    TabView(selection: $page) {
                        ForEach(Array(files.enumerated()), id: \.element.id) { index, file in
                            PhotoPage(api: api, ledger: ledger, file: file, label: label(index, of: files.count)) {
                                fullScreen = file
                            }
                            .tag(index)
                        }
                    }
                    .tabViewStyle(.page(indexDisplayMode: .never))
                    // Ink dots: the system's white ones vanish on paper. The photo's label
                    // already says which page it is.
                    if files.count > 1 {
                        HStack(spacing: 8) {
                            ForEach(files.indices, id: \.self) { index in
                                Circle().fill(index == page ? Palette.ink : Palette.controlLine.opacity(0.5))
                                    .frame(width: 7, height: 7)
                            }
                        }
                        .accessibilityHidden(true)
                    }
                }
            } else if failed {
                VStack(spacing: 12) {
                    Notice(kind: .danger, text: "Couldn’t load the photo.")
                    Button("Try again") { Task { await load() } }.buttonStyle(.pill(.secondary, fullWidth: true))
                }
            } else {
                ProgressView("Loading photo…").tint(Palette.inkMuted).foregroundStyle(Palette.inkMuted)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .frame(maxWidth: .infinity, minHeight: 300, maxHeight: 560)
        .task { if files == nil { await load() } }
        .fullScreenCover(item: $fullScreen) { file in
            FullScreenPhoto(api: api, ledger: ledger, file: file)
        }
    }

    private func label(_ index: Int, of count: Int) -> String {
        count > 1 ? "Receipt photo \(index + 1) of \(count)" : "Receipt photo"
    }

    private func load() async {
        failed = false
        do { files = try await api.receiptFiles(receipt.id, ledger: ledger.id) } catch { failed = true }
    }
}

/// One photo, fetched when its page is shown and dropped with the view.
private struct PhotoPage: View {
    let api: APIClient
    let ledger: Ledger
    let file: ReceiptFile
    let label: String
    let open: () -> Void
    @State private var image: UIImage?
    @State private var failed = false

    var body: some View {
        Group {
            if !file.hasPhoto {
                Text(file.mediaType == "application/pdf" ? "PDF document" : "Preview unavailable")
                    .font(Typography.body).foregroundStyle(Palette.inkMuted)
            } else if let image {
                Button(action: open) {
                    Image(uiImage: image).resizable().scaledToFit()
                        .clipShape(.rect(cornerRadius: 8))
                }
                .buttonStyle(.plain)
                .accessibilityLabel(label)
                .accessibilityHint("Opens it full screen.")
            } else if failed {
                Text("Preview unavailable").font(Typography.body).foregroundStyle(Palette.inkMuted)
            } else {
                ProgressView().tint(Palette.inkMuted)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .task(id: file.id) {
            guard file.hasPhoto, image == nil else { return }
            let data = try? await api.photo(file.id, ledger: ledger.id)
            image = data.flatMap(UIImage.init(data:))
            failed = image == nil
        }
    }
}

/// The full-size photo over black, with pinch and double-tap to zoom.
private struct FullScreenPhoto: View {
    let api: APIClient
    let ledger: Ledger
    let file: ReceiptFile
    @State private var image: UIImage?
    @State private var failed = false
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ZStack(alignment: .topTrailing) {
            Color.black.ignoresSafeArea()
            if let image {
                ZoomingImage(image: image).ignoresSafeArea().accessibilityLabel("Receipt photo")
            } else if failed {
                Text("Preview unavailable").foregroundStyle(.white).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ProgressView().tint(.white).frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            Button("Close") { dismiss() }
                .buttonStyle(.pill(.secondary))
                .padding(16)
        }
        .task {
            let data = try? await api.photo(file.id, ledger: ledger.id, full: true)
            image = data.flatMap(UIImage.init(data:))
            failed = image == nil
        }
    }
}

/// UIKit's zooming scroll view: pinch, pan, bounce, and a double tap to zoom in or out.
private struct ZoomingImage: UIViewRepresentable {
    let image: UIImage

    func makeUIView(context: Context) -> UIScrollView {
        let scroll = UIScrollView()
        scroll.minimumZoomScale = 1
        scroll.maximumZoomScale = 5
        scroll.showsHorizontalScrollIndicator = false
        scroll.showsVerticalScrollIndicator = false
        scroll.delegate = context.coordinator
        let view = UIImageView(image: image)
        view.contentMode = .scaleAspectFit
        view.frame = scroll.bounds
        view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        scroll.addSubview(view)
        context.coordinator.image = view
        let tap = UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.zoom(_:)))
        tap.numberOfTapsRequired = 2
        scroll.addGestureRecognizer(tap)
        return scroll
    }

    func updateUIView(_ scroll: UIScrollView, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator() }

    @MainActor final class Coordinator: NSObject, UIScrollViewDelegate {
        weak var image: UIImageView?

        func viewForZooming(in scrollView: UIScrollView) -> UIView? { image }

        @objc func zoom(_ tap: UITapGestureRecognizer) {
            guard let scroll = tap.view as? UIScrollView else { return }
            if scroll.zoomScale > 1 {
                scroll.setZoomScale(1, animated: true)
            } else {
                let point = tap.location(in: image)
                scroll.zoom(to: CGRect(x: point.x - 60, y: point.y - 60, width: 120, height: 120), animated: true)
            }
        }
    }
}
