import SwiftUI
import UIKit

// The web app's look, from frontend/app/globals.css: the same color tokens in light and
// dark, the system fonts, flat cards with a hairline edge, dashed row separators, pill
// buttons and bordered fields. Change a token there and here together.

enum Palette {
    static let canvas = Color(light: 0xEFEAE0, dark: 0x15130F)
    static let card = Color(light: 0xFBF8F2, dark: 0x201D18)
    static let surface = Color(light: 0xFFFFFF, dark: 0x2A2620)
    static let sunken = Color(light: 0xE6DFD2, dark: 0x2B271F)
    static let ink = Color(light: 0x1E1B16, dark: 0xF2EDE3)
    static let inkMuted = Color(light: 0x6A6257, dark: 0xAAA194)
    static let walnut = Color(light: 0x7A5A3F, dark: 0xD0AA86)
    static let inflow = Color(light: 0x3F6B2A, dark: 0x9FD07A)
    static let leaf = Color(light: 0x7FB24A, dark: 0x7FB24A)
    static let leafSoft = Color(light: 0xDCE8C8, dark: 0x2C3B20)
    static let leafInk = Color(light: 0x1D3811, dark: 0xB9DC95)
    static let instrument = Color(light: 0x16181A, dark: 0x0D0E0F)
    static let instrumentGlow = Color(light: 0x9CCB6B, dark: 0x9CCB6B)
    static let instrumentInk = Color(light: 0xF2EDE3, dark: 0xF2EDE3)
    static let instrumentLabel = Color(light: 0xA8B0A0, dark: 0xA8B0A0)
    static let danger = Color(light: 0xA33A28, dark: 0xF0907C)
    static let dangerSoft = Color(light: 0xF6E3DF, dark: 0x3D201A)
    static let warn = Color(light: 0x9A6B12, dark: 0xE0B354)
    static let warnSoft = Color(light: 0xF5ECD9, dark: 0x35291A)
    static let onInk = Color(light: 0xF2EDE3, dark: 0x15130F)
    static let onLeaf = Color(light: 0x1E1B16, dark: 0x1E1B16)
    static let shadowSoft = Color(light: 0x1E1B16, dark: 0x000000).opacity(0.1)

    // Increase Contrast firms separators and control edges, as on the web.
    static let line = Color(light: 0xE2DACB, dark: 0x3A342B, highContrast: (0x8F897E, 0x7D7568))
    static let controlLine = Color(light: 0x8F897E, dark: 0x7D7568, highContrast: (0x6A6257, 0xAAA194))
    /// Edge of a chosen segment. In dark the raised surface is almost the track's color,
    /// so the edge carries the selection there (3.3:1 against the track).
    static let chosenEdge = Color(light: 0xE2DACB, dark: 0x7D7568, highContrast: (0x6A6257, 0xAAA194))
}

extension Color {
    init(light: UInt32, dark: UInt32, highContrast: (UInt32, UInt32)? = nil) {
        self.init(UIColor { traits in
            let darkMode = traits.userInterfaceStyle == .dark
            let hex = traits.accessibilityContrast == .high && highContrast != nil
                ? (darkMode ? highContrast!.1 : highContrast!.0)
                : (darkMode ? dark : light)
            return UIColor(
                red: CGFloat(hex >> 16 & 0xFF) / 255, green: CGFloat(hex >> 8 & 0xFF) / 255,
                blue: CGFloat(hex & 0xFF) / 255, alpha: 1
            )
        })
    }
}

/// Type follows the web's scale but stays on Dynamic Type text styles so it scales.
enum Typography {
    static let pageTitle = Font.largeTitle.weight(.bold)  // 34, the web's h1
    static let label = Font.footnote.weight(.semibold)  // 13, the web's section label
    static let body = Font.callout  // 16, the web's body
    static let button = Font.subheadline.weight(.semibold)  // 15
    static let amount = Font.title3.monospacedDigit()  // 20, history amounts
    static let tag = Font.caption  // 12
    /// History day headings: the sketchbook hand, still scaling with Dynamic Type.
    static let dayHeading = Font.custom("Noteworthy-Bold", size: 22, relativeTo: .title3)
}

// MARK: - Surfaces

/// `.ui-card`: card fill, 1px hairline, 20pt corners.
struct Card<Content: View>: View {
    var padding: CGFloat = 20
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 16) { content }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(padding)
            .background(Palette.card, in: .rect(cornerRadius: 20))
            .overlay(RoundedRectangle(cornerRadius: 20).strokeBorder(Palette.line, lineWidth: 1))
    }
}

/// A scrolling page on the canvas, with the web's 16pt gutter.
struct Page<Content: View>: View {
    let title: String
    /// Stretches the content to the visible height, so a `Spacer` inside can push the
    /// last items down next to actions placed in a bottom inset.
    var settlesAtBottom = false
    @ViewBuilder var content: Content

    var body: some View {
        GeometryReader { visible in
            ScrollView {
                VStack(alignment: .leading, spacing: 20) { content }
                    .padding(16)
                    .frame(minHeight: settlesAtBottom ? visible.size.height : nil, alignment: .top)
                    .frame(maxWidth: 640, alignment: .leading)
                    .frame(maxWidth: .infinity)
            }
            .defaultScrollAnchor(settlesAtBottom ? .bottom : nil)
            .scrollDismissesKeyboard(.interactively)
        }
        .background(Palette.canvas.ignoresSafeArea())
        .navigationTitle(title)
        .toolbarBackground(Palette.canvas, for: .navigationBar)
    }
}

/// `.empty-state`: dashed outline, muted centered text.
struct EmptyState: View {
    let title: String
    let message: String

    var body: some View {
        VStack(spacing: 6) {
            Text(title).font(Typography.body.weight(.semibold)).foregroundStyle(Palette.ink)
            Text(message).font(Typography.body).foregroundStyle(Palette.inkMuted)
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity)
        .padding(.vertical, 40)
        .padding(.horizontal, 24)
        .overlay(
            RoundedRectangle(cornerRadius: 20)
                .strokeBorder(Palette.line, style: StrokeStyle(lineWidth: 1.5, dash: [6, 4]))
        )
    }
}

/// `.ui-notice`: a tinted block for status and errors.
struct Notice: View {
    enum Kind { case info, warn, danger }
    let kind: Kind
    let text: String

    var body: some View {
        Text(text)
            .font(Typography.body)
            .foregroundStyle(Palette.ink)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.vertical, 12)
            .padding(.horizontal, 16)
            .background(fill, in: .rect(cornerRadius: 18))
    }

    private var fill: Color {
        switch kind {
        case .info: Palette.sunken
        case .warn: Palette.warnSoft
        case .danger: Palette.dangerSoft
        }
    }
}

/// `.ui-tag`: a small sunken pill.
struct Tag: View {
    enum Tone { case neutral, leaf, warn }
    let text: String
    var tone = Tone.neutral

    var body: some View {
        Text(text)
            .font(Typography.tag)
            .foregroundStyle(tone == .leaf ? Palette.leafInk : tone == .warn ? Palette.warn : Palette.inkMuted)
            .padding(.vertical, 3)
            .padding(.horizontal, 8)
            .background(tone == .leaf ? Palette.leafSoft : tone == .warn ? Palette.warnSoft : Palette.sunken, in: .capsule)
    }
}

/// The 1px dashed separator between list rows.
struct DashedDivider: View {
    var body: some View {
        Rectangle()
            .fill(.clear)
            .frame(height: 1)
            .overlay(
                Line().stroke(Palette.line, style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
            )
            .accessibilityHidden(true)
    }

    private struct Line: Shape {
        func path(in rect: CGRect) -> Path {
            Path { $0.move(to: CGPoint(x: 0, y: rect.midY)); $0.addLine(to: CGPoint(x: rect.maxX, y: rect.midY)) }
        }
    }
}

/// `.auth-mark`: the "pe" mark on the instrument panel color.
struct BrandMark: View {
    var body: some View {
        Text("pe")
            .font(.subheadline.weight(.bold))
            .foregroundStyle(Palette.instrumentGlow)
            .frame(width: 40, height: 40)
            .background(Palette.instrument, in: .rect(cornerRadius: 12))
            .accessibilityHidden(true)
    }
}

// MARK: - Controls

/// `.ui-button` and its variants: 44pt pills, 15pt semibold.
struct PillButtonStyle: ButtonStyle {
    enum Kind { case primary, secondary, capture, quiet }
    var kind: Kind = .secondary
    var fullWidth = false
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(Typography.button)
            .foregroundStyle(foreground)
            .padding(.horizontal, 16)
            .frame(minHeight: 44)
            .frame(maxWidth: fullWidth ? .infinity : nil)
            .background(fill(pressed: configuration.isPressed), in: .capsule)
            .overlay(Capsule().strokeBorder(edge, lineWidth: 1))
            .opacity(enabled ? 1 : 0.45)
            .contentShape(.capsule)
    }

    private var foreground: Color {
        switch kind {
        case .primary: Palette.onInk
        case .capture: Palette.onLeaf
        case .secondary, .quiet: Palette.ink
        }
    }

    private var edge: Color {
        switch kind {
        case .primary: Palette.ink
        case .secondary: Palette.line
        case .capture, .quiet: .clear
        }
    }

    private func fill(pressed: Bool) -> Color {
        switch kind {
        case .primary: pressed ? Palette.inkMuted : Palette.ink
        case .capture: pressed ? Palette.leaf.opacity(0.8) : Palette.leaf
        case .secondary: pressed ? Palette.sunken : Palette.surface
        case .quiet: pressed ? Palette.sunken : .clear
        }
    }
}

/// The one big action on a capture screen: a tall leaf tile, placed low for one-handed use.
struct CaptureTileStyle: ButtonStyle {
    @Environment(\.isEnabled) private var enabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    func makeBody(configuration: Configuration) -> some View {
        let shape = RoundedRectangle(cornerRadius: 28, style: .continuous)
        configuration.label
            .foregroundStyle(Palette.onLeaf)
            .frame(maxWidth: .infinity, minHeight: 168)
            .padding(16)
            .background(configuration.isPressed ? Palette.leaf.opacity(0.8) : Palette.leaf, in: shape)
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.98 : 1)
            .animation(.snappy(duration: 0.15), value: configuration.isPressed)
            .opacity(enabled ? 1 : 0.45)
            .contentShape(shape)
    }
}

struct CaptureTileLabel: View {
    let title: String
    let detail: String
    let systemImage: String

    var body: some View {
        VStack(spacing: 8) {
            Image(systemName: systemImage).font(.largeTitle).accessibilityHidden(true)
            Text(title).font(.title3.weight(.semibold))
            Text(detail).font(.footnote).opacity(0.8)
        }
        .multilineTextAlignment(.center)
        .accessibilityElement(children: .combine)
    }
}

extension ButtonStyle where Self == PillButtonStyle {
    static func pill(_ kind: PillButtonStyle.Kind = .secondary, fullWidth: Bool = false) -> PillButtonStyle {
        PillButtonStyle(kind: kind, fullWidth: fullWidth)
    }
}

/// `.ui-field`: a 13pt muted label above a bordered control, with an optional error.
struct Field<Control: View>: View {
    let label: String
    var error: String?
    @ViewBuilder var control: Control

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label).font(Typography.label).foregroundStyle(Palette.inkMuted)
                .accessibilityHidden(true)
            control
                .font(Typography.body)
                .foregroundStyle(Palette.ink)
                .tint(Palette.ink)
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
                .frame(minHeight: 44)
                .background(Palette.surface, in: .rect(cornerRadius: 12))
                .overlay(
                    RoundedRectangle(cornerRadius: 12)
                        .strokeBorder(error == nil ? Palette.controlLine : Palette.danger, lineWidth: 1)
                )
                .accessibilityLabel(label)
            if let error {
                Text(error).font(.subheadline).foregroundStyle(Palette.danger)
            }
        }
    }
}

/// `.ui-segmented`: a sunken track with the chosen option raised on the surface color.
struct Segmented<Option: Hashable & Identifiable>: View {
    let label: String
    let options: [Option]
    @Binding var selection: Option
    let title: (Option) -> String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label).font(Typography.label).foregroundStyle(Palette.inkMuted)
            // One row when every option fits whole, then two per row, then one per row
            // (wrapping at the largest text sizes). Never truncated.
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 2) { ForEach(options) { segment($0, fixed: true) } }
                Grid(horizontalSpacing: 2, verticalSpacing: 2) {
                    ForEach(Array(stride(from: 0, to: options.count, by: 2)), id: \.self) { start in
                        GridRow {
                            ForEach(options[start..<min(start + 2, options.count)]) { segment($0, fixed: true) }
                        }
                    }
                }
                VStack(spacing: 2) { ForEach(options) { segment($0, fixed: false) } }
            }
            .padding(4)
            // Same as a capsule on one row; keeps a pill outline when the options wrap.
            .background(Palette.sunken, in: .rect(cornerRadius: 22, style: .continuous))
            .accessibilityElement(children: .contain)
            .accessibilityLabel(label)
        }
    }

    private func segment(_ option: Option, fixed: Bool) -> some View {
        let chosen = option == selection
        return Button { selection = option } label: {
            Text(title(option))
                .font(Typography.button.weight(chosen ? .semibold : .regular))
                .foregroundStyle(chosen ? Palette.ink : Palette.inkMuted)
                .fixedSize(horizontal: fixed, vertical: true)
                .padding(.horizontal, 10)
                .padding(.vertical, fixed ? 0 : 6)
                .frame(maxWidth: .infinity, minHeight: 36)
                .background(chosen ? Palette.surface : .clear, in: .capsule)
                .overlay { if chosen { Capsule().strokeBorder(Palette.chosenEdge, lineWidth: 1) } }
                .shadow(color: chosen ? Palette.shadowSoft : .clear, radius: 1, y: 1)
                .contentShape(.capsule)
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(chosen ? .isSelected : [])
    }
}

/// The web's styled select: a bordered field that opens a list on the card color,
/// never the bare system menu.
struct ChoiceField<Option: Hashable & Identifiable>: View {
    let label: String
    let options: [Option]
    @Binding var selection: Option
    let title: (Option) -> String
    @State private var open = false

    var body: some View {
        FieldButton(label: label, value: title(selection)) { open = true }
            .sheet(isPresented: $open) {
                ChoiceSheet(label: label, options: options, title: title, isChosen: { $0 == selection }) {
                    selection = $0
                    open = false
                }
            }
    }
}

/// The web's `MultiSelect`: the same list, where each row toggles and the sheet stays open.
struct MultiChoiceField<Option: Hashable & Identifiable>: View {
    let label: String
    let allLabel: String
    let options: [Option]
    @Binding var selection: [Option.ID]
    let title: (Option) -> String
    @State private var open = false

    private var summary: String {
        switch selection.count {
        case 0: allLabel
        case 1: options.first { $0.id == selection[0] }.map(title) ?? "1 selected"
        default: "\(selection.count) selected"
        }
    }

    var body: some View {
        FieldButton(label: label, value: summary) { open = true }
            .sheet(isPresented: $open) {
                ChoiceSheet(label: label, options: options, title: title, isChosen: { selection.contains($0.id) }) {
                    option in
                    if let index = selection.firstIndex(of: option.id) {
                        selection.remove(at: index)
                    } else {
                        selection.append(option.id)
                    }
                }
            }
    }
}

/// A field whose control is a button showing the current value and a chevron.
private struct FieldButton: View {
    let label: String
    let value: String
    let action: () -> Void

    var body: some View {
        Field(label: label) {
            Button(action: action) {
                HStack {
                    Text(value).foregroundStyle(Palette.ink)
                    Spacer()
                    Image(systemName: "chevron.down").font(.footnote.weight(.semibold))
                        .foregroundStyle(Palette.inkMuted)
                }
                .contentShape(.rect)
            }
            .buttonStyle(.plain)
            .accessibilityValue(value)
        }
    }
}

/// The styled option list both choice fields open.
private struct ChoiceSheet<Option: Hashable & Identifiable>: View {
    let label: String
    let options: [Option]
    let title: (Option) -> String
    let isChosen: (Option) -> Bool
    let choose: (Option) -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                Card(padding: 0) {
                    VStack(spacing: 0) {
                        ForEach(Array(options.enumerated()), id: \.element.id) { index, option in
                            if index > 0 { DashedDivider() }
                            Button { choose(option) } label: {
                                HStack {
                                    Text(title(option)).foregroundStyle(Palette.ink)
                                    Spacer()
                                    if isChosen(option) {
                                        Image(systemName: "checkmark").foregroundStyle(Palette.leafInk)
                                    }
                                }
                                .font(Typography.body)
                                .padding(.horizontal, 16)
                                .frame(minHeight: 52)
                                .contentShape(.rect)
                            }
                            .buttonStyle(.plain)
                            .accessibilityAddTraits(isChosen(option) ? .isSelected : [])
                        }
                    }
                }
                .padding(16)
            }
            .background(Palette.canvas.ignoresSafeArea())
            .navigationTitle(label)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close") { dismiss() }.tint(Palette.ink)
                }
            }
        }
        .presentationDetents([.medium, .large])
    }
}

/// An optional date: "Any date" until set, then the system date picker and a Clear button.
struct OptionalDateField: View {
    let label: String
    @Binding var date: Date?

    var body: some View {
        Field(label: label) {
            if let chosen = date {
                HStack {
                    DatePicker(label, selection: Binding(get: { chosen }, set: { date = $0 }),
                               displayedComponents: .date)
                        .labelsHidden()
                        .tint(Palette.leafInk)
                    Spacer()
                    Button("Clear") { date = nil }
                        .font(Typography.button)
                        .foregroundStyle(Palette.ink)
                        .accessibilityLabel("Clear \(label.lowercased())")
                }
            } else {
                Button { date = Date() } label: {
                    HStack {
                        Text("Any date").foregroundStyle(Palette.inkMuted)
                        Spacer()
                        Image(systemName: "calendar").foregroundStyle(Palette.inkMuted)
                    }
                    .contentShape(.rect)
                }
                .buttonStyle(.plain)
            }
        }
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
