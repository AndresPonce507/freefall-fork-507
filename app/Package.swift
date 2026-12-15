// swift-tools-version: 6.0
// Freefall macOS client. Builds with Command Line Tools only (no Xcode):
//   swift build && swift test
import Foundation
import PackageDescription

let v5: [SwiftSetting] = [.swiftLanguageMode(.v5)]

// With Command Line Tools only, swift-testing's Testing.framework lives outside
// the default search path. Add it only then: under full Xcode an older CLT copy
// clashes with Xcode's @Test macros. Same check as scripts/test.sh.
let cltFrameworks = "/Library/Developer/CommandLineTools/Library/Developer/Frameworks"
func xcodePlatformFound() -> Bool {
    let xcrun = Process()
    xcrun.executableURL = URL(fileURLWithPath: "/usr/bin/xcrun")
    xcrun.arguments = ["--show-sdk-platform-path"]
    xcrun.standardOutput = FileHandle.nullDevice
    xcrun.standardError = FileHandle.nullDevice
    guard (try? xcrun.run()) != nil else { return false }
    xcrun.waitUntilExit()
    return xcrun.terminationStatus == 0
}
let hasCLTTesting = FileManager.default.fileExists(atPath: cltFrameworks + "/Testing.framework") && !xcodePlatformFound()
// The CLT copy of _Testing_Foundation ships without a module, so the
// Testing+Foundation cross-import overlay is turned off.
let testSwift: [SwiftSetting] = v5 + (hasCLTTesting
    ? [.unsafeFlags(["-F", cltFrameworks, "-Xfrontend", "-disable-cross-import-overlays"])] : [])
let testLink: [LinkerSetting] = hasCLTTesting ? [.unsafeFlags(["-F", cltFrameworks, "-Xlinker", "-rpath", "-Xlinker", cltFrameworks])] : []

let package = Package(
    name: "Freefall",
    platforms: [.macOS(.v14)],
    products: [
        .library(name: "FreefallCore", targets: ["FreefallCore"]),
        .library(name: "FreefallClient", targets: ["FreefallClient"]),
        .executable(name: "FreefallApp", targets: ["FreefallApp"]),
        .executable(name: "freefall-client", targets: ["freefall-client"]),
        .executable(name: "FixtureApp", targets: ["FixtureApp"]),
    ],
    targets: [
        // Pure Foundation: protocol, parser, mapping, event planning, kill switch.
        .target(name: "FreefallCore", swiftSettings: v5),
        // macOS frameworks: capture, audio, executor, input tap, overlay, session.
        .target(
            name: "FreefallClient",
            dependencies: ["FreefallCore"],
            swiftSettings: v5,
            linkerSettings: [
                .linkedFramework("ScreenCaptureKit"),
                .linkedFramework("AVFoundation"),
                .linkedFramework("ApplicationServices"),
                .linkedFramework("AppKit"),
                .linkedFramework("Carbon"),
                .linkedFramework("Speech"),
            ]
        ),
        .executableTarget(
            name: "FreefallApp",
            dependencies: ["FreefallCore", "FreefallClient"],
            swiftSettings: v5,
            linkerSettings: [.linkedFramework("Carbon"), .linkedFramework("Security")]
        ),
        .executableTarget(name: "freefall-client", dependencies: ["FreefallCore", "FreefallClient"], swiftSettings: v5),
        .executableTarget(name: "FixtureApp", swiftSettings: v5),
        .testTarget(name: "FreefallAppTests", dependencies: ["FreefallApp"], swiftSettings: testSwift, linkerSettings: testLink),
        .testTarget(name: "FreefallCoreTests", dependencies: ["FreefallCore"], swiftSettings: testSwift, linkerSettings: testLink),
        .testTarget(
            name: "FreefallClientTests", dependencies: ["FreefallCore", "FreefallClient"],
            swiftSettings: testSwift, linkerSettings: testLink),
    ]
)
