import SwiftUI
import UIKit

// The web app's look, from frontend/app/globals.css: the same color tokens in light and
// dark, the system font at the iOS text styles, white cards with a soft warm shadow, a
// forest-green capsule for the main action, and Liquid Glass only on floating controls. Change a
// token there and here together (frontend/tests/unit/design-tokens.test.ts checks both).

enum Palette {
    static let canvas = Color(light: 0xF7F8F3, dark: 0x121510)
    static let card = Color(light: 0xFFFFFF, dark: 0x1C2019)
    static let surface = Color(light: 0xFFFFFF, dark: 0x232820)
    static let sunken = Color(light: 0xEEF0E8, dark: 0x272C23)
    static let ink = Color(light: 0x1D201B, dark: 0xEEF0E8)
    static let inkMuted = Color(light: 0x67635A, dark: 0xA9A59B)
    /// The main action: forest green, on one token so its colour is a one-line change.
    static let action = Color(light: 0x3F6E44, dark: 0x8CC47F)
    static let actionPressed = Color(light: 0x345C39, dark: 0x78B06B)
    static let onAction = Color(light: 0xFFFFFF, dark: 0x122010)
    /// Soft warm brown: only the in-progress status dot ("Reading the receipt").
    static let walnut = Color(light: 0xB08D6C, dark: 0xC6A17E)
    /// Deep green as text: money in (always beside a "Refund" or "Income" label), links.
    static let inflow = Color(light: 0x355A34, dark: 0xA8D59C)
    /// Deep green as a fill: the selected tab, category bars.
    static let leaf = Color(light: 0x4B7A49, dark: 0x8CC47F)
    static let onLeaf = Color(light: 0xFFFFFF, dark: 0x121510)
    /// Light green: the header band and soft green fills, with their ink.
    static let leafSoft = Color(light: 0xDBEACB, dark: 0x24301F)
    static let leafInk = Color(light: 0x2C4529, dark: 0xDCEBCC)
    /// The faint highlight in the header band's top right (`--band-glow`).
    static let bandGlow = Color(light: 0xCFE2B9, dark: 0x2C3A27)
    /// The figure panel is the white card with a faint green grid.
    static let instrument = card
    static let instrumentInk = ink
    static let instrumentLabel = inkMuted
    static let instrumentGlow = inflow
    static let instrumentGrid = Color(light: 0x4B7A49, dark: 0x8CC47F).opacity(0.07)
    static let danger = Color(light: 0xA33A28, dark: 0xF0907C)
    static let dangerSoft = Color(light: 0xF6E3DF, dark: 0x3D201A)
    static let warn = Color(light: 0x8A5F10, dark: 0xE0B354)
    static let warnSoft = Color(light: 0xF5ECD9, dark: 0x35291A)
    /// The warm shadow under cards (`--shadow-card`) and the main action (`--shadow-action`).
    static let cardShadow = Color(light: 0x463723, dark: 0x000000).opacity(0.06)
    static let actionShadow = Color(light: 0x2C4529, dark: 0x000000).opacity(0.28)
    static let shadowSoft = Color(light: 0x1D201B, dark: 0x000000).opacity(0.1)
    /// The frosted panel's 1px light edge (`--frost-edge`).
    static let frostEdge = Color(uiColor: UIColor { traits in
        .white.withAlphaComponent(traits.userInterfaceStyle == .dark ? 0.16 : 0.9)
    })

    // Increase Contrast firms separators and control edges, as on the web.
    static let line = Color(light: 0xEBEAE3, dark: 0x2A2E26, highContrast: (0x8F897E, 0x7D7568))
    static let controlLine = Color(light: 0x8F897E, dark: 0x7D7568, highContrast: (0x67635A, 0xA9A59B))
    /// Edge of a chosen segment. In dark the raised surface is almost the track's color,
    /// so the edge carries the selection there (3.3:1 against the track).
    static let chosenEdge = Color(light: 0xEBEAE3, dark: 0x7D7568, highContrast: (0x67635A, 0xA9A59B))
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

/// The standard iOS sizes, each tied to a text style so Dynamic Type scales it. The web
/// mirrors them in rem (`--text-*` in globals.css).
enum Typography {
    static let pageTitle = Font.largeTitle.weight(.bold)  // 34
    static let cardFigure = Font.title2.weight(.semibold).monospacedDigit()  // 22
    static let body = Font.body  // 17, row names
    static let amount = Font.body.weight(.semibold).monospacedDigit()  // 17, row amounts
    static let label = Font.subheadline.weight(.medium)  // 15
    static let caption = Font.footnote  // 13
    static let button = Font.subheadline.weight(.semibold)  // 15
    static let tag = Font.caption  // 12
    /// Section and day headings: a keycap legend. Use `.legend()` for the case and tracking.
    static let legend = Font.footnote.weight(.semibold).monospaced()  // 13
}

extension View {
    /// `.mono-label`: 13pt mono capitals with open tracking, for section and day headings.
    func legend() -> some View {
        font(Typography.legend).tracking(0.9).textCase(.uppercase)
    }
}

/// The main figure: 40pt semibold tabular digits with the cents at half size in muted
/// ink ("$1,312" + ".40"), scaling with Dynamic Type from the large title.
struct FigureText: View {
    let text: String
    @ScaledMetric(relativeTo: .largeTitle) private var size: CGFloat = 40

    var body: some View {
        let split = text.lastIndex(of: Character(Locale.current.decimalSeparator ?? "."))
            .flatMap { index in text[text.index(after: index)...].first?.isNumber == true ? index : nil }
            ?? text.endIndex
        Text("\(Text(text[..<split]))\(Text(text[split...]).font(.system(size: size / 2, weight: .semibold)).foregroundStyle(Palette.inkMuted))")
            .font(.system(size: size, weight: .semibold))
            .monospacedDigit()
            .accessibilityLabel(text)
    }
}

// MARK: - Surfaces

/// `.ui-card`: a white card, 18pt corners, a soft warm shadow and no border (a hairline
/// returns with Increase Contrast).
struct Card<Content: View>: View {
    var padding: CGFloat = 20
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 16) { content }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(padding)
            .cardSurface()
    }
}

struct CardSurface<S: InsettableShape>: ViewModifier {
    var fill = Palette.card
    let shape: S
    @Environment(\.colorSchemeContrast) private var contrast

    func body(content: Content) -> some View {
        content
            .background(fill, in: shape)
            .overlay { if contrast == .increased { shape.strokeBorder(Palette.line, lineWidth: 1) } }
            .compositingGroup()
            .shadow(color: Palette.cardShadow, radius: 1, y: 1)
            .shadow(color: Palette.cardShadow, radius: 7, y: 4)
    }
}

extension View {
    func cardSurface(_ fill: Color = Palette.card, cornerRadius: CGFloat = 18) -> some View {
        modifier(CardSurface(fill: fill, shape: RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)))
    }

    /// `.instrument`: the figure panel, a white card on a faint 14pt green grid. Frosted
    /// (Reports, straddling the header band) it is content, so a standard material rather
    /// than Liquid Glass; the system makes it opaque with Reduce Transparency.
    @ViewBuilder func figurePanel(frosted: Bool = false) -> some View {
        let shape = RoundedRectangle(cornerRadius: 20, style: .continuous)
        let gridded = padding(.vertical, 16).padding(.horizontal, 18)
            .background { GridPaper().stroke(Palette.instrumentGrid, lineWidth: 1).clipShape(shape) }
        if frosted {
            gridded
                .background(.regularMaterial, in: shape)
                .overlay(shape.strokeBorder(Palette.frostEdge, lineWidth: 1))
                .compositingGroup()
                .shadow(color: Palette.actionShadow.opacity(0.6), radius: 15, y: 10)
        } else {
            gridded.modifier(CardSurface(fill: Palette.instrument, shape: shape))
        }
    }

    /// Liquid Glass for floating controls only (custom segmented controls, floating
    /// buttons); never on content. iOS 18 gets the system material. Both turn opaque with
    /// Reduce Transparency.
    @ViewBuilder func floatingGlass<S: Shape>(in shape: S, when enabled: Bool = true) -> some View {
        if !enabled {
            self
        } else if #available(iOS 26, *) {
            glassEffect(.regular, in: shape)
        } else {
            background(.ultraThinMaterial, in: shape)
        }
    }
}

private struct GridPaper: Shape {
    func path(in rect: CGRect) -> Path {
        Path { path in
            for x in stride(from: rect.minX + 14, to: rect.maxX, by: 14) {
                path.move(to: CGPoint(x: x, y: rect.minY)); path.addLine(to: CGPoint(x: x, y: rect.maxY))
            }
            for y in stride(from: rect.minY + 14, to: rect.maxY, by: 14) {
                path.move(to: CGPoint(x: rect.minX, y: y)); path.addLine(to: CGPoint(x: rect.maxX, y: y))
            }
        }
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

/// A tab's screen, as on the web at phone width (`.page-band`): the page title on the light
/// green header band, with an optional floating glass button and controls under it; then
/// the sheet, with 28pt top corners, overlapping the band by 14pt. A view marked
/// `.straddlesBand()` moves the sheet's edge to its middle (the Reports figure panel).
struct TabPage<Content: View, Trailing: View, Header: View>: View {
    let title: String
    /// Stretches the sheet to the visible height, so a `Spacer` inside can push the last
    /// items down next to actions placed in a bottom inset.
    var settlesAtBottom = false
    /// Band below the header; less when a straddling panel follows.
    var bandBottom: CGFloat = 30
    @ViewBuilder var trailing: Trailing
    @ViewBuilder var header: Header
    @ViewBuilder var content: Content
    @State private var scrolled = false

    var body: some View {
        GeometryReader { visible in
            ScrollView {
                VStack(spacing: 0) {
                    VStack(alignment: .leading, spacing: 16) {
                        HStack(alignment: .bottom, spacing: 12) {
                            Text(title)
                                .font(Typography.pageTitle).foregroundStyle(Palette.leafInk)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .accessibilityAddTraits(.isHeader)
                            trailing
                        }
                        header
                    }
                    .padding(.horizontal, 20)
                    .padding(.top, 12)
                    .padding(.bottom, bandBottom)
                    .frame(maxWidth: 640)
                    .anchorPreference(key: BandEdge.self, value: .bounds) { BandEdge.Value(band: $0) }
                    VStack(alignment: .leading, spacing: 20) { content }
                        .padding(.horizontal, 16)
                        .padding(.top, 18 - 14)
                        .padding(.bottom, 16)
                        .frame(maxWidth: 640, maxHeight: settlesAtBottom ? .infinity : nil, alignment: .top)
                }
                .frame(maxWidth: .infinity)
                .frame(minHeight: settlesAtBottom ? visible.size.height : nil, alignment: .top)
                .backgroundPreferenceValue(BandEdge.self) { edge in
                    GeometryReader { page in
                        let seam = edge.straddle.map { page[$0].midY } ?? edge.band.map { page[$0].maxY - 14 } ?? 0
                        ZStack(alignment: .top) {
                            // Reaches up under the status bar and into the pull-down overscroll.
                            Palette.leafSoft.frame(height: seam + 640).offset(y: -600)
                            RadialGradient(colors: [Palette.bandGlow, Palette.bandGlow.opacity(0)],
                                           center: .center, startRadius: 0, endRadius: 260)
                                .frame(width: 520, height: 520)
                                .position(x: page.size.width, y: 0)
                            UnevenRoundedRectangle(topLeadingRadius: 28, topTrailingRadius: 28, style: .continuous)
                                .fill(Palette.canvas)
                                .padding(.top, seam)
                                .padding(.bottom, -2000)
                        }
                    }
                    .accessibilityHidden(true)
                }
            }
            .defaultScrollAnchor(settlesAtBottom ? .bottom : nil)
            .scrollDismissesKeyboard(.interactively)
            .onScrollGeometryChange(for: Bool.self) { $0.contentOffset.y + $0.contentInsets.top > 24 } action: {
                scrolled = $1
            }
            // Once the band scrolls away, the status bar sits on the sheet's colour.
            .overlay(alignment: .top) {
                Palette.canvas.frame(height: 0).background(Palette.canvas.ignoresSafeArea(edges: .top))
                    .opacity(scrolled ? 1 : 0)
                    .animation(.easeOut(duration: 0.15), value: scrolled)
            }
        }
        .background(Palette.canvas.ignoresSafeArea())
        .toolbar(.hidden, for: .navigationBar)
    }
}

extension TabPage where Trailing == EmptyView, Header == EmptyView {
    init(title: String, settlesAtBottom: Bool = false, @ViewBuilder content: () -> Content) {
        self.init(title: title, settlesAtBottom: settlesAtBottom, trailing: { EmptyView() },
                  header: { EmptyView() }, content: content)
    }
}

extension TabPage where Header == EmptyView {
    init(title: String, @ViewBuilder trailing: () -> Trailing, @ViewBuilder content: () -> Content) {
        self.init(title: title, trailing: trailing, header: { EmptyView() }, content: content)
    }
}

extension TabPage where Trailing == EmptyView {
    init(title: String, bandBottom: CGFloat, @ViewBuilder header: () -> Header,
         @ViewBuilder content: () -> Content) {
        self.init(title: title, bandBottom: bandBottom, trailing: { EmptyView() }, header: header,
                  content: content)
    }
}

/// Where the band ends: the header's bottom, or the middle of a straddling view.
private struct BandEdge: PreferenceKey {
    struct Value { var band: Anchor<CGRect>?; var straddle: Anchor<CGRect>? }
    static let defaultValue = Value()
    static func reduce(value: inout Value, nextValue: () -> Value) {
        let next = nextValue()
        value.band = value.band ?? next.band
        value.straddle = value.straddle ?? next.straddle
    }
}

extension View {
    /// Sits across the header band's lower edge, half on the band and half on the sheet.
    func straddlesBand() -> some View {
        anchorPreference(key: BandEdge.self, value: .bounds) { BandEdge.Value(straddle: $0) }
    }
}

/// `.gbtn`: a 44pt round glass button floating on the header band.
struct GlassIconButton: View {
    let label: String
    let systemImage: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: systemImage)
                .font(.title3.weight(.medium))
                .foregroundStyle(Palette.leafInk)
                .frame(width: 44, height: 44)
                .floatingGlass(in: Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// `.legend` over a white card of rows split by solid hairlines.
struct RowGroup<Trailing: View, Rows: View>: View {
    let title: String
    @ViewBuilder var trailing: Trailing
    @ViewBuilder var rows: Rows

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline) {
                Text(title).legend().foregroundStyle(Palette.inkMuted)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 12)
                trailing
            }
            .padding(.horizontal, 4)
            VStack(spacing: 0) {
                Group(subviews: rows) { subviews in
                    ForEach(Array(subviews.enumerated()), id: \.offset) { index, row in
                        if index > 0 { Hairline() }
                        row
                    }
                }
            }
            .padding(.horizontal, 16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .cardSurface()
        }
    }
}

extension RowGroup where Trailing == EmptyView {
    init(title: String, @ViewBuilder rows: () -> Rows) {
        self.init(title: title, trailing: { EmptyView() }, rows: rows)
    }
}

/// The 1px solid separator between rows in a card.
struct Hairline: View {
    var body: some View {
        Rectangle().fill(Palette.line).frame(height: 1).accessibilityHidden(true)
    }
}

/// A status line: a 7pt dot and muted words ("Reading the receipt").
struct StatusLine: View {
    let text: String
    let dot: Color

    var body: some View {
        HStack(spacing: 7) {
            Circle().fill(dot).frame(width: 7, height: 7).accessibilityHidden(true)
            Text(text).font(Typography.caption).foregroundStyle(Palette.inkMuted)
        }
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
            RoundedRectangle(cornerRadius: 18)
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
            .background(fill, in: .rect(cornerRadius: 16))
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

/// `.auth-mark`: the "pe" mark on the light green band color.
struct BrandMark: View {
    var body: some View {
        Text("ga")
            .font(.subheadline.weight(.bold))
            .foregroundStyle(Palette.leafInk)
            .frame(width: 40, height: 40)
            .background(Palette.leafSoft, in: .rect(cornerRadius: 12))
            .accessibilityHidden(true)
    }
}

// MARK: - Controls

/// `.ui-button` and its variants: 44pt capsules, 15pt semibold; full-width ones are the
/// screen's own actions at 17pt on 52pt (`.ui-button-lg`). `primary` is the forest-green
/// main action; `secondary` a white capsule with a hairline; `link` deep-green text.
struct PillButtonStyle: ButtonStyle {
    enum Kind { case primary, secondary, quiet, link }
    var kind: Kind = .secondary
    var fullWidth = false
    @Environment(\.isEnabled) private var enabled

    func makeBody(configuration: Configuration) -> some View {
        if kind == .primary {
            MainActionBody(configuration: configuration, fullWidth: fullWidth)
        } else {
            configuration.label
                .font(fullWidth ? Typography.body.weight(.semibold) : Typography.button)
                .foregroundStyle(kind == .link ? Palette.inflow : Palette.ink)
                .padding(.horizontal, kind == .link ? 0 : 16)
                .frame(minHeight: fullWidth ? 52 : 44)
                .frame(maxWidth: fullWidth ? .infinity : nil)
                .background(fill(pressed: configuration.isPressed), in: .capsule)
                .overlay { if kind == .secondary { Capsule().strokeBorder(Palette.line, lineWidth: 1) } }
                .compositingGroup()
                .shadow(color: kind == .secondary ? Palette.cardShadow : .clear, radius: 1.5, y: 1)
                .opacity(enabled ? 1 : 0.45)
                .opacity(kind == .link && configuration.isPressed ? 0.6 : 1)
                .contentShape(.capsule)
        }
    }

    private func fill(pressed: Bool) -> Color {
        switch kind {
        case .secondary: pressed ? Palette.sunken : Palette.card
        case .quiet: pressed ? Palette.sunken : .clear
        case .primary, .link: .clear
        }
    }
}

/// The forest-green capsule: a soft shadow and a 2pt darker bottom edge. Pressed, it settles 1pt
/// and loses the shadow with a light tap; with Reduce Motion only the colour changes.
private struct MainActionBody: View {
    let configuration: ButtonStyleConfiguration
    let fullWidth: Bool
    @Environment(\.isEnabled) private var enabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let pressed = configuration.isPressed
        let settles = pressed && !reduceMotion
        configuration.label
            .font(fullWidth ? Typography.body.weight(.semibold) : Typography.button)
            .foregroundStyle(Palette.onAction)
            .padding(.horizontal, 20)
            .frame(minHeight: fullWidth ? 52 : 44)
            .frame(maxWidth: fullWidth ? .infinity : nil)
            .background { KeyFill(shape: Capsule(), pressed: pressed, edge: settles ? 0 : 2) }
            .compositingGroup()
            .shadow(color: settles ? .clear : Palette.actionShadow, radius: 3, y: 2)
            .offset(y: settles ? 1 : 0)
            .animation(.snappy(duration: 0.12), value: pressed)
            .sensoryFeedback(.impact(weight: .light), trigger: pressed) { _, now in now }
            .opacity(enabled ? 1 : 0.45)
            .contentShape(.capsule)
    }
}

/// The main action's fill: its colour over a 16% darker bottom edge, which shows while
/// the key is up and closes when it settles.
private struct KeyFill<S: Shape>: View {
    let shape: S
    let pressed: Bool
    let edge: CGFloat

    var body: some View {
        ZStack(alignment: .top) {
            shape.fill(Palette.action).overlay(shape.fill(.black.opacity(0.16)))
            shape.fill(pressed ? Palette.actionPressed : Palette.action).padding(.bottom, edge)
        }
    }
}

extension ButtonStyle where Self == PillButtonStyle {
    static func pill(_ kind: PillButtonStyle.Kind = .secondary, fullWidth: Bool = false) -> PillButtonStyle {
        PillButtonStyle(kind: kind, fullWidth: fullWidth)
    }
}

/// `.ui-field`: a 15pt muted label above a bordered control, with an optional error.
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
    /// Hide the label when the options name themselves; VoiceOver still reads it.
    var showsLabel = true
    /// Floating on the header band: a Liquid Glass track instead of the sunken one.
    var onGlass = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if showsLabel { Text(label).font(Typography.label).foregroundStyle(Palette.inkMuted) }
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
            .padding(onGlass ? 3 : 4)
            // Same as a capsule on one row; keeps a pill outline when the options wrap.
            .background { if !onGlass { track.fill(Palette.sunken) } }
            .floatingGlass(in: track, when: onGlass)
            .accessibilityElement(children: .contain)
            .accessibilityLabel(label)
        }
    }

    private var track: RoundedRectangle { .rect(cornerRadius: 22, style: .continuous) }

    private func segment(_ option: Option, fixed: Bool) -> some View {
        let chosen = option == selection
        return Button { selection = option } label: {
            Text(title(option))
                .font(Typography.button)
                .foregroundStyle(chosen ? Palette.ink : Palette.inkMuted)
                .fixedSize(horizontal: fixed, vertical: true)
                .padding(.horizontal, 10)
                .padding(.vertical, fixed ? 0 : 6)
                .frame(maxWidth: .infinity, minHeight: 36)
                .background(chosen ? Palette.surface : .clear, in: .capsule)
                .overlay { if chosen { Capsule().strokeBorder(Palette.chosenEdge, lineWidth: 1) } }
                .shadow(color: chosen ? Palette.shadowSoft : .clear, radius: 2, y: 1)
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
                                        Image(systemName: "checkmark").foregroundStyle(Palette.inflow)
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
                        .tint(Palette.inflow)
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
