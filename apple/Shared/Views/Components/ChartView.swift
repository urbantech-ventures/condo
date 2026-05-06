import SwiftUI

struct ChartView: View {
    let data: [ChartPoint]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("6M CHART")
                .font(.system(size: 10, weight: .bold, design: .monospaced))
                .foregroundColor(.termDimText)
                .tracking(2)

            GeometryReader { geo in
                Canvas { context, size in
                    guard data.count > 1 else { return }

                    let prices = data.map { $0.c }
                    let minPrice = prices.min() ?? 0
                    let maxPrice = prices.max() ?? 1
                    let range = max(maxPrice - minPrice, 0.01)
                    let padding: CGFloat = 4

                    // Draw horizontal guide lines
                    for i in 0...3 {
                        let y = padding + (size.height - 2 * padding) * CGFloat(i) / 3.0
                        var guidePath = Path()
                        guidePath.move(to: CGPoint(x: 0, y: y))
                        guidePath.addLine(to: CGPoint(x: size.width, y: y))
                        context.stroke(guidePath, with: .color(Color.termBorder), lineWidth: 0.5)
                    }

                    // Draw price line
                    var path = Path()
                    let stepX = size.width / CGFloat(data.count - 1)

                    for (i, point) in data.enumerated() {
                        let x = CGFloat(i) * stepX
                        let normalizedY = (point.c - minPrice) / range
                        let y = padding + (size.height - 2 * padding) * (1 - CGFloat(normalizedY))

                        if i == 0 {
                            path.move(to: CGPoint(x: x, y: y))
                        } else {
                            path.addLine(to: CGPoint(x: x, y: y))
                        }
                    }

                    context.stroke(path, with: .color(Color.condoAccent), lineWidth: 2)
                }
            }

            // Min/Max labels
            if !data.isEmpty {
                let prices = data.map { $0.c }
                HStack {
                    Text(String(format: "L: %.2f", prices.min() ?? 0))
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundColor(.termDimText)
                    Spacer()
                    Text(String(format: "H: %.2f", prices.max() ?? 0))
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundColor(.termDimText)
                }
            }
        }
        .padding(12)
        .background(Color.termSurface)
        .clipShape(RoundedRectangle(cornerRadius: 4))
    }
}
