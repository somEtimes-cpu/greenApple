// swift-tools-version: 6.0
// The app's networking and data layer, kept free of UI so `swift test` covers it on the Mac.
import PackageDescription

let package = Package(
    name: "GreenAppleCore",
    platforms: [.iOS(.v18), .macOS(.v14)],
    products: [.library(name: "GreenAppleCore", targets: ["GreenAppleCore"])],
    targets: [
        .target(name: "GreenAppleCore"),
        .testTarget(name: "GreenAppleCoreTests", dependencies: ["GreenAppleCore"]),
    ]
)
