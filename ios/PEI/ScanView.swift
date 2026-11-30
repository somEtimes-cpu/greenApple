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

    var body: some View {
        NavigationStack {
            VStack(spacing: 16) {
                Image(systemName: "doc.viewfinder").font(.system(size: 56)).foregroundStyle(.secondary)
                Text("Scan a receipt and it’s read and filed for you. Check it in Receipts on the web.")
                    .multilineTextAlignment(.center)
                    .foregroundStyle(.secondary)
                if VNDocumentCameraViewController.isSupported {
                    Button("Scan receipt") { scanning = true }
                        .buttonStyle(.borderedProminent)
                        .disabled(working || !ledger.canEdit)
                }
                PhotosPicker(
                    "Choose photos", selection: $picked, maxSelectionCount: 20, matching: .images
                )
                .disabled(working || !ledger.canEdit)
                if working { ProgressView("Uploading…") }
                if let status { Text(status) }
                if let error { Text(error).foregroundStyle(.red) }
                if !ledger.canEdit {
                    Text("You can view this ledger but not add to it.").foregroundStyle(.secondary)
                }
            }
            .padding()
            .navigationTitle("Scan")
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

    private func upload(_ pages: [Data]) {
        guard !pages.isEmpty else { return error = "Those images couldn’t be read. Try again." }
        working = true
        (status, error) = (nil, nil)
        Task {
            do {
                _ = try await api.uploadReceipt(pages: pages, ledger: ledger.id)
                status = pages.count == 1 ? "Receipt sent." : "Receipt sent (\(pages.count) pages)."
            } catch {
                self.error = AppModel.message(for: error)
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
