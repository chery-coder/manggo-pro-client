import UIKit

/// Manggo 中英文翻译键盘（iOS Keyboard Extension）。
///
/// 核心能力：
/// 1. 内置中英文双语输入（默认中文拼音，一键 `中/英` 切换）与 `123` 数字/标点面板，
///    打字时无需来回切系统输入法。
/// 2. 任意 App 输入框内连按三次空格即原地翻译当前行（支持中→英与英→中双向自动识别）。
/// 3. 任意 App 复制文本后，在键盘顶部栏弹出「翻译剪贴板」询问条（仅查 changeCount/hasStrings，
///    不触发 iOS 16+ 无端粘贴弹窗），用户可选择点击翻译（一键填入或复制结果）或点 × 忽略。
/// 4. 全部按键与键盘背景严格跟随宿主输入框 / 系统深浅色外观，功能键与字母键保持统一中性键帽配色。
final class KeyboardViewController: UIInputViewController {

    // MARK: - 尺寸与配色

    private enum Metrics {
        static let topBarHeight: CGFloat = 38
        static let keyHeight: CGFloat = 44
        static let rowSpacing: CGFloat = 6
        static let sidePadding: CGFloat = 4
        static let corner: CGFloat = 8
        static let modeKeyWidth: CGFloat = 44
        static let globeKeyWidth: CGFloat = 40
        static let enterKeyWidth: CGFloat = 52
        static var totalHeight: CGFloat {
            topBarHeight + 4 + keyHeight * 4 + rowSpacing * 3 + sidePadding * 2 + 4
        }
    }

    private struct ThemeColors {
        let background: UIColor
        let key: UIColor
        let keyPressed: UIColor
        let label: UIColor
        let secondaryLabel: UIColor
        let pillBackground: UIColor
        let divider: UIColor
        let shiftActiveKey: UIColor
        let shiftActiveLabel: UIColor

        static let light = ThemeColors(
            background: UIColor(red: 0.847, green: 0.859, blue: 0.882, alpha: 1), // #D8DBE1
            key: .white,
            keyPressed: UIColor(red: 0.902, green: 0.910, blue: 0.925, alpha: 1),
            label: UIColor(red: 0.110, green: 0.122, blue: 0.141, alpha: 1), // #1C1F24
            secondaryLabel: UIColor(red: 0.365, green: 0.392, blue: 0.435, alpha: 1),
            pillBackground: UIColor(red: 1, green: 1, blue: 1, alpha: 0.92),
            divider: UIColor(red: 0, green: 0, blue: 0, alpha: 0.10),
            shiftActiveKey: UIColor(red: 0.110, green: 0.122, blue: 0.141, alpha: 1),
            shiftActiveLabel: .white
        )

        static let dark = ThemeColors(
            background: UIColor(red: 0.106, green: 0.110, blue: 0.118, alpha: 0.96), // #1B1C1E
            key: UIColor(red: 0.227, green: 0.231, blue: 0.247, alpha: 1), // #3A3B3F
            keyPressed: UIColor(red: 0.310, green: 0.314, blue: 0.333, alpha: 1),
            label: UIColor(red: 0.949, green: 0.957, blue: 0.969, alpha: 1), // #F2F4F7
            secondaryLabel: UIColor(red: 0.650, green: 0.675, blue: 0.714, alpha: 1),
            pillBackground: UIColor(red: 0.227, green: 0.231, blue: 0.247, alpha: 1),
            divider: UIColor(red: 1, green: 1, blue: 1, alpha: 0.12),
            shiftActiveKey: UIColor(red: 0.920, green: 0.930, blue: 0.950, alpha: 1),
            shiftActiveLabel: UIColor(red: 0.067, green: 0.071, blue: 0.082, alpha: 1)
        )
    }

    private enum InputMode: String {
        case zh
        case en
    }

    private enum TopBarState {
        case idle
        case composing
        case clipboardPrompt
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

    private static let statusIdle = "空格 ×3 翻译这一段"
    private static let spaceWindow: TimeInterval = 1.5
    private static let modePrefKey = "manggo_keyboard_input_mode"
    private static let handledPasteboardKey = "manggo_keyboard_handled_pb_count"

    private var inputMode: InputMode = .zh
    private var isSymbolsMode = false
    private var isShiftOn = false
    private var spaceTaps = 0
    private var isTranslating = false
    private var translateToken = 0

    // 中文拼音组合态
    private var composingPinyin = ""
    private var currentCandidates: [PinyinCandidate] = []
    private var pinyinQueryToken = 0
    private var cloudPinyinWorkItem: DispatchWorkItem?

    // 剪贴板翻译状态
    private var topBarState: TopBarState = .idle
    private var clipboardResultText: String?
    private var statusMessage: String = KeyboardViewController.statusIdle
    private var pasteboardObserver: NSObjectProtocol?

    // MARK: - UI 引用

    private var topBarContainer: UIView!
    private var topBarDivider: UIView!
    private var idleStatusLabel: UILabel!
    private var quickPunctButtons: [UIButton] = []

    private var composingStack: UIStackView!
    private var pinyinPreviewLabel: UILabel!
    private var candidateScrollView: UIScrollView!
    private var candidateStackView: UIStackView!

    private var clipboardBarView: UIStackView!
    private var clipboardPromptLabel: UILabel!
    private var clipboardPrimaryBtn: UIButton!
    private var clipboardSecondaryBtn: UIButton!
    private var clipboardCloseBtn: UIButton!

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

    override func viewDidLoad() {
        super.viewDidLoad()
        if let saved = UserDefaults.standard.string(forKey: Self.modePrefKey),
           let parsed = InputMode(rawValue: saved) {
            inputMode = parsed
        }
        buildKeyboard()
        applyTheme()
        refreshModeUI()
        observePasteboard()
        // 后台预热拼音词库，避免首次切到中文输入时卡顿
        PinyinEngine.shared.warmUp()
    }

    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        spaceTaps = 0
        isTranslating = false
        clearComposing()
        setStatus(Self.statusIdle)
        applyTheme()
        refreshModeUI()
        checkPasteboardForNewContent()
    }

    override func textDidChange(_ textInput: UITextInput?) {
        super.textDidChange(textInput)
        applyTheme()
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
        translateToken += 1
        if let obs = pasteboardObserver {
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
            root.topAnchor.constraint(equalTo: view.topAnchor, constant: 2),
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
    }

    // MARK: - 顶部功能栏（候选词 / 剪贴板翻译询问 / 状态与常用标点）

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

        // 1. 空闲态栏：左侧状态提示 + 右侧快捷标点
        let idleRow = UIStackView()
        idleRow.axis = .horizontal
        idleRow.alignment = .center
        idleRow.spacing = 6
        idleRow.translatesAutoresizingMaskIntoConstraints = false
        idleRow.tag = 1001
        topBarContainer.addSubview(idleRow)
        NSLayoutConstraint.activate([
            idleRow.leadingAnchor.constraint(equalTo: topBarContainer.leadingAnchor, constant: 6),
            idleRow.trailingAnchor.constraint(equalTo: topBarContainer.trailingAnchor, constant: -4),
            idleRow.topAnchor.constraint(equalTo: topBarContainer.topAnchor),
            idleRow.bottomAnchor.constraint(equalTo: topBarContainer.bottomAnchor, constant: -1),
        ])

        idleStatusLabel = UILabel()
        idleStatusLabel.font = UIFont.systemFont(ofSize: 12.5, weight: .medium)
        idleStatusLabel.text = Self.statusIdle
        idleStatusLabel.setContentHuggingPriority(.defaultLow, for: .horizontal)
        idleStatusLabel.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        idleRow.addArrangedSubview(idleStatusLabel)

        for idx in 0..<3 {
            let btn = UIButton(type: .system)
            btn.titleLabel?.font = UIFont.systemFont(ofSize: 15, weight: .medium)
            btn.layer.cornerRadius = 6
            btn.translatesAutoresizingMaskIntoConstraints = false
            btn.widthAnchor.constraint(equalToConstant: 32).isActive = true
            btn.heightAnchor.constraint(equalToConstant: 28).isActive = true
            btn.addAction(UIAction { [weak self] _ in
                self?.onQuickPunctuation(index: idx)
            }, for: .touchUpInside)
            quickPunctButtons.append(btn)
            idleRow.addArrangedSubview(btn)
        }

        // 2. 拼音组合态栏：左侧分节拼音 + 右侧滚动候选条
        composingStack = UIStackView()
        composingStack.axis = .horizontal
        composingStack.alignment = .center
        composingStack.spacing = 6
        composingStack.translatesAutoresizingMaskIntoConstraints = false
        composingStack.isHidden = true
        topBarContainer.addSubview(composingStack)
        NSLayoutConstraint.activate([
            composingStack.leadingAnchor.constraint(equalTo: topBarContainer.leadingAnchor, constant: 4),
            composingStack.trailingAnchor.constraint(equalTo: topBarContainer.trailingAnchor, constant: -4),
            composingStack.topAnchor.constraint(equalTo: topBarContainer.topAnchor),
            composingStack.bottomAnchor.constraint(equalTo: topBarContainer.bottomAnchor, constant: -1),
        ])

        pinyinPreviewLabel = UILabel()
        pinyinPreviewLabel.font = UIFont.monospacedSystemFont(ofSize: 12.5, weight: .semibold)
        pinyinPreviewLabel.setContentHuggingPriority(.required, for: .horizontal)
        pinyinPreviewLabel.setContentCompressionResistancePriority(.defaultHigh, for: .horizontal)
        composingStack.addArrangedSubview(pinyinPreviewLabel)

        candidateScrollView = UIScrollView()
        candidateScrollView.showsHorizontalScrollIndicator = false
        candidateScrollView.translatesAutoresizingMaskIntoConstraints = false
        candidateScrollView.setContentHuggingPriority(.defaultLow, for: .horizontal)
        composingStack.addArrangedSubview(candidateScrollView)
        candidateScrollView.heightAnchor.constraint(equalToConstant: 34).isActive = true

        candidateStackView = UIStackView()
        candidateStackView.axis = .horizontal
        candidateStackView.alignment = .center
        candidateStackView.spacing = 4
        candidateStackView.translatesAutoresizingMaskIntoConstraints = false
        candidateScrollView.addSubview(candidateStackView)
        NSLayoutConstraint.activate([
            candidateStackView.leadingAnchor.constraint(equalTo: candidateScrollView.contentLayoutGuide.leadingAnchor),
            candidateStackView.trailingAnchor.constraint(equalTo: candidateScrollView.contentLayoutGuide.trailingAnchor),
            candidateStackView.topAnchor.constraint(equalTo: candidateScrollView.contentLayoutGuide.topAnchor),
            candidateStackView.bottomAnchor.constraint(equalTo: candidateScrollView.contentLayoutGuide.bottomAnchor),
            candidateStackView.heightAnchor.constraint(equalTo: candidateScrollView.frameLayoutGuide.heightAnchor),
        ])

        // 3. 剪贴板翻译询问 / 结果栏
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
            self?.onClipboardPrimaryAction()
        }
        clipboardBarView.addArrangedSubview(clipboardPrimaryBtn)

        clipboardSecondaryBtn = makeTopBarButton(title: "复制") { [weak self] in
            self?.onClipboardSecondaryAction()
        }
        clipboardSecondaryBtn.isHidden = true
        clipboardBarView.addArrangedSubview(clipboardSecondaryBtn)

        clipboardCloseBtn = makeTopBarButton(title: "×") { [weak self] in
            self?.dismissClipboardBar()
        }
        clipboardCloseBtn.widthAnchor.constraint(equalToConstant: 28).isActive = true
        clipboardBarView.addArrangedSubview(clipboardCloseBtn)

        parent.addArrangedSubview(topBarContainer)
    }

    private func makeTopBarButton(title: String, action: @escaping () -> Void) -> UIButton {
        let btn = UIButton(type: .system)
        btn.setTitle(title, for: .normal)
        btn.titleLabel?.font = UIFont.systemFont(ofSize: 12.5, weight: .semibold)
        btn.layer.cornerRadius = 6
        btn.contentEdgeInsets = UIEdgeInsets(top: 4, left: 10, bottom: 4, right: 10)
        btn.translatesAutoresizingMaskIntoConstraints = false
        btn.heightAnchor.constraint(equalToConstant: 28).isActive = true
        btn.setContentHuggingPriority(.required, for: .horizontal)
        btn.setContentCompressionResistancePriority(.required, for: .horizontal)
        btn.addAction(UIAction { _ in action() }, for: .touchUpInside)
        return btn
    }

    // MARK: - 按键构建（全部使用统一中性键帽色，无绿色底色）

    private func makeKeyButton(title: String, fontSize: CGFloat) -> UIButton {
        let theme = activeTheme
        let button = UIButton(type: .system)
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
            if btn !== self.shiftButton || !self.isShiftOn {
                btn.backgroundColor = self.activeTheme.keyPressed
            }
        }, for: .touchDown)
        let restore: (UIAction) -> Void = { [weak self, weak button] _ in
            guard let self = self, let btn = button else { return }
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
            let button = makeKeyButton(title: letter, fontSize: 20)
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
            let button = makeKeyButton(title: letter, fontSize: 20)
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
            let btn = makeKeyButton(title: zhSym, fontSize: 18)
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
            let btn = makeKeyButton(title: zhSym, fontSize: 18)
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

        let langBtn = makeKeyButton(title: "中/英", fontSize: 13.5)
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
        pinyinPreviewLabel?.textColor = theme.secondaryLabel
        clipboardPromptLabel?.textColor = theme.label

        for btn in quickPunctButtons {
            btn.backgroundColor = theme.pillBackground
            btn.setTitleColor(theme.label, for: .normal)
        }
        for btn in [clipboardPrimaryBtn, clipboardSecondaryBtn, clipboardCloseBtn].compactMap({ $0 }) {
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
        let idleRow = topBarContainer.viewWithTag(1001)
        idleRow?.isHidden = true
        composingStack.isHidden = true
        clipboardBarView.isHidden = true

        switch topBarState {
        case .idle:
            idleRow?.isHidden = false
            idleStatusLabel.text = statusMessage
        case .composing:
            composingStack.isHidden = false
        case .clipboardPrompt:
            clipboardBarView.isHidden = false
            clipboardPromptLabel.text = "📋 检测到剪贴板有新内容"
            clipboardPrimaryBtn.setTitle("翻译", for: .normal)
            clipboardPrimaryBtn.isEnabled = true
            clipboardSecondaryBtn.isHidden = true
        case .clipboardTranslating:
            clipboardBarView.isHidden = false
            clipboardPromptLabel.text = "📋 正在翻译剪贴板…"
            clipboardPrimaryBtn.setTitle("…", for: .normal)
            clipboardPrimaryBtn.isEnabled = false
            clipboardSecondaryBtn.isHidden = true
        case .clipboardResult(let translated):
            clipboardBarView.isHidden = false
            clipboardPromptLabel.text = translated
            clipboardPrimaryBtn.setTitle("填入", for: .normal)
            clipboardPrimaryBtn.isEnabled = true
            clipboardSecondaryBtn.setTitle("复制", for: .normal)
            clipboardSecondaryBtn.isHidden = false
        }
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
        refreshModeUI()
    }

    private func toggleSymbolsMode() {
        if !composingPinyin.isEmpty {
            commitFirstCandidateOrRaw()
        }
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
        resetStatusIfIdle()

        // 中文模式下且未按 Shift：进入拼音组合态（按了 Shift 则直接输出大写英文字母，方便混输）
        if inputMode == .zh && !isShiftOn {
            composingPinyin.append(letter.lowercased())
            updatePinyinCandidates()
            return
        }

        textDocumentProxy.insertText(isShiftOn ? letter.uppercased() : letter)
        if isShiftOn { setShift(false) }
    }

    private func onSymbol(_ sym: String) {
        if !composingPinyin.isEmpty {
            commitFirstCandidateOrRaw()
        }
        textDocumentProxy.insertText(sym)
        spaceTaps = 0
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
                clearComposing()
            } else {
                updatePinyinCandidates()
            }
            return
        }
        textDocumentProxy.deleteBackward()
    }

    private func onEnter() {
        spaceTaps = 0
        if !composingPinyin.isEmpty {
            // 中文模式下按回车直接上屏原始英文字母（符合苹果/搜狗习惯）
            commitRawComposing()
            return
        }
        textDocumentProxy.insertText("\n")
    }

    // MARK: - 拼音候选词处理

    private func updatePinyinCandidates() {
        guard !composingPinyin.isEmpty else {
            clearComposing()
            return
        }
        topBarState = .composing
        pinyinPreviewLabel.text = PinyinEngine.shared.segmentedPreview(composingPinyin)

        let query = composingPinyin
        let offline = PinyinEngine.shared.offlineCandidates(for: query)
        currentCandidates = offline
        rebuildCandidateButtons()
        updateTopBarVisibility()

        // 开启「允许完全访问」时做 60ms 防抖云端整句联想增强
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
                // 保守合并：本地精确候选始终排第一，云端只补充完整覆盖输入的正确候选
                self.currentCandidates = PinyinEngine.shared.mergeCloudCandidates(
                    cloud,
                    with: offline,
                    input: query
                )
                self.rebuildCandidateButtons()
            }
        }
        cloudPinyinWorkItem = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.06, execute: work)
    }

    private func rebuildCandidateButtons() {
        guard let stack = candidateStackView else { return }
        for view in stack.arrangedSubviews {
            stack.removeArrangedSubview(view)
            view.removeFromSuperview()
        }
        let theme = activeTheme
        for (idx, cand) in currentCandidates.enumerated() {
            let btn = UIButton(type: .system)
            btn.setTitle(cand.text, for: .normal)
            btn.setTitleColor(theme.label, for: .normal)
            btn.titleLabel?.font = UIFont.systemFont(
                ofSize: idx == 0 ? 16 : 15,
                weight: idx == 0 ? .semibold : .regular
            )
            btn.backgroundColor = idx == 0 ? theme.pillBackground : .clear
            btn.layer.cornerRadius = 6
            btn.contentEdgeInsets = UIEdgeInsets(top: 4, left: 10, bottom: 4, right: 10)
            btn.addAction(UIAction { [weak self] _ in
                self?.selectCandidate(cand)
            }, for: .touchUpInside)
            stack.addArrangedSubview(btn)
        }
        candidateScrollView?.setContentOffset(.zero, animated: false)
    }

    private func selectCandidate(_ candidate: PinyinCandidate) {
        let consumed = min(candidate.matchedLength, composingPinyin.count)
        // 记住用户这次的选择，下次同样拼音优先展示（不覆盖正确全拼，只做同一输入内的偏好）
        if consumed > 0 {
            let consumedPinyin = String(composingPinyin.prefix(consumed))
            PinyinEngine.shared.noteUserSelection(input: consumedPinyin, text: candidate.text)
        }
        textDocumentProxy.insertText(candidate.text)
        spaceTaps = 0
        if consumed >= composingPinyin.count {
            clearComposing()
        } else {
            composingPinyin.removeFirst(consumed)
            updatePinyinCandidates()
        }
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
        clearComposing()
        if !raw.isEmpty {
            textDocumentProxy.insertText(raw)
        }
    }

    private func clearComposing() {
        cloudPinyinWorkItem?.cancel()
        pinyinQueryToken += 1
        composingPinyin = ""
        currentCandidates = []
        pinyinPreviewLabel?.text = ""
        if case .composing = topBarState {
            topBarState = .idle
            updateTopBarVisibility()
        }
    }

    // MARK: - 任意 App 复制后「翻译剪贴板」询问栏

    private func observePasteboard() {
        pasteboardObserver = NotificationCenter.default.addObserver(
            forName: UIPasteboard.changedNotification,
            object: nil,
            queue: .main
        ) { [weak self] _ in
            self?.checkPasteboardForNewContent()
        }
    }

    private func checkPasteboardForNewContent() {
        guard hasFullAccess else { return }
        guard composingPinyin.isEmpty, !isTranslating else { return }
        // hasStrings 与 changeCount 不会触发 iOS 16+ 的「允许粘贴」系统弹窗
        let pb = UIPasteboard.general
        guard pb.hasStrings else { return }
        let changeCount = pb.changeCount
        let handled = UserDefaults.standard.integer(forKey: Self.handledPasteboardKey)
        guard changeCount != handled else { return }

        if case .clipboardResult = topBarState { return }
        if case .clipboardTranslating = topBarState { return }

        topBarState = .clipboardPrompt
        updateTopBarVisibility()
    }

    private func markCurrentPasteboardHandled() {
        UserDefaults.standard.set(UIPasteboard.general.changeCount, forKey: Self.handledPasteboardKey)
    }

    private func onClipboardPrimaryAction() {
        switch topBarState {
        case .clipboardPrompt:
            translateClipboardContent()
        case .clipboardResult(let translated):
            textDocumentProxy.insertText(translated)
            dismissClipboardBar()
            setStatus("已填入剪贴板译文 ✓")
        default:
            break
        }
    }

    private func onClipboardSecondaryAction() {
        guard case .clipboardResult(let translated) = topBarState else { return }
        UIPasteboard.general.string = translated
        markCurrentPasteboardHandled()
        dismissClipboardBar()
        setStatus("已复制译文 ✓")
    }

    private func dismissClipboardBar() {
        markCurrentPasteboardHandled()
        clipboardResultText = nil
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
        markCurrentPasteboardHandled()
        let raw = (UIPasteboard.general.string ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty else {
            dismissClipboardBar()
            return
        }
        let clipped = raw.count > 1800 ? String(raw.prefix(1800)) : raw
        topBarState = .clipboardTranslating
        updateTopBarVisibility()

        translateToken += 1
        let token = translateToken
        KeyboardTranslator.translate(clipped) { [weak self] result in
            guard let self = self, token == self.translateToken else { return }
            guard let translated = result?.text, !translated.isEmpty else {
                self.topBarState = .idle
                self.setStatus("剪贴板翻译失败，请检查网络")
                return
            }
            self.clipboardResultText = translated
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

        // 拼音组合态下，空格优先上屏首选候选词，不计入三连空格翻译
        if !composingPinyin.isEmpty {
            commitFirstCandidateOrRaw()
            return
        }

        spaceTaps += 1
        if spaceTaps >= 3 {
            spaceTaps = 0
            resetTapsWorkItem?.cancel()
            translateCurrentLine()
            return
        }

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
        let content = line.trimmingCharacters(in: .whitespaces)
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

            for _ in 0..<line.count {
                self.textDocumentProxy.deleteBackward()
            }
            self.textDocumentProxy.insertText(result.text)
            self.setStatus(result.online ? "已翻译 ✓" : "已翻译 ✓（离线词表）")
        }
    }
}
