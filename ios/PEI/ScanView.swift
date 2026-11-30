import PEICore
import PhotosUI
import SwiftUI
import VisionKit

struct ScanView: View {
    let api: APIClient
    let ledger: Ledger
    @State private var scanning = false
    @State private var picked: [PhotosPickerItem] = []
    @State private var slips: [CapturedReceipt] = []
    @State private var notice: String?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var canScan: Bool { VNDocumentCameraViewController.isSupported }
    private var uploading: Bool { slips.contains { $0.state == .uploading } }

    var body: some View {
        NavigationStack {
            Page(title: "Add receipt", settlesAtBottom: true) {
                Text("Scan a receipt and it’s read and filed for you. Check the details in Receipts on the web.")
                    .font(Typography.body).foregroundStyle(Palette.inkMuted)
                Spacer(minLength: 8)
                // The tray: this visit's receipts, newest next to the capture button.
                VStack(spacing: 10) {
                    if slips.isEmpty {
                        EmptySlip()
                    }
                    ForEach(slips) { slip in
                        ReceiptSlip(slip: slip) { send(slip.pages, replacing: slip.id) }
                            .transition(reduceMotion ? .opacity : .move(edge: .bottom).combined(with: .opacity))
                    }
                }
            }
            // The actions sit at the bottom, in thumb reach.
            .safeAreaInset(edge: .bottom) {
                VStack(spacing: 12) {
                    if !ledger.canEdit {
                        Notice(kind: .info, text: "You can view this ledger but not add to it.")
                    }
                    if let notice { Notice(kind: .danger, text: notice) }
                    if canScan {
                        Button { scanning = true } label: {
                            CaptureTileLabel(title: "Scan receipt", detail: "Up to 20 pages", systemImage: "camera.fill")
                        }
                        .buttonStyle(CaptureTileStyle())
                        photos {
                            Label("Choose photos", systemImage: "photo.on.rectangle").padding(.vertical, 6)
                        }
                        .buttonStyle(.pill(.secondary, fullWidth: true))
                    } else {
                        photos {
                            CaptureTileLabel(title: "Choose photos", detail: "Up to 20 photos", systemImage: "photo.on.rectangle")
                        }
                        .buttonStyle(CaptureTileStyle())
                    }
                }
                .disabled(uploading || !ledger.canEdit)
                .padding(.horizontal, 16)
                .padding(.bottom, 12)
                .frame(maxWidth: 640)
            }
            .sensoryFeedback(trigger: slips.map(\.state)) { old, new in
                let added = new.filter { $0.isAdded }.count > old.filter { $0.isAdded }.count
                let failed = new.filter { $0.isFailed }.count > old.filter { $0.isFailed }.count
                return added ? .success : failed ? .error : nil
            }
            .fullScreenCover(isPresented: $scanning) {
                DocumentScanner { pages in
                    scanning = false
                    if !pages.isEmpty { add(pages.compactMap(ReceiptImage.jpeg)) }
                }
                .ignoresSafeArea()
            }
            .onChange(of: picked) { _, items in
                guard !items.isEmpty else { return }
                picked = []
                Task {
                    var pages: [Data] = []
                    for item in items {
                        if let data = try? await item.loadTransferable(type: Data.self),
                           let image = UIImage(data: data), let jpeg = ReceiptImage.jpeg(image) {
                            pages.append(jpeg)
                        }
                    }
                    add(pages)
                }
            }
        }
    }

    private func photos<Label: View>(@ViewBuilder label: () -> Label) -> some View {
        PhotosPicker(selection: $picked, maxSelectionCount: 20, matching: .images, label: label)
    }

    private func add(_ pages: [Data]) {
        guard !pages.isEmpty else { return notice = "Couldn’t read those images. Try again." }
        send(pages, replacing: nil)
    }

    /// Uploads one receipt. A failed slip keeps its pages so "Try again" resends them.
    private func send(_ pages: [Data], replacing id: UUID?) {
        notice = nil
        let slip = CapturedReceipt(id: id ?? UUID(), pages: pages)
        withAnimation(reduceMotion ? nil : .snappy) {
            if let index = slips.firstIndex(where: { $0.id == slip.id }) {
                slips[index] = slip
            } else {
                slips.append(slip)
            }
        }
        Task {
            let state: CapturedReceipt.State
            do {
                _ = try await api.uploadReceipt(pages: pages, ledger: ledger.id)
                state = .added(Date())
            } catch {
                state = .failed((error as? PEIError) == .network
                    ? AppModel.message(for: error)
                    : "Couldn’t add this receipt. " + AppModel.message(for: error))
            }
            withAnimation(reduceMotion ? nil : .snappy) {
                if let index = slips.firstIndex(where: { $0.id == slip.id }) { slips[index].state = state }
            }
            AccessibilityNotification.Announcement(state.announcement).post()
        }
    }
}

/// A receipt sent from this screen. Lives only while the screen does.
struct CapturedReceipt: Identifiable {
    enum State: Equatable {
        case uploading
        case added(Date)
        case failed(String)

        var isAdded: Bool { if case .added = self { true } else { false } }
        var isFailed: Bool { if case .failed = self { true } else { false } }

        var announcement: String {
            switch self {
            case .uploading: "Uploading receipt"
            case .added: "Receipt added"
            case .failed(let message): message
            }
        }
    }

    let id: UUID
    let pages: [Data]
    var state = State.uploading
}

/// One receipt in the tray: a paper slip with a torn edge.
struct ReceiptSlip: View {
    let slip: CapturedReceipt
    let retry: () -> Void

    private var title: String { slip.pages.count == 1 ? "1 page" : "\(slip.pages.count) pages" }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(Typography.body.weight(.semibold)).foregroundStyle(Palette.ink)
                    detail
                }
                Spacer(minLength: 8)
                mark
            }
            .accessibilityElement(children: .combine)
            if case .failed = slip.state {
                Button("Try again", action: retry).buttonStyle(.pill(.secondary))
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 14)
        .padding(.bottom, 14 + TornEdge.depth)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(slip.state.isFailed ? Palette.dangerSoft : Palette.surface, in: TornEdge())
        .overlay(TornEdge().stroke(Palette.line, lineWidth: 1))
    }

    @ViewBuilder private var detail: some View {
        switch slip.state {
        case .uploading:
            Text("Uploading…").font(Typography.body).foregroundStyle(Palette.inkMuted)
        case .added(let date):
            Text("Added at \(date.formatted(date: .omitted, time: .shortened))")
                .font(Typography.body).foregroundStyle(Palette.inkMuted)
        case .failed(let message):
            Text(message).font(Typography.body).foregroundStyle(Palette.danger)
        }
    }

    @ViewBuilder private var mark: some View {
        switch slip.state {
        case .uploading: ProgressView().tint(Palette.inkMuted)
        case .added: Image(systemName: "checkmark.circle.fill").foregroundStyle(Palette.inflow)
        case .failed: Image(systemName: "exclamationmark.circle.fill").foregroundStyle(Palette.danger)
        }
    }
}

/// The tray before anything is added: an empty slip outline saying what will appear there.
struct EmptySlip: View {
    var body: some View {
        Text("Receipts you add show up here.")
            .font(Typography.body).foregroundStyle(Palette.inkMuted)
            .padding(.horizontal, 16)
            .padding(.top, 18)
            .padding(.bottom, 18 + TornEdge.depth)
            .frame(maxWidth: .infinity)
            .overlay(TornEdge().stroke(Palette.controlLine, lineWidth: 1))
    }
}

/// A receipt's outline: square top, zigzag bottom where it was torn off the roll.
struct TornEdge: Shape {
    static let depth: CGFloat = 5
    private let tooth: CGFloat = 12

    func path(in rect: CGRect) -> Path {
        var path = Path()
        let count = max(1, Int((rect.width / tooth).rounded()))
        let step = rect.width / CGFloat(count)
        path.move(to: CGPoint(x: rect.minX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.minY))
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY - Self.depth))
        for index in 0..<count {
            let x = rect.maxX - CGFloat(index) * step
            path.addLine(to: CGPoint(x: x - step / 2, y: rect.maxY))
            path.addLine(to: CGPoint(x: x - step, y: rect.maxY - Self.depth))
        }
        path.closeSubpath()
        return path
    }
}

enum ReceiptImage {
    /// A JPEG no larger than the scan needs: longest side 2400 points, quality 0.8.
    /// Re-encoding also drops the photo's location and other metadata.
    static func jpeg(_ image: UIImage) -> Data? {
        let longest = max(image.size.width, image.size.height)
        let scale = min(1, 2400 / max(longest, 1))
        let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let resized = UIGraphicsImageRenderer(size: size, format: format).image { _ in
            image.draw(in: CGRect(origin: .zero, size: size))
        }
        return resized.jpegData(compressionQuality: 0.8)
    }
}

/// The system document camera: finds the page edges, flattens it and supports several pages.
struct DocumentScanner: UIViewControllerRepresentable {
    let finished: ([UIImage]) -> Void

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let controller = VNDocumentCameraViewController()
        controller.delegate = context.coordinator
        return controller
    }

    func updateUIViewController(_ controller: VNDocumentCameraViewController, context: Context) {}

    func makeCoordinator() -> Coordinator { Coordinator(finished: finished) }

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        let finished: ([UIImage]) -> Void
        init(finished: @escaping ([UIImage]) -> Void) { self.finished = finished }

        func documentCameraViewController(
            _ controller: VNDocumentCameraViewController, didFinishWith scan: VNDocumentCameraScan
        ) {
            finished((0..<min(scan.pageCount, 20)).map(scan.imageOfPage))
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) {
            finished([])
        }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) {
            finished([])
        }
    }
}
