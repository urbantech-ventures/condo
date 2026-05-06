import SwiftUI

// MARK: - Cross-platform color compatibility
// UIColor system colors are not available on macOS/tvOS in the same way.
// We define our own that work everywhere.

extension Color {
    #if os(macOS)
    static let systemBackground = Color(NSColor.windowBackgroundColor)
    static let systemGray6 = Color(NSColor.controlBackgroundColor)
    static let systemGray5 = Color(NSColor.separatorColor)
    static let systemGray4 = Color(NSColor.tertiaryLabelColor)
    #elseif os(tvOS)
    // tvOS has limited UIColor support; define equivalent grays
    static let systemBackground = Color(white: 0.11)
    static let systemGray6 = Color(white: 0.17)
    static let systemGray5 = Color(white: 0.23)
    static let systemGray4 = Color(white: 0.36)
    #else
    // iOS / iPadOS - UIColor is available
    static let systemBackground = Color(UIColor.systemBackground)
    static let systemGray6 = Color(UIColor.systemGray6)
    static let systemGray5 = Color(UIColor.systemGray5)
    static let systemGray4 = Color(UIColor.systemGray4)
    #endif
}

// MARK: - Conditional view modifiers

extension View {
    @ViewBuilder
    func platformPadding() -> some View {
        #if os(tvOS)
        self.padding(32)
        #elseif os(macOS)
        self.padding(16)
        #else
        self.padding(16)
        #endif
    }
}
