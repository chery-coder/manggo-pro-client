import Foundation

/// 一条中文拼音候选词。
struct PinyinCandidate: Equatable {
    /// 上屏文本（汉字或词组）
    let text: String
    /// 该候选消耗掉的拼音字母数（用于部分选词后保留剩余未确认拼音）
    let matchedLength: Int
}

/// ManggoKeyboard 内置的轻量级中英文拼音引擎（本地零延迟 + 联网整句增强）。
///
/// 设计约束（适配 iOS Keyboard Extension 严格内存上限）：
/// - 本地层：内置 GB2312 一级 3,755 常用简体字（含高频重排与多音字）+ 300+ 高频词组与简拼，
///   支持多音节动态切分与整句贪心拼装，离线 / 弱网 / 未开完全访问下仍可 0ms 流畅打字。
/// - 云端层：开启「允许完全访问」时异步请求 Google Input Tools 整句拼音接口（1.8s 超时 + 60s 失败冷却 + NSCache），
///   返回后把高准确度整句联想（含精确 matched_length）平滑前置到候选栏首位。
final class PinyinEngine {

    static let shared = PinyinEngine()

    private lazy var singleCharMap: [String: [String]] = {
        var map: [String: [String]] = [:]
        map.reserveCapacity(420)
        for line in Self.rawSingleLexicon.split(separator: "\n") {
            guard let colon = line.firstIndex(of: ":") else { continue }
            let py = String(line[..<colon])
            let chars = line[line.index(after: colon)...].map { String($0) }
            if !chars.isEmpty {
                map[py] = chars
            }
        }
        return map
    }()

    private lazy var phraseMap: [String: [String]] = {
        var map: [String: [String]] = [:]
        map.reserveCapacity(360)
        for line in Self.rawPhraseLexicon.split(separator: "\n") {
            guard let colon = line.firstIndex(of: ":") else { continue }
            let py = String(line[..<colon])
            let words = line[line.index(after: colon)...]
                .split(separator: "/")
                .map(String.init)
            if !words.isEmpty {
                map[py] = words
            }
        }
        return map
    }()

    private lazy var validSyllables: Set<String> = Set(singleCharMap.keys)

    private static let cloudSession: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 1.8
        config.timeoutIntervalForResource = 2.2
        config.waitsForConnectivity = false
        return URLSession(configuration: config)
    }()

    private let cloudCache: NSCache<NSString, NSArray> = {
        let c = NSCache<NSString, NSArray>()
        c.countLimit = 300
        return c
    }()

    private var cloudCooldownUntil: Date?
    private let stateLock = NSLock()

    private init() {}

    // MARK: - 分节展示（如 "nihao" -> "ni'hao"）

    func segmentedPreview(_ rawInput: String) -> String {
        let input = normalize(rawInput)
        guard !input.isEmpty else { return "" }
        return segment(input).joined(separator: "'")
    }

    // MARK: - 离线即时候选（< 1ms）

    func offlineCandidates(for rawInput: String, limit: Int = 24) -> [PinyinCandidate] {
        let input = normalize(rawInput)
        guard !input.isEmpty else { return [] }

        var result: [PinyinCandidate] = []
        var seen = Set<String>()

        func append(_ text: String, length: Int) {
            guard !text.isEmpty, length > 0, length <= input.count else { return }
            let key = "\(text)#\(length)"
            guard seen.insert(key).inserted else { return }
            result.append(PinyinCandidate(text: text, matchedLength: length))
        }

        // 1. 完整词组 / 简拼精确命中
        if let exactPhrases = phraseMap[input] {
            for word in exactPhrases {
                append(word, length: input.count)
            }
        }

        // 2. 多音节切分并拼装整句候选
        let syllables = segment(input)
        if syllables.count > 1 {
            var assembled = ""
            var consumed = 0
            var idx = 0
            while idx < syllables.count {
                var matchedPhrase = false
                for span in stride(from: min(4, syllables.count - idx), through: 2, by: -1) {
                    let joined = syllables[idx..<(idx + span)].joined()
                    if let hit = phraseMap[joined]?.first {
                        assembled += hit
                        consumed += joined.count
                        idx += span
                        matchedPhrase = true
                        break
                    }
                }
                if matchedPhrase { continue }

                let syl = syllables[idx]
                if let firstChar = firstCharForSyllable(syl) {
                    assembled += firstChar
                    consumed += syl.count
                    idx += 1
                } else {
                    break
                }
            }
            if !assembled.isEmpty && consumed > 0 {
                append(assembled, length: consumed)
            }

            // 前缀多音节词组（如 "jintiantianqi" 除整句外也提供 "今天"）
            if syllables.count >= 2 {
                for span in stride(from: min(4, syllables.count), through: 2, by: -1) {
                    let prefixKey = syllables[0..<span].joined()
                    if let hits = phraseMap[prefixKey] {
                        for w in hits {
                            append(w, length: prefixKey.count)
                        }
                    }
                }
            }
        }

        // 3. 完整单音节候选字
        if let exactChars = singleCharMap[input] {
            for ch in exactChars {
                append(ch, length: input.count)
                if result.count >= limit { return result }
            }
        }

        // 4. 首音节候选字（便于长串拼音逐字/逐词选取）
        if let firstSyl = syllables.first {
            if let chars = singleCharMap[firstSyl] {
                for ch in chars {
                    append(ch, length: firstSyl.count)
                    if result.count >= limit { return result }
                }
            }
            if firstSyl.count == input.count && singleCharMap[firstSyl] == nil {
                let prefixMatches = singleCharMap.keys
                    .filter { $0.hasPrefix(input) }
                    .sorted { $0.count != $1.count ? $0.count < $1.count : $0 < $1 }
                for key in prefixMatches.prefix(8) {
                    if let ch = singleCharMap[key]?.first {
                        append(ch, length: input.count)
                        if result.count >= limit { return result }
                    }
                }
            }
        }

        // 5. 词组前缀联想（如输 "nih" 即提示 "你好"）
        if result.count < limit && input.count >= 2 {
            let prefixKeys = phraseMap.keys
                .filter { $0.hasPrefix(input) && $0 != input }
                .sorted { $0.count < $1.count }
            for key in prefixKeys.prefix(6) {
                if let w = phraseMap[key]?.first {
                    append(w, length: input.count)
                    if result.count >= limit { break }
                }
            }
        }

        return result
    }

    // MARK: - 联网整句拼音增强（Google Input Tools，自动缓存与失败冷却）

    func fetchCloudCandidates(for rawInput: String,
                              completion: @escaping ([PinyinCandidate]?) -> Void) {
        let input = normalize(rawInput)
        guard !input.isEmpty else {
            DispatchQueue.main.async { completion(nil) }
            return
        }

        if let cached = cloudCache.object(forKey: input as NSString) as? [PinyinCandidate] {
            DispatchQueue.main.async { completion(cached) }
            return
        }

        stateLock.lock()
        let inCooldown = (cloudCooldownUntil.map { Date() < $0 }) ?? false
        stateLock.unlock()
        if inCooldown {
            DispatchQueue.main.async { completion(nil) }
            return
        }

        var comps = URLComponents(string: "https://inputtools.google.com/request")
        comps?.queryItems = [
            URLQueryItem(name: "text", value: input),
            URLQueryItem(name: "itc", value: "zh-t-i0-pinyin"),
            URLQueryItem(name: "num", value: "10"),
            URLQueryItem(name: "cp", value: "0"),
            URLQueryItem(name: "cs", value: "1"),
            URLQueryItem(name: "ie", value: "utf-8"),
            URLQueryItem(name: "oe", value: "utf-8"),
        ]
        guard let url = comps?.url else {
            DispatchQueue.main.async { completion(nil) }
            return
        }

        var request = URLRequest(url: url)
        request.setValue("Mozilla/5.0", forHTTPHeaderField: "User-Agent")

        Self.cloudSession.dataTask(with: request) { [weak self] data, response, error in
            guard let self = self else { return }
            guard error == nil,
                  let http = response as? HTTPURLResponse,
                  (200..<300).contains(http.statusCode),
                  let data = data,
                  let parsed = Self.parseGoogleCandidates(data, inputLength: input.count),
                  !parsed.isEmpty else {
                self.stateLock.lock()
                self.cloudCooldownUntil = Date().addingTimeInterval(60)
                self.stateLock.unlock()
                DispatchQueue.main.async { completion(nil) }
                return
            }

            self.stateLock.lock()
            self.cloudCooldownUntil = nil
            self.stateLock.unlock()
            self.cloudCache.setObject(parsed as NSArray, forKey: input as NSString)
            DispatchQueue.main.async { completion(parsed) }
        }.resume()
    }

    private static func parseGoogleCandidates(_ data: Data, inputLength: Int) -> [PinyinCandidate]? {
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [Any],
              root.count >= 2,
              (root[0] as? String) == "SUCCESS",
              let outer = root[1] as? [Any],
              let firstGroup = outer.first as? [Any],
              firstGroup.count >= 2,
              let words = firstGroup[1] as? [String] else {
            return nil
        }

        var matchedLengths: [Int] = []
        if firstGroup.count >= 4,
           let meta = firstGroup[3] as? [String: Any],
           let lens = meta["matched_length"] as? [Int] {
            matchedLengths = lens
        }

        var out: [PinyinCandidate] = []
        out.reserveCapacity(words.count)
        for (idx, word) in words.enumerated() where !word.isEmpty {
            let len = idx < matchedLengths.count ? min(max(1, matchedLengths[idx]), inputLength) : inputLength
            out.append(PinyinCandidate(text: word, matchedLength: len))
        }
        return out
    }

    // MARK: - 内部切分工具

    private func normalize(_ raw: String) -> String {
        raw.lowercased().filter { $0 >= "a" && $0 <= "z" }
    }

    private func firstCharForSyllable(_ syl: String) -> String? {
        if let ch = singleCharMap[syl]?.first { return ch }
        if let prefix = singleCharMap.keys.filter({ $0.hasPrefix(syl) }).sorted().first {
            return singleCharMap[prefix]?.first
        }
        return nil
    }

    private func segment(_ input: String) -> [String] {
        let chars = Array(input)
        let n = chars.count
        var result: [String] = []
        var i = 0
        while i < n {
            var bestLen = 0
            let maxLen = min(6, n - i)
            for len in stride(from: maxLen, through: 1, by: -1) {
                let candidate = String(chars[i..<(i + len)])
                if validSyllables.contains(candidate) {
                    if i + len < n && len > 1 {
                        let nextStart = String(chars[i + len])
                        let nextCanStart = validSyllables.contains(where: { $0.hasPrefix(nextStart) })
                        if !nextCanStart { continue }
                    }
                    bestLen = len
                    break
                }
            }
            if bestLen > 0 {
                result.append(String(chars[i..<(i + bestLen)]))
                i += bestLen
            } else {
                let tail = String(chars[i..<n])
                if tail.count <= 2 && validSyllables.contains(where: { $0.hasPrefix(tail) }) {
                    result.append(tail)
                    break
                }
                result.append(String(chars[i]))
                i += 1
            }
        }
        return result
    }

    // MARK: - 离线词库数据（GB2312 一级 3,755 字 + 高频重排 + 常用词组）

    private static let rawSingleLexicon = """
a:啊阿呵
ai:爱矮唉哎哀埃癌碍挨皑蔼艾隘
an:安按案暗岸俺鞍氨胺
ang:昂肮盎
ao:奥傲熬澳凹袄敖翱懊
ba:把吧八爸巴拔罢霸芭捌扒叭笆疤跋靶耙坝
bai:白百摆败拜柏佰稗
ban:办班半版板般搬扮伴斑扳颁拌瓣绊
bang:帮棒绑榜傍邦梆膀磅蚌镑谤
bao:包保报宝抱暴饱薄爆胞苞褒雹堡豹鲍
bei:被北杯背备倍悲碑辈卑贝钡狈惫焙
ben:本奔笨苯
beng:崩蹦泵绷甭迸
bi:比必笔闭币避毕壁鼻彼逼鄙碧蓖蔽毙毖庇痹敝弊臂陛
bian:变边便遍编辩辨扁鞭贬卞辫
biao:表标票彪膘
bie:别憋瘪鳖
bin:宾滨濒彬斌摈
bing:并病冰兵饼柄丙秉炳
bo:波博播拨伯玻薄泊勃剥菠钵搏铂箔帛舶脖膊渤驳卜
bu:不步部布补捕堡哺埠簿怖埔
ca:擦
cai:才菜财彩猜采裁材踩睬蔡
can:参餐残惨灿惭蚕
cang:藏仓苍舱沧
cao:草操槽曹糙
ce:测策册侧厕
ceng:曾层蹭
cha:查差茶插察叉岔茬碴搽诧
chai:拆柴差豺
chan:产缠禅颤馋铲搀掺蝉谗阐
chang:长常场唱厂尝肠偿畅倡昌猖敞
chao:超朝潮吵炒抄嘲钞巢
che:车彻撤扯澈掣
chen:陈沉晨尘称趁臣衬郴辰忱
cheng:成城程称承诚乘呈撑澄橙惩逞骋秤
chi:吃持迟池尺齿赤翅斥痴弛驰耻侈炽
chong:冲充重虫宠崇
chou:抽愁丑臭筹酬仇稠畴踌绸瞅
chu:出处初除触楚厨储畜橱躇锄雏滁础矗搐
chuan:传穿船川串喘
chuang:创窗床闯疮
chui:吹垂锤炊
chun:春纯唇蠢醇椿淳
chuo:戳绰
chv:吹炊捶锤垂戳绰
chvi:揣
chvn:川穿椽传船喘串
chvng:疮窗幢床闯创
ci:次词此辞刺慈磁瓷赐疵茨雌伺
cong:从聪丛匆葱囱
cou:凑
cu:粗促醋簇
cuan:窜篡
cui:催脆翠摧粹
cun:存村寸
cuo:错措搓挫撮
cv:摧崔催脆瘁粹淬翠磋撮搓措挫错
cvn:蹿篡窜
da:大打达答搭瘩
dai:带代待袋戴呆贷逮歹傣殆怠
dan:但单担淡蛋弹胆诞丹耽郸掸旦氮惮
dang:当党档挡荡
dao:到道倒刀导岛稻盗悼捣蹈祷
de:的得地德
deng:等灯登凳瞪蹬邓
di:地第低底的敌弟帝递滴抵堤迪笛狄涤翟嫡蒂缔
dian:点电店典垫颠殿淀掂滇碘靛佃甸惦奠
diao:调掉吊钓雕碉叼凋刁
die:跌叠蝶爹碟迭谍
ding:定顶订丁盯钉鼎叮锭
diu:丢
dong:东动懂冬洞冻董栋侗恫
dou:都斗豆抖陡兜逗痘
du:读度都独毒肚堵渡督赌犊睹杜镀妒
duan:段短断端锻
dui:对队堆兑
dun:顿盾蹲吨钝炖墩敦囤遁
duo:多朵夺躲堕舵
dv:堆兑队对掇哆多夺垛躲朵跺舵剁惰堕
dvn:端短锻段断缎
e:饿恶额鹅哦俄阿扼蛾峨讹娥厄遏鄂
ei:诶
en:恩嗯
er:二而儿耳尔饵洱贰
fa:发法罚乏伐阀筏珐
fan:反饭翻烦范繁泛凡贩犯藩帆番樊矾钒返
fang:放方房防访仿芳妨坊肪纺
fei:非飞费肥肺废沸菲啡匪诽吠
fen:分份粉纷奋愤氛坟芬酚吩焚汾忿粪
feng:风封丰峰疯锋缝逢奉凤枫蜂烽冯讽
fo:佛
fou:否
fu:服复福付父副夫富负附府幅扶浮符妇肤辅佛敷孵拂辐氟伏俘涪袱弗甫抚俯釜斧腑腐赴覆赋傅阜腹讣缚咐
ga:嘎咖噶
gai:该改盖概钙溉
gan:干感敢赶甘肝杆尴柑竿秆赣
gang:刚钢港岗纲缸扛冈肛杠
gao:高告搞稿糕膏篙皋羔镐
ge:个各哥歌格割隔革阁鸽搁戈胳疙葛铬咯
gei:给
gen:跟根
geng:更耕梗耿庚羹埂
gong:工公功共供攻宫恭弓贡龚躬巩汞拱
gou:够狗购构沟勾钩苟垢
gu:古故股顾固鼓骨姑孤谷估雇辜菇咕箍沽蛊
gua:挂瓜刮寡
guai:怪乖拐
guan:关管官观馆惯冠贯灌
guang:光广逛
gui:贵规归鬼柜轨桂跪龟
gun:滚棍辊
guo:国过果锅郭裹
gv:刮瓜剐寡挂褂瑰规圭硅归龟闺轨鬼诡癸桂柜跪贵刽锅郭国果裹过
gvi:乖拐怪
gvn:棺关官冠观管馆罐惯灌贯
gvng:光广逛
ha:哈蛤
hai:还海害孩咳骇骸氦亥
han:汉喊含寒汗旱韩函涵酣憨邯罕翰撼捍憾悍焊
hang:行航杭夯
hao:好号豪耗毫浩壕嚎郝貉
he:和喝合河何核盒贺荷赫呵菏禾阂涸褐鹤
hei:黑嘿
hen:很恨狠痕
heng:横衡恒哼亨
hong:红洪宏轰虹烘鸿哄弘
hou:后候厚猴喉吼侯
hu:护户呼湖互虎胡乎糊忽狐瑚壶葫蝴弧唬沪
hua:话花画化划华滑哗
huai:坏怀淮徊
huan:换还欢环缓唤患幻
huang:黄慌皇荒晃谎煌
hui:会回汇惠灰挥辉毁悔慧绘
hun:婚混魂昏浑荤
huo:活火或货获伙祸惑豁
hv:花哗华猾滑画划化话灰挥辉徽恢蛔回毁悔慧卉惠晦贿秽会烩汇讳诲绘豁活伙火获或惑霍货祸
hvi:槐徊怀淮坏
hvn:欢环桓缓换患唤痪豢焕涣宦幻
hvng:荒慌黄磺蝗簧皇凰惶煌晃幌恍谎
ji:几机记计己及级极急集即基击鸡季技寄纪既济际绩继积激圾畸稽箕肌饥迹讥姬缉吉棘辑籍疾汲嫉挤脊蓟冀伎祭剂悸寂忌妓藉
jia:家加假价架驾嫁佳嘉夹甲枷荚颊贾钾稼茄
jian:见间件建简坚减检渐健尖肩剑监兼践鉴剪键歼笺煎艰奸缄茧柬碱硷拣捡俭荐贱箭舰饯溅涧
jiang:将讲江降奖姜酱疆僵浆蒋桨匠
jiao:叫教交觉脚角较胶焦骄娇浇蕉椒礁郊搅铰矫侥狡饺缴绞剿酵轿窖
jie:接节解结界姐借街介届洁阶皆截戒揭秸劫桔杰捷睫竭芥疥诫
jin:今进金近紧尽仅禁劲巾津筋斤襟锦谨靳晋烬浸
jing:经精京静景警镜净竞境敬惊晶径荆兢茎睛鲸粳井颈痉靖竟
jiong:窘炯
jiu:就九久酒救旧究纠揪玖韭灸厩臼舅咎疚
ju:句局具居举据聚剧距巨拒俱鞠拘狙疽驹菊咀矩沮踞锯惧炬
juan:卷捐倦绢圈
jue:觉决绝掘嚼倔
jun:军均君俊菌峻钧竣浚郡骏
jv:嚼撅攫抉掘倔爵觉决诀绝
jvn:捐鹃娟倦眷卷绢
ka:卡咖喀
kai:开凯慨揩楷
kan:看刊砍堪勘槛坎
kang:抗康慷扛糠亢炕
kao:考靠烤拷
ke:可科客课克刻颗渴壳咳坷苛柯棵磕
ken:肯恳啃垦
keng:坑吭
kong:空控恐孔
kou:口扣抠寇
ku:苦哭酷库裤枯窟
kua:夸跨垮
kuai:快块筷会
kuan:宽款
kuang:况框狂矿旷
kui:亏愧溃窥馈
kun:困昆捆坤
kuo:扩阔括
kv:夸垮挎跨胯亏盔岿窥葵奎魁傀馈愧溃括扩廓阔
kvi:块筷侩快
kvn:宽款
kvng:匡筐狂框矿眶旷况
la:拉啦辣落蜡垃喇腊
lai:来赖莱
lan:蓝懒烂篮栏兰览拦缆婪阑澜谰揽滥
lang:浪狼朗廊琅榔郎
lao:老劳牢捞姥涝佬酪烙
le:了乐勒
lei:类累泪雷勒垒蕾镭磊儡擂肋
leng:冷愣棱楞
li:里理力立离历利例礼丽李粒励厉梨厘犁黎篱狸漓鲤莉荔吏栗砾傈俐痢沥隶璃哩
lia:俩
lian:连联练脸恋怜链廉莲镰涟帘敛炼
liang:两量亮良凉粮梁辆谅粱晾
liao:聊料了辽疗僚撩燎寥潦撂镣廖
lie:列烈裂猎劣
lin:林临邻淋磷琳霖鳞凛赁吝拎
ling:领令零灵另龄凌铃岭玲菱伶羚陵
liu:六流留刘柳溜硫琉榴馏瘤
long:龙隆笼拢聋咙窿垄陇
lou:楼漏露搂娄篓陋
lu:路录陆露炉鹿鲁芦卢颅庐掳卤虏麓碌赂潞禄戮
luan:乱卵
lue:略掠
lun:论轮伦沦抡仑纶
luo:落罗络逻螺裸洛
lv:绿旅律虑率滤履铝驴吕侣屡缕氯萝螺罗逻锣箩骡裸落洛骆络
lve:略掠
lvn:峦挛孪滦卵乱
ma:吗妈马骂麻码嘛抹玛蚂
mai:买卖麦迈埋脉
man:慢满漫曼蛮瞒馒蔓谩
mang:忙盲茫芒莽氓
mao:毛猫帽贸冒矛貌茂茅锚铆卯
me:么嘛
mei:没美每妹煤梅眉枚媒魅玫酶霉镁昧寐媚
men:们门闷
meng:梦猛蒙盟萌孟檬锰
mi:米密迷秘蜜谜弥眯醚靡糜觅泌幂
mian:面免棉眠绵勉冕娩缅
miao:秒妙苗描庙瞄藐渺
mie:灭蔑
min:民敏悯抿皿闽
ming:明名命鸣铭螟
miu:谬
mo:模末莫摸默魔墨抹磨陌摹蘑膜摩沫漠寞
mou:某谋牟
mu:目母木幕牧墓慕姆拇牡亩暮募睦穆
na:那拿哪纳呐钠娜
nai:奶耐乃奈氖
nan:南难男
nang:囊
nao:脑闹恼挠淖
ne:呢呐
nei:内哪馁
nen:嫩
neng:能
ni:你拟尼泥逆妮腻霓倪匿溺
nian:年念粘碾蔫拈撵捻
niang:娘酿
niao:鸟尿
nie:捏涅孽聂啮镊镍
nin:您
ning:宁凝拧柠狞泞
niu:牛扭纽钮
nong:农弄浓脓
nu:怒努奴
nuan:暖
nue:虐
nuo:诺挪糯
nv:女挪懦糯诺
nve:虐疟
nvn:暖
o:哦噢喔
ou:欧偶呕鸥藕殴沤
pa:怕爬趴帕啪琶
pai:拍排派牌徘湃
pan:判盘盼攀叛畔潘磐
pang:旁胖庞乓耪
pao:跑泡炮抛袍咆刨
pei:配陪赔培佩沛呸胚裴
pen:喷盆
peng:朋碰捧棚膨彭烹砰抨澎蓬硼篷鹏
pi:批皮疲脾匹啤劈屁譬辟坯砒霹披琵毗痞僻
pian:片偏篇骗便
piao:票飘漂瓢
pie:撇瞥
pin:品拼贫频聘
ping:平评苹瓶凭屏萍坪乒
po:破迫坡婆泼颇泊魄粕
pou:剖
pu:普铺扑谱朴葡瀑脯仆莆菩蒲圃浦曝
qi:起气期七器奇其企骑齐弃棋妻欺启漆栖戚凄柒沏歧畦崎脐旗祈祁岂乞契砌迄汽泣讫
qia:恰卡掐洽
qian:前钱千签浅欠迁牵谦铅潜扦钎仟乾黔钳遣谴堑嵌歉
qiang:强抢墙枪腔呛羌蔷
qiao:桥巧敲悄瞧乔侨壳橇锹鞘撬翘峭俏窍
qie:切且窃茄怯
qin:亲勤琴侵禽寝芹钦秦擒沁
qing:请清轻青情晴庆倾氢卿擎氰顷
qiong:穷琼
qiu:求球秋丘囚邱酋泅
qu:去区取趣曲驱屈趋渠蛆躯娶龋
quan:全权劝圈泉拳券
que:确却缺雀瘸
qun:群裙
qv:缺炔瘸却鹊榷确雀
qvn:圈颧权醛泉全痊拳犬券劝
ran:然燃染冉
rang:让嚷壤瓤攘
rao:绕扰饶
re:热惹
ren:人任认忍仁刃韧壬妊纫
reng:仍扔
ri:日
rong:容融荣溶绒茸戎蓉熔冗
rou:肉柔揉
ru:如入乳儒辱茹蠕孺汝褥
ruan:软
rui:瑞锐蕊
run:润闰
ruo:若弱
rv:蕊瑞锐若弱
rvn:软阮
sa:洒撒萨
sai:赛塞腮鳃
san:三散伞叁
sang:桑丧嗓
sao:扫骚嫂搔
se:色涩瑟
sen:森
seng:僧
sha:沙杀傻啥纱刹莎砂煞厦
shai:晒筛
shan:山善闪删衫扇擅陕珊苫杉煽赡膳汕缮
shang:上商伤尚赏晌墒裳
shao:少烧稍勺梢哨捎芍韶邵绍
she:设社射舍涉蛇舌摄奢赊赦慑
shei:谁
shen:什深身神审伸慎申肾渗砷呻娠绅沈婶甚
sheng:生声省胜升圣盛剩绳甥牲
shi:是时事实际使世市师十识试室适示始视势失石食史施湿匙狮诗尸虱拾蚀矢屎驶式士柿拭誓逝嗜噬仕侍释饰氏恃
shou:手收受首守售瘦寿兽授
shu:书数树属术输熟叔舒暑鼠疏述竖蔬枢梳殊抒淑赎孰薯曙署蜀黍束戍墅庶漱恕
shua:刷耍
shuai:率帅摔甩衰
shuan:拴栓
shuang:双爽霜
shui:水谁睡税
shun:顺瞬吮舜
shuo:说硕烁
shv:刷耍水睡税说硕朔烁
shvi:摔衰甩帅
shvn:栓拴
shvng:霜双爽
si:四思死司丝似私斯寺撕饲嘶肆嗣巳
song:送松宋颂耸诵怂讼
sou:搜艘嗽擞
su:诉速素苏俗宿塑肃酥粟僳溯
suan:算酸蒜
sui:岁虽随碎遂穗
sun:损孙笋
suo:所缩锁索唆
sv:虽隋随绥髓碎岁穗遂隧祟蓑梭唆缩琐索锁所
svn:酸蒜算
ta:他她它踏塌塔獭挞蹋拓
tai:太台态抬泰胎苔酞汰
tan:谈弹探叹坛炭贪坦摊毯坍瘫滩檀痰潭谭袒碳
tang:糖汤躺堂唐烫趟塘搪棠膛倘淌
tao:套逃讨桃陶涛掏滔绦萄淘
te:特
teng:疼腾藤誊
ti:提体题替梯踢啼剔锑蹄嚏惕涕剃屉
tian:天田添甜填舔恬腆
tiao:条跳调挑眺迢
tie:铁贴帖
ting:听停厅庭挺艇亭烃汀廷
tong:同通统痛童铜筒桐酮瞳彤桶捅
tou:头透投偷
tu:图土突涂吐徒途屠兔凸秃
tuan:团湍
tui:推退腿颓褪
tun:吞屯臀
tuo:拖脱托妥拓驼
tv:推颓腿蜕褪退拖托脱鸵陀驮驼椭妥唾
tvn:湍团
wa:哇挖娃瓦袜蛙洼
wai:外歪
wan:万完晚玩碗湾弯顽挽豌丸烷皖惋宛婉腕
wang:王望网往忘旺亡汪枉妄
wei:为位微未味围伟委卫维危尾唯喂违威巍韦桅惟潍苇萎伪纬蔚畏胃魏渭谓尉慰
wen:问文闻温稳吻蚊纹瘟紊
weng:翁嗡瓮
wo:我握卧窝沃蜗挝涡斡
wu:无五物务屋误午舞武雾污勿吴乌巫呜钨诬芜梧吾毋捂伍侮坞戊晤悟
xi:西喜洗系细息习戏吸希惜析稀席袭夕昔熙硒矽晰嘻锡牺悉膝熄烯溪汐犀檄媳铣隙
xia:下夏吓瞎狭峡霞虾匣辖暇侠
xian:先现线显限险鲜县闲仙献咸贤嫌宪弦掀锨纤衔舷涎腺馅羡陷
xiang:想向像象响香乡箱项相详享降厢镶襄湘翔祥巷橡
xiao:小笑校晓消效销肖宵削哮萧硝霄嚣淆孝啸
xie:写谢些鞋协斜血泄歇械携胁楔蝎挟邪谐卸蟹懈泻屑
xin:新心信辛欣薪芯锌忻衅
xing:行性星兴形型醒姓幸刑杏腥猩惺邢
xiong:兄胸雄熊凶匈汹
xiu:修休秀袖绣锈嗅羞朽
xu:需许续序虚须徐蓄叙恤墟戌嘘酗旭絮婿绪吁
xuan:选宣旋悬玄轩喧
xue:学雪血削穴靴
xun:寻训讯迅循旬勋巡熏询驯殉汛逊
xv:削靴薛学穴雪血
xvn:轩喧宣悬旋玄选癣眩绚
ya:呀压亚牙雅鸭押芽哑崖鸦丫蚜衙涯讶轧
yan:眼言研演严验烟盐沿颜延岩宴咽厌焰焉阉淹蜒阎炎奄掩衍艳堰燕砚雁唁彦谚
yang:样养阳洋央扬羊氧仰痒殃鸯秧杨佯疡漾
yao:要药腰摇遥邀咬耀妖瑶尧窑谣姚舀钥
ye:也业夜页叶爷野液椰噎耶冶掖曳腋
yi:一以已意医议义易衣移艺益亿疑依仪遗译宜翼椅壹揖铱伊颐夷胰沂姨彝蚁倚乙矣抑邑屹役臆逸肄疫亦裔毅忆溢诣谊异翌绎
yin:因音引银印阴饮隐姻吟茵荫殷淫寅尹
ying:应影英营迎硬赢映婴鹰盈樱缨莹萤荧蝇颖
yo:哟
yong:用永拥勇泳涌佣庸臃痈雍踊蛹咏恿
you:有又由友右游油优邮幼犹诱忧幽悠尤铀酉佑釉
yu:与于语雨鱼育预遇余玉域欲愈宇羽愉娱狱浴迂淤盂榆虞愚舆俞逾渝渔隅予屿禹芋郁喻峪御誉寓裕豫驭
yuan:元原远院员愿圆园源缘怨援渊
yue:月越约阅乐跃悦岳粤
yun:运云允匀孕晕韵蕴耘郧陨酝
yv:曰约越跃岳粤月悦阅
yvn:鸳渊冤元垣袁原援辕园员圆猿源缘远苑愿怨院
za:杂砸咋扎匝
zai:在再载栽灾宰仔哉
zan:赞咱暂攒
zang:藏脏葬赃
zao:早造遭糟澡灶噪枣燥凿藻蚤躁皂
ze:则责择泽
zei:贼
zen:怎
zeng:增曾赠憎
zha:扎炸渣眨闸诈喳札铡栅榨乍柞
zhai:摘窄债宅斋寨
zhan:站展战占粘斩暂盏崭瞻毡詹沾辗蘸栈湛绽
zhang:长张章掌账涨障丈帐胀樟彰漳杖仗瘴
zhao:找照着招朝赵罩兆爪昭沼肇召
zhe:这着者折浙遮哲蔗蛰辙锗
zhen:真针阵震镇珍振诊枕斟甄砧臻贞侦疹帧
zheng:正政整争证征郑症蒸挣睁狰怔拯
zhi:只知之直指纸至制治质志值支织职执植止智置滞芝枝吱蜘肢脂汁殖侄址趾旨挚掷致帜峙秩稚炙痔窒
zhong:中种重众钟忠终肿仲盅衷
zhou:周洲舟州轴昼皱骤粥诌肘帚咒宙
zhu:主住注助著祝柱筑猪竹逐煮朱珠嘱株蛛诸诛烛拄瞩蛀贮铸驻
zhua:抓爪
zhuai:拽
zhuan:转专传赚砖撰
zhuang:装状撞庄壮妆桩
zhui:追坠缀锥
zhun:准谆
zhuo:桌捉着卓琢酌拙
zhv:抓椎锥追赘坠缀捉拙卓桌茁酌啄灼浊
zhvi:拽
zhvn:专砖转撰赚篆
zhvng:桩庄装妆撞壮状
zi:自字子资紫仔姿滋咨姊兹淄孜籽滓渍
zong:总宗纵综棕踪鬃
zou:走奏揍邹
zu:组族足祖阻租卒诅
zuan:钻纂
zui:最嘴罪醉
zun:尊遵
zuo:做作坐座左昨佐
zv:琢嘴醉最罪昨左佐做作坐座
zvn:钻纂
"""

    private static let rawPhraseLexicon = """
anquan:安全
anzhuang:安装
banben:版本
bangmang:帮忙
bangwo:帮我
bangzhu:帮助
baocun:保存
baogao:报告
baoqian:抱歉
baozhong:保重
beifen:备份
beijing:北京
beizhu:备注
biaodian:标点
biaoti:标题
bieren:别人
bingqie:并且
bixu:必须
bucuo:不错
buguo:不过
buhaoyisi:不好意思
bukeqi:不客气
bukeyi:不可以
buzhidao:不知道
canting:餐厅
ceshi:测试
chanpin:产品
chaoshi:超市
chaxun:查询
chengdu:成都
chenggong:成功
chifan:吃饭
chongqi:重启
chuchai:出差
chufa:出发
chumen:出门
cuowu:错误
dache:打车
dajia:大家
dakai:打开
dangran:当然
danshi:但是
danxin:担心
daochu:导出
daoda:到达
daoru:导入
daxie:大写
deguo:德国
dengdai:等待
denglu:登录
dianhua:电话
diannao:电脑
dianzan:点赞
difang:地方
dingdan:订单
ditie:地铁
dizhi:地址
douhao:逗号
duibuqi:对不起
duoshao:多少
duoshaoqian:多少钱
erqie:而且
faguo:法国
fangan:方案
fangbian:方便
fangfa:方法
fangxin:放心
fankui:反馈
fanyi:翻译
fasong:发送
feichang:非常
feiji:飞机
fenxiang:分享
fujin:附近
fukuan:付款
fuwu:服务
fuza:复杂
fuzhi:复制
fy:翻译
gangcai:刚才
ganshou:感受
ganxie:感谢
gaotie:高铁
gaoxing:高兴
gengxin:更新
gongjiao:公交
gongneng:功能
gongsi:公司
gongxi:恭喜
gongzuo:工作
guanbi:关闭
guangzhou:广州
guanzhu:关注
haipa:害怕
haishi:还是
hanguo:韩国
hangzhou:杭州
hanwen:韩文
haochi:好吃
haode:好的
haokan:好看
haowan:好玩
hd:好的
henhao:很好
heshui:喝水
houtian:后天
huanying:欢迎
huiche:回车
huifu:恢复
huijia:回家
huiyi:会议
huoche:火车
huodong:活动
huozhe:或者
jiaban:加班
jiage:价格
jiancha:检查
jianchi:坚持
jiandan:简单
jiankang:健康
jianmian:见面
jianpan:键盘
jiantieban:剪贴板
jianyi:建议
jiayou:加油
jieguo:结果
jiejue:解决
jiemian:界面
jieshu:结束
jihua:计划
jinbu:进步
jintian:今天
jintiantianqi:今天天气
jiudian:酒店
jt:今天
juede:觉得
juhao:句号
jujue:拒绝
kafei:咖啡
kaiche:开车
kaifa:开发
kaihui:开会
kaishi:开始
kaixin:开心
kankan:看看
kehu:客户
keneng:可能
keyi:可以
kongge:空格
kuaidi:快递
kuaile:快乐
kuaisu:快速
ky:可以
laoban:老板
laoshi:老师
lianxi:联系
lijie:理解
liwu:礼物
lvxing:旅行
lvyou:旅游
mafanni:麻烦你
mangguo:芒果
mashang:马上
meiguanxi:没关系
meiguo:美国
meitian:每天
meiwenti:没问题
meiyou:没有
mima:密码
mingbai:明白
mingtian:明天
moren:默认
moshi:模式
mt:明天
mubiao:目标
mwt:没问题
my:没有
naicha:奶茶
nali:哪里/那里
nanguo:难过
nayang:那样
neirong:内容
nh:你好
nihao:你好
nimen:你们
nuli:努力
pengyou:朋友
pianyi:便宜
piaoliang:漂亮
pingguo:苹果
pinglun:评论
qianse:浅色
qidong:启动
qiehuan:切换
qingjia:请假
qingkong:清空
qingkuang:情况
qingwen:请问
qishi:其实
qiwang:期望
queren:确认
quxiao:取消
ranhou:然后
renwei:认为
renwu:任务
riben:日本
riwen:日文
ruanjian:软件
ruguo:如果
shanchu:删除
shangban:上班
shanghai:上海
sheji:设计
shenghuo:生活
shengqi:生气
shengri:生日
shenme:什么
shense:深色
shenzhen:深圳
shezhi:设置
shibai:失败
shihou:时候
shijian:时间
shijie:世界
shipin:视频
shiyong:使用
shoucang:收藏
shoudong:手动
shouji:手机
shuijiao:睡觉
shuju:数据
shuoming:说明
shurufa:输入法
shuzi:数字
sm:什么
sousuo:搜索
sudu:速度
suiran:虽然
suoyi:所以
taigui:太贵
taihaole:太好了
tamen:他们/她们/它们
tebie:特别
tianqi:天气
tigao:提高
tijiao:提交
tixing:提醒
tiyan:体验
tongshi:同事
tongxue:同学
tongyi:同意
tongzhi:通知
tq:天气
tuichu:退出
tuijian:推荐
tupian:图片
waimai:外卖
wanan:晚安
wancheng:完成
wangluo:网络
wanmei:完美
wanshanghao:晚上好
weishenme:为什么
weixin:微信
wending:稳定
wenjian:文件
wenti:问题
wm:我们
women:我们
wsm:为什么
xiaban:下班
xiangmu:项目
xiangxin:相信
xiangyao:想要
xianzai:现在
xiaoguo:效果
xiaolv:效率
xiaoxi:消息
xiaoxie:小写
xiaoxin:小心
xiawuhao:下午好
xiazai:下载
xiexie:谢谢
xihuan:喜欢
xingqi:星期
xinku:辛苦
xinkule:辛苦了
xinnian:新年
xinxi:信息
xitong:系统
xiufu:修复
xiugai:修改
xiuxi:休息
xiwang:希望
xuesheng:学生
xuexi:学习
xuexiao:学校
xuqiu:需求
xuyao:需要
xx:谢谢/消息/学习
xz:现在
yichang:异常
yidian:一点
yiding:一定
yihui:一会
yijian:意见
yijing:已经
yinggai:应该
yingguo:英国
yingwen:英文
yinhang:银行
yinwei:因为
yiqi:一起
yixia:一下
yiyuan:医院
youhua:优化
youhui:优惠
youjian:邮件
youqu:有趣
yuanyin:原因
yunxing:运行
yuyan:语言
yuyin:语音
yw:英文
zaijian:再见
zaoan:早安
zaoshanghao:早上好
zd:知道
zenme:怎么
zenmeyang:怎么样
zg:中国
zhanghao:账号
zhantie:粘贴
zhantieban:粘贴板
zheli:这里
zhenbucuo:真不错
zhende:真的
zhengchang:正常
zhengque:正确
zheyang:这样
zhichi:支持
zhidao:知道
zhifu:支付
zhijie:直接
zhiliang:质量
zhongguo:中国
zhongwen:中文
zhongyao:重要
zhoumo:周末
zhuangtai:状态
zhuce:注册
zhufu:祝福
zhunbei:准备
zhuti:主题
zhuyi:注意
zidong:自动
ziji:自己
zimu:字母
zm:怎么
zuotian:昨天
zw:中文
"""
}
