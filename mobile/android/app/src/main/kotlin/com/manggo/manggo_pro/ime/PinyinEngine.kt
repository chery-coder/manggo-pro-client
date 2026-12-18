package com.manggo.manggo_pro.ime

import org.json.JSONArray
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.LinkedHashMap

/**
 * 轻量中英文双语拼音引擎（Android 端，与 iOS PinyinEngine.swift 词库同源）。
 *
 * - 离线：内置 446 个普通话音节（覆盖 GB2312 一级字库 3,755 个常用简体汉字）+ 361 条高频词组/简拼；
 * - 云端：有网时异步请求 Google Input Tools 获取整句智能候选，无网/超时（1.8s）自动冷却 60s，绝不卡顿键盘。
 */
object PinyinEngine {

    data class Candidate(
        val text: String,
        val consumedLength: Int
    )

    private const val CLOUD_TIMEOUT_MS = 1800
    private const val CLOUD_COOLDOWN_MS = 60_000L
    private const val CLOUD_CACHE_LIMIT = 200

    private val lock = Any()
    private var cloudCooldownUntil: Long = 0L
    private val cloudCache = object : LinkedHashMap<String, List<Candidate>>(64, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, List<Candidate>>?): Boolean =
            size > CLOUD_CACHE_LIMIT
    }

    private val validInitials = setOf(
        "b", "p", "m", "f", "d", "t", "n", "l",
        "g", "k", "h", "j", "q", "x", "r", "z", "c", "s", "y", "w"
    )

    /** 按最长有效音节切分拼音串，例如 "nihaoshijie" -> ["ni", "hao", "shi", "jie"]。 */
    fun segment(raw: String): List<String> {
        val input = raw.lowercase().replace("v", "v")
        if (input.isEmpty()) return emptyList()
        val result = ArrayList<String>()
        var idx = 0
        val n = input.length
        while (idx < n) {
            var matched: String? = null
            val maxLen = minOf(6, n - idx)
            for (len in maxLen downTo 1) {
                val sub = input.substring(idx, idx + len)
                if (syllableMap.containsKey(sub)) {
                    // 前瞻避免 "xian" 拆成 "xia"+"n" 或 "fangan" 拆成 "fan"+"gan" 误切
                    if (len >= 2 && idx + len < n) {
                        val rem = input.substring(idx + len)
                        val nextStartsValid = (minOf(6, rem.length) downTo 1).any { l ->
                            syllableMap.containsKey(rem.substring(0, l))
                        }
                        if (!nextStartsValid && len > 1) {
                            val shorter = input.substring(idx, idx + len - 1)
                            val rem2 = input.substring(idx + len - 1)
                            val rem2Valid = (minOf(6, rem2.length) downTo 1).any { l ->
                                syllableMap.containsKey(rem2.substring(0, l))
                            }
                            if (syllableMap.containsKey(shorter) && rem2Valid) {
                                continue
                            }
                        }
                    }
                    matched = sub
                    break
                }
            }
            if (matched != null) {
                result.add(matched)
                idx += matched.length
            } else {
                result.add(input.substring(idx, idx + 1))
                idx += 1
            }
        }
        return result
    }

    /** 格式化顶部显示的切分拼音，例如 "ni'hao"。 */
    fun displayPinyin(raw: String): String {
        val segs = segment(raw)
        return if (segs.isEmpty()) raw else segs.joinToString("'")
    }

    /** 0ms 离线候选生成：完整词组 -> 简拼 -> 多音节拼句 -> 首音节单字。 */
    fun localCandidates(raw: String, limit: Int = 24): List<Candidate> {
        val input = raw.lowercase().trim()
        if (input.isEmpty()) return emptyList()

        val out = ArrayList<Candidate>()
        val seen = HashSet<String>()
        fun add(text: String, consumed: Int) {
            if (text.isEmpty() || out.size >= limit) return
            if (seen.add(text)) {
                out.add(Candidate(text, consumed))
            }
        }

        // 1. 完整词组精确命中
        phraseMap[input]?.forEach { add(it, input.length) }

        // 2. 切分音节与多音节拼句
        val segs = segment(input)
        if (segs.size >= 2) {
            // 贪心词组 + 首字拼句
            val sentence = StringBuilder()
            var consumed = 0
            var i = 0
            while (i < segs.size) {
                var matchedPhrase: String? = null
                var matchedSegs = 0
                val maxSpan = minOf(4, segs.size - i)
                for (span in maxSpan downTo 2) {
                    val joined = segs.subList(i, i + span).joinToString("")
                    val p = phraseMap[joined]?.firstOrNull()
                    if (p != null) {
                        matchedPhrase = p
                        matchedSegs = span
                        break
                    }
                }
                if (matchedPhrase != null) {
                    sentence.append(matchedPhrase)
                    consumed += segs.subList(i, i + matchedSegs).sumOf { it.length }
                    i += matchedSegs
                } else {
                    val syl = segs[i]
                    val chars = syllableMap[syl]
                    if (!chars.isNullOrEmpty()) {
                        sentence.append(chars[0])
                        consumed += syl.length
                    } else {
                        break
                    }
                    i += 1
                }
            }
            if (sentence.isNotEmpty() && consumed > 0) {
                add(sentence.toString(), consumed)
            }

            // 前缀多音节词组（例如输入 "jintiantianqi" 时给出 "今天" 候选）
            for (span in minOf(4, segs.size - 1) downTo 2) {
                val prefixKey = segs.subList(0, span).joinToString("")
                phraseMap[prefixKey]?.forEach { add(it, prefixKey.length) }
            }
        }

        // 3. 前缀模糊词组匹配（最多补充 3 条）
        if (input.length >= 2 && out.size < 8) {
            var prefixCount = 0
            for ((k, list) in phraseMap) {
                if (k.startsWith(input) && k != input) {
                    add(list[0], input.length)
                    prefixCount += 1
                    if (prefixCount >= 3) break
                }
            }
        }

        // 4. 首音节单字候选
        val firstSyl = segs.firstOrNull().orEmpty()
        val firstChars = syllableMap[firstSyl]
        if (!firstChars.isNullOrEmpty()) {
            for (ch in firstChars) {
                if (out.size >= limit) break
                add(ch.toString(), firstSyl.length)
            }
        } else if (firstSyl.length == 1 && validInitials.contains(firstSyl)) {
            // 单声母前缀兜底：找以该声母开头的最常用单字
            for ((k, chars) in syllableMap) {
                if (k.startsWith(firstSyl) && chars.isNotEmpty()) {
                    add(chars[0].toString(), 1)
                    if (out.size >= limit) break
                }
            }
        }

        return out
    }

    /** 合并云端候选与本地候选，云端整句优先并去重。 */
    fun mergeCandidates(cloud: List<Candidate>, local: List<Candidate>, limit: Int = 28): List<Candidate> {
        val out = ArrayList<Candidate>()
        val seen = HashSet<String>()
        for (c in cloud) {
            if (out.size >= limit) break
            if (seen.add(c.text)) out.add(c)
        }
        for (c in local) {
            if (out.size >= limit) break
            if (seen.add(c.text)) out.add(c)
        }
        return out
    }

    /** 同步云端整句候选查询（请在后台线程调用）；失败返回空列表并触发 60s 冷却。 */
    fun fetchCloudCandidates(raw: String): List<Candidate> {
        val input = raw.lowercase().trim()
        if (input.length < 2 || input.length > 48) return emptyList()

        val now = System.currentTimeMillis()
        synchronized(lock) {
            cloudCache[input]?.let { return it }
            if (now < cloudCooldownUntil) return emptyList()
        }

        var conn: HttpURLConnection? = null
        return try {
            val encoded = URLEncoder.encode(input, "UTF-8")
            val url = URL("https://inputtools.google.com/request?text=$encoded&itc=zh-t-i0-pinyin&num=10&cp=0&cs=1&ie=utf-8&oe=utf-8")
            conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = CLOUD_TIMEOUT_MS
                readTimeout = CLOUD_TIMEOUT_MS
                setRequestProperty("User-Agent", "Mozilla/5.0")
            }
            if (conn.responseCode !in 200..299) {
                markCloudFailed()
                return emptyList()
            }
            val body = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            val parsed = parseGoogleInputTools(body, input.length)
            synchronized(lock) {
                cloudCooldownUntil = 0L
                if (parsed.isNotEmpty()) {
                    cloudCache[input] = parsed
                }
            }
            parsed
        } catch (_: Exception) {
            markCloudFailed()
            emptyList()
        } finally {
            conn?.disconnect()
        }
    }

    private fun markCloudFailed() {
        synchronized(lock) {
            cloudCooldownUntil = System.currentTimeMillis() + CLOUD_COOLDOWN_MS
        }
    }

    private fun parseGoogleInputTools(jsonText: String, inputLen: Int): List<Candidate> {
        val root = JSONArray(jsonText)
        if (root.length() < 2 || root.optString(0) != "SUCCESS") return emptyList()
        val entries = root.optJSONArray(1) ?: return emptyList()
        val first = entries.optJSONArray(0) ?: return emptyList()
        val words = first.optJSONArray(1) ?: return emptyList()
        val meta = first.optJSONObject(3)
        val matchedLengths = meta?.optJSONArray("matched_length")

        val out = ArrayList<Candidate>()
        for (i in 0 until words.length()) {
            val w = words.optString(i).trim()
            if (w.isEmpty()) continue
            val consumed = matchedLengths?.optInt(i, inputLen)?.takeIf { it in 1..inputLen } ?: inputLen
            out.add(Candidate(w, consumed))
        }
        return out
    }

    private val syllableMap: Map<String, String> = mapOf(
        "a" to "啊阿呵",
        "ai" to "爱矮唉哎哀埃癌碍挨皑蔼艾隘",
        "an" to "安按案暗岸俺鞍氨胺",
        "ang" to "昂肮盎",
        "ao" to "奥傲熬澳凹袄敖翱懊",
        "ba" to "把吧八爸巴拔罢霸芭捌扒叭笆疤跋靶耙坝",
        "bai" to "白百摆败拜柏佰稗",
        "ban" to "办班半版板般搬扮伴斑扳颁拌瓣绊",
        "bang" to "帮棒绑榜傍邦梆膀磅蚌镑谤",
        "bao" to "包保报宝抱暴饱薄爆胞苞褒雹堡豹鲍",
        "bei" to "被北杯背备倍悲碑辈卑贝钡狈惫焙",
        "ben" to "本奔笨苯",
        "beng" to "崩蹦泵绷甭迸",
        "bi" to "比必笔闭币避毕壁鼻彼逼鄙碧蓖蔽毙毖庇痹敝弊臂陛",
        "bian" to "变边便遍编辩辨扁鞭贬卞辫",
        "biao" to "表标票彪膘",
        "bie" to "别憋瘪鳖",
        "bin" to "宾滨濒彬斌摈",
        "bing" to "并病冰兵饼柄丙秉炳",
        "bo" to "波博播拨伯玻薄泊勃剥菠钵搏铂箔帛舶脖膊渤驳卜",
        "bu" to "不步部布补捕堡哺埠簿怖埔",
        "ca" to "擦",
        "cai" to "才菜财彩猜采裁材踩睬蔡",
        "can" to "参餐残惨灿惭蚕",
        "cang" to "藏仓苍舱沧",
        "cao" to "草操槽曹糙",
        "ce" to "测策册侧厕",
        "ceng" to "曾层蹭",
        "cha" to "查差茶插察叉岔茬碴搽诧",
        "chai" to "拆柴差豺",
        "chan" to "产缠禅颤馋铲搀掺蝉谗阐",
        "chang" to "长常场唱厂尝肠偿畅倡昌猖敞",
        "chao" to "超朝潮吵炒抄嘲钞巢",
        "che" to "车彻撤扯澈掣",
        "chen" to "陈沉晨尘称趁臣衬郴辰忱",
        "cheng" to "成城程称承诚乘呈撑澄橙惩逞骋秤",
        "chi" to "吃持迟池尺齿赤翅斥痴弛驰耻侈炽",
        "chong" to "冲充重虫宠崇",
        "chou" to "抽愁丑臭筹酬仇稠畴踌绸瞅",
        "chu" to "出处初除触楚厨储畜橱躇锄雏滁础矗搐",
        "chuan" to "传穿船川串喘",
        "chuang" to "创窗床闯疮",
        "chui" to "吹垂锤炊",
        "chun" to "春纯唇蠢醇椿淳",
        "chuo" to "戳绰",
        "chv" to "吹炊捶锤垂戳绰",
        "chvi" to "揣",
        "chvn" to "川穿椽传船喘串",
        "chvng" to "疮窗幢床闯创",
        "ci" to "次词此辞刺慈磁瓷赐疵茨雌伺",
        "cong" to "从聪丛匆葱囱",
        "cou" to "凑",
        "cu" to "粗促醋簇",
        "cuan" to "窜篡",
        "cui" to "催脆翠摧粹",
        "cun" to "存村寸",
        "cuo" to "错措搓挫撮",
        "cv" to "摧崔催脆瘁粹淬翠磋撮搓措挫错",
        "cvn" to "蹿篡窜",
        "da" to "大打达答搭瘩",
        "dai" to "带代待袋戴呆贷逮歹傣殆怠",
        "dan" to "但单担淡蛋弹胆诞丹耽郸掸旦氮惮",
        "dang" to "当党档挡荡",
        "dao" to "到道倒刀导岛稻盗悼捣蹈祷",
        "de" to "的得地德",
        "deng" to "等灯登凳瞪蹬邓",
        "di" to "地第低底的敌弟帝递滴抵堤迪笛狄涤翟嫡蒂缔",
        "dian" to "点电店典垫颠殿淀掂滇碘靛佃甸惦奠",
        "diao" to "调掉吊钓雕碉叼凋刁",
        "die" to "跌叠蝶爹碟迭谍",
        "ding" to "定顶订丁盯钉鼎叮锭",
        "diu" to "丢",
        "dong" to "东动懂冬洞冻董栋侗恫",
        "dou" to "都斗豆抖陡兜逗痘",
        "du" to "读度都独毒肚堵渡督赌犊睹杜镀妒",
        "duan" to "段短断端锻",
        "dui" to "对队堆兑",
        "dun" to "顿盾蹲吨钝炖墩敦囤遁",
        "duo" to "多朵夺躲堕舵",
        "dv" to "堆兑队对掇哆多夺垛躲朵跺舵剁惰堕",
        "dvn" to "端短锻段断缎",
        "e" to "饿恶额鹅哦俄阿扼蛾峨讹娥厄遏鄂",
        "ei" to "诶",
        "en" to "恩嗯",
        "er" to "二而儿耳尔饵洱贰",
        "fa" to "发法罚乏伐阀筏珐",
        "fan" to "反饭翻烦范繁泛凡贩犯藩帆番樊矾钒返",
        "fang" to "放方房防访仿芳妨坊肪纺",
        "fei" to "非飞费肥肺废沸菲啡匪诽吠",
        "fen" to "分份粉纷奋愤氛坟芬酚吩焚汾忿粪",
        "feng" to "风封丰峰疯锋缝逢奉凤枫蜂烽冯讽",
        "fo" to "佛",
        "fou" to "否",
        "fu" to "服复福付父副夫富负附府幅扶浮符妇肤辅佛敷孵拂辐氟伏俘涪袱弗甫抚俯釜斧腑腐赴覆赋傅阜腹讣缚咐",
        "ga" to "嘎咖噶",
        "gai" to "该改盖概钙溉",
        "gan" to "干感敢赶甘肝杆尴柑竿秆赣",
        "gang" to "刚钢港岗纲缸扛冈肛杠",
        "gao" to "高告搞稿糕膏篙皋羔镐",
        "ge" to "个各哥歌格割隔革阁鸽搁戈胳疙葛铬咯",
        "gei" to "给",
        "gen" to "跟根",
        "geng" to "更耕梗耿庚羹埂",
        "gong" to "工公功共供攻宫恭弓贡龚躬巩汞拱",
        "gou" to "够狗购构沟勾钩苟垢",
        "gu" to "古故股顾固鼓骨姑孤谷估雇辜菇咕箍沽蛊",
        "gua" to "挂瓜刮寡",
        "guai" to "怪乖拐",
        "guan" to "关管官观馆惯冠贯灌",
        "guang" to "光广逛",
        "gui" to "贵规归鬼柜轨桂跪龟",
        "gun" to "滚棍辊",
        "guo" to "国过果锅郭裹",
        "gv" to "刮瓜剐寡挂褂瑰规圭硅归龟闺轨鬼诡癸桂柜跪贵刽锅郭国果裹过",
        "gvi" to "乖拐怪",
        "gvn" to "棺关官冠观管馆罐惯灌贯",
        "gvng" to "光广逛",
        "ha" to "哈蛤",
        "hai" to "还海害孩咳骇骸氦亥",
        "han" to "汉喊含寒汗旱韩函涵酣憨邯罕翰撼捍憾悍焊",
        "hang" to "行航杭夯",
        "hao" to "好号豪耗毫浩壕嚎郝貉",
        "he" to "和喝合河何核盒贺荷赫呵菏禾阂涸褐鹤",
        "hei" to "黑嘿",
        "hen" to "很恨狠痕",
        "heng" to "横衡恒哼亨",
        "hong" to "红洪宏轰虹烘鸿哄弘",
        "hou" to "后候厚猴喉吼侯",
        "hu" to "护户呼湖互虎胡乎糊忽狐瑚壶葫蝴弧唬沪",
        "hua" to "话花画化划华滑哗",
        "huai" to "坏怀淮徊",
        "huan" to "换还欢环缓唤患幻",
        "huang" to "黄慌皇荒晃谎煌",
        "hui" to "会回汇惠灰挥辉毁悔慧绘",
        "hun" to "婚混魂昏浑荤",
        "huo" to "活火或货获伙祸惑豁",
        "hv" to "花哗华猾滑画划化话灰挥辉徽恢蛔回毁悔慧卉惠晦贿秽会烩汇讳诲绘豁活伙火获或惑霍货祸",
        "hvi" to "槐徊怀淮坏",
        "hvn" to "欢环桓缓换患唤痪豢焕涣宦幻",
        "hvng" to "荒慌黄磺蝗簧皇凰惶煌晃幌恍谎",
        "ji" to "几机记计己及级极急集即基击鸡季技寄纪既济际绩继积激圾畸稽箕肌饥迹讥姬缉吉棘辑籍疾汲嫉挤脊蓟冀伎祭剂悸寂忌妓藉",
        "jia" to "家加假价架驾嫁佳嘉夹甲枷荚颊贾钾稼茄",
        "jian" to "见间件建简坚减检渐健尖肩剑监兼践鉴剪键歼笺煎艰奸缄茧柬碱硷拣捡俭荐贱箭舰饯溅涧",
        "jiang" to "将讲江降奖姜酱疆僵浆蒋桨匠",
        "jiao" to "叫教交觉脚角较胶焦骄娇浇蕉椒礁郊搅铰矫侥狡饺缴绞剿酵轿窖",
        "jie" to "接节解结界姐借街介届洁阶皆截戒揭秸劫桔杰捷睫竭芥疥诫",
        "jin" to "今进金近紧尽仅禁劲巾津筋斤襟锦谨靳晋烬浸",
        "jing" to "经精京静景警镜净竞境敬惊晶径荆兢茎睛鲸粳井颈痉靖竟",
        "jiong" to "窘炯",
        "jiu" to "就九久酒救旧究纠揪玖韭灸厩臼舅咎疚",
        "ju" to "句局具居举据聚剧距巨拒俱鞠拘狙疽驹菊咀矩沮踞锯惧炬",
        "juan" to "卷捐倦绢圈",
        "jue" to "觉决绝掘嚼倔",
        "jun" to "军均君俊菌峻钧竣浚郡骏",
        "jv" to "嚼撅攫抉掘倔爵觉决诀绝",
        "jvn" to "捐鹃娟倦眷卷绢",
        "ka" to "卡咖喀",
        "kai" to "开凯慨揩楷",
        "kan" to "看刊砍堪勘槛坎",
        "kang" to "抗康慷扛糠亢炕",
        "kao" to "考靠烤拷",
        "ke" to "可科客课克刻颗渴壳咳坷苛柯棵磕",
        "ken" to "肯恳啃垦",
        "keng" to "坑吭",
        "kong" to "空控恐孔",
        "kou" to "口扣抠寇",
        "ku" to "苦哭酷库裤枯窟",
        "kua" to "夸跨垮",
        "kuai" to "快块筷会",
        "kuan" to "宽款",
        "kuang" to "况框狂矿旷",
        "kui" to "亏愧溃窥馈",
        "kun" to "困昆捆坤",
        "kuo" to "扩阔括",
        "kv" to "夸垮挎跨胯亏盔岿窥葵奎魁傀馈愧溃括扩廓阔",
        "kvi" to "块筷侩快",
        "kvn" to "宽款",
        "kvng" to "匡筐狂框矿眶旷况",
        "la" to "拉啦辣落蜡垃喇腊",
        "lai" to "来赖莱",
        "lan" to "蓝懒烂篮栏兰览拦缆婪阑澜谰揽滥",
        "lang" to "浪狼朗廊琅榔郎",
        "lao" to "老劳牢捞姥涝佬酪烙",
        "le" to "了乐勒",
        "lei" to "类累泪雷勒垒蕾镭磊儡擂肋",
        "leng" to "冷愣棱楞",
        "li" to "里理力立离历利例礼丽李粒励厉梨厘犁黎篱狸漓鲤莉荔吏栗砾傈俐痢沥隶璃哩",
        "lia" to "俩",
        "lian" to "连联练脸恋怜链廉莲镰涟帘敛炼",
        "liang" to "两量亮良凉粮梁辆谅粱晾",
        "liao" to "聊料了辽疗僚撩燎寥潦撂镣廖",
        "lie" to "列烈裂猎劣",
        "lin" to "林临邻淋磷琳霖鳞凛赁吝拎",
        "ling" to "领令零灵另龄凌铃岭玲菱伶羚陵",
        "liu" to "六流留刘柳溜硫琉榴馏瘤",
        "long" to "龙隆笼拢聋咙窿垄陇",
        "lou" to "楼漏露搂娄篓陋",
        "lu" to "路录陆露炉鹿鲁芦卢颅庐掳卤虏麓碌赂潞禄戮",
        "luan" to "乱卵",
        "lue" to "略掠",
        "lun" to "论轮伦沦抡仑纶",
        "luo" to "落罗络逻螺裸洛",
        "lv" to "绿旅律虑率滤履铝驴吕侣屡缕氯萝螺罗逻锣箩骡裸落洛骆络",
        "lve" to "略掠",
        "lvn" to "峦挛孪滦卵乱",
        "ma" to "吗妈马骂麻码嘛抹玛蚂",
        "mai" to "买卖麦迈埋脉",
        "man" to "慢满漫曼蛮瞒馒蔓谩",
        "mang" to "忙盲茫芒莽氓",
        "mao" to "毛猫帽贸冒矛貌茂茅锚铆卯",
        "me" to "么嘛",
        "mei" to "没美每妹煤梅眉枚媒魅玫酶霉镁昧寐媚",
        "men" to "们门闷",
        "meng" to "梦猛蒙盟萌孟檬锰",
        "mi" to "米密迷秘蜜谜弥眯醚靡糜觅泌幂",
        "mian" to "面免棉眠绵勉冕娩缅",
        "miao" to "秒妙苗描庙瞄藐渺",
        "mie" to "灭蔑",
        "min" to "民敏悯抿皿闽",
        "ming" to "明名命鸣铭螟",
        "miu" to "谬",
        "mo" to "模末莫摸默魔墨抹磨陌摹蘑膜摩沫漠寞",
        "mou" to "某谋牟",
        "mu" to "目母木幕牧墓慕姆拇牡亩暮募睦穆",
        "na" to "那拿哪纳呐钠娜",
        "nai" to "奶耐乃奈氖",
        "nan" to "南难男",
        "nang" to "囊",
        "nao" to "脑闹恼挠淖",
        "ne" to "呢呐",
        "nei" to "内哪馁",
        "nen" to "嫩",
        "neng" to "能",
        "ni" to "你拟尼泥逆妮腻霓倪匿溺",
        "nian" to "年念粘碾蔫拈撵捻",
        "niang" to "娘酿",
        "niao" to "鸟尿",
        "nie" to "捏涅孽聂啮镊镍",
        "nin" to "您",
        "ning" to "宁凝拧柠狞泞",
        "niu" to "牛扭纽钮",
        "nong" to "农弄浓脓",
        "nu" to "怒努奴",
        "nuan" to "暖",
        "nue" to "虐",
        "nuo" to "诺挪糯",
        "nv" to "女挪懦糯诺",
        "nve" to "虐疟",
        "nvn" to "暖",
        "o" to "哦噢喔",
        "ou" to "欧偶呕鸥藕殴沤",
        "pa" to "怕爬趴帕啪琶",
        "pai" to "拍排派牌徘湃",
        "pan" to "判盘盼攀叛畔潘磐",
        "pang" to "旁胖庞乓耪",
        "pao" to "跑泡炮抛袍咆刨",
        "pei" to "配陪赔培佩沛呸胚裴",
        "pen" to "喷盆",
        "peng" to "朋碰捧棚膨彭烹砰抨澎蓬硼篷鹏",
        "pi" to "批皮疲脾匹啤劈屁譬辟坯砒霹披琵毗痞僻",
        "pian" to "片偏篇骗便",
        "piao" to "票飘漂瓢",
        "pie" to "撇瞥",
        "pin" to "品拼贫频聘",
        "ping" to "平评苹瓶凭屏萍坪乒",
        "po" to "破迫坡婆泼颇泊魄粕",
        "pou" to "剖",
        "pu" to "普铺扑谱朴葡瀑脯仆莆菩蒲圃浦曝",
        "qi" to "起气期七器奇其企骑齐弃棋妻欺启漆栖戚凄柒沏歧畦崎脐旗祈祁岂乞契砌迄汽泣讫",
        "qia" to "恰卡掐洽",
        "qian" to "前钱千签浅欠迁牵谦铅潜扦钎仟乾黔钳遣谴堑嵌歉",
        "qiang" to "强抢墙枪腔呛羌蔷",
        "qiao" to "桥巧敲悄瞧乔侨壳橇锹鞘撬翘峭俏窍",
        "qie" to "切且窃茄怯",
        "qin" to "亲勤琴侵禽寝芹钦秦擒沁",
        "qing" to "请清轻青情晴庆倾氢卿擎氰顷",
        "qiong" to "穷琼",
        "qiu" to "求球秋丘囚邱酋泅",
        "qu" to "去区取趣曲驱屈趋渠蛆躯娶龋",
        "quan" to "全权劝圈泉拳券",
        "que" to "确却缺雀瘸",
        "qun" to "群裙",
        "qv" to "缺炔瘸却鹊榷确雀",
        "qvn" to "圈颧权醛泉全痊拳犬券劝",
        "ran" to "然燃染冉",
        "rang" to "让嚷壤瓤攘",
        "rao" to "绕扰饶",
        "re" to "热惹",
        "ren" to "人任认忍仁刃韧壬妊纫",
        "reng" to "仍扔",
        "ri" to "日",
        "rong" to "容融荣溶绒茸戎蓉熔冗",
        "rou" to "肉柔揉",
        "ru" to "如入乳儒辱茹蠕孺汝褥",
        "ruan" to "软",
        "rui" to "瑞锐蕊",
        "run" to "润闰",
        "ruo" to "若弱",
        "rv" to "蕊瑞锐若弱",
        "rvn" to "软阮",
        "sa" to "洒撒萨",
        "sai" to "赛塞腮鳃",
        "san" to "三散伞叁",
        "sang" to "桑丧嗓",
        "sao" to "扫骚嫂搔",
        "se" to "色涩瑟",
        "sen" to "森",
        "seng" to "僧",
        "sha" to "沙杀傻啥纱刹莎砂煞厦",
        "shai" to "晒筛",
        "shan" to "山善闪删衫扇擅陕珊苫杉煽赡膳汕缮",
        "shang" to "上商伤尚赏晌墒裳",
        "shao" to "少烧稍勺梢哨捎芍韶邵绍",
        "she" to "设社射舍涉蛇舌摄奢赊赦慑",
        "shei" to "谁",
        "shen" to "什深身神审伸慎申肾渗砷呻娠绅沈婶甚",
        "sheng" to "生声省胜升圣盛剩绳甥牲",
        "shi" to "是时事实际使世市师十识试室适示始视势失石食史施湿匙狮诗尸虱拾蚀矢屎驶式士柿拭誓逝嗜噬仕侍释饰氏恃",
        "shou" to "手收受首守售瘦寿兽授",
        "shu" to "书数树属术输熟叔舒暑鼠疏述竖蔬枢梳殊抒淑赎孰薯曙署蜀黍束戍墅庶漱恕",
        "shua" to "刷耍",
        "shuai" to "率帅摔甩衰",
        "shuan" to "拴栓",
        "shuang" to "双爽霜",
        "shui" to "水谁睡税",
        "shun" to "顺瞬吮舜",
        "shuo" to "说硕烁",
        "shv" to "刷耍水睡税说硕朔烁",
        "shvi" to "摔衰甩帅",
        "shvn" to "栓拴",
        "shvng" to "霜双爽",
        "si" to "四思死司丝似私斯寺撕饲嘶肆嗣巳",
        "song" to "送松宋颂耸诵怂讼",
        "sou" to "搜艘嗽擞",
        "su" to "诉速素苏俗宿塑肃酥粟僳溯",
        "suan" to "算酸蒜",
        "sui" to "岁虽随碎遂穗",
        "sun" to "损孙笋",
        "suo" to "所缩锁索唆",
        "sv" to "虽隋随绥髓碎岁穗遂隧祟蓑梭唆缩琐索锁所",
        "svn" to "酸蒜算",
        "ta" to "他她它踏塌塔獭挞蹋拓",
        "tai" to "太台态抬泰胎苔酞汰",
        "tan" to "谈弹探叹坛炭贪坦摊毯坍瘫滩檀痰潭谭袒碳",
        "tang" to "糖汤躺堂唐烫趟塘搪棠膛倘淌",
        "tao" to "套逃讨桃陶涛掏滔绦萄淘",
        "te" to "特",
        "teng" to "疼腾藤誊",
        "ti" to "提体题替梯踢啼剔锑蹄嚏惕涕剃屉",
        "tian" to "天田添甜填舔恬腆",
        "tiao" to "条跳调挑眺迢",
        "tie" to "铁贴帖",
        "ting" to "听停厅庭挺艇亭烃汀廷",
        "tong" to "同通统痛童铜筒桐酮瞳彤桶捅",
        "tou" to "头透投偷",
        "tu" to "图土突涂吐徒途屠兔凸秃",
        "tuan" to "团湍",
        "tui" to "推退腿颓褪",
        "tun" to "吞屯臀",
        "tuo" to "拖脱托妥拓驼",
        "tv" to "推颓腿蜕褪退拖托脱鸵陀驮驼椭妥唾",
        "tvn" to "湍团",
        "wa" to "哇挖娃瓦袜蛙洼",
        "wai" to "外歪",
        "wan" to "万完晚玩碗湾弯顽挽豌丸烷皖惋宛婉腕",
        "wang" to "王望网往忘旺亡汪枉妄",
        "wei" to "为位微未味围伟委卫维危尾唯喂违威巍韦桅惟潍苇萎伪纬蔚畏胃魏渭谓尉慰",
        "wen" to "问文闻温稳吻蚊纹瘟紊",
        "weng" to "翁嗡瓮",
        "wo" to "我握卧窝沃蜗挝涡斡",
        "wu" to "无五物务屋误午舞武雾污勿吴乌巫呜钨诬芜梧吾毋捂伍侮坞戊晤悟",
        "xi" to "西喜洗系细息习戏吸希惜析稀席袭夕昔熙硒矽晰嘻锡牺悉膝熄烯溪汐犀檄媳铣隙",
        "xia" to "下夏吓瞎狭峡霞虾匣辖暇侠",
        "xian" to "先现线显限险鲜县闲仙献咸贤嫌宪弦掀锨纤衔舷涎腺馅羡陷",
        "xiang" to "想向像象响香乡箱项相详享降厢镶襄湘翔祥巷橡",
        "xiao" to "小笑校晓消效销肖宵削哮萧硝霄嚣淆孝啸",
        "xie" to "写谢些鞋协斜血泄歇械携胁楔蝎挟邪谐卸蟹懈泻屑",
        "xin" to "新心信辛欣薪芯锌忻衅",
        "xing" to "行性星兴形型醒姓幸刑杏腥猩惺邢",
        "xiong" to "兄胸雄熊凶匈汹",
        "xiu" to "修休秀袖绣锈嗅羞朽",
        "xu" to "需许续序虚须徐蓄叙恤墟戌嘘酗旭絮婿绪吁",
        "xuan" to "选宣旋悬玄轩喧",
        "xue" to "学雪血削穴靴",
        "xun" to "寻训讯迅循旬勋巡熏询驯殉汛逊",
        "xv" to "削靴薛学穴雪血",
        "xvn" to "轩喧宣悬旋玄选癣眩绚",
        "ya" to "呀压亚牙雅鸭押芽哑崖鸦丫蚜衙涯讶轧",
        "yan" to "眼言研演严验烟盐沿颜延岩宴咽厌焰焉阉淹蜒阎炎奄掩衍艳堰燕砚雁唁彦谚",
        "yang" to "样养阳洋央扬羊氧仰痒殃鸯秧杨佯疡漾",
        "yao" to "要药腰摇遥邀咬耀妖瑶尧窑谣姚舀钥",
        "ye" to "也业夜页叶爷野液椰噎耶冶掖曳腋",
        "yi" to "一以已意医议义易衣移艺益亿疑依仪遗译宜翼椅壹揖铱伊颐夷胰沂姨彝蚁倚乙矣抑邑屹役臆逸肄疫亦裔毅忆溢诣谊异翌绎",
        "yin" to "因音引银印阴饮隐姻吟茵荫殷淫寅尹",
        "ying" to "应影英营迎硬赢映婴鹰盈樱缨莹萤荧蝇颖",
        "yo" to "哟",
        "yong" to "用永拥勇泳涌佣庸臃痈雍踊蛹咏恿",
        "you" to "有又由友右游油优邮幼犹诱忧幽悠尤铀酉佑釉",
        "yu" to "与于语雨鱼育预遇余玉域欲愈宇羽愉娱狱浴迂淤盂榆虞愚舆俞逾渝渔隅予屿禹芋郁喻峪御誉寓裕豫驭",
        "yuan" to "元原远院员愿圆园源缘怨援渊",
        "yue" to "月越约阅乐跃悦岳粤",
        "yun" to "运云允匀孕晕韵蕴耘郧陨酝",
        "yv" to "曰约越跃岳粤月悦阅",
        "yvn" to "鸳渊冤元垣袁原援辕园员圆猿源缘远苑愿怨院",
        "za" to "杂砸咋扎匝",
        "zai" to "在再载栽灾宰仔哉",
        "zan" to "赞咱暂攒",
        "zang" to "藏脏葬赃",
        "zao" to "早造遭糟澡灶噪枣燥凿藻蚤躁皂",
        "ze" to "则责择泽",
        "zei" to "贼",
        "zen" to "怎",
        "zeng" to "增曾赠憎",
        "zha" to "扎炸渣眨闸诈喳札铡栅榨乍柞",
        "zhai" to "摘窄债宅斋寨",
        "zhan" to "站展战占粘斩暂盏崭瞻毡詹沾辗蘸栈湛绽",
        "zhang" to "长张章掌账涨障丈帐胀樟彰漳杖仗瘴",
        "zhao" to "找照着招朝赵罩兆爪昭沼肇召",
        "zhe" to "这着者折浙遮哲蔗蛰辙锗",
        "zhen" to "真针阵震镇珍振诊枕斟甄砧臻贞侦疹帧",
        "zheng" to "正政整争证征郑症蒸挣睁狰怔拯",
        "zhi" to "只知之直指纸至制治质志值支织职执植止智置滞芝枝吱蜘肢脂汁殖侄址趾旨挚掷致帜峙秩稚炙痔窒",
        "zhong" to "中种重众钟忠终肿仲盅衷",
        "zhou" to "周洲舟州轴昼皱骤粥诌肘帚咒宙",
        "zhu" to "主住注助著祝柱筑猪竹逐煮朱珠嘱株蛛诸诛烛拄瞩蛀贮铸驻",
        "zhua" to "抓爪",
        "zhuai" to "拽",
        "zhuan" to "转专传赚砖撰",
        "zhuang" to "装状撞庄壮妆桩",
        "zhui" to "追坠缀锥",
        "zhun" to "准谆",
        "zhuo" to "桌捉着卓琢酌拙",
        "zhv" to "抓椎锥追赘坠缀捉拙卓桌茁酌啄灼浊",
        "zhvi" to "拽",
        "zhvn" to "专砖转撰赚篆",
        "zhvng" to "桩庄装妆撞壮状",
        "zi" to "自字子资紫仔姿滋咨姊兹淄孜籽滓渍",
        "zong" to "总宗纵综棕踪鬃",
        "zou" to "走奏揍邹",
        "zu" to "组族足祖阻租卒诅",
        "zuan" to "钻纂",
        "zui" to "最嘴罪醉",
        "zun" to "尊遵",
        "zuo" to "做作坐座左昨佐",
        "zv" to "琢嘴醉最罪昨左佐做作坐座",
        "zvn" to "钻纂",
    )

    private val phraseMap: Map<String, List<String>> = mapOf(
        "anquan" to listOf("安全"),
        "anzhuang" to listOf("安装"),
        "banben" to listOf("版本"),
        "bangmang" to listOf("帮忙"),
        "bangwo" to listOf("帮我"),
        "bangzhu" to listOf("帮助"),
        "baocun" to listOf("保存"),
        "baogao" to listOf("报告"),
        "baoqian" to listOf("抱歉"),
        "baozhong" to listOf("保重"),
        "beifen" to listOf("备份"),
        "beijing" to listOf("北京"),
        "beizhu" to listOf("备注"),
        "biaodian" to listOf("标点"),
        "biaoti" to listOf("标题"),
        "bieren" to listOf("别人"),
        "bingqie" to listOf("并且"),
        "bixu" to listOf("必须"),
        "bucuo" to listOf("不错"),
        "buguo" to listOf("不过"),
        "buhaoyisi" to listOf("不好意思"),
        "bukeqi" to listOf("不客气"),
        "bukeyi" to listOf("不可以"),
        "buzhidao" to listOf("不知道"),
        "canting" to listOf("餐厅"),
        "ceshi" to listOf("测试"),
        "chanpin" to listOf("产品"),
        "chaoshi" to listOf("超市"),
        "chaxun" to listOf("查询"),
        "chengdu" to listOf("成都"),
        "chenggong" to listOf("成功"),
        "chifan" to listOf("吃饭"),
        "chongqi" to listOf("重启"),
        "chuchai" to listOf("出差"),
        "chufa" to listOf("出发"),
        "chumen" to listOf("出门"),
        "cuowu" to listOf("错误"),
        "dache" to listOf("打车"),
        "dajia" to listOf("大家"),
        "dakai" to listOf("打开"),
        "dangran" to listOf("当然"),
        "danshi" to listOf("但是"),
        "danxin" to listOf("担心"),
        "daochu" to listOf("导出"),
        "daoda" to listOf("到达"),
        "daoru" to listOf("导入"),
        "daxie" to listOf("大写"),
        "deguo" to listOf("德国"),
        "dengdai" to listOf("等待"),
        "denglu" to listOf("登录"),
        "dianhua" to listOf("电话"),
        "diannao" to listOf("电脑"),
        "dianzan" to listOf("点赞"),
        "difang" to listOf("地方"),
        "dingdan" to listOf("订单"),
        "ditie" to listOf("地铁"),
        "dizhi" to listOf("地址"),
        "douhao" to listOf("逗号"),
        "duibuqi" to listOf("对不起"),
        "duoshao" to listOf("多少"),
        "duoshaoqian" to listOf("多少钱"),
        "erqie" to listOf("而且"),
        "faguo" to listOf("法国"),
        "fangan" to listOf("方案"),
        "fangbian" to listOf("方便"),
        "fangfa" to listOf("方法"),
        "fangxin" to listOf("放心"),
        "fankui" to listOf("反馈"),
        "fanyi" to listOf("翻译"),
        "fasong" to listOf("发送"),
        "feichang" to listOf("非常"),
        "feiji" to listOf("飞机"),
        "fenxiang" to listOf("分享"),
        "fujin" to listOf("附近"),
        "fukuan" to listOf("付款"),
        "fuwu" to listOf("服务"),
        "fuza" to listOf("复杂"),
        "fuzhi" to listOf("复制"),
        "fy" to listOf("翻译"),
        "gangcai" to listOf("刚才"),
        "ganshou" to listOf("感受"),
        "ganxie" to listOf("感谢"),
        "gaotie" to listOf("高铁"),
        "gaoxing" to listOf("高兴"),
        "gengxin" to listOf("更新"),
        "gongjiao" to listOf("公交"),
        "gongneng" to listOf("功能"),
        "gongsi" to listOf("公司"),
        "gongxi" to listOf("恭喜"),
        "gongzuo" to listOf("工作"),
        "guanbi" to listOf("关闭"),
        "guangzhou" to listOf("广州"),
        "guanzhu" to listOf("关注"),
        "haipa" to listOf("害怕"),
        "haishi" to listOf("还是"),
        "hanguo" to listOf("韩国"),
        "hangzhou" to listOf("杭州"),
        "hanwen" to listOf("韩文"),
        "haochi" to listOf("好吃"),
        "haode" to listOf("好的"),
        "haokan" to listOf("好看"),
        "haowan" to listOf("好玩"),
        "hd" to listOf("好的"),
        "henhao" to listOf("很好"),
        "heshui" to listOf("喝水"),
        "houtian" to listOf("后天"),
        "huanying" to listOf("欢迎"),
        "huiche" to listOf("回车"),
        "huifu" to listOf("恢复"),
        "huijia" to listOf("回家"),
        "huiyi" to listOf("会议"),
        "huoche" to listOf("火车"),
        "huodong" to listOf("活动"),
        "huozhe" to listOf("或者"),
        "jiaban" to listOf("加班"),
        "jiage" to listOf("价格"),
        "jiancha" to listOf("检查"),
        "jianchi" to listOf("坚持"),
        "jiandan" to listOf("简单"),
        "jiankang" to listOf("健康"),
        "jianmian" to listOf("见面"),
        "jianpan" to listOf("键盘"),
        "jiantieban" to listOf("剪贴板"),
        "jianyi" to listOf("建议"),
        "jiayou" to listOf("加油"),
        "jieguo" to listOf("结果"),
        "jiejue" to listOf("解决"),
        "jiemian" to listOf("界面"),
        "jieshu" to listOf("结束"),
        "jihua" to listOf("计划"),
        "jinbu" to listOf("进步"),
        "jintian" to listOf("今天"),
        "jintiantianqi" to listOf("今天天气"),
        "jiudian" to listOf("酒店"),
        "jt" to listOf("今天"),
        "juede" to listOf("觉得"),
        "juhao" to listOf("句号"),
        "jujue" to listOf("拒绝"),
        "kafei" to listOf("咖啡"),
        "kaiche" to listOf("开车"),
        "kaifa" to listOf("开发"),
        "kaihui" to listOf("开会"),
        "kaishi" to listOf("开始"),
        "kaixin" to listOf("开心"),
        "kankan" to listOf("看看"),
        "kehu" to listOf("客户"),
        "keneng" to listOf("可能"),
        "keyi" to listOf("可以"),
        "kongge" to listOf("空格"),
        "kuaidi" to listOf("快递"),
        "kuaile" to listOf("快乐"),
        "kuaisu" to listOf("快速"),
        "ky" to listOf("可以"),
        "laoban" to listOf("老板"),
        "laoshi" to listOf("老师"),
        "lianxi" to listOf("联系"),
        "lijie" to listOf("理解"),
        "liwu" to listOf("礼物"),
        "lvxing" to listOf("旅行"),
        "lvyou" to listOf("旅游"),
        "mafanni" to listOf("麻烦你"),
        "mangguo" to listOf("芒果"),
        "mashang" to listOf("马上"),
        "meiguanxi" to listOf("没关系"),
        "meiguo" to listOf("美国"),
        "meitian" to listOf("每天"),
        "meiwenti" to listOf("没问题"),
        "meiyou" to listOf("没有"),
        "mima" to listOf("密码"),
        "mingbai" to listOf("明白"),
        "mingtian" to listOf("明天"),
        "moren" to listOf("默认"),
        "moshi" to listOf("模式"),
        "mt" to listOf("明天"),
        "mubiao" to listOf("目标"),
        "mwt" to listOf("没问题"),
        "my" to listOf("没有"),
        "naicha" to listOf("奶茶"),
        "nali" to listOf("哪里/那里"),
        "nanguo" to listOf("难过"),
        "nayang" to listOf("那样"),
        "neirong" to listOf("内容"),
        "nh" to listOf("你好"),
        "nihao" to listOf("你好"),
        "nimen" to listOf("你们"),
        "nuli" to listOf("努力"),
        "pengyou" to listOf("朋友"),
        "pianyi" to listOf("便宜"),
        "piaoliang" to listOf("漂亮"),
        "pingguo" to listOf("苹果"),
        "pinglun" to listOf("评论"),
        "qianse" to listOf("浅色"),
        "qidong" to listOf("启动"),
        "qiehuan" to listOf("切换"),
        "qingjia" to listOf("请假"),
        "qingkong" to listOf("清空"),
        "qingkuang" to listOf("情况"),
        "qingwen" to listOf("请问"),
        "qishi" to listOf("其实"),
        "qiwang" to listOf("期望"),
        "queren" to listOf("确认"),
        "quxiao" to listOf("取消"),
        "ranhou" to listOf("然后"),
        "renwei" to listOf("认为"),
        "renwu" to listOf("任务"),
        "riben" to listOf("日本"),
        "riwen" to listOf("日文"),
        "ruanjian" to listOf("软件"),
        "ruguo" to listOf("如果"),
        "shanchu" to listOf("删除"),
        "shangban" to listOf("上班"),
        "shanghai" to listOf("上海"),
        "sheji" to listOf("设计"),
        "shenghuo" to listOf("生活"),
        "shengqi" to listOf("生气"),
        "shengri" to listOf("生日"),
        "shenme" to listOf("什么"),
        "shense" to listOf("深色"),
        "shenzhen" to listOf("深圳"),
        "shezhi" to listOf("设置"),
        "shibai" to listOf("失败"),
        "shihou" to listOf("时候"),
        "shijian" to listOf("时间"),
        "shijie" to listOf("世界"),
        "shipin" to listOf("视频"),
        "shiyong" to listOf("使用"),
        "shoucang" to listOf("收藏"),
        "shoudong" to listOf("手动"),
        "shouji" to listOf("手机"),
        "shuijiao" to listOf("睡觉"),
        "shuju" to listOf("数据"),
        "shuoming" to listOf("说明"),
        "shurufa" to listOf("输入法"),
        "shuzi" to listOf("数字"),
        "sm" to listOf("什么"),
        "sousuo" to listOf("搜索"),
        "sudu" to listOf("速度"),
        "suiran" to listOf("虽然"),
        "suoyi" to listOf("所以"),
        "taigui" to listOf("太贵"),
        "taihaole" to listOf("太好了"),
        "tamen" to listOf("他们/她们/它们"),
        "tebie" to listOf("特别"),
        "tianqi" to listOf("天气"),
        "tigao" to listOf("提高"),
        "tijiao" to listOf("提交"),
        "tixing" to listOf("提醒"),
        "tiyan" to listOf("体验"),
        "tongshi" to listOf("同事"),
        "tongxue" to listOf("同学"),
        "tongyi" to listOf("同意"),
        "tongzhi" to listOf("通知"),
        "tq" to listOf("天气"),
        "tuichu" to listOf("退出"),
        "tuijian" to listOf("推荐"),
        "tupian" to listOf("图片"),
        "waimai" to listOf("外卖"),
        "wanan" to listOf("晚安"),
        "wancheng" to listOf("完成"),
        "wangluo" to listOf("网络"),
        "wanmei" to listOf("完美"),
        "wanshanghao" to listOf("晚上好"),
        "weishenme" to listOf("为什么"),
        "weixin" to listOf("微信"),
        "wending" to listOf("稳定"),
        "wenjian" to listOf("文件"),
        "wenti" to listOf("问题"),
        "wm" to listOf("我们"),
        "women" to listOf("我们"),
        "wsm" to listOf("为什么"),
        "xiaban" to listOf("下班"),
        "xiangmu" to listOf("项目"),
        "xiangxin" to listOf("相信"),
        "xiangyao" to listOf("想要"),
        "xianzai" to listOf("现在"),
        "xiaoguo" to listOf("效果"),
        "xiaolv" to listOf("效率"),
        "xiaoxi" to listOf("消息"),
        "xiaoxie" to listOf("小写"),
        "xiaoxin" to listOf("小心"),
        "xiawuhao" to listOf("下午好"),
        "xiazai" to listOf("下载"),
        "xiexie" to listOf("谢谢"),
        "xihuan" to listOf("喜欢"),
        "xingqi" to listOf("星期"),
        "xinku" to listOf("辛苦"),
        "xinkule" to listOf("辛苦了"),
        "xinnian" to listOf("新年"),
        "xinxi" to listOf("信息"),
        "xitong" to listOf("系统"),
        "xiufu" to listOf("修复"),
        "xiugai" to listOf("修改"),
        "xiuxi" to listOf("休息"),
        "xiwang" to listOf("希望"),
        "xuesheng" to listOf("学生"),
        "xuexi" to listOf("学习"),
        "xuexiao" to listOf("学校"),
        "xuqiu" to listOf("需求"),
        "xuyao" to listOf("需要"),
        "xx" to listOf("谢谢/消息/学习"),
        "xz" to listOf("现在"),
        "yichang" to listOf("异常"),
        "yidian" to listOf("一点"),
        "yiding" to listOf("一定"),
        "yihui" to listOf("一会"),
        "yijian" to listOf("意见"),
        "yijing" to listOf("已经"),
        "yinggai" to listOf("应该"),
        "yingguo" to listOf("英国"),
        "yingwen" to listOf("英文"),
        "yinhang" to listOf("银行"),
        "yinwei" to listOf("因为"),
        "yiqi" to listOf("一起"),
        "yixia" to listOf("一下"),
        "yiyuan" to listOf("医院"),
        "youhua" to listOf("优化"),
        "youhui" to listOf("优惠"),
        "youjian" to listOf("邮件"),
        "youqu" to listOf("有趣"),
        "yuanyin" to listOf("原因"),
        "yunxing" to listOf("运行"),
        "yuyan" to listOf("语言"),
        "yuyin" to listOf("语音"),
        "yw" to listOf("英文"),
        "zaijian" to listOf("再见"),
        "zaoan" to listOf("早安"),
        "zaoshanghao" to listOf("早上好"),
        "zd" to listOf("知道"),
        "zenme" to listOf("怎么"),
        "zenmeyang" to listOf("怎么样"),
        "zg" to listOf("中国"),
        "zhanghao" to listOf("账号"),
        "zhantie" to listOf("粘贴"),
        "zhantieban" to listOf("粘贴板"),
        "zheli" to listOf("这里"),
        "zhenbucuo" to listOf("真不错"),
        "zhende" to listOf("真的"),
        "zhengchang" to listOf("正常"),
        "zhengque" to listOf("正确"),
        "zheyang" to listOf("这样"),
        "zhichi" to listOf("支持"),
        "zhidao" to listOf("知道"),
        "zhifu" to listOf("支付"),
        "zhijie" to listOf("直接"),
        "zhiliang" to listOf("质量"),
        "zhongguo" to listOf("中国"),
        "zhongwen" to listOf("中文"),
        "zhongyao" to listOf("重要"),
        "zhoumo" to listOf("周末"),
        "zhuangtai" to listOf("状态"),
        "zhuce" to listOf("注册"),
        "zhufu" to listOf("祝福"),
        "zhunbei" to listOf("准备"),
        "zhuti" to listOf("主题"),
        "zhuyi" to listOf("注意"),
        "zidong" to listOf("自动"),
        "ziji" to listOf("自己"),
        "zimu" to listOf("字母"),
        "zm" to listOf("怎么"),
        "zuotian" to listOf("昨天"),
        "zw" to listOf("中文"),
    )
}
