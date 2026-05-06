import SwiftUI

enum ChipStyle {
    case category
    case keyword
}

struct CategoryChip: View {
    let text: String
    let style: ChipStyle

    var body: some View {
        Text(text)
            .font(.system(size: 11))
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(chipBackground)
            .foregroundColor(chipForeground)
            .clipShape(Capsule())
    }

    private var chipBackground: Color {
        switch style {
        case .category:
            return .condoPurple100
        case .keyword:
            return Color.systemGray6
        }
    }

    private var chipForeground: Color {
        switch style {
        case .category:
            return .condoPurple
        case .keyword:
            return .secondary
        }
    }
}
