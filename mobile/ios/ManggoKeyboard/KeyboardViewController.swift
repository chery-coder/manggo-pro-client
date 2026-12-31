import ObjectiveC
import UIKit

/// 支持原生键盘点击音效反馈的根视图。
private final class ManggoKeyboardRootView: UIView, UIInputViewAudioFeedback {
    var enableInputClicksWhenVisible: Bool { true }
}

/// 纯自定义按钮（避免 `.system` 按钮在 iOS 26+ 触发 Liquid Glass 叠层）。
private final class PaddedCustomButton: UIButton {
    var horizontalPadding: CGFloat = 11
    var verticalPadding: CGFloat = 3

    override var intrinsicContentSize: CGSize {
        guard let label = titleLabel, let text = title(for: .normal), !text.isEmpty else {
            return super.intrinsicContentSize
        }
        let font = label.font ?? UIFont.systemFont(ofSize: 15)
        let textSize = (text as NSString).size(withAttributes: [.font: font])
        return CGSize(
            width: ceil(textSize.width) + horizontalPadding * 2,
            height: ceil(textSize.height) + verticalPadding * 2
        )
    }

    override var isHighlighted: Bool {
        didSet {
            alpha = isHighlighted ? 0.65 : 1.0
        }
    }
}

/// 候选词栏右侧展开 / 收起箭头按钮（纯自定义矢量绘制，严格上下居中，避免 `.system` 按钮触发 iOS 26+ 磨砂叠层）。
private final class CandidateExpandButton: UIButton {
    var isExpanded: Bool = false {
        didSet {
            accessibilityLabel = isExpanded ? "收起候选词" : "展开全部候选词"
            setNeedsDisplay()
        }
    }
    var arrowColor: UIColor = .darkGray {
        didSet { setNeedsDisplay() }
    }

    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .clear
        isOpaque = false
        contentMode = .redraw
        accessibilityLabel = "展开全部候选词"
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        setNeedsDisplay()
    }

    override var isHighlighted: Bool {
        didSet {
            alpha = isHighlighted ? 0.5 : 1.0
        }
    }

    override func draw(_ rect: CGRect) {
        let cx = bounds.midX
        let cy = bounds.midY
        let halfW: CGFloat = 5.5
        let halfH: CGFloat = 3.0

        let path = UIBezierPath()
        if isExpanded {
            path.move(to: CGPoint(x: cx - halfW, y: cy + halfH))
            path.addLine(to: CGPoint(x: cx, y: cy - halfH))
            path.addLine(to: CGPoint(x: cx + halfW, y: cy + halfH))
        } else {
            path.move(to: CGPoint(x: cx - halfW, y: cy - halfH))
            path.addLine(to: CGPoint(x: cx, y: cy + halfH))
            path.addLine(to: CGPoint(x: cx + halfW, y: cy - halfH))
        }
        path.lineWidth = 1.8
        path.lineCapStyle = .round
        path.lineJoinStyle = .round
        arrowColor.setStroke()
        path.stroke()
    }
}

/// 顶栏画中画快捷启动按钮（纯自定义矢量绘制 PiP 图标，避免 `.system` 按钮在 iOS 26+ 触发磨砂叠层）。
private final class PipLaunchButton: UIButton {
    var iconColor: UIColor = .darkGray {
        didSet { setNeedsDisplay() }
    }

    override init(frame: CGRect) {
        super.init(frame: frame)
        isOpaque = false
        contentMode = .redraw
        accessibilityLabel = "开启画中画翻译悬浮窗"
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        setNeedsDisplay()
    }

    override var isHighlighted: Bool {
        didSet {
            alpha = isHighlighted ? 0.55 : 1.0
        }
    }

    override func draw(_ rect: CGRect) {
        let w: CGFloat = 17
        let h: CGFloat = 13
        let ox = bounds.midX - w / 2
        let oy = bounds.midY - h / 2

        let outer = UIBezierPath(roundedRect: CGRect(x: ox, y: oy, width: w, height: h), cornerRadius: 2.5)
        outer.lineWidth = 1.5
        iconColor.setStroke()
        outer.stroke()

        let pipRect = CGRect(x: ox + w - 7.5, y: oy + h - 5.8, width: 5.5, height: 3.8)
        let inner = UIBezierPath(roundedRect: pipRect, cornerRadius: 1.0)
        iconColor.setFill()
        inner.fill()
    }
}

/// 纯 UIView 横向候选词条（彻底替代 UIScrollView）：
/// iOS 26+ Liquid Glass 会对键盘扩展顶部的 UIScrollView 强制注入磨砂边缘遮挡（scroll pocket / edge effect），
/// 改用纯 UIView + UIPanGestureRecognizer + 自定义按钮实现横向滑动与惯性滚动，从根源消除磨砂遮挡。
private final class CandidateStripView: UIView {
    struct Item {
        let title: String
        let action: () -> Void
    }

    struct Style {
        let textColor: UIColor
        let accentColor: UIColor
        let firstPillColor: UIColor
    }

    private let contentView = UIView()
    private var itemButtons: [PaddedCustomButton] = []
    private var contentWidth: CGFloat = 0
    private var scrollOffset: CGFloat = 0
    private var panStartOffset: CGFloat = 0

    override init(frame: CGRect) {
        super.init(frame: frame)
        clipsToBounds = true
        backgroundColor = .clear
        contentView.backgroundColor = .clear
        addSubview(contentView)

        let pan = UIPanGestureRecognizer(target: self, action: #selector(handlePan(_:)))
        pan.cancelsTouchesInView = true
        addGestureRecognizer(pan)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    func update(items: [Item], style: Style) {
        contentView.layer.removeAllAnimations()
        for btn in itemButtons {
            btn.removeFromSuperview()
        }
        itemButtons.removeAll()

        for (idx, item) in items.enumerated() {
            let btn = PaddedCustomButton(frame: .zero)
            btn.horizontalPadding = 11
            btn.verticalPadding = 3
            btn.setTitle(item.title, for: .normal)
            btn.setTitleColor(idx == 0 ? style.accentColor : style.textColor, for: .normal)
            btn.titleLabel?.font = UIFont.systemFont(
                ofSize: idx == 0 ? 16 : 15,
                weight: idx == 0 ? .semibold : .regular
            )
            btn.backgroundColor = idx == 0 ? style.firstPillColor : .clear
            btn.layer.cornerRadius = 7
            btn.addAction(UIAction { _ in
                UIDevice.current.playInputClick()
                item.action()
            }, for: .touchUpInside)
            contentView.addSubview(btn)
            itemButtons.append(btn)
        }

        scrollOffset = 0
        layoutItems()
        setNeedsLayout()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        layoutItems()
    }

    private var minScrollOffset: CGFloat {
        min(0, bounds.width - contentWidth)
    }

    private func layoutItems() {
        let stripHeight = bounds.height > 0 ? bounds.height : 34
        let itemHeight = min(30, stripHeight - 2)
        let itemY = (stripHeight - itemHeight) / 2
        let spacing: CGFloat = 6

        var x: CGFloat = 0
        for btn in itemButtons {
            let size = btn.intrinsicContentSize
            let w = max(ceil(size.width), 34)
            btn.frame = CGRect(x: x, y: itemY, width: w, height: itemHeight)
            x += w + spacing
        }
        contentWidth = max(0, x - (itemButtons.isEmpty ? 0 : spacing))
        scrollOffset = max(minScrollOffset, min(0, scrollOffset))
        contentView.frame = CGRect(
            x: scrollOffset,
            y: 0,
            width: max(contentWidth, bounds.width),
            height: stripHeight
        )
    }

    @objc private func handlePan(_ gesture: UIPanGestureRecognizer) {
        let minOffset = minScrollOffset
        switch gesture.state {
        case .began:
            if let presentationX = contentView.layer.presentation()?.frame.origin.x {
                scrollOffset = presentationX
                contentView.frame.origin.x = presentationX
            }
            contentView.layer.removeAllAnimations()
            panStartOffset = scrollOffset

        case .changed:
            let dx = gesture.translation(in: self).x
            var target = panStartOffset + dx
            if target > 0 {
                target *= 0.35
            } else if target < minOffset {
                target = minOffset + (target - minOffset) * 0.35
            }
            scrollOffset = target
            contentView.frame.origin.x = target

        case .ended, .cancelled:
            let vx = gesture.velocity(in: self).x
            let projected = scrollOffset + vx * 0.16
            let clamped = max(minOffset, min(0, projected))
            scrollOffset = clamped
            UIView.animate(
                withDuration: 0.24,
                delay: 0,
                options: [.curveEaseOut, .allowUserInteraction, .beginFromCurrentState]
            ) {
                self.contentView.frame.origin.x = clamped
            }

        default:
            break
        }
    }
}

/// 纯 UIView 纵向展开全量候选词网格（彻底替代 UIScrollView，避免 iOS 26+ 磨砂遮挡）。
private final class CandidateDrawerView: UIView {
    struct Item {
        let title: String
        let action: () -> Void
    }

    struct Style {
        let backgroundColor: UIColor
        let textColor: UIColor
        let accentColor: UIColor
        let itemBackgroundColor: UIColor
    }

    private let contentView = UIView()
    private var itemButtons: [PaddedCustomButton] = []
    private var contentHeight: CGFloat = 0
    private var scrollOffset: CGFloat = 0
    private var panStartOffset: CGFloat = 0

    override init(frame: CGRect) {
        super.init(frame: frame)
        clipsToBounds = true
        contentView.backgroundColor = .clear
        addSubview(contentView)

        let pan = UIPanGestureRecognizer(target: self, action: #selector(handlePan(_:)))
        pan.cancelsTouchesInView = true
        addGestureRecognizer(pan)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    func update(items: [Item], style: Style) {
        backgroundColor = style.backgroundColor
        contentView.layer.removeAllAnimations()
        for btn in itemButtons {
            btn.removeFromSuperview()
        }
        itemButtons.removeAll()

        for (idx, item) in items.enumerated() {
            let btn = PaddedCustomButton(frame: .zero)
            btn.horizontalPadding = 11
            btn.verticalPadding = 6
            btn.setTitle(item.title, for: .normal)
            btn.setTitleColor(idx == 0 ? style.accentColor : style.textColor, for: .normal)
            btn.titleLabel?.font = UIFont.systemFont(
                ofSize: 16,
                weight: idx == 0 ? .semibold : .regular
            )
            btn.titleLabel?.lineBreakMode = .byTruncatingTail
            btn.backgroundColor = style.itemBackgroundColor
            btn.layer.cornerRadius = 8
            btn.addAction(UIAction { _ in
                UIDevice.current.playInputClick()
                item.action()
            }, for: .touchUpInside)
            contentView.addSubview(btn)
            itemButtons.append(btn)
        }

        scrollOffset = 0
        layoutItems()
        setNeedsLayout()
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        layoutItems()
    }

    private var minScrollOffset: CGFloat {
        min(0, bounds.height - contentHeight)
    }

    private func layoutItems() {
        let totalWidth = bounds.width > 0 ? bounds.width : 320
        let hInset: CGFloat = 6
        let topInset: CGFloat = 6
        let bottomInset: CGFloat = 10
        let hSpacing: CGFloat = 6
        let vSpacing: CGFloat = 6
        let itemHeight: CGFloat = 36
        let maxItemWidth = max(48, totalWidth - hInset * 2)

        var x = hInset
        var y = topInset
        for btn in itemButtons {
            let intrinsic = btn.intrinsicContentSize
            let w = min(maxItemWidth, max(ceil(intrinsic.width), 44))
            if x > hInset && x + w > totalWidth - hInset {
                x = hInset
                y += itemHeight + vSpacing
            }
            btn.frame = CGRect(x: x, y: y, width: w, height: itemHeight)
            x += w + hSpacing
        }

        contentHeight = itemButtons.isEmpty ? 0 : (y + itemHeight + bottomInset)
        scrollOffset = max(minScrollOffset, min(0, scrollOffset))
        contentView.frame = CGRect(
            x: 0,
            y: scrollOffset,
            width: totalWidth,
            height: max(contentHeight, bounds.height)
        )
    }

    @objc private func handlePan(_ gesture: UIPanGestureRecognizer) {
        let minOffset = minScrollOffset
        switch gesture.state {
        case .began:
            if let presentationY = contentView.layer.presentation()?.frame.origin.y {
                scrollOffset = presentationY
                contentView.frame.origin.y = presentationY
            }
            contentView.layer.removeAllAnimations()
            panStartOffset = scrollOffset

        case .changed:
            let dy = gesture.translation(in: self).y
            var target = panStartOffset + dy
            if target > 0 {
                target *= 0.35
            } else if target < minOffset {
                target = minOffset + (target - minOffset) * 0.35
            }
            scrollOffset = target
            contentView.frame.origin.y = target

        case .ended, .cancelled:
            let vy = gesture.velocity(in: self).y
            let projected = scrollOffset + vy * 0.16
            let clamped = max(minOffset, min(0, projected))
            scrollOffset = clamped
            UIView.animate(
                withDuration: 0.24,
                delay: 0,
                options: [.curveEaseOut, .allowUserInteraction, .beginFromCurrentState]
            ) {
                self.contentView.frame.origin.y = clamped
            }

        default:
            break
        }
    }
}

/// 纯 UIView 多行可滚动译文面板（不使用 UITextView / UIScrollView，彻底规避 iOS 26+ Liquid Glass 边缘裁切与单行截断）。
private final class ScrollableTextPanelView: UIView {
    var onScrollabilityChanged: ((Bool) -> Void)?

    private let contentView = UIView()
    private let textLabel = UILabel()
    private let scrollIndicator = UIView()

    private var currentText = ""
    private var currentColor: UIColor = .label
    private var contentHeight: CGFloat = 0
    private var scrollOffset: CGFloat = 0
    private var panStartOffset: CGFloat = 0

    override init(frame: CGRect) {
        super.init(frame: frame)
        clipsToBounds = true
        backgroundColor = .clear

        contentView.backgroundColor = .clear
        addSubview(contentView)

        textLabel.numberOfLines = 0
        textLabel.lineBreakMode = .byWordWrapping
        textLabel.backgroundColor = .clear
        contentView.addSubview(textLabel)

        scrollIndicator.layer.cornerRadius = 1.5
        scrollIndicator.isUserInteractionEnabled = false
        scrollIndicator.isHidden = true
        addSubview(scrollIndicator)

        let pan = UIPanGestureRecognizer(target: self, action: #selector(handlePan(_:)))
        pan.cancelsTouchesInView = true
        addGestureRecognizer(pan)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    func update(text: String, textColor: UIColor, indicatorColor: UIColor) {
        contentView.layer.removeAllAnimations()
        currentText = text
        currentColor = textColor
        scrollIndicator.backgroundColor = indicatorColor
        applyAttributedText()
        scrollOffset = 0
        layoutText()
        setNeedsLayout()
    }

    private func applyAttributedText() {
        let style = NSMutableParagraphStyle()
        style.lineSpacing = 4
        style.lineBreakMode = .byWordWrapping
        let attrs: [NSAttributedString.Key: Any] = [
            .font: UIFont.systemFont(ofSize: 15.5, weight: .regular),
            .foregroundColor: currentColor,
            .paragraphStyle: style,
        ]
        textLabel.attributedText = NSAttributedString(string: currentText, attributes: attrs)
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        layoutText()
    }

    private var minScrollOffset: CGFloat {
        min(0, bounds.height - contentHeight)
    }

    private func layoutText() {
        let totalWidth = bounds.width > 0 ? bounds.width : 300
        let hPad: CGFloat = 10
        let topPad: CGFloat = 6
        let bottomPad: CGFloat = 14
        let textWidth = max(40, totalWidth - hPad * 2 - 4)

        let measured: CGSize
        if let attr = textLabel.attributedText, attr.length > 0 {
            let rect = attr.boundingRect(
                with: CGSize(width: textWidth, height: .greatestFiniteMagnitude),
                options: [.usesLineFragmentOrigin, .usesFontLeading],
                context: nil
            )
            measured = CGSize(width: textWidth, height: ceil(rect.height))
        } else {
            measured = .zero
        }

        textLabel.frame = CGRect(x: hPad, y: topPad, width: textWidth, height: measured.height)
        contentHeight = topPad + measured.height + bottomPad
        scrollOffset = max(minScrollOffset, min(0, scrollOffset))
        contentView.frame = CGRect(
            x: 0,
            y: scrollOffset,
            width: totalWidth,
            height: max(contentHeight, bounds.height)
        )
        updateScrollIndicator()
        onScrollabilityChanged?(contentHeight > bounds.height + 2)
    }

    private func updateScrollIndicator() {
        guard bounds.height > 20, contentHeight > bounds.height + 2 else {
            scrollIndicator.isHidden = true
            return
        }
        scrollIndicator.isHidden = false
        let trackPad: CGFloat = 4
        let trackHeight = bounds.height - trackPad * 2
        let thumbHeight = max(24, trackHeight * (bounds.height / contentHeight))
        let maxTravel = max(0, trackHeight - thumbHeight)
        let progress = minScrollOffset < 0 ? min(1, max(0, scrollOffset / minScrollOffset)) : 0
        scrollIndicator.frame = CGRect(
            x: bounds.width - 5,
            y: trackPad + maxTravel * progress,
            width: 3,
            height: thumbHeight
        )
    }

    @objc private func handlePan(_ gesture: UIPanGestureRecognizer) {
        let minOffset = minScrollOffset
        switch gesture.state {
        case .began:
            if let presentationY = contentView.layer.presentation()?.frame.origin.y {
                scrollOffset = presentationY
                contentView.frame.origin.y = presentationY
            }
            contentView.layer.removeAllAnimations()
            panStartOffset = scrollOffset

        case .changed:
            let dy = gesture.translation(in: self).y
            var target = panStartOffset + dy
            if target > 0 {
                target *= 0.35
            } else if target < minOffset {
                target = minOffset + (target - minOffset) * 0.35
            }
            scrollOffset = target
            contentView.frame.origin.y = target
            updateScrollIndicator()

        case .ended, .cancelled:
            let vy = gesture.velocity(in: self).y
            let projected = scrollOffset + vy * 0.16
            let clamped = max(minOffset, min(0, projected))
            scrollOffset = clamped
            UIView.animate(
                withDuration: 0.24,
                delay: 0,
                options: [.curveEaseOut, .allowUserInteraction, .beginFromCurrentState]
            ) {
                self.contentView.frame.origin.y = clamped
                self.updateScrollIndicator()
            }

        default:
            break
        }
    }
}

/// Manggo 中英文翻译键盘（iOS Keyboard Extension）。
///
/// 核心能力：
/// 1. 与 iOS 原生输入法一致的拼音组合体验：敲击字母通过 `UITextDocumentProxy.setMarkedText` 直接在
///    焦点输入框内展示下划线拼音，顶部候选栏 100% 全宽用于候选词与右侧展开/收起箭头（`⌄`/`⌃`），
///    选中候选词即自动替换输入框中的组合拼音；同时支持英文 `UITextChecker` 纠错补全与中文语义联想。
/// 2. 任意 App 输入框内连按三次空格即原地翻译当前行（支持中→英与英→中双向自动识别，多通道预热 + 并发竞速）。
/// 3. 任意 App 复制文本后即时感知（轻量 `changeCount` 轮询 + 宿主前后台通知，绝不触发无端粘贴弹窗），
///    点击翻译后以纯 UIView 多行可滚动译文面板完整展示全部译文，支持一键「填入 / 复制 / ×」。
/// 4. 顶栏内置「画中画」快捷入口，一键唤起 Manggo Pro 画中画悬浮翻译小窗。
final class KeyboardViewController: UIInputViewController {

    // MARK: - 尺寸与配色

    private enum Metrics {
        static let topPadding: CGFloat = 4
        static let bottomPadding: CGFloat = 6
        static let topBarHeight: CGFloat = 42
        static let keyHeight: CGFloat = 44
        static let rowSpacing: CGFloat = 6
        static let sidePadding: CGFloat = 4
        static let corner: CGFloat = 8
        static let modeKeyWidth: CGFloat = 44
        static let globeKeyWidth: CGFloat = 40
        static let enterKeyWidth: CGFloat = 52
        static var totalHeight: CGFloat {
            topPadding + topBarHeight + rowSpacing + (keyHeight * 3 + rowSpacing * 2) + rowSpacing + keyHeight + bottomPadding
        }
    }

    private struct ThemeColors {
        let background: UIColor
        let key: UIColor
        let keyPressed: UIColor
        let label: UIColor
        let secondaryLabel: UIColor
        let accentLabel: UIColor
        let pillBackground: UIColor
        let firstCandidatePill: UIColor
        let panelBackground: UIColor
        let divider: UIColor
        let shiftActiveKey: UIColor
        let shiftActiveLabel: UIColor

        static let light = ThemeColors(
            background: UIColor(red: 0.918, green: 0.918, blue: 0.937, alpha: 1), // #EAEAEF
            key: .white,
            keyPressed: UIColor(red: 0.925, green: 0.925, blue: 0.933, alpha: 1),
            label: UIColor(red: 0.090, green: 0.090, blue: 0.090, alpha: 1), // #171717
            secondaryLabel: UIColor(red: 0.322, green: 0.322, blue: 0.322, alpha: 1), // #525252
            accentLabel: UIColor(red: 0.784, green: 0.294, blue: 0.035, alpha: 1), // #C84B09 Ripe Mango
            pillBackground: UIColor(red: 1, green: 1, blue: 1, alpha: 0.96),
            firstCandidatePill: UIColor(red: 0.784, green: 0.294, blue: 0.035, alpha: 0.10),
            panelBackground: UIColor(red: 1.0, green: 1.0, blue: 1.0, alpha: 0.99),
            divider: UIColor(red: 0.090, green: 0.090, blue: 0.090, alpha: 0.09),
            shiftActiveKey: UIColor(red: 0.090, green: 0.090, blue: 0.090, alpha: 1),
            shiftActiveLabel: .white
        )

        static let dark = ThemeColors(
            background: UIColor(red: 0.078, green: 0.078, blue: 0.086, alpha: 0.98), // #141416 Pure Graphite
            key: UIColor(red: 0.196, green: 0.196, blue: 0.220, alpha: 1), // #323238
            keyPressed: UIColor(red: 0.267, green: 0.267, blue: 0.294, alpha: 1),
            label: UIColor(red: 0.929, green: 0.929, blue: 0.925, alpha: 1), // #EDEDEC
            secondaryLabel: UIColor(red: 0.639, green: 0.639, blue: 0.659, alpha: 1), // #A3A3A8
            accentLabel: UIColor(red: 0.910, green: 0.420, blue: 0.145, alpha: 1), // #E86B25 Ripe Mango Dark
            pillBackground: UIColor(red: 0.149, green: 0.149, blue: 0.165, alpha: 1), // #26262A
            firstCandidatePill: UIColor(red: 0.910, green: 0.420, blue: 0.145, alpha: 0.16),
            panelBackground: UIColor(red: 0.102, green: 0.102, blue: 0.114, alpha: 0.99), // #1A1A1D
            divider: UIColor(red: 0.929, green: 0.929, blue: 0.925, alpha: 0.10),
            shiftActiveKey: UIColor(red: 0.929, green: 0.929, blue: 0.925, alpha: 1),
            shiftActiveLabel: UIColor(red: 0.078, green: 0.078, blue: 0.086, alpha: 1)
        )
    }

    private enum InputMode: String {
        case zh
        case en
    }

    private enum TopBarState {
        case idle
        case composing
        case predicting([String])
        case enSuggestions(word: String, items: [String])
        case clipboardPrompt(hint: String?)
        case clipboardTranslating
        case clipboardResult(String)
    }

    private var isDarkAppearance: Bool {
        switch textDocumentProxy.keyboardAppearance {
        case .dark:
            return true
        case .light:
            return false
        default:
            return traitCollection.userInterfaceStyle == .dark
        }
    }

    private var activeTheme: ThemeColors {
        isDarkAppearance ? .dark : .light
    }

    // MARK: - 状态

    private static let statusIdle = "空格 ×3 翻译"
    private static let spaceWindow: TimeInterval = 1.5
    private static let modePrefKey = "manggo_keyboard_input_mode"
    private static let handledPasteboardKey = "manggo_keyboard_handled_pb_count"
    private static let pipLaunchURLString = "manggopro://pip/start"

    private var inputMode: InputMode = .zh
    private var isSymbolsMode = false
    private var isShiftOn = false
    private var spaceTaps = 0
    private var isTranslating = false
    private var translateToken = 0

    // 中文拼音组合态（直接通过 setMarkedText 展示在焦点输入框内）& 英文拼写检查
    private var composingPinyin = ""
    private var currentMarkedText = ""
    private var lastLocalTextEditTime: Date = .distantPast
    private var currentCandidates: [PinyinCandidate] = []
    private var pinyinQueryToken = 0
    private var cloudPinyinWorkItem: DispatchWorkItem?
    private let textChecker = UITextChecker()

    // 剪贴板翻译状态（轻量轮询 + 跨进程变化实时感知）
    private var topBarState: TopBarState = .idle
    private var clipboardResultText: String?
    private var activeClipboardResultChangeCount: Int?
    private var statusMessage: String = KeyboardViewController.statusIdle
    private var pasteboardObserver: NSObjectProtocol?
    private var hostActiveObserver: NSObjectProtocol?
    private var hostForegroundObserver: NSObjectProtocol?
    private var pasteboardPollTimer: Timer?

    // MARK: - UI 引用

    private var topBarContainer: UIView!
    private var topBarDivider: UIView!
    private var idleRowView: UIStackView!
    private var idleStatusLabel: UILabel!
    private var pipLaunchButton: PipLaunchButton!
    private var quickPunctButtons: [PaddedCustomButton] = []

    // 单行全宽候选条 + 右侧上下居中展开/收起箭头（不再在顶栏占位显示拼音字母）
    private var candidateBarRow: UIStackView!
    private var candidateStripView: CandidateStripView!
    private var candidateExpandDivider: UIView!
    private var candidateExpandBtn: CandidateExpandButton!

    // 候选词展开网格面板（点 ⌄ 展开全部同音词与单字，纯 UIView 避免 iOS 26+ 磨砂遮挡）
    private var isCandidateGridExpanded = false
    private var candidateGridOverlay: UIView!
    private var candidateDrawerView: CandidateDrawerView!

    // 剪贴板单行询问条
    private var clipboardBarView: UIStackView!
    private var clipboardPromptLabel: UILabel!
    private var clipboardPrimaryBtn: PaddedCustomButton!
    private var clipboardCloseBtn: PaddedCustomButton!

    // 剪贴板多行可滚动译文面板（纯 UIView + UIPanGestureRecognizer，完整显示多行长译文）
    private var clipboardResultOverlay: UIView!
    private var clipboardResultTitleLabel: UILabel!
    private var clipboardResultScrollPanel: ScrollableTextPanelView!
    private var clipboardInsertBtn: PaddedCustomButton!
    private var clipboardCopyBtn: PaddedCustomButton!
    private var clipboardDismissBtn: PaddedCustomButton!

    // 按键放大预览气泡（对称圆角正方形，四边完整闭合）
    private var keyPopupView: UIView!
    private var keyPopupLabel: UILabel!

    private var letterRowsContainer: UIStackView!
    private var symbolRowsContainer: UIStackView!

    private var spaceButton: UIButton?
    private var shiftButton: UIButton?
    private var symbolsToggleButton: UIButton?
    private var langToggleButton: UIButton?
    private var letterButtons: [(button: UIButton, letter: String)] = []
    private var symbolButtons: [(button: UIButton, zhSymbol: String, enSymbol: String)] = []
    private var allKeyButtons: [UIButton] = []
    private var resetTapsWorkItem: DispatchWorkItem?

    // MARK: - 生命周期

    override func loadView() {
        view = ManggoKeyboardRootView()
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        if let saved = UserDefaults.standard.string(forKey: Self.modePrefKey),
           let parsed = InputMode(rawValue: saved) {
            inputMode = parsed
        }
        buildKeyboard()
        applyTheme()
        refreshModeUI()
        observePasteboardAndLifecycle()
        // 后台预热拼音词库与翻译连接池，减少首次输入与三连空格延迟
        PinyinEngine.shared.warmUp()
        if hasFullAccess {
            KeyboardTranslator.warmUp()
        }
    }

    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        spaceTaps = 0
        isTranslating = false
        clearComposing(clearMarked: false)
        setStatus(Self.statusIdle)
        applyTheme()
        refreshModeUI()
        if hasFullAccess {
            KeyboardTranslator.warmUp()
        }
        checkPasteboardForNewContent()
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        startPasteboardMonitor()
        checkPasteboardForNewContent()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.18) { [weak self] in
            self?.checkPasteboardForNewContent()
        }
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        stopPasteboardMonitor()
        hideKeyPopup()
        if !currentMarkedText.isEmpty {
            currentMarkedText = ""
            textDocumentProxy.unmarkText()
        }
        clearComposing(clearMarked: false)
    }

    override func textDidChange(_ textInput: UITextInput?) {
        super.textDidChange(textInput)
        // 若宿主输入框被外部清空/发送（非本键盘刚刚的编辑），自动收起残留拼音候选态
        if !composingPinyin.isEmpty,
           Date().timeIntervalSince(lastLocalTextEditTime) > 0.35,
           (textDocumentProxy.documentContextBeforeInput ?? "").isEmpty {
            currentMarkedText = ""
            clearComposing(clearMarked: false)
        }
        applyTheme()
        checkPasteboardForNewContent()
    }

    override func selectionDidChange(_ textInput: UITextInput?) {
        super.selectionDidChange(textInput)
        checkPasteboardForNewContent()
    }

    override func traitCollectionDidChange(_ previousTraitCollection: UITraitCollection?) {
        super.traitCollectionDidChange(previousTraitCollection)
        if previousTraitCollection?.userInterfaceStyle != traitCollection.userInterfaceStyle {
            applyTheme()
        }
    }

    deinit {
        resetTapsWorkItem?.cancel()
        cloudPinyinWorkItem?.cancel()
        stopPasteboardMonitor()
        translateToken += 1
        for obs in [pasteboardObserver, hostActiveObserver, hostForegroundObserver].compactMap({ $0 }) {
            NotificationCenter.default.removeObserver(obs)
        }
    }

    // MARK: - 键盘整体布局

    private func buildKeyboard() {
        view.backgroundColor = activeTheme.background

        let root = UIStackView()
        root.axis = .vertical
        root.spacing = Metrics.rowSpacing
        root.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(root)

        NSLayoutConstraint.activate([
            root.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: Metrics.sidePadding),
            root.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -Metrics.sidePadding),
            root.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: Metrics.topPadding),
        ])

        let height = view.heightAnchor.constraint(equalToConstant: Metrics.totalHeight)
        height.priority = UILayoutPriority(999)
        height.isActive = true

        buildTopBar(into: root)

        letterRowsContainer = UIStackView()
        letterRowsContainer.axis = .vertical
        letterRowsContainer.spacing = Metrics.rowSpacing
        addLetterRow(letterRowsContainer, letters: Array("qwertyuiop").map(String.init), inset: 0)
        addLetterRow(letterRowsContainer, letters: Array("asdfghjkl").map(String.init), inset: 12)
        addLetterBottomRow(letterRowsContainer, letters: Array("zxcvbnm").map(String.init))
        root.addArrangedSubview(letterRowsContainer)

        symbolRowsContainer = UIStackView()
        symbolRowsContainer.axis = .vertical
        symbolRowsContainer.spacing = Metrics.rowSpacing
        addSymbolRow(symbolRowsContainer, pairs: [("1","1"),("2","2"),("3","3"),("4","4"),("5","5"),("6","6"),("7","7"),("8","8"),("9","9"),("0","0")])
        addSymbolRow(symbolRowsContainer, pairs: [("，",","),("。","."),("？","?"),("！","!"),("：",":"),("；",";"),("“","\""),("”","'"),("（","("),("）",")")])
        addSymbolBottomRow(symbolRowsContainer, pairs: [("-","-"),("/","/"),("@","@"),("#","#"),("%","%"),("&","&"),("+","+"),("=","=")])
        symbolRowsContainer.isHidden = true
        root.addArrangedSubview(symbolRowsContainer)

        addFunctionRow(root)

        buildCandidateGridOverlay()
        buildClipboardResultOverlay()
        buildKeyPopupView()
    }

    // MARK: - 顶部功能栏（全宽候选词条 + 展开箭头 / 剪贴板询问 / 状态与画中画及快捷标点）

    private func buildTopBar(into parent: UIStackView) {
        topBarContainer = UIView()
        topBarContainer.translatesAutoresizingMaskIntoConstraints = false
        topBarContainer.heightAnchor.constraint(equalToConstant: Metrics.topBarHeight).isActive = true

        topBarDivider = UIView()
        topBarDivider.translatesAutoresizingMaskIntoConstraints = false
        topBarContainer.addSubview(topBarDivider)
        NSLayoutConstraint.activate([
            topBarDivider.leadingAnchor.constraint(equalTo: topBarContainer.leadingAnchor),
            topBarDivider.trailingAnchor.constraint(equalTo: topBarContainer.trailingAnchor),
            topBarDivider.bottomAnchor.constraint(equalTo: topBarContainer.bottomAnchor),
            topBarDivider.heightAnchor.constraint(equalToConstant: 0.5),
        ])

        // 1. 空闲态栏：左侧状态提示 + 画中画一键启动按钮 + 右侧快捷标点
        idleRowView = UIStackView()
        idleRowView.axis = .horizontal
        idleRowView.alignment = .center
        idleRowView.spacing = 6
        idleRowView.translatesAutoresizingMaskIntoConstraints = false
        topBarContainer.addSubview(idleRowView)
        NSLayoutConstraint.activate([
            idleRowView.leadingAnchor.constraint(equalTo: topBarContainer.leadingAnchor, constant: 6),
            idleRowView.trailingAnchor.constraint(equalTo: topBarContainer.trailingAnchor, constant: -4),
            idleRowView.topAnchor.constraint(equalTo: topBarContainer.topAnchor),
            idleRowView.bottomAnchor.constraint(equalTo: topBarContainer.bottomAnchor, constant: -1),
        ])

        idleStatusLabel = UILabel()
        idleStatusLabel.font = UIFont.systemFont(ofSize: 12.5, weight: .medium)
        idleStatusLabel.text = Self.statusIdle
        idleStatusLabel.lineBreakMode = .byTruncatingTail
        idleStatusLabel.setContentHuggingPriority(.defaultLow, for: .horizontal)
        idleStatusLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        idleRowView.addArrangedSubview(idleStatusLabel)

        pipLaunchButton = PipLaunchButton(frame: .zero)
        pipLaunchButton.layer.cornerRadius = 7
        pipLaunchButton.translatesAutoresizingMaskIntoConstraints = false
        pipLaunchButton.widthAnchor.constraint(equalToConstant: 34).isActive = true
        pipLaunchButton.heightAnchor.constraint(equalToConstant: 30).isActive = true
        pipLaunchButton.setContentHuggingPriority(.required, for: .horizontal)
        pipLaunchButton.setContentCompressionResistancePriority(.required, for: .horizontal)
        pipLaunchButton.addAction(UIAction { [weak self] _ in
            UIDevice.current.playInputClick()
            self?.launchPipTranslator()
        }, for: .touchUpInside)
        idleRowView.addArrangedSubview(pipLaunchButton)

        for idx in 0..<3 {
            let btn = PaddedCustomButton(frame: .zero)
            btn.horizontalPadding = 0
            btn.verticalPadding = 0
            btn.titleLabel?.font = UIFont.systemFont(ofSize: 15.5, weight: .medium)
            btn.layer.cornerRadius = 7
            btn.translatesAutoresizingMaskIntoConstraints = false
            btn.widthAnchor.constraint(equalToConstant: 32).isActive = true
            btn.heightAnchor.constraint(equalToConstant: 30).isActive = true
            btn.addAction(UIAction { [weak self] _ in
                UIDevice.current.playInputClick()
                self?.onQuickPunctuation(index: idx)
            }, for: .touchUpInside)
            quickPunctButtons.append(btn)
            idleRowView.addArrangedSubview(btn)
        }

        // 2. 候选词栏（全宽候选滑动条 + 垂直分隔线 + 右侧上下居中展开/收起箭头）
        candidateBarRow = UIStackView()
        candidateBarRow.axis = .horizontal
        candidateBarRow.alignment = .center
        candidateBarRow.spacing = 4
        candidateBarRow.translatesAutoresizingMaskIntoConstraints = false
        candidateBarRow.isHidden = true
        topBarContainer.addSubview(candidateBarRow)
        NSLayoutConstraint.activate([
            candidateBarRow.leadingAnchor.constraint(equalTo: topBarContainer.leadingAnchor, constant: 4),
            candidateBarRow.trailingAnchor.constraint(equalTo: topBarContainer.trailingAnchor, constant: -4),
            candidateBarRow.topAnchor.constraint(equalTo: topBarContainer.topAnchor),
            candidateBarRow.bottomAnchor.constraint(equalTo: topBarContainer.bottomAnchor, constant: -1),
        ])

        candidateStripView = CandidateStripView()
        candidateStripView.translatesAutoresizingMaskIntoConstraints = false
        candidateStripView.heightAnchor.constraint(equalToConstant: 34).isActive = true
        candidateStripView.setContentHuggingPriority(.defaultLow, for: .horizontal)
        candidateStripView.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        candidateBarRow.addArrangedSubview(candidateStripView)

        candidateExpandDivider = UIView()
        candidateExpandDivider.translatesAutoresizingMaskIntoConstraints = false
        candidateExpandDivider.widthAnchor.constraint(equalToConstant: 0.5).isActive = true
        candidateExpandDivider.heightAnchor.constraint(equalToConstant: 18).isActive = true
        candidateBarRow.addArrangedSubview(candidateExpandDivider)

        candidateExpandBtn = CandidateExpandButton(frame: .zero)
        candidateExpandBtn.layer.cornerRadius = 7
        candidateExpandBtn.translatesAutoresizingMaskIntoConstraints = false
        candidateExpandBtn.widthAnchor.constraint(equalToConstant: 34).isActive = true
        candidateExpandBtn.heightAnchor.constraint(equalToConstant: 34).isActive = true
        candidateExpandBtn.setContentHuggingPriority(.required, for: .horizontal)
        candidateExpandBtn.setContentCompressionResistancePriority(.required, for: .horizontal)
        candidateExpandBtn.addAction(UIAction { [weak self] _ in
            UIDevice.current.playInputClick()
            self?.toggleCandidateGrid()
        }, for: .touchUpInside)
        candidateBarRow.addArrangedSubview(candidateExpandBtn)

        // 3. 剪贴板单行询问 / 翻译中栏
        clipboardBarView = UIStackView()
        clipboardBarView.axis = .horizontal
        clipboardBarView.alignment = .center
        clipboardBarView.spacing = 6
        clipboardBarView.translatesAutoresizingMaskIntoConstraints = false
        clipboardBarView.isHidden = true
        topBarContainer.addSubview(clipboardBarView)
        NSLayoutConstraint.activate([
            clipboardBarView.leadingAnchor.constraint(equalTo: topBarContainer.leadingAnchor, constant: 6),
            clipboardBarView.trailingAnchor.constraint(equalTo: topBarContainer.trailingAnchor, constant: -4),
            clipboardBarView.topAnchor.constraint(equalTo: topBarContainer.topAnchor),
            clipboardBarView.bottomAnchor.constraint(equalTo: topBarContainer.bottomAnchor, constant: -1),
        ])

        clipboardPromptLabel = UILabel()
        clipboardPromptLabel.font = UIFont.systemFont(ofSize: 13, weight: .medium)
        clipboardPromptLabel.lineBreakMode = .byTruncatingTail
        clipboardPromptLabel.setContentHuggingPriority(.defaultLow, for: .horizontal)
        clipboardPromptLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        clipboardBarView.addArrangedSubview(clipboardPromptLabel)

        clipboardPrimaryBtn = makeTopBarButton(title: "翻译") { [weak self] in
            self?.translateClipboardContent()
        }
        clipboardBarView.addArrangedSubview(clipboardPrimaryBtn)

        clipboardCloseBtn = makeTopBarButton(title: "×") { [weak self] in
            self?.dismissClipboardBar()
        }
        clipboardCloseBtn.horizontalPadding = 0
        clipboardCloseBtn.widthAnchor.constraint(equalToConstant: 30).isActive = true
        clipboardBarView.addArrangedSubview(clipboardCloseBtn)

        parent.addArrangedSubview(topBarContainer)
    }

    /// 候选词展开网格面板：点顶部栏右侧 ⌄ 时覆盖按键区，分行纵向滚动展示全部同音词与单字。
    private func buildCandidateGridOverlay() {
        candidateGridOverlay = UIView()
        candidateGridOverlay.translatesAutoresizingMaskIntoConstraints = false
        candidateGridOverlay.isHidden = true
        candidateGridOverlay.clipsToBounds = true
        view.addSubview(candidateGridOverlay)

        NSLayoutConstraint.activate([
            candidateGridOverlay.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            candidateGridOverlay.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            candidateGridOverlay.topAnchor.constraint(equalTo: topBarContainer.bottomAnchor, constant: 1),
            candidateGridOverlay.bottomAnchor.constraint(equalTo: view.bottomAnchor),
        ])

        candidateDrawerView = CandidateDrawerView()
        candidateDrawerView.translatesAutoresizingMaskIntoConstraints = false
        candidateGridOverlay.addSubview(candidateDrawerView)

        NSLayoutConstraint.activate([
            candidateDrawerView.leadingAnchor.constraint(equalTo: candidateGridOverlay.leadingAnchor),
            candidateDrawerView.trailingAnchor.constraint(equalTo: candidateGridOverlay.trailingAnchor),
            candidateDrawerView.topAnchor.constraint(equalTo: candidateGridOverlay.topAnchor),
            candidateDrawerView.bottomAnchor.constraint(equalTo: candidateGridOverlay.bottomAnchor),
        ])
    }

    private func toggleCandidateGrid() {
        setCandidateGridExpanded(!isCandidateGridExpanded)
    }

    private func setCandidateGridExpanded(_ expanded: Bool) {
        isCandidateGridExpanded = expanded
        candidateExpandBtn?.isExpanded = expanded
        candidateStripView?.alpha = expanded ? 0 : 1
        candidateStripView?.isUserInteractionEnabled = !expanded
        candidateGridOverlay?.isHidden = !expanded
        if expanded {
            rebuildCandidateGrid()
            view.bringSubviewToFront(candidateGridOverlay)
        }
    }

    /// 剪贴板翻译多行可滚动译文面板：覆盖整个键盘区域，完整展示多行长译文，上下滑动不截断。
    private func buildClipboardResultOverlay() {
        clipboardResultOverlay = UIView()
        clipboardResultOverlay.translatesAutoresizingMaskIntoConstraints = false
        clipboardResultOverlay.layer.cornerRadius = 12
        clipboardResultOverlay.layer.borderWidth = 1
        clipboardResultOverlay.clipsToBounds = true
        clipboardResultOverlay.isHidden = true
        view.addSubview(clipboardResultOverlay)

        NSLayoutConstraint.activate([
            clipboardResultOverlay.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 6),
            clipboardResultOverlay.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -6),
            clipboardResultOverlay.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor, constant: 4),
            clipboardResultOverlay.bottomAnchor.constraint(equalTo: view.bottomAnchor, constant: -6),
        ])

        let header = UIStackView()
        header.axis = .horizontal
        header.alignment = .center
        header.spacing = 6
        header.translatesAutoresizingMaskIntoConstraints = false
        clipboardResultOverlay.addSubview(header)

        clipboardResultTitleLabel = UILabel()
        clipboardResultTitleLabel.text = "剪贴板译文"
        clipboardResultTitleLabel.font = UIFont.systemFont(ofSize: 12.5, weight: .semibold)
        clipboardResultTitleLabel.lineBreakMode = .byTruncatingTail
        clipboardResultTitleLabel.setContentHuggingPriority(.defaultLow, for: .horizontal)
        clipboardResultTitleLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        header.addArrangedSubview(clipboardResultTitleLabel)

        clipboardInsertBtn = makeTopBarButton(title: "填入") { [weak self] in
            self?.onInsertClipboardTranslation()
        }
        header.addArrangedSubview(clipboardInsertBtn)

        clipboardCopyBtn = makeTopBarButton(title: "复制") { [weak self] in
            self?.onCopyClipboardTranslation()
        }
        header.addArrangedSubview(clipboardCopyBtn)

        clipboardDismissBtn = makeTopBarButton(title: "×") { [weak self] in
            self?.dismissClipboardBar()
        }
        clipboardDismissBtn.horizontalPadding = 0
        clipboardDismissBtn.widthAnchor.constraint(equalToConstant: 30).isActive = true
        header.addArrangedSubview(clipboardDismissBtn)

        let headerDivider = UIView()
        headerDivider.translatesAutoresizingMaskIntoConstraints = false
        headerDivider.tag = 2001
        clipboardResultOverlay.addSubview(headerDivider)

        clipboardResultScrollPanel = ScrollableTextPanelView()
        clipboardResultScrollPanel.translatesAutoresizingMaskIntoConstraints = false
        clipboardResultScrollPanel.onScrollabilityChanged = { [weak self] scrollable in
            self?.clipboardResultTitleLabel?.text = scrollable ? "剪贴板译文（上下滑动查看全部）" : "剪贴板译文"
        }
        clipboardResultOverlay.addSubview(clipboardResultScrollPanel)

        NSLayoutConstraint.activate([
            header.leadingAnchor.constraint(equalTo: clipboardResultOverlay.leadingAnchor, constant: 10),
            header.trailingAnchor.constraint(equalTo: clipboardResultOverlay.trailingAnchor, constant: -8),
            header.topAnchor.constraint(equalTo: clipboardResultOverlay.topAnchor, constant: 8),
            header.heightAnchor.constraint(equalToConstant: 30),

            headerDivider.leadingAnchor.constraint(equalTo: clipboardResultOverlay.leadingAnchor, constant: 8),
            headerDivider.trailingAnchor.constraint(equalTo: clipboardResultOverlay.trailingAnchor, constant: -8),
            headerDivider.topAnchor.constraint(equalTo: header.bottomAnchor, constant: 6),
            headerDivider.heightAnchor.constraint(equalToConstant: 0.5),

            clipboardResultScrollPanel.leadingAnchor.constraint(equalTo: clipboardResultOverlay.leadingAnchor, constant: 2),
            clipboardResultScrollPanel.trailingAnchor.constraint(equalTo: clipboardResultOverlay.trailingAnchor, constant: -2),
            clipboardResultScrollPanel.topAnchor.constraint(equalTo: headerDivider.bottomAnchor, constant: 2),
            clipboardResultScrollPanel.bottomAnchor.constraint(equalTo: clipboardResultOverlay.bottomAnchor, constant: -4),
        ])
    }

    /// 对称圆角正方形按键放大预览卡片：按下字母/符号键时在手指正上方显示清晰放大字符。
    private func buildKeyPopupView() {
        keyPopupView = UIView(frame: CGRect(x: 0, y: 0, width: 48, height: 48))
        keyPopupView.layer.cornerRadius = 10
        keyPopupView.layer.borderWidth = 0.5
        keyPopupView.layer.shadowColor = UIColor.black.cgColor
        keyPopupView.layer.shadowOpacity = 0.22
        keyPopupView.layer.shadowRadius = 7
        keyPopupView.layer.shadowOffset = CGSize(width: 0, height: 3)
        keyPopupView.isUserInteractionEnabled = false
        keyPopupView.isHidden = true

        keyPopupLabel = UILabel(frame: keyPopupView.bounds)
        keyPopupLabel.textAlignment = .center
        keyPopupLabel.font = UIFont.systemFont(ofSize: 27, weight: .medium)
        keyPopupLabel.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        keyPopupView.addSubview(keyPopupLabel)

        view.addSubview(keyPopupView)
    }

    private func showKeyPopup(for button: UIButton) {
        guard let title = button.title(for: .normal), !title.isEmpty else { return }
        let frameInView = button.convert(button.bounds, to: view)
        let popupSize: CGFloat = 48
        let popupW: CGFloat = max(popupSize, ceil(frameInView.width * 1.2))
        let popupH: CGFloat = popupSize
        let rawX = frameInView.midX - popupW / 2
        let clampedX = min(max(4, rawX), max(4, view.bounds.width - popupW - 4))
        let popupY = max(2, frameInView.minY - popupH - 6)

        keyPopupView.frame = CGRect(x: clampedX, y: popupY, width: popupW, height: popupH)
        keyPopupView.backgroundColor = activeTheme.key
        keyPopupView.layer.borderColor = (isDarkAppearance ? UIColor(white: 1, alpha: 0.16) : UIColor(white: 0, alpha: 0.12)).cgColor
        keyPopupView.layer.shadowPath = UIBezierPath(roundedRect: keyPopupView.bounds, cornerRadius: 10).cgPath
        keyPopupLabel.textColor = activeTheme.label
        keyPopupLabel.text = title
        view.bringSubviewToFront(keyPopupView)
        keyPopupView.isHidden = false
    }

    private func hideKeyPopup() {
        keyPopupView?.isHidden = true
    }

    private func makeTopBarButton(title: String, action: @escaping () -> Void) -> PaddedCustomButton {
        let btn = PaddedCustomButton(frame: .zero)
        btn.horizontalPadding = 10
        btn.verticalPadding = 4
        btn.setTitle(title, for: .normal)
        btn.titleLabel?.font = UIFont.systemFont(ofSize: 12.5, weight: .semibold)
        btn.layer.cornerRadius = 6
        btn.translatesAutoresizingMaskIntoConstraints = false
        btn.heightAnchor.constraint(equalToConstant: 28).isActive = true
        btn.setContentHuggingPriority(.required, for: .horizontal)
        btn.setContentCompressionResistancePriority(.required, for: .horizontal)
        btn.addAction(UIAction { _ in
            UIDevice.current.playInputClick()
            action()
        }, for: .touchUpInside)
        return btn
    }

    // MARK: - 按键构建（统一中性键帽色 + 放大预览气泡 + 点击音效）

    private func makeKeyButton(title: String, fontSize: CGFloat, showPopup: Bool = false) -> UIButton {
        let theme = activeTheme
        let button = UIButton(type: .custom)
        button.setTitle(title, for: .normal)
        button.setTitleColor(theme.label, for: .normal)
        button.titleLabel?.font = UIFont.systemFont(ofSize: fontSize)
        button.titleLabel?.adjustsFontSizeToFitWidth = true
        button.titleLabel?.minimumScaleFactor = 0.65
        button.backgroundColor = theme.key
        button.layer.cornerRadius = Metrics.corner
        button.translatesAutoresizingMaskIntoConstraints = false
        button.heightAnchor.constraint(equalToConstant: Metrics.keyHeight).isActive = true

        button.addAction(UIAction { [weak self, weak button] _ in
            guard let self = self, let btn = button else { return }
            UIDevice.current.playInputClick()
            if btn !== self.shiftButton || !self.isShiftOn {
                btn.backgroundColor = self.activeTheme.keyPressed
            }
            if showPopup {
                self.showKeyPopup(for: btn)
            }
        }, for: .touchDown)

        let restore: (UIAction) -> Void = { [weak self, weak button] _ in
            guard let self = self, let btn = button else { return }
            if showPopup {
                self.hideKeyPopup()
            }
            if btn === self.shiftButton {
                self.updateShiftAppearance()
            } else {
                btn.backgroundColor = self.activeTheme.key
            }
        }
        button.addAction(UIAction(handler: restore), for: .touchUpInside)
        button.addAction(UIAction(handler: restore), for: .touchUpOutside)
        button.addAction(UIAction(handler: restore), for: .touchCancel)
        allKeyButtons.append(button)
        return button
    }

    private func addLetterRow(_ parent: UIStackView, letters: [String], inset: CGFloat) {
        let row = UIStackView()
        row.axis = .horizontal
        row.spacing = Metrics.rowSpacing
        row.distribution = .fillEqually
        row.translatesAutoresizingMaskIntoConstraints = false
        row.isLayoutMarginsRelativeArrangement = inset > 0
        if inset > 0 {
            row.layoutMargins = UIEdgeInsets(top: 0, left: inset, bottom: 0, right: inset)
        }
        for letter in letters {
            let button = makeKeyButton(title: letter, fontSize: 20, showPopup: true)
            letterButtons.append((button, letter))
            button.addAction(UIAction { [weak self] _ in
                self?.onLetter(letter)
            }, for: .touchUpInside)
            row.addArrangedSubview(button)
        }
        parent.addArrangedSubview(row)
    }

    private func addLetterBottomRow(_ parent: UIStackView, letters: [String]) {
        let row = UIStackView()
        row.axis = .horizontal
        row.spacing = Metrics.rowSpacing
        row.distribution = .fillEqually
        row.translatesAutoresizingMaskIntoConstraints = false

        let shift = makeKeyButton(title: "⇧", fontSize: 18)
        shift.addAction(UIAction { [weak self] _ in
            self?.toggleShift()
        }, for: .touchUpInside)
        shiftButton = shift
        row.addArrangedSubview(shift)

        for letter in letters {
            let button = makeKeyButton(title: letter, fontSize: 20, showPopup: true)
            letterButtons.append((button, letter))
            button.addAction(UIAction { [weak self] _ in
                self?.onLetter(letter)
            }, for: .touchUpInside)
            row.addArrangedSubview(button)
        }

        let delete = makeKeyButton(title: "⌫", fontSize: 18)
        delete.addAction(UIAction { [weak self] _ in
            self?.onDeleteBackward()
        }, for: .touchUpInside)
        row.addArrangedSubview(delete)

        parent.addArrangedSubview(row)
    }

    private func addSymbolRow(_ parent: UIStackView, pairs: [(String, String)]) {
        let row = UIStackView()
        row.axis = .horizontal
        row.spacing = Metrics.rowSpacing
        row.distribution = .fillEqually
        row.translatesAutoresizingMaskIntoConstraints = false
        for (zhSym, enSym) in pairs {
            let btn = makeKeyButton(title: zhSym, fontSize: 18, showPopup: true)
            symbolButtons.append((btn, zhSym, enSym))
            btn.addAction(UIAction { [weak self] _ in
                guard let self = self else { return }
                self.onSymbol(self.inputMode == .zh ? zhSym : enSym)
            }, for: .touchUpInside)
            row.addArrangedSubview(btn)
        }
        parent.addArrangedSubview(row)
    }

    private func addSymbolBottomRow(_ parent: UIStackView, pairs: [(String, String)]) {
        let row = UIStackView()
        row.axis = .horizontal
        row.spacing = Metrics.rowSpacing
        row.distribution = .fillEqually
        row.translatesAutoresizingMaskIntoConstraints = false
        for (zhSym, enSym) in pairs {
            let btn = makeKeyButton(title: zhSym, fontSize: 18, showPopup: true)
            symbolButtons.append((btn, zhSym, enSym))
            btn.addAction(UIAction { [weak self] _ in
                guard let self = self else { return }
                self.onSymbol(self.inputMode == .zh ? zhSym : enSym)
            }, for: .touchUpInside)
            row.addArrangedSubview(btn)
        }
        let delete = makeKeyButton(title: "⌫", fontSize: 18)
        delete.addAction(UIAction { [weak self] _ in
            self?.onDeleteBackward()
        }, for: .touchUpInside)
        row.addArrangedSubview(delete)
        parent.addArrangedSubview(row)
    }

    private func addFunctionRow(_ parent: UIStackView) {
        let row = UIStackView()
        row.axis = .horizontal
        row.spacing = Metrics.rowSpacing
        row.distribution = .fill
        row.translatesAutoresizingMaskIntoConstraints = false

        let symBtn = makeKeyButton(title: "123", fontSize: 14)
        symBtn.widthAnchor.constraint(equalToConstant: Metrics.modeKeyWidth).isActive = true
        symBtn.addAction(UIAction { [weak self] _ in
            self?.toggleSymbolsMode()
        }, for: .touchUpInside)
        symbolsToggleButton = symBtn
        row.addArrangedSubview(symBtn)

        let globe = makeKeyButton(title: "🌐", fontSize: 16)
        globe.widthAnchor.constraint(equalToConstant: Metrics.globeKeyWidth).isActive = true
        globe.addAction(UIAction { [weak self] _ in
            self?.advanceToNextInputMode()
        }, for: .touchUpInside)
        row.addArrangedSubview(globe)

        let langBtn = makeKeyButton(title: "中", fontSize: 14)
        langBtn.widthAnchor.constraint(equalToConstant: Metrics.modeKeyWidth).isActive = true
        langBtn.addAction(UIAction { [weak self] _ in
            self?.toggleInputMode()
        }, for: .touchUpInside)
        langToggleButton = langBtn
        row.addArrangedSubview(langBtn)

        let space = makeKeyButton(title: "空格", fontSize: 14)
        space.setContentHuggingPriority(.defaultLow, for: .horizontal)
        space.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        space.addAction(UIAction { [weak self] _ in
            self?.onSpace()
        }, for: .touchUpInside)
        spaceButton = space
        row.addArrangedSubview(space)

        let enter = makeKeyButton(title: "↵", fontSize: 18)
        enter.widthAnchor.constraint(equalToConstant: Metrics.enterKeyWidth).isActive = true
        enter.addAction(UIAction { [weak self] _ in
            self?.onEnter()
        }, for: .touchUpInside)
        row.addArrangedSubview(enter)

        parent.addArrangedSubview(row)
    }

    // MARK: - 主题刷新

    private func applyTheme() {
        let theme = activeTheme
        view.backgroundColor = theme.background
        topBarContainer?.backgroundColor = .clear
        topBarDivider?.backgroundColor = theme.divider

        for button in allKeyButtons where button !== shiftButton {
            button.backgroundColor = theme.key
            button.setTitleColor(theme.label, for: .normal)
        }
        updateShiftAppearance()

        idleStatusLabel?.textColor = theme.secondaryLabel
        pipLaunchButton?.backgroundColor = theme.pillBackground
        pipLaunchButton?.iconColor = theme.accentLabel
        candidateExpandDivider?.backgroundColor = theme.divider
        candidateExpandBtn?.backgroundColor = .clear
        candidateExpandBtn?.arrowColor = theme.secondaryLabel
        candidateGridOverlay?.backgroundColor = theme.background
        candidateDrawerView?.backgroundColor = theme.background
        clipboardPromptLabel?.textColor = theme.label

        clipboardResultOverlay?.backgroundColor = theme.panelBackground
        clipboardResultOverlay?.layer.borderColor = theme.divider.cgColor
        clipboardResultOverlay?.viewWithTag(2001)?.backgroundColor = theme.divider
        clipboardResultTitleLabel?.textColor = theme.accentLabel
        if let translated = clipboardResultText, case .clipboardResult = topBarState {
            clipboardResultScrollPanel?.update(
                text: translated,
                textColor: theme.label,
                indicatorColor: theme.secondaryLabel.withAlphaComponent(0.45)
            )
        }

        for btn in quickPunctButtons {
            btn.backgroundColor = theme.pillBackground
            btn.setTitleColor(theme.label, for: .normal)
        }
        for btn in [clipboardPrimaryBtn, clipboardCloseBtn, clipboardInsertBtn, clipboardCopyBtn, clipboardDismissBtn].compactMap({ $0 }) {
            btn.backgroundColor = theme.pillBackground
            btn.setTitleColor(theme.label, for: .normal)
        }
        rebuildCandidateButtons()
    }

    private func updateShiftAppearance() {
        let theme = activeTheme
        shiftButton?.backgroundColor = isShiftOn ? theme.shiftActiveKey : theme.key
        shiftButton?.setTitleColor(isShiftOn ? theme.shiftActiveLabel : theme.label, for: .normal)
    }

    private func refreshModeUI() {
        letterRowsContainer.isHidden = isSymbolsMode
        symbolRowsContainer.isHidden = !isSymbolsMode
        symbolsToggleButton?.setTitle(isSymbolsMode ? (inputMode == .zh ? "拼音" : "ABC") : "123", for: .normal)
        langToggleButton?.setTitle(inputMode == .zh ? "中" : "英", for: .normal)
        spaceButton?.setTitle(inputMode == .zh ? "空格" : "space", for: .normal)

        let puncts = inputMode == .zh ? ["，", "。", "？"] : [",", ".", "?"]
        for (idx, btn) in quickPunctButtons.enumerated() where idx < puncts.count {
            btn.setTitle(puncts[idx], for: .normal)
        }
        for entry in symbolButtons {
            entry.button.setTitle(inputMode == .zh ? entry.zhSymbol : entry.enSymbol, for: .normal)
        }
        updateTopBarVisibility()
    }

    private func updateTopBarVisibility() {
        idleRowView.isHidden = true
        candidateBarRow.isHidden = true
        clipboardBarView.isHidden = true
        clipboardResultOverlay.isHidden = true

        switch topBarState {
        case .idle:
            setCandidateGridExpanded(false)
            idleRowView.isHidden = false
            idleStatusLabel.text = statusMessage
        case .composing:
            candidateBarRow.isHidden = false
            let empty = currentCandidates.isEmpty
            candidateExpandDivider.isHidden = empty
            candidateExpandBtn.isHidden = empty
        case .predicting(let words):
            candidateBarRow.isHidden = false
            let empty = words.isEmpty
            candidateExpandDivider.isHidden = empty
            candidateExpandBtn.isHidden = empty
        case .enSuggestions(_, let items):
            candidateBarRow.isHidden = false
            let empty = items.isEmpty
            candidateExpandDivider.isHidden = empty
            candidateExpandBtn.isHidden = empty
        case .clipboardPrompt(let hint):
            setCandidateGridExpanded(false)
            clipboardBarView.isHidden = false
            clipboardPromptLabel.text = hint ?? "📋 检测到剪贴板有新内容"
            clipboardPrimaryBtn.setTitle("翻译", for: .normal)
            clipboardPrimaryBtn.isEnabled = true
        case .clipboardTranslating:
            setCandidateGridExpanded(false)
            clipboardBarView.isHidden = false
            clipboardPromptLabel.text = "📋 正在翻译剪贴板…"
            clipboardPrimaryBtn.setTitle("…", for: .normal)
            clipboardPrimaryBtn.isEnabled = false
        case .clipboardResult(let translated):
            setCandidateGridExpanded(false)
            idleRowView.isHidden = false
            idleStatusLabel.text = "已译出剪贴板内容"
            let theme = activeTheme
            clipboardResultScrollPanel.update(
                text: translated,
                textColor: theme.label,
                indicatorColor: theme.secondaryLabel.withAlphaComponent(0.45)
            )
            clipboardResultOverlay.isHidden = false
            view.bringSubviewToFront(clipboardResultOverlay)
        }
    }

    // MARK: - 焦点输入框组合态同步（与 iOS 原生输入法一致）

    private func syncMarkedPinyin() {
        guard !composingPinyin.isEmpty else {
            clearMarkedPinyin()
            return
        }
        let segmented = PinyinEngine.shared.segmentedPreview(composingPinyin)
            .replacingOccurrences(of: "'", with: " ")
        let marked = segmented.isEmpty ? composingPinyin : segmented
        currentMarkedText = marked
        lastLocalTextEditTime = Date()
        textDocumentProxy.setMarkedText(marked, selectedRange: NSRange(location: marked.utf16.count, length: 0))
    }

    private func clearMarkedPinyin() {
        guard !currentMarkedText.isEmpty else { return }
        currentMarkedText = ""
        lastLocalTextEditTime = Date()
        textDocumentProxy.setMarkedText("", selectedRange: NSRange(location: 0, length: 0))
        textDocumentProxy.unmarkText()
    }

    // MARK: - 模式切换与输入事件

    private func toggleInputMode() {
        if !composingPinyin.isEmpty {
            commitRawComposing()
        }
        inputMode = (inputMode == .zh) ? .en : .zh
        UserDefaults.standard.set(inputMode.rawValue, forKey: Self.modePrefKey)
        if inputMode == .zh && isShiftOn {
            setShift(false)
        }
        spaceTaps = 0
        clearComposingAndPredictions()
        refreshModeUI()
    }

    private func toggleSymbolsMode() {
        commitAllComposingBeforeSymbol()
        isSymbolsMode.toggle()
        spaceTaps = 0
        refreshModeUI()
    }

    private func toggleShift() {
        setShift(!isShiftOn)
    }

    private func setShift(_ on: Bool) {
        isShiftOn = on
        updateShiftAppearance()
        for entry in letterButtons {
            entry.button.setTitle(on ? entry.letter.uppercased() : entry.letter, for: .normal)
        }
    }

    private func onLetter(_ letter: String) {
        spaceTaps = 0
        setCandidateGridExpanded(false)
        resetStatusIfIdle()
        if case .clipboardResult = topBarState {
            dismissClipboardBar()
        }

        // 中文模式下且未按 Shift：将组合拼音直接以 markedText 显示在焦点输入框内，顶栏全宽展示候选词
        if inputMode == .zh && !isShiftOn {
            composingPinyin.append(letter.lowercased())
            updatePinyinCandidates()
            return
        }

        let charToInsert = isShiftOn ? letter.uppercased() : letter
        lastLocalTextEditTime = Date()
        textDocumentProxy.insertText(charToInsert)
        if isShiftOn { setShift(false) }

        if inputMode == .en {
            updateEnglishSuggestions(appending: charToInsert)
        }
    }

    private func commitAllComposingBeforeSymbol() {
        var safety = 0
        while !composingPinyin.isEmpty && safety < 8 {
            safety += 1
            let beforeCount = composingPinyin.count
            commitFirstCandidateOrRaw()
            if composingPinyin.count >= beforeCount {
                commitRawComposing()
                break
            }
        }
    }

    private func onSymbol(_ sym: String) {
        commitAllComposingBeforeSymbol()
        lastLocalTextEditTime = Date()
        textDocumentProxy.insertText(sym)
        spaceTaps = 0
        clearPredictionsIfNeeded()
        resetStatusIfIdle()
    }

    private func onQuickPunctuation(index: Int) {
        let puncts = inputMode == .zh ? ["，", "。", "？"] : [",", ".", "?"]
        guard index < puncts.count else { return }
        onSymbol(puncts[index])
    }

    private func onDeleteBackward() {
        spaceTaps = 0
        resetStatusIfIdle()
        if !composingPinyin.isEmpty {
            composingPinyin.removeLast()
            if composingPinyin.isEmpty {
                clearComposing(clearMarked: true)
            } else {
                updatePinyinCandidates()
            }
            return
        }
        lastLocalTextEditTime = Date()
        textDocumentProxy.deleteBackward()
        if inputMode == .en {
            DispatchQueue.main.async { [weak self] in
                self?.updateEnglishSuggestions(appending: nil)
            }
        } else {
            clearPredictionsIfNeeded()
        }
    }

    private func onEnter() {
        spaceTaps = 0
        if !composingPinyin.isEmpty {
            commitRawComposing()
            return
        }
        clearPredictionsIfNeeded()
        lastLocalTextEditTime = Date()
        textDocumentProxy.insertText("\n")
    }

    // MARK: - 英文拼写纠错与补全（Apple 原生 UITextChecker）

    private func currentTrailingEnglishWord(appending extra: String?) -> String {
        let before = (textDocumentProxy.documentContextBeforeInput ?? "") + (extra ?? "")
        var chars: [Character] = []
        for ch in before.reversed() {
            if ch.isASCII && (ch.isLetter || ch == "'") {
                chars.append(ch)
                if chars.count >= 24 { break }
            } else {
                break
            }
        }
        return String(chars.reversed())
    }

    private func updateEnglishSuggestions(appending extra: String?) {
        let word = currentTrailingEnglishWord(appending: extra)
        guard word.count >= 2 else {
            if case .enSuggestions = topBarState {
                topBarState = .idle
                updateTopBarVisibility()
            }
            return
        }

        let nsWord = word as NSString
        let range = NSRange(location: 0, length: nsWord.length)
        var suggestions: [String] = []
        var seen = Set<String>()

        func add(_ s: String) {
            let trimmed = s.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { return }
            if seen.insert(trimmed.lowercased()).inserted {
                suggestions.append(trimmed)
            }
        }

        let misspelled = textChecker.rangeOfMisspelledWord(
            in: word,
            range: range,
            startingAt: 0,
            wrap: false,
            language: "en_US"
        )
        if misspelled.location != NSNotFound,
           let guesses = textChecker.guesses(forWordRange: range, in: word, language: "en_US") {
            for g in guesses.prefix(5) {
                add(g)
            }
        }

        if let completions = textChecker.completions(forPartialWordRange: range, in: word, language: "en_US") {
            for c in completions.prefix(6) {
                add(c)
            }
        }

        add(word)

        topBarState = .enSuggestions(word: word, items: Array(suggestions.prefix(8)))
        rebuildCandidateButtons()
        updateTopBarVisibility()
    }

    private func applyEnglishSuggestion(_ replacement: String, originalWord: String) {
        let liveWord = currentTrailingEnglishWord(appending: nil)
        let deleteCount = liveWord.isEmpty ? originalWord.count : liveWord.count
        lastLocalTextEditTime = Date()
        for _ in 0..<deleteCount {
            textDocumentProxy.deleteBackward()
        }
        textDocumentProxy.insertText(replacement + " ")
        topBarState = .idle
        updateTopBarVisibility()
    }

    // MARK: - 中文拼音候选词 & 语义联想推荐

    private func updatePinyinCandidates() {
        guard !composingPinyin.isEmpty else {
            clearComposing(clearMarked: true)
            return
        }
        topBarState = .composing

        let query = composingPinyin
        let offline = PinyinEngine.shared.offlineCandidates(for: query)
        currentCandidates = offline
        syncMarkedPinyin()
        rebuildCandidateButtons()
        updateTopBarVisibility()

        // 开启「允许完全访问」时做 50ms 防抖云端整句联想增强
        cloudPinyinWorkItem?.cancel()
        guard hasFullAccess else { return }
        pinyinQueryToken += 1
        let token = pinyinQueryToken
        let work = DispatchWorkItem { [weak self] in
            PinyinEngine.shared.fetchCloudCandidates(for: query) { [weak self] cloud in
                guard let self = self,
                      token == self.pinyinQueryToken,
                      self.composingPinyin == query,
                      let cloud = cloud,
                      !cloud.isEmpty else { return }
                self.currentCandidates = PinyinEngine.shared.mergeCloudCandidates(
                    cloud,
                    with: offline,
                    input: query
                )
                self.rebuildCandidateButtons()
            }
        }
        cloudPinyinWorkItem = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05, execute: work)
    }

    private func showSemanticPredictions(after committedText: String) {
        let context = (textDocumentProxy.documentContextBeforeInput ?? "") + committedText
        let preds = PinyinEngine.shared.nextWordPredictions(after: context, limit: 8)
        guard !preds.isEmpty else {
            topBarState = .idle
            updateTopBarVisibility()
            checkPasteboardForNewContent()
            return
        }
        topBarState = .predicting(preds)
        rebuildCandidateButtons()
        updateTopBarVisibility()
    }

    private func rebuildCandidateButtons() {
        guard let strip = candidateStripView else { return }
        let theme = activeTheme

        var stripItems: [CandidateStripView.Item] = []
        switch topBarState {
        case .composing:
            stripItems = currentCandidates.map { cand in
                CandidateStripView.Item(title: cand.text) { [weak self] in
                    self?.selectCandidate(cand)
                }
            }
        case .predicting(let words):
            stripItems = words.map { word in
                CandidateStripView.Item(title: word) { [weak self] in
                    self?.selectPredictedWord(word)
                }
            }
        case .enSuggestions(let word, let items):
            stripItems = items.map { item in
                CandidateStripView.Item(title: item) { [weak self] in
                    self?.applyEnglishSuggestion(item, originalWord: word)
                }
            }
        default:
            break
        }

        strip.update(
            items: stripItems,
            style: CandidateStripView.Style(
                textColor: theme.label,
                accentColor: theme.accentLabel,
                firstPillColor: theme.firstCandidatePill
            )
        )

        if isCandidateGridExpanded {
            rebuildCandidateGrid()
        }
    }

    private func rebuildCandidateGrid() {
        guard let drawer = candidateDrawerView else { return }
        let theme = activeTheme

        var items: [CandidateDrawerView.Item] = []
        switch topBarState {
        case .composing:
            for cand in currentCandidates {
                items.append(CandidateDrawerView.Item(title: cand.text) { [weak self] in
                    self?.setCandidateGridExpanded(false)
                    self?.selectCandidate(cand)
                })
            }
        case .predicting(let words):
            for word in words {
                items.append(CandidateDrawerView.Item(title: word) { [weak self] in
                    self?.setCandidateGridExpanded(false)
                    self?.selectPredictedWord(word)
                })
            }
        case .enSuggestions(let word, let list):
            for item in list {
                items.append(CandidateDrawerView.Item(title: item) { [weak self] in
                    self?.setCandidateGridExpanded(false)
                    self?.applyEnglishSuggestion(item, originalWord: word)
                })
            }
        default:
            break
        }

        drawer.update(
            items: items,
            style: CandidateDrawerView.Style(
                backgroundColor: theme.background,
                textColor: theme.label,
                accentColor: theme.accentLabel,
                itemBackgroundColor: theme.key
            )
        )
    }

    private func selectCandidate(_ candidate: PinyinCandidate) {
        let consumed = min(candidate.matchedLength, composingPinyin.count)
        if consumed > 0 {
            let consumedPinyin = String(composingPinyin.prefix(consumed))
            PinyinEngine.shared.noteUserSelection(input: consumedPinyin, text: candidate.text)
        }
        // insertText 会自动替换焦点输入框中当前的 markedText 并解除组合态
        currentMarkedText = ""
        lastLocalTextEditTime = Date()
        textDocumentProxy.insertText(candidate.text)
        spaceTaps = 0
        if consumed >= composingPinyin.count {
            clearComposing(keepPredictions: true, clearMarked: false)
            showSemanticPredictions(after: candidate.text)
        } else {
            composingPinyin.removeFirst(consumed)
            updatePinyinCandidates()
        }
    }

    private func selectPredictedWord(_ word: String) {
        lastLocalTextEditTime = Date()
        textDocumentProxy.insertText(word)
        spaceTaps = 0
        showSemanticPredictions(after: word)
    }

    private func commitFirstCandidateOrRaw() {
        if let first = currentCandidates.first {
            selectCandidate(first)
        } else {
            commitRawComposing()
        }
    }

    private func commitRawComposing() {
        let raw = composingPinyin
        currentMarkedText = ""
        clearComposing(clearMarked: false)
        if !raw.isEmpty {
            lastLocalTextEditTime = Date()
            textDocumentProxy.insertText(raw)
        }
    }

    private func clearComposing(keepPredictions: Bool = false, clearMarked: Bool = true) {
        cloudPinyinWorkItem?.cancel()
        pinyinQueryToken += 1
        composingPinyin = ""
        currentCandidates = []
        if clearMarked {
            clearMarkedPinyin()
        }
        setCandidateGridExpanded(false)
        if !keepPredictions {
            if case .composing = topBarState {
                topBarState = .idle
                updateTopBarVisibility()
                checkPasteboardForNewContent()
            }
        }
    }

    private func clearPredictionsIfNeeded() {
        switch topBarState {
        case .predicting, .enSuggestions:
            topBarState = .idle
            updateTopBarVisibility()
        default:
            break
        }
    }

    private func clearComposingAndPredictions() {
        clearComposing(clearMarked: true)
        clearPredictionsIfNeeded()
    }

    // MARK: - 键盘内一键开启画中画悬浮翻译小窗

    private func launchPipTranslator() {
        guard hasFullAccess else {
            topBarState = .idle
            setStatus("需开启「允许完全访问」")
            updateTopBarVisibility()
            return
        }
        guard let url = URL(string: Self.pipLaunchURLString) else { return }
        if openHostAppURL(url) {
            topBarState = .idle
            setStatus("正在开启画中画…")
            updateTopBarVisibility()
        } else {
            topBarState = .idle
            setStatus("请在 Manggo Pro 中开启画中画")
            updateTopBarVisibility()
        }
    }

    private func openHostAppURL(_ url: URL) -> Bool {
        let openSelector = NSSelectorFromString("openURL:options:completionHandler:")
        let legacySelector = NSSelectorFromString("openURL:")
        var responder: UIResponder? = self
        while let current = responder {
            if let app = current as? UIApplication {
                if app.responds(to: openSelector),
                   let method = class_getInstanceMethod(type(of: app), openSelector) {
                    typealias OpenMethod = @convention(c) (AnyObject, Selector, NSURL, NSDictionary, AnyObject?) -> Void
                    let fn = unsafeBitCast(method_getImplementation(method), to: OpenMethod.self)
                    fn(app, openSelector, url as NSURL, [:], nil)
                    return true
                }
                if app.responds(to: legacySelector) {
                    _ = app.perform(legacySelector, with: url)
                    return true
                }
            }
            responder = current.next
        }
        return false
    }

    // MARK: - 任意 App 复制后「翻译剪贴板」询问栏 & 多行译文面板

    private func observePasteboardAndLifecycle() {
        pasteboardObserver = NotificationCenter.default.addObserver(
            forName: UIPasteboard.changedNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.checkPasteboardForNewContent()
        }
        hostActiveObserver = NotificationCenter.default.addObserver(
            forName: NSNotification.Name.NSExtensionHostDidBecomeActive,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.checkPasteboardForNewContent()
        }
        hostForegroundObserver = NotificationCenter.default.addObserver(
            forName: NSNotification.Name.NSExtensionHostWillEnterForeground,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.checkPasteboardForNewContent()
        }
    }

    /// 键盘可见期间每 0.5s 轻量探测 changeCount / hasStrings：
    /// 跨 App 复制（如微信内长按拷贝）不会触发同进程 UIPasteboard.changedNotification，
    /// 轻量轮询 changeCount（纯整型 IPC，绝不触发 iOS 16+ 粘贴权限弹窗）确保首次复制立即识别。
    private func startPasteboardMonitor() {
        stopPasteboardMonitor()
        let timer = Timer(timeInterval: 0.5, repeats: true) { [weak self] _ in
            guard let self = self else { return }
            self.checkPasteboardForNewContent()
            if self.hasFullAccess {
                KeyboardTranslator.warmUp()
            }
        }
        RunLoop.main.add(timer, forMode: .common)
        pasteboardPollTimer = timer
    }

    private func stopPasteboardMonitor() {
        pasteboardPollTimer?.invalidate()
        pasteboardPollTimer = nil
    }

    private func handledPasteboardChangeCount() -> Int? {
        UserDefaults.standard.object(forKey: Self.handledPasteboardKey) as? Int
    }

    private func markPasteboardHandled(_ changeCount: Int) {
        UserDefaults.standard.set(changeCount, forKey: Self.handledPasteboardKey)
    }

    private func checkPasteboardForNewContent() {
        guard hasFullAccess else { return }
        guard composingPinyin.isEmpty, !isTranslating else { return }
        let pb = UIPasteboard.general
        let changeCount = pb.changeCount
        if let handled = handledPasteboardChangeCount(), changeCount == handled {
            return
        }
        // hasStrings 在跨 App 刚写入剪贴板的瞬间可能短暂滞后，此处不标记 handled，留待下一次 0.5s 轮询捕获
        guard pb.hasStrings else { return }

        if case .clipboardTranslating = topBarState { return }
        if case .clipboardResult = topBarState, activeClipboardResultChangeCount == changeCount {
            return
        }
        if case .clipboardPrompt = topBarState {
            return
        }

        // 若有旧译文展示且用户刚刚复制了新内容，立即切换为新剪贴板翻译询问
        clipboardResultText = nil
        activeClipboardResultChangeCount = nil
        topBarState = .clipboardPrompt(hint: nil)
        updateTopBarVisibility()
    }

    private func onInsertClipboardTranslation() {
        guard let translated = clipboardResultText, !translated.isEmpty else {
            dismissClipboardBar()
            return
        }
        lastLocalTextEditTime = Date()
        textDocumentProxy.insertText(translated)
        dismissClipboardBar()
        setStatus("已填入剪贴板译文 ✓")
    }

    private func onCopyClipboardTranslation() {
        guard let translated = clipboardResultText, !translated.isEmpty else {
            dismissClipboardBar()
            return
        }
        UIPasteboard.general.string = translated
        markPasteboardHandled(UIPasteboard.general.changeCount)
        dismissClipboardBar()
        setStatus("已复制译文 ✓")
    }

    private func dismissClipboardBar() {
        markPasteboardHandled(UIPasteboard.general.changeCount)
        clipboardResultText = nil
        activeClipboardResultChangeCount = nil
        topBarState = composingPinyin.isEmpty ? .idle : .composing
        updateTopBarVisibility()
    }

    private func translateClipboardContent() {
        guard hasFullAccess else {
            setStatus("需开启「允许完全访问」")
            topBarState = .idle
            updateTopBarVisibility()
            return
        }
        let pb = UIPasteboard.general
        let pbCountAtStart = pb.changeCount
        let raw = (pb.string ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty else {
            // 若 iOS 16+ 首次粘贴弹窗被拒绝或尚未授权导致 string 为空，不吞掉 changeCount，允许直接再点「翻译」重试
            if pb.hasStrings {
                topBarState = .clipboardPrompt(hint: "请允许粘贴后点「翻译」重试")
                updateTopBarVisibility()
            } else {
                markPasteboardHandled(pbCountAtStart)
                dismissClipboardBar()
            }
            return
        }

        markPasteboardHandled(pbCountAtStart)
        let clipped = raw.count > 1800 ? String(raw.prefix(1800)) : raw
        topBarState = .clipboardTranslating
        updateTopBarVisibility()

        translateToken += 1
        let token = translateToken
        KeyboardTranslator.translate(clipped) { [weak self] result in
            guard let self = self, token == self.translateToken else { return }
            guard let translated = result?.text, !translated.isEmpty else {
                self.topBarState = .clipboardPrompt(hint: "翻译失败，点「翻译」重试")
                self.updateTopBarVisibility()
                return
            }
            self.clipboardResultText = translated
            self.activeClipboardResultChangeCount = pbCountAtStart
            self.topBarState = .clipboardResult(translated)
            self.updateTopBarVisibility()
        }
    }

    // MARK: - 状态与三连空格原地翻译

    private func resetStatusIfIdle() {
        guard !isTranslating else { return }
        if statusMessage != Self.statusIdle {
            setStatus(Self.statusIdle)
        }
    }

    private func setStatus(_ text: String) {
        statusMessage = text
        if case .idle = topBarState {
            idleStatusLabel?.text = text
        }
    }

    private func onSpace() {
        guard !isTranslating else { return }

        if !composingPinyin.isEmpty {
            commitFirstCandidateOrRaw()
            return
        }

        clearPredictionsIfNeeded()

        spaceTaps += 1
        if spaceTaps == 1 && hasFullAccess {
            KeyboardTranslator.warmUp()
        }
        if spaceTaps >= 3 {
            spaceTaps = 0
            resetTapsWorkItem?.cancel()
            translateCurrentLine()
            return
        }

        lastLocalTextEditTime = Date()
        textDocumentProxy.insertText(" ")
        resetTapsWorkItem?.cancel()
        let item = DispatchWorkItem { [weak self] in
            self?.spaceTaps = 0
        }
        resetTapsWorkItem = item
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.spaceWindow, execute: item)
    }

    private func translateCurrentLine() {
        guard !isTranslating else { return }

        if !hasFullAccess {
            topBarState = .idle
            setStatus("需开启「允许完全访问」")
            updateTopBarVisibility()
            return
        }

        guard let before = textDocumentProxy.documentContextBeforeInput else {
            topBarState = .idle
            setStatus("此输入框不支持读取")
            updateTopBarVisibility()
            return
        }

        let line = before.components(separatedBy: "\n").last ?? before
        let content = line.trimmingCharacters(in: CharacterSet(charactersIn: " \t。.")).trimmingCharacters(in: .whitespaces)
        if content.isEmpty {
            topBarState = .idle
            setStatus("先输入内容")
            updateTopBarVisibility()
            return
        }

        isTranslating = true
        translateToken += 1
        let token = translateToken
        topBarState = .idle
        setStatus("翻译中…")
        updateTopBarVisibility()

        KeyboardTranslator.translate(content) { [weak self] result in
            guard let self = self else { return }
            guard token == self.translateToken else { return }
            defer { self.isTranslating = false }

            guard let result = result else {
                self.setStatus("翻译失败，请检查网络")
                return
            }

            let now = self.textDocumentProxy.documentContextBeforeInput ?? ""
            guard now.hasSuffix(line) else {
                self.setStatus("内容已变化，已取消")
                return
            }

            self.lastLocalTextEditTime = Date()
            for _ in 0..<line.count {
                self.textDocumentProxy.deleteBackward()
            }
            self.textDocumentProxy.insertText(result.text)
            self.setStatus(result.online ? "已翻译 ✓" : "已翻译 ✓（离线词表）")
        }
    }
}
