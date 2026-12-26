import Foundation

let suiteName = "com.manggo.pinyin.engine.tests"
let defaults = UserDefaults(suiteName: suiteName)!
defaults.removePersistentDomain(forName: suiteName)
let engine = PinyinEngine.shared
engine.userChoiceDefaults = defaults
engine.resetUserChoices()

var failures = 0

func checkTop(_ input: String, _ expected: String) {
    let start = Date()
    let cands = engine.offlineCandidates(for: input)
    let ms = Date().timeIntervalSince(start) * 1000
    let top = cands.first?.text ?? ""
    let listed = cands.prefix(5).map { "\($0.text)(\($0.kind.rawValue))" }.joined(separator: " ")
    if top == expected {
        print(String(format: "OK   %6.2fms %@ -> %@ | %@", ms, input, top, listed))
    } else {
        failures += 1
        print(String(format: "FAIL %6.2fms %@ -> %@ (expected %@) | %@", ms, input, top, expected, listed))
    }
}

// 1) 连拼整句（离线整句解码）
let sentenceCases: [(String, String)] = [
    ("jintiantianqihenhao", "今天天气很好"),
    ("woxiangni", "我想你"),
    ("wozaijiadengni", "我在家等你"),
    ("mingtianyiqiqukandianying", "明天一起去看电影"),
    ("wanshangchishenme", "晚上吃什么"),
    ("wobuzhidao", "我不知道"),
    ("nihaoma", "你好吗"),
    ("zaijian", "再见"),
    ("wanan", "晚安"),
    ("xiexie", "谢谢"),
    ("duibuqi", "对不起"),
    ("meiguanxi", "没关系"),
    ("zhegezenmemai", "这个怎么买"),
    ("duoshaoqian", "多少钱"),
    ("jintianjiaban", "今天加班"),
    ("woyaohuijia", "我要回家"),
    ("shengrikuaile", "生日快乐"),
    ("xinniankuaile", "新年快乐"),
    ("henkaixinrenshini", "很开心认识你"),
    ("wojuedehenbucuo", "我觉得很不错"),
    ("woxihuanni", "我喜欢你"),
    ("taihaole", "太好了"),
    ("wohuilaile", "我回来了"),
    ("chifanlema", "吃饭了吗"),
    ("zaishangban", "在上班"),
    ("zhunbeihaolema", "准备好了吗"),
    ("shifoukeyi", "是否可以"),
    ("xiezhengque", "写正确"),
    ("kuaile", "快乐"),
    ("xianzai", "现在"),
    ("fangan", "方案"),
    ("jintian", "今天"),
    ("nihao", "你好"),
    ("yinhang", "银行"),
    ("chongqing", "重庆"),
    ("zhangda", "长大"),
    ("maifangzi", "买房子"),
    ("juede", "觉得"),
    ("shuijiao", "睡觉"),
    ("yinyue", "音乐"),
    ("lvxing", "旅行"),
    ("nvpengyou", "女朋友"),
    ("woyijingdaole", "我已经到了"),
    ("qingwenzenmeyang", "请问怎么样"),
    ("daolegaosuwomen", "到了告诉我们"),
    ("jintiantianqi", "今天天气"),
    ("shurufagongzuozhengchangma", "输入法工作正常吗"),
    ("zhongguorenmin", "中国人民"),
    ("womeiyouqianle", "我没有钱了"),
    ("womaiyibeikafei", "我买一杯咖啡"),
    ("womenyiqiquba", "我们一起去吧"),
    ("wozaina", "我在哪"),
    ("zhengjian", "证件"),
    ("jiaofei", "缴费"),
    ("jiazhao", "驾照"),
    ("zhuzhi", "住址"),
    ("shuidianranqi", "水电燃气"),
    ("shenfenzheng", "身份证"),
    ("yinhangka", "银行卡"),
    ("xinyongka", "信用卡"),
    ("yanzhengma", "验证码"),
    ("woyoumeiguozhuzhideshuidianranqi", "我有美国住址的水电燃气"),
]
for (input, expected) in sentenceCases { checkTop(input, expected) }

// 1b) 同音多词 & 单音节单字完整展示（不再硬截断在 2 个词 / 23 个单字）
let shishiWords = Set(engine.offlineCandidates(for: "shishi").map { $0.text })
for required in ["事实", "试试", "实施", "实时", "时事", "逝世", "史诗"] {
    if !shishiWords.contains(required) {
        failures += 1
        print("FAIL shishi missing homophone: \(required) (got \(shishiWords.count) candidates)")
    }
}
print("OK   shishi homophones count=\(shishiWords.count)")

for (syl, ch) in [("zhi", "址"), ("jiao", "缴"), ("jia", "驾"), ("bei", "呗")] {
    let cands = engine.offlineCandidates(for: syl)
    if cands.contains(where: { $0.text == ch }) {
        print("OK   single-syllable \(syl) includes \(ch) (total \(cands.count) cands)")
    } else {
        failures += 1
        print("FAIL single-syllable \(syl) missing \(ch) (total \(cands.count) cands)")
    }
}

// 2) 未输完补全（不吞字、不误删）
for (input, expected) in [("nih", "你好"), ("jintiantianq", "今天天气"), ("jintiant", "今天"), ("jintiantianqihao", "今天天气好")] {
    checkTop(input, expected)
}

// 3) 容错（非法输入 -> 纠错）
for (input, expected) in [("nihoa", "你好"), ("nihap", "你好"), ("niihao", "你好")] {
    checkTop(input, expected)
}

// 4) 简拼 / 单声母
for (input, expected) in [("nh", "你好"), ("wm", "我们"), ("jttq", "今天天气"), ("zg", "中国"), ("bj", "北京"),
                          ("z", "在"), ("zh", "这"), ("ch", "出"), ("n", "你")] {
    checkTop(input, expected)
}

// 5) 保守性：合法全拼的精确候选不能被纠错顶掉
let conservativeCases: [(String, [String])] = [
    ("jitian", ["几天"]),
    ("jintan", ["进谈", "今天"]),
    ("si", ["死", "四"]),
]
for (input, expectedFirst) in conservativeCases {
    let cands = engine.offlineCandidates(for: input)
    let first = cands.first?.text ?? ""
    if first == expectedFirst[0] {
        print("OK   conservative \(input) -> \(cands.prefix(8).map { $0.text }.joined(separator: " "))")
    } else {
        failures += 1
        print("FAIL conservative \(input) top=\(first) expected=\(expectedFirst[0])")
    }
}

// 6) 任何输入都不会吞掉原始拼音：候选非空且兜底包含原始字母
for input in ["nih", "nihoa", "xyzq", "jintiantianq", "si", "z", "n"] {
    let cands = engine.offlineCandidates(for: input)
    if cands.isEmpty || cands.last?.kind != .raw || cands.last?.text != input {
        failures += 1
        print("FAIL raw fallback \(input): last=\(String(describing: cands.last))")
    }
}

// 7) 分节预览
let preview = engine.segmentedPreview("fangan")
if preview == "fang'an" {
    print("OK   preview fangan -> \(preview)")
} else {
    failures += 1
    print("FAIL preview fangan -> \(preview)")
}

// 8) 用户词频记忆
_ = engine.offlineCandidates(for: "jitian")
engine.noteUserSelection(input: "jitian", text: "今天")
if engine.offlineCandidates(for: "jitian").first?.text == "今天" {
    print("OK   user choice remembered")
} else {
    failures += 1
    print("FAIL user choice not remembered")
}
engine.resetUserChoices()

// 9) 云端候选保守合并：不顶掉本地首个精确候选；不接受未完整覆盖输入的云端候选
let local = engine.offlineCandidates(for: "nihao")
let fakeCloud = [
    PinyinCandidate(text: "你号", matchedLength: 5, kind: .cloud),
    PinyinCandidate(text: "你好呀", matchedLength: 1, kind: .cloud),
]
let merged = engine.mergeCloudCandidates(fakeCloud, with: local, input: "nihao")
if merged.first?.text == "你好",
   !merged.contains(where: { $0.text == "你好呀" }),
   merged.contains(where: { $0.text == "你号" && $0.matchedLength == 5 }) {
    print("OK   cloud merge conservative")
} else {
    failures += 1
    print("FAIL cloud merge: \(merged.map { "\($0.text)#\($0.matchedLength)" })")
}

// 10) 性能（预热后）
let perfInputs = ["jintiantianqihenhao", "woyaoqumaifangzi", "nihoa", "nihap", "jintiantianq", "ni", "jintian"]
let perfStart = Date()
var calls = 0
for _ in 0..<100 {
    for p in perfInputs {
        _ = engine.offlineCandidates(for: p)
        calls += 1
    }
}
let perfMs = Date().timeIntervalSince(perfStart) * 1000
print(String(format: "PERF %.3f ms/call (%d calls)", perfMs / Double(calls), calls))

defaults.removePersistentDomain(forName: suiteName)
print(failures == 0 ? "ALL TESTS PASSED" : "FAILURES: \(failures)")
exit(failures == 0 ? 0 : 1)
