import SwiftUI

struct RadarDataSet {
    let label: String
    let values: [Double]
    let color: Color
}

struct RadarChart: View {
    let categories: [String]
    let dataSets: [RadarDataSet]

    private let maxValue: Double = 10.0
    private let rings = 5

    var body: some View {
        GeometryReader { geo in
            let center = CGPoint(x: geo.size.width / 2, y: geo.size.height / 2)
            let radius = min(geo.size.width, geo.size.height) / 2 - 40
            let angleStep = 2 * .pi / Double(categories.count)

            Canvas { context, size in
                let center = CGPoint(x: size.width / 2, y: size.height / 2)

                // Draw rings
                for ring in 1...rings {
                    let r = radius * CGFloat(ring) / CGFloat(rings)
                    var ringPath = Path()
                    for i in 0..<categories.count {
                        let angle = angleStep * Double(i) - .pi / 2
                        let point = CGPoint(
                            x: center.x + r * CGFloat(cos(angle)),
                            y: center.y + r * CGFloat(sin(angle))
                        )
                        if i == 0 {
                            ringPath.move(to: point)
                        } else {
                            ringPath.addLine(to: point)
                        }
                    }
                    ringPath.closeSubpath()
                    context.stroke(ringPath, with: .color(Color.systemGray4), lineWidth: 0.5)
                }

                // Draw axes
                for i in 0..<categories.count {
                    let angle = angleStep * Double(i) - .pi / 2
                    let endPoint = CGPoint(
                        x: center.x + radius * CGFloat(cos(angle)),
                        y: center.y + radius * CGFloat(sin(angle))
                    )
                    var axisPath = Path()
                    axisPath.move(to: center)
                    axisPath.addLine(to: endPoint)
                    context.stroke(axisPath, with: .color(Color.systemGray4), lineWidth: 0.5)
                }

                // Draw data sets
                for dataSet in dataSets {
                    var dataPath = Path()
                    for (i, value) in dataSet.values.enumerated() {
                        let normalizedValue = min(value / maxValue, 1.0)
                        let angle = angleStep * Double(i) - .pi / 2
                        let point = CGPoint(
                            x: center.x + radius * CGFloat(normalizedValue) * CGFloat(cos(angle)),
                            y: center.y + radius * CGFloat(normalizedValue) * CGFloat(sin(angle))
                        )
                        if i == 0 {
                            dataPath.move(to: point)
                        } else {
                            dataPath.addLine(to: point)
                        }
                    }
                    dataPath.closeSubpath()

                    // Fill
                    context.fill(dataPath, with: .color(dataSet.color.opacity(0.15)))
                    // Stroke
                    context.stroke(dataPath, with: .color(dataSet.color), lineWidth: 2)

                    // Points
                    for (i, value) in dataSet.values.enumerated() {
                        let normalizedValue = min(value / maxValue, 1.0)
                        let angle = angleStep * Double(i) - .pi / 2
                        let point = CGPoint(
                            x: center.x + radius * CGFloat(normalizedValue) * CGFloat(cos(angle)),
                            y: center.y + radius * CGFloat(normalizedValue) * CGFloat(sin(angle))
                        )
                        let dotRect = CGRect(x: point.x - 3, y: point.y - 3, width: 6, height: 6)
                        context.fill(Path(ellipseIn: dotRect), with: .color(dataSet.color))
                    }
                }
            }

            // Category labels
            ForEach(Array(categories.enumerated()), id: \.offset) { index, category in
                let angle = angleStep * Double(index) - .pi / 2
                let labelRadius = radius + 24
                let labelPoint = CGPoint(
                    x: center.x + labelRadius * CGFloat(cos(angle)),
                    y: center.y + labelRadius * CGFloat(sin(angle))
                )

                Text(category.capitalized)
                    .font(.system(size: 10))
                    .foregroundColor(.secondary)
                    .position(labelPoint)
            }

            // Legend
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(dataSets.enumerated()), id: \.offset) { _, dataSet in
                    HStack(spacing: 6) {
                        Circle()
                            .fill(dataSet.color)
                            .frame(width: 8, height: 8)
                        Text(dataSet.label)
                            .font(.system(size: 10))
                            .foregroundColor(.secondary)
                            .lineLimit(1)
                    }
                }
            }
            .position(x: 60, y: geo.size.height - 20)
        }
    }
}
