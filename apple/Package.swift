// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "CondoApp",
    platforms: [
        .iOS(.v17),
        .macOS(.v14),
        .tvOS(.v17)
    ],
    products: [
        .executable(name: "CondoApp", targets: ["CondoApp"])
    ],
    targets: [
        .executableTarget(
            name: "CondoApp",
            path: "Shared",
            resources: [
                .process("Resources")
            ]
        )
    ]
)
