import PEICore
import PhotosUI
import SwiftUI
import VisionKit

struct ScanView: View {
    let api: APIClient
    let ledger: Ledger
    @State private var scanning = false
    @State private var picked: [PhotosPickerItem] = []
    @State private var working = false
    @State private var status: String?
    @State private var error: String?

    private var canScan: Bool { VNDocumentCameraViewController.isSupported }

    var body: some View {
        NavigationStack {
            Page(title: "Add receipt") {
                Text("Scan a receipt and it’s read and filed for you. Review it in Receipts on the web.")
                    .font(Typography.body).foregroundStyle(Palette.inkMuted)
            }
            // The actions sit at the bottom, in thumb reach, with feedback just above them.
            .safeAreaInset(edge: .bottom) {
                VStack(spacing: 12) {
                    if !ledger.canEdit {
                        Notice(kind: .info, text: "You can view this ledger but not add to it.")
                    }
                    if working {
                        HStack(spacing: 8) {
                            ProgressView().tint(Palette.inkMuted)
                            Text("Uploading…").font(Typography.body).foregroundStyle(Palette.inkMuted)
                        }
                    }
                    if let status { Notice(kind: .info, text: status) }
                    if let error { Notice(kind: .danger, text: error) }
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
                .disabled(working || !ledger.canEdit)
                .padding(.horizontal, 16)
                .padding(.bottom, 12)
                .frame(maxWidth: 640)
            }
            .sensoryFeedback(.success, trigger: status) { _, new in new != nil }
            .fullScreenCover(isPresented: $scanning) {
                DocumentScanner { pages in
                    scanning = false
                    if !pages.isEmpty { upload(pages.compactMap(ReceiptImage.jpeg)) }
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
                    upload(pages)
                }
            }
        }
    }

    private func photos<Label: View>(@ViewBuilder label: () -> Label) -> some View {
        PhotosPicker(selection: $picked, maxSelectionCount: 20, matching: .images, label: label)
    }

    private func upload(_ pages: [Data]) {
        guard !pages.isEmpty else { return error = "Couldn’t read those images. Try again." }
        working = true
        (status, error) = (nil, nil)
        Task {
            do {
                _ = try await api.uploadReceipt(pages: pages, ledger: ledger.id)
                status = pages.count == 1 ? "Receipt added." : "Receipt added (\(pages.count) pages)."
            } catch {
                self.error = (error as? PEIError) == .network
                    ? AppModel.message(for: error)
                    : "Couldn’t add this receipt. " + AppModel.message(for: error)
            }
            working = false
        }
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
