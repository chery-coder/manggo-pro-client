/**
 * 轻量中英文双语离线拼音引擎（HarmonyOS NEXT 端，与 iOS/Android 同源字库）。
 *
 * 内置 446 个普通话音节（覆盖 GB2312 一级字库 3,755 个常用简体汉字）+ 361 条高频词组与简拼，
 * 采用纯字符串懒解析为 Map，严格遵循 ArkTS 类型约束，0ms 响应、零网络依赖。
 */

export class PinyinCandidate {
  readonly text: string;
  readonly consumedLength: number;

  constructor(text: string, consumedLength: number) {
    this.text = text;
    this.consumedLength = consumedLength;
  }
}

const VALID_INITIALS: string = 'bpmfdtnlgkhjqxrzcsyw';

const RAW_SYLLABLES: string = 'a:啊阿呵\nai:爱矮唉哎哀埃癌碍挨皑蔼艾隘\nan:安按案暗岸俺鞍氨胺\nang:昂肮盎\nao:奥傲熬澳凹袄敖翱懊\nba:把吧八爸巴拔罢霸芭捌扒叭笆疤跋靶耙坝\nbai:白百摆败拜柏佰稗\nban:办班半版板般搬扮伴斑扳颁拌瓣绊\nbang:帮棒绑榜傍邦梆膀磅蚌镑谤\nbao:包保报宝抱暴饱薄爆胞苞褒雹堡豹鲍\nbei:被北杯背备倍悲碑辈卑贝钡狈惫焙\nben:本奔笨苯\nbeng:崩蹦泵绷甭迸\nbi:比必笔闭币避毕壁鼻彼逼鄙碧蓖蔽毙毖庇痹敝弊臂陛\nbian:变边便遍编辩辨扁鞭贬卞辫\nbiao:表标票彪膘\nbie:别憋瘪鳖\nbin:宾滨濒彬斌摈\nbing:并病冰兵饼柄丙秉炳\nbo:波博播拨伯玻薄泊勃剥菠钵搏铂箔帛舶脖膊渤驳卜\nbu:不步部布补捕堡哺埠簿怖埔\nca:擦\ncai:才菜财彩猜采裁材踩睬蔡\ncan:参餐残惨灿惭蚕\ncang:藏仓苍舱沧\ncao:草操槽曹糙\nce:测策册侧厕\nceng:曾层蹭\ncha:查差茶插察叉岔茬碴搽诧\nchai:拆柴差豺\nchan:产缠禅颤馋铲搀掺蝉谗阐\nchang:长常场唱厂尝肠偿畅倡昌猖敞\nchao:超朝潮吵炒抄嘲钞巢\nche:车彻撤扯澈掣\nchen:陈沉晨尘称趁臣衬郴辰忱\ncheng:成城程称承诚乘呈撑澄橙惩逞骋秤\nchi:吃持迟池尺齿赤翅斥痴弛驰耻侈炽\nchong:冲充重虫宠崇\nchou:抽愁丑臭筹酬仇稠畴踌绸瞅\nchu:出处初除触楚厨储畜橱躇锄雏滁础矗搐\nchuan:传穿船川串喘\nchuang:创窗床闯疮\nchui:吹垂锤炊\nchun:春纯唇蠢醇椿淳\nchuo:戳绰\nchv:吹炊捶锤垂戳绰\nchvi:揣\nchvn:川穿椽传船喘串\nchvng:疮窗幢床闯创\nci:次词此辞刺慈磁瓷赐疵茨雌伺\ncong:从聪丛匆葱囱\ncou:凑\ncu:粗促醋簇\ncuan:窜篡\ncui:催脆翠摧粹\ncun:存村寸\ncuo:错措搓挫撮\ncv:摧崔催脆瘁粹淬翠磋撮搓措挫错\ncvn:蹿篡窜\nda:大打达答搭瘩\ndai:带代待袋戴呆贷逮歹傣殆怠\ndan:但单担淡蛋弹胆诞丹耽郸掸旦氮惮\ndang:当党档挡荡\ndao:到道倒刀导岛稻盗悼捣蹈祷\nde:的得地德\ndeng:等灯登凳瞪蹬邓\ndi:地第低底的敌弟帝递滴抵堤迪笛狄涤翟嫡蒂缔\ndian:点电店典垫颠殿淀掂滇碘靛佃甸惦奠\ndiao:调掉吊钓雕碉叼凋刁\ndie:跌叠蝶爹碟迭谍\nding:定顶订丁盯钉鼎叮锭\ndiu:丢\ndong:东动懂冬洞冻董栋侗恫\ndou:都斗豆抖陡兜逗痘\ndu:读度都独毒肚堵渡督赌犊睹杜镀妒\nduan:段短断端锻\ndui:对队堆兑\ndun:顿盾蹲吨钝炖墩敦囤遁\nduo:多朵夺躲堕舵\ndv:堆兑队对掇哆多夺垛躲朵跺舵剁惰堕\ndvn:端短锻段断缎\ne:饿恶额鹅哦俄阿扼蛾峨讹娥厄遏鄂\nei:诶\nen:恩嗯\ner:二而儿耳尔饵洱贰\nfa:发法罚乏伐阀筏珐\nfan:反饭翻烦范繁泛凡贩犯藩帆番樊矾钒返\nfang:放方房防访仿芳妨坊肪纺\nfei:非飞费肥肺废沸菲啡匪诽吠\nfen:分份粉纷奋愤氛坟芬酚吩焚汾忿粪\nfeng:风封丰峰疯锋缝逢奉凤枫蜂烽冯讽\nfo:佛\nfou:否\nfu:服复福付父副夫富负附府幅扶浮符妇肤辅佛敷孵拂辐氟伏俘涪袱弗甫抚俯釜斧腑腐赴覆赋傅阜腹讣缚咐\nga:嘎咖噶\ngai:该改盖概钙溉\ngan:干感敢赶甘肝杆尴柑竿秆赣\ngang:刚钢港岗纲缸扛冈肛杠\ngao:高告搞稿糕膏篙皋羔镐\nge:个各哥歌格割隔革阁鸽搁戈胳疙葛铬咯\ngei:给\ngen:跟根\ngeng:更耕梗耿庚羹埂\ngong:工公功共供攻宫恭弓贡龚躬巩汞拱\ngou:够狗购构沟勾钩苟垢\ngu:古故股顾固鼓骨姑孤谷估雇辜菇咕箍沽蛊\ngua:挂瓜刮寡\nguai:怪乖拐\nguan:关管官观馆惯冠贯灌\nguang:光广逛\ngui:贵规归鬼柜轨桂跪龟\ngun:滚棍辊\nguo:国过果锅郭裹\ngv:刮瓜剐寡挂褂瑰规圭硅归龟闺轨鬼诡癸桂柜跪贵刽锅郭国果裹过\ngvi:乖拐怪\ngvn:棺关官冠观管馆罐惯灌贯\ngvng:光广逛\nha:哈蛤\nhai:还海害孩咳骇骸氦亥\nhan:汉喊含寒汗旱韩函涵酣憨邯罕翰撼捍憾悍焊\nhang:行航杭夯\nhao:好号豪耗毫浩壕嚎郝貉\nhe:和喝合河何核盒贺荷赫呵菏禾阂涸褐鹤\nhei:黑嘿\nhen:很恨狠痕\nheng:横衡恒哼亨\nhong:红洪宏轰虹烘鸿哄弘\nhou:后候厚猴喉吼侯\nhu:护户呼湖互虎胡乎糊忽狐瑚壶葫蝴弧唬沪\nhua:话花画化划华滑哗\nhuai:坏怀淮徊\nhuan:换还欢环缓唤患幻\nhuang:黄慌皇荒晃谎煌\nhui:会回汇惠灰挥辉毁悔慧绘\nhun:婚混魂昏浑荤\nhuo:活火或货获伙祸惑豁\nhv:花哗华猾滑画划化话灰挥辉徽恢蛔回毁悔慧卉惠晦贿秽会烩汇讳诲绘豁活伙火获或惑霍货祸\nhvi:槐徊怀淮坏\nhvn:欢环桓缓换患唤痪豢焕涣宦幻\nhvng:荒慌黄磺蝗簧皇凰惶煌晃幌恍谎\nji:几机记计己及级极急集即基击鸡季技寄纪既济际绩继积激圾畸稽箕肌饥迹讥姬缉吉棘辑籍疾汲嫉挤脊蓟冀伎祭剂悸寂忌妓藉\njia:家加假价架驾嫁佳嘉夹甲枷荚颊贾钾稼茄\njian:见间件建简坚减检渐健尖肩剑监兼践鉴剪键歼笺煎艰奸缄茧柬碱硷拣捡俭荐贱箭舰饯溅涧\njiang:将讲江降奖姜酱疆僵浆蒋桨匠\njiao:叫教交觉脚角较胶焦骄娇浇蕉椒礁郊搅铰矫侥狡饺缴绞剿酵轿窖\njie:接节解结界姐借街介届洁阶皆截戒揭秸劫桔杰捷睫竭芥疥诫\njin:今进金近紧尽仅禁劲巾津筋斤襟锦谨靳晋烬浸\njing:经精京静景警镜净竞境敬惊晶径荆兢茎睛鲸粳井颈痉靖竟\njiong:窘炯\njiu:就九久酒救旧究纠揪玖韭灸厩臼舅咎疚\nju:句局具居举据聚剧距巨拒俱鞠拘狙疽驹菊咀矩沮踞锯惧炬\njuan:卷捐倦绢圈\njue:觉决绝掘嚼倔\njun:军均君俊菌峻钧竣浚郡骏\njv:嚼撅攫抉掘倔爵觉决诀绝\njvn:捐鹃娟倦眷卷绢\nka:卡咖喀\nkai:开凯慨揩楷\nkan:看刊砍堪勘槛坎\nkang:抗康慷扛糠亢炕\nkao:考靠烤拷\nke:可科客课克刻颗渴壳咳坷苛柯棵磕\nken:肯恳啃垦\nkeng:坑吭\nkong:空控恐孔\nkou:口扣抠寇\nku:苦哭酷库裤枯窟\nkua:夸跨垮\nkuai:快块筷会\nkuan:宽款\nkuang:况框狂矿旷\nkui:亏愧溃窥馈\nkun:困昆捆坤\nkuo:扩阔括\nkv:夸垮挎跨胯亏盔岿窥葵奎魁傀馈愧溃括扩廓阔\nkvi:块筷侩快\nkvn:宽款\nkvng:匡筐狂框矿眶旷况\nla:拉啦辣落蜡垃喇腊\nlai:来赖莱\nlan:蓝懒烂篮栏兰览拦缆婪阑澜谰揽滥\nlang:浪狼朗廊琅榔郎\nlao:老劳牢捞姥涝佬酪烙\nle:了乐勒\nlei:类累泪雷勒垒蕾镭磊儡擂肋\nleng:冷愣棱楞\nli:里理力立离历利例礼丽李粒励厉梨厘犁黎篱狸漓鲤莉荔吏栗砾傈俐痢沥隶璃哩\nlia:俩\nlian:连联练脸恋怜链廉莲镰涟帘敛炼\nliang:两量亮良凉粮梁辆谅粱晾\nliao:聊料了辽疗僚撩燎寥潦撂镣廖\nlie:列烈裂猎劣\nlin:林临邻淋磷琳霖鳞凛赁吝拎\nling:领令零灵另龄凌铃岭玲菱伶羚陵\nliu:六流留刘柳溜硫琉榴馏瘤\nlong:龙隆笼拢聋咙窿垄陇\nlou:楼漏露搂娄篓陋\nlu:路录陆露炉鹿鲁芦卢颅庐掳卤虏麓碌赂潞禄戮\nluan:乱卵\nlue:略掠\nlun:论轮伦沦抡仑纶\nluo:落罗络逻螺裸洛\nlv:绿旅律虑率滤履铝驴吕侣屡缕氯萝螺罗逻锣箩骡裸落洛骆络\nlve:略掠\nlvn:峦挛孪滦卵乱\nma:吗妈马骂麻码嘛抹玛蚂\nmai:买卖麦迈埋脉\nman:慢满漫曼蛮瞒馒蔓谩\nmang:忙盲茫芒莽氓\nmao:毛猫帽贸冒矛貌茂茅锚铆卯\nme:么嘛\nmei:没美每妹煤梅眉枚媒魅玫酶霉镁昧寐媚\nmen:们门闷\nmeng:梦猛蒙盟萌孟檬锰\nmi:米密迷秘蜜谜弥眯醚靡糜觅泌幂\nmian:面免棉眠绵勉冕娩缅\nmiao:秒妙苗描庙瞄藐渺\nmie:灭蔑\nmin:民敏悯抿皿闽\nming:明名命鸣铭螟\nmiu:谬\nmo:模末莫摸默魔墨抹磨陌摹蘑膜摩沫漠寞\nmou:某谋牟\nmu:目母木幕牧墓慕姆拇牡亩暮募睦穆\nna:那拿哪纳呐钠娜\nnai:奶耐乃奈氖\nnan:南难男\nnang:囊\nnao:脑闹恼挠淖\nne:呢呐\nnei:内哪馁\nnen:嫩\nneng:能\nni:你拟尼泥逆妮腻霓倪匿溺\nnian:年念粘碾蔫拈撵捻\nniang:娘酿\nniao:鸟尿\nnie:捏涅孽聂啮镊镍\nnin:您\nning:宁凝拧柠狞泞\nniu:牛扭纽钮\nnong:农弄浓脓\nnu:怒努奴\nnuan:暖\nnue:虐\nnuo:诺挪糯\nnv:女挪懦糯诺\nnve:虐疟\nnvn:暖\no:哦噢喔\nou:欧偶呕鸥藕殴沤\npa:怕爬趴帕啪琶\npai:拍排派牌徘湃\npan:判盘盼攀叛畔潘磐\npang:旁胖庞乓耪\npao:跑泡炮抛袍咆刨\npei:配陪赔培佩沛呸胚裴\npen:喷盆\npeng:朋碰捧棚膨彭烹砰抨澎蓬硼篷鹏\npi:批皮疲脾匹啤劈屁譬辟坯砒霹披琵毗痞僻\npian:片偏篇骗便\npiao:票飘漂瓢\npie:撇瞥\npin:品拼贫频聘\nping:平评苹瓶凭屏萍坪乒\npo:破迫坡婆泼颇泊魄粕\npou:剖\npu:普铺扑谱朴葡瀑脯仆莆菩蒲圃浦曝\nqi:起气期七器奇其企骑齐弃棋妻欺启漆栖戚凄柒沏歧畦崎脐旗祈祁岂乞契砌迄汽泣讫\nqia:恰卡掐洽\nqian:前钱千签浅欠迁牵谦铅潜扦钎仟乾黔钳遣谴堑嵌歉\nqiang:强抢墙枪腔呛羌蔷\nqiao:桥巧敲悄瞧乔侨壳橇锹鞘撬翘峭俏窍\nqie:切且窃茄怯\nqin:亲勤琴侵禽寝芹钦秦擒沁\nqing:请清轻青情晴庆倾氢卿擎氰顷\nqiong:穷琼\nqiu:求球秋丘囚邱酋泅\nqu:去区取趣曲驱屈趋渠蛆躯娶龋\nquan:全权劝圈泉拳券\nque:确却缺雀瘸\nqun:群裙\nqv:缺炔瘸却鹊榷确雀\nqvn:圈颧权醛泉全痊拳犬券劝\nran:然燃染冉\nrang:让嚷壤瓤攘\nrao:绕扰饶\nre:热惹\nren:人任认忍仁刃韧壬妊纫\nreng:仍扔\nri:日\nrong:容融荣溶绒茸戎蓉熔冗\nrou:肉柔揉\nru:如入乳儒辱茹蠕孺汝褥\nruan:软\nrui:瑞锐蕊\nrun:润闰\nruo:若弱\nrv:蕊瑞锐若弱\nrvn:软阮\nsa:洒撒萨\nsai:赛塞腮鳃\nsan:三散伞叁\nsang:桑丧嗓\nsao:扫骚嫂搔\nse:色涩瑟\nsen:森\nseng:僧\nsha:沙杀傻啥纱刹莎砂煞厦\nshai:晒筛\nshan:山善闪删衫扇擅陕珊苫杉煽赡膳汕缮\nshang:上商伤尚赏晌墒裳\nshao:少烧稍勺梢哨捎芍韶邵绍\nshe:设社射舍涉蛇舌摄奢赊赦慑\nshei:谁\nshen:什深身神审伸慎申肾渗砷呻娠绅沈婶甚\nsheng:生声省胜升圣盛剩绳甥牲\nshi:是时事实际使世市师十识试室适示始视势失石食史施湿匙狮诗尸虱拾蚀矢屎驶式士柿拭誓逝嗜噬仕侍释饰氏恃\nshou:手收受首守售瘦寿兽授\nshu:书数树属术输熟叔舒暑鼠疏述竖蔬枢梳殊抒淑赎孰薯曙署蜀黍束戍墅庶漱恕\nshua:刷耍\nshuai:率帅摔甩衰\nshuan:拴栓\nshuang:双爽霜\nshui:水谁睡税\nshun:顺瞬吮舜\nshuo:说硕烁\nshv:刷耍水睡税说硕朔烁\nshvi:摔衰甩帅\nshvn:栓拴\nshvng:霜双爽\nsi:四思死司丝似私斯寺撕饲嘶肆嗣巳\nsong:送松宋颂耸诵怂讼\nsou:搜艘嗽擞\nsu:诉速素苏俗宿塑肃酥粟僳溯\nsuan:算酸蒜\nsui:岁虽随碎遂穗\nsun:损孙笋\nsuo:所缩锁索唆\nsv:虽隋随绥髓碎岁穗遂隧祟蓑梭唆缩琐索锁所\nsvn:酸蒜算\nta:他她它踏塌塔獭挞蹋拓\ntai:太台态抬泰胎苔酞汰\ntan:谈弹探叹坛炭贪坦摊毯坍瘫滩檀痰潭谭袒碳\ntang:糖汤躺堂唐烫趟塘搪棠膛倘淌\ntao:套逃讨桃陶涛掏滔绦萄淘\nte:特\nteng:疼腾藤誊\nti:提体题替梯踢啼剔锑蹄嚏惕涕剃屉\ntian:天田添甜填舔恬腆\ntiao:条跳调挑眺迢\ntie:铁贴帖\nting:听停厅庭挺艇亭烃汀廷\ntong:同通统痛童铜筒桐酮瞳彤桶捅\ntou:头透投偷\ntu:图土突涂吐徒途屠兔凸秃\ntuan:团湍\ntui:推退腿颓褪\ntun:吞屯臀\ntuo:拖脱托妥拓驼\ntv:推颓腿蜕褪退拖托脱鸵陀驮驼椭妥唾\ntvn:湍团\nwa:哇挖娃瓦袜蛙洼\nwai:外歪\nwan:万完晚玩碗湾弯顽挽豌丸烷皖惋宛婉腕\nwang:王望网往忘旺亡汪枉妄\nwei:为位微未味围伟委卫维危尾唯喂违威巍韦桅惟潍苇萎伪纬蔚畏胃魏渭谓尉慰\nwen:问文闻温稳吻蚊纹瘟紊\nweng:翁嗡瓮\nwo:我握卧窝沃蜗挝涡斡\nwu:无五物务屋误午舞武雾污勿吴乌巫呜钨诬芜梧吾毋捂伍侮坞戊晤悟\nxi:西喜洗系细息习戏吸希惜析稀席袭夕昔熙硒矽晰嘻锡牺悉膝熄烯溪汐犀檄媳铣隙\nxia:下夏吓瞎狭峡霞虾匣辖暇侠\nxian:先现线显限险鲜县闲仙献咸贤嫌宪弦掀锨纤衔舷涎腺馅羡陷\nxiang:想向像象响香乡箱项相详享降厢镶襄湘翔祥巷橡\nxiao:小笑校晓消效销肖宵削哮萧硝霄嚣淆孝啸\nxie:写谢些鞋协斜血泄歇械携胁楔蝎挟邪谐卸蟹懈泻屑\nxin:新心信辛欣薪芯锌忻衅\nxing:行性星兴形型醒姓幸刑杏腥猩惺邢\nxiong:兄胸雄熊凶匈汹\nxiu:修休秀袖绣锈嗅羞朽\nxu:需许续序虚须徐蓄叙恤墟戌嘘酗旭絮婿绪吁\nxuan:选宣旋悬玄轩喧\nxue:学雪血削穴靴\nxun:寻训讯迅循旬勋巡熏询驯殉汛逊\nxv:削靴薛学穴雪血\nxvn:轩喧宣悬旋玄选癣眩绚\nya:呀压亚牙雅鸭押芽哑崖鸦丫蚜衙涯讶轧\nyan:眼言研演严验烟盐沿颜延岩宴咽厌焰焉阉淹蜒阎炎奄掩衍艳堰燕砚雁唁彦谚\nyang:样养阳洋央扬羊氧仰痒殃鸯秧杨佯疡漾\nyao:要药腰摇遥邀咬耀妖瑶尧窑谣姚舀钥\nye:也业夜页叶爷野液椰噎耶冶掖曳腋\nyi:一以已意医议义易衣移艺益亿疑依仪遗译宜翼椅壹揖铱伊颐夷胰沂姨彝蚁倚乙矣抑邑屹役臆逸肄疫亦裔毅忆溢诣谊异翌绎\nyin:因音引银印阴饮隐姻吟茵荫殷淫寅尹\nying:应影英营迎硬赢映婴鹰盈樱缨莹萤荧蝇颖\nyo:哟\nyong:用永拥勇泳涌佣庸臃痈雍踊蛹咏恿\nyou:有又由友右游油优邮幼犹诱忧幽悠尤铀酉佑釉\nyu:与于语雨鱼育预遇余玉域欲愈宇羽愉娱狱浴迂淤盂榆虞愚舆俞逾渝渔隅予屿禹芋郁喻峪御誉寓裕豫驭\nyuan:元原远院员愿圆园源缘怨援渊\nyue:月越约阅乐跃悦岳粤\nyun:运云允匀孕晕韵蕴耘郧陨酝\nyv:曰约越跃岳粤月悦阅\nyvn:鸳渊冤元垣袁原援辕园员圆猿源缘远苑愿怨院\nza:杂砸咋扎匝\nzai:在再载栽灾宰仔哉\nzan:赞咱暂攒\nzang:藏脏葬赃\nzao:早造遭糟澡灶噪枣燥凿藻蚤躁皂\nze:则责择泽\nzei:贼\nzen:怎\nzeng:增曾赠憎\nzha:扎炸渣眨闸诈喳札铡栅榨乍柞\nzhai:摘窄债宅斋寨\nzhan:站展战占粘斩暂盏崭瞻毡詹沾辗蘸栈湛绽\nzhang:长张章掌账涨障丈帐胀樟彰漳杖仗瘴\nzhao:找照着招朝赵罩兆爪昭沼肇召\nzhe:这着者折浙遮哲蔗蛰辙锗\nzhen:真针阵震镇珍振诊枕斟甄砧臻贞侦疹帧\nzheng:正政整争证征郑症蒸挣睁狰怔拯\nzhi:只知之直指纸至制治质志值支织职执植止智置滞芝枝吱蜘肢脂汁殖侄址趾旨挚掷致帜峙秩稚炙痔窒\nzhong:中种重众钟忠终肿仲盅衷\nzhou:周洲舟州轴昼皱骤粥诌肘帚咒宙\nzhu:主住注助著祝柱筑猪竹逐煮朱珠嘱株蛛诸诛烛拄瞩蛀贮铸驻\nzhua:抓爪\nzhuai:拽\nzhuan:转专传赚砖撰\nzhuang:装状撞庄壮妆桩\nzhui:追坠缀锥\nzhun:准谆\nzhuo:桌捉着卓琢酌拙\nzhv:抓椎锥追赘坠缀捉拙卓桌茁酌啄灼浊\nzhvi:拽\nzhvn:专砖转撰赚篆\nzhvng:桩庄装妆撞壮状\nzi:自字子资紫仔姿滋咨姊兹淄孜籽滓渍\nzong:总宗纵综棕踪鬃\nzou:走奏揍邹\nzu:组族足祖阻租卒诅\nzuan:钻纂\nzui:最嘴罪醉\nzun:尊遵\nzuo:做作坐座左昨佐\nzv:琢嘴醉最罪昨左佐做作坐座\nzvn:钻纂';

const RAW_PHRASES: string = 'anquan:安全\nanzhuang:安装\nbanben:版本\nbangmang:帮忙\nbangwo:帮我\nbangzhu:帮助\nbaocun:保存\nbaogao:报告\nbaoqian:抱歉\nbaozhong:保重\nbeifen:备份\nbeijing:北京\nbeizhu:备注\nbiaodian:标点\nbiaoti:标题\nbieren:别人\nbingqie:并且\nbixu:必须\nbucuo:不错\nbuguo:不过\nbuhaoyisi:不好意思\nbukeqi:不客气\nbukeyi:不可以\nbuzhidao:不知道\ncanting:餐厅\nceshi:测试\nchanpin:产品\nchaoshi:超市\nchaxun:查询\nchengdu:成都\nchenggong:成功\nchifan:吃饭\nchongqi:重启\nchuchai:出差\nchufa:出发\nchumen:出门\ncuowu:错误\ndache:打车\ndajia:大家\ndakai:打开\ndangran:当然\ndanshi:但是\ndanxin:担心\ndaochu:导出\ndaoda:到达\ndaoru:导入\ndaxie:大写\ndeguo:德国\ndengdai:等待\ndenglu:登录\ndianhua:电话\ndiannao:电脑\ndianzan:点赞\ndifang:地方\ndingdan:订单\nditie:地铁\ndizhi:地址\ndouhao:逗号\nduibuqi:对不起\nduoshao:多少\nduoshaoqian:多少钱\nerqie:而且\nfaguo:法国\nfangan:方案\nfangbian:方便\nfangfa:方法\nfangxin:放心\nfankui:反馈\nfanyi:翻译\nfasong:发送\nfeichang:非常\nfeiji:飞机\nfenxiang:分享\nfujin:附近\nfukuan:付款\nfuwu:服务\nfuza:复杂\nfuzhi:复制\nfy:翻译\ngangcai:刚才\nganshou:感受\nganxie:感谢\ngaotie:高铁\ngaoxing:高兴\ngengxin:更新\ngongjiao:公交\ngongneng:功能\ngongsi:公司\ngongxi:恭喜\ngongzuo:工作\nguanbi:关闭\nguangzhou:广州\nguanzhu:关注\nhaipa:害怕\nhaishi:还是\nhanguo:韩国\nhangzhou:杭州\nhanwen:韩文\nhaochi:好吃\nhaode:好的\nhaokan:好看\nhaowan:好玩\nhd:好的\nhenhao:很好\nheshui:喝水\nhoutian:后天\nhuanying:欢迎\nhuiche:回车\nhuifu:恢复\nhuijia:回家\nhuiyi:会议\nhuoche:火车\nhuodong:活动\nhuozhe:或者\njiaban:加班\njiage:价格\njiancha:检查\njianchi:坚持\njiandan:简单\njiankang:健康\njianmian:见面\njianpan:键盘\njiantieban:剪贴板\njianyi:建议\njiayou:加油\njieguo:结果\njiejue:解决\njiemian:界面\njieshu:结束\njihua:计划\njinbu:进步\njintian:今天\njintiantianqi:今天天气\njiudian:酒店\njt:今天\njuede:觉得\njuhao:句号\njujue:拒绝\nkafei:咖啡\nkaiche:开车\nkaifa:开发\nkaihui:开会\nkaishi:开始\nkaixin:开心\nkankan:看看\nkehu:客户\nkeneng:可能\nkeyi:可以\nkongge:空格\nkuaidi:快递\nkuaile:快乐\nkuaisu:快速\nky:可以\nlaoban:老板\nlaoshi:老师\nlianxi:联系\nlijie:理解\nliwu:礼物\nlvxing:旅行\nlvyou:旅游\nmafanni:麻烦你\nmangguo:芒果\nmashang:马上\nmeiguanxi:没关系\nmeiguo:美国\nmeitian:每天\nmeiwenti:没问题\nmeiyou:没有\nmima:密码\nmingbai:明白\nmingtian:明天\nmoren:默认\nmoshi:模式\nmt:明天\nmubiao:目标\nmwt:没问题\nmy:没有\nnaicha:奶茶\nnali:哪里/那里\nnanguo:难过\nnayang:那样\nneirong:内容\nnh:你好\nnihao:你好\nnimen:你们\nnuli:努力\npengyou:朋友\npianyi:便宜\npiaoliang:漂亮\npingguo:苹果\npinglun:评论\nqianse:浅色\nqidong:启动\nqiehuan:切换\nqingjia:请假\nqingkong:清空\nqingkuang:情况\nqingwen:请问\nqishi:其实\nqiwang:期望\nqueren:确认\nquxiao:取消\nranhou:然后\nrenwei:认为\nrenwu:任务\nriben:日本\nriwen:日文\nruanjian:软件\nruguo:如果\nshanchu:删除\nshangban:上班\nshanghai:上海\nsheji:设计\nshenghuo:生活\nshengqi:生气\nshengri:生日\nshenme:什么\nshense:深色\nshenzhen:深圳\nshezhi:设置\nshibai:失败\nshihou:时候\nshijian:时间\nshijie:世界\nshipin:视频\nshiyong:使用\nshoucang:收藏\nshoudong:手动\nshouji:手机\nshuijiao:睡觉\nshuju:数据\nshuoming:说明\nshurufa:输入法\nshuzi:数字\nsm:什么\nsousuo:搜索\nsudu:速度\nsuiran:虽然\nsuoyi:所以\ntaigui:太贵\ntaihaole:太好了\ntamen:他们/她们/它们\ntebie:特别\ntianqi:天气\ntigao:提高\ntijiao:提交\ntixing:提醒\ntiyan:体验\ntongshi:同事\ntongxue:同学\ntongyi:同意\ntongzhi:通知\ntq:天气\ntuichu:退出\ntuijian:推荐\ntupian:图片\nwaimai:外卖\nwanan:晚安\nwancheng:完成\nwangluo:网络\nwanmei:完美\nwanshanghao:晚上好\nweishenme:为什么\nweixin:微信\nwending:稳定\nwenjian:文件\nwenti:问题\nwm:我们\nwomen:我们\nwsm:为什么\nxiaban:下班\nxiangmu:项目\nxiangxin:相信\nxiangyao:想要\nxianzai:现在\nxiaoguo:效果\nxiaolv:效率\nxiaoxi:消息\nxiaoxie:小写\nxiaoxin:小心\nxiawuhao:下午好\nxiazai:下载\nxiexie:谢谢\nxihuan:喜欢\nxingqi:星期\nxinku:辛苦\nxinkule:辛苦了\nxinnian:新年\nxinxi:信息\nxitong:系统\nxiufu:修复\nxiugai:修改\nxiuxi:休息\nxiwang:希望\nxuesheng:学生\nxuexi:学习\nxuexiao:学校\nxuqiu:需求\nxuyao:需要\nxx:谢谢/消息/学习\nxz:现在\nyichang:异常\nyidian:一点\nyiding:一定\nyihui:一会\nyijian:意见\nyijing:已经\nyinggai:应该\nyingguo:英国\nyingwen:英文\nyinhang:银行\nyinwei:因为\nyiqi:一起\nyixia:一下\nyiyuan:医院\nyouhua:优化\nyouhui:优惠\nyoujian:邮件\nyouqu:有趣\nyuanyin:原因\nyunxing:运行\nyuyan:语言\nyuyin:语音\nyw:英文\nzaijian:再见\nzaoan:早安\nzaoshanghao:早上好\nzd:知道\nzenme:怎么\nzenmeyang:怎么样\nzg:中国\nzhanghao:账号\nzhantie:粘贴\nzhantieban:粘贴板\nzheli:这里\nzhenbucuo:真不错\nzhende:真的\nzhengchang:正常\nzhengque:正确\nzheyang:这样\nzhichi:支持\nzhidao:知道\nzhifu:支付\nzhijie:直接\nzhiliang:质量\nzhongguo:中国\nzhongwen:中文\nzhongyao:重要\nzhoumo:周末\nzhuangtai:状态\nzhuce:注册\nzhufu:祝福\nzhunbei:准备\nzhuti:主题\nzhuyi:注意\nzidong:自动\nziji:自己\nzimu:字母\nzm:怎么\nzuotian:昨天\nzw:中文';

export class PinyinEngine {
  private static syllableMapCache: Map<string, string> | undefined = undefined;
  private static phraseMapCache: Map<string, string[]> | undefined = undefined;

  private static getSyllableMap(): Map<string, string> {
    if (PinyinEngine.syllableMapCache !== undefined) {
      return PinyinEngine.syllableMapCache;
    }
    const map: Map<string, string> = new Map<string, string>();
    const lines: string[] = RAW_SYLLABLES.split('\n');
    for (let i = 0; i < lines.length; i++) {
      const line: string = lines[i];
      const idx: number = line.indexOf(':');
      if (idx > 0 && idx + 1 < line.length) {
        map.set(line.substring(0, idx), line.substring(idx + 1));
      }
    }
    PinyinEngine.syllableMapCache = map;
    return map;
  }

  private static getPhraseMap(): Map<string, string[]> {
    if (PinyinEngine.phraseMapCache !== undefined) {
      return PinyinEngine.phraseMapCache;
    }
    const map: Map<string, string[]> = new Map<string, string[]>();
    const lines: string[] = RAW_PHRASES.split('\n');
    for (let i = 0; i < lines.length; i++) {
      const line: string = lines[i];
      const idx: number = line.indexOf(':');
      if (idx > 0 && idx + 1 < line.length) {
        const key: string = line.substring(0, idx);
        const vals: string[] = line.substring(idx + 1).split(',');
        if (vals.length > 0) {
          map.set(key, vals);
        }
      }
    }
    PinyinEngine.phraseMapCache = map;
    return map;
  }

  private static startsWithSyllable(s: string, sylMap: Map<string, string>): boolean {
    const maxLen: number = s.length < 6 ? s.length : 6;
    for (let l = maxLen; l >= 1; l--) {
      if (sylMap.has(s.substring(0, l))) {
        return true;
      }
    }
    return false;
  }

  /** 按最长有效音节切分拼音串。 */
  static segment(raw: string): string[] {
    const input: string = raw.toLowerCase();
    if (input.length === 0) {
      return [];
    }
    const sylMap: Map<string, string> = PinyinEngine.getSyllableMap();
    const result: string[] = [];
    let idx: number = 0;
    const n: number = input.length;
    while (idx < n) {
      let matched: string = '';
      const maxLen: number = (n - idx) < 6 ? (n - idx) : 6;
      for (let len = maxLen; len >= 1; len--) {
        const sub: string = input.substring(idx, idx + len);
        if (sylMap.has(sub)) {
          if (len >= 2 && idx + len < n) {
            const rem: string = input.substring(idx + len);
            if (!PinyinEngine.startsWithSyllable(rem, sylMap)) {
              const shorter: string = input.substring(idx, idx + len - 1);
              const rem2: string = input.substring(idx + len - 1);
              if (sylMap.has(shorter) && PinyinEngine.startsWithSyllable(rem2, sylMap)) {
                continue;
              }
            }
          }
          matched = sub;
          break;
        }
      }
      if (matched.length > 0) {
        result.push(matched);
        idx += matched.length;
      } else {
        result.push(input.substring(idx, idx + 1));
        idx += 1;
      }
    }
    return result;
  }

  /** 格式化顶部显示的切分拼音，例如 "ni'hao"。 */
  static displayPinyin(raw: string): string {
    const segs: string[] = PinyinEngine.segment(raw);
    return segs.length > 0 ? segs.join("'") : raw;
  }

  /** 0ms 离线候选生成：完整词组 -> 多音节拼句 -> 前缀词组 -> 首音节单字。 */
  static candidates(raw: string, limit: number = 24): PinyinCandidate[] {
    const input: string = raw.toLowerCase().trim();
    if (input.length === 0) {
      return [];
    }
    const sylMap: Map<string, string> = PinyinEngine.getSyllableMap();
    const phrMap: Map<string, string[]> = PinyinEngine.getPhraseMap();
    const out: PinyinCandidate[] = [];
    const seen: Set<string> = new Set<string>();

    const push = (text: string, consumed: number): void => {
      if (text.length === 0 || out.length >= limit || seen.has(text)) {
        return;
      }
      seen.add(text);
      out.push(new PinyinCandidate(text, consumed));
    };

    const exact: string[] | undefined = phrMap.get(input);
    if (exact !== undefined) {
      for (let i = 0; i < exact.length; i++) {
        push(exact[i], input.length);
      }
    }

    const segs: string[] = PinyinEngine.segment(input);
    if (segs.length >= 2) {
      let sentence: string = '';
      let consumed: number = 0;
      let i: number = 0;
      while (i < segs.length) {
        let matchedPhrase: string = '';
        let matchedSpan: number = 0;
        const maxSpan: number = (segs.length - i) < 4 ? (segs.length - i) : 4;
        for (let span = maxSpan; span >= 2; span--) {
          let joined: string = '';
          for (let j = i; j < i + span; j++) {
            joined += segs[j];
          }
          const hit: string[] | undefined = phrMap.get(joined);
          if (hit !== undefined && hit.length > 0) {
            matchedPhrase = hit[0];
            matchedSpan = span;
            break;
          }
        }
        if (matchedPhrase.length > 0) {
          sentence += matchedPhrase;
          for (let j = i; j < i + matchedSpan; j++) {
            consumed += segs[j].length;
          }
          i += matchedSpan;
        } else {
          const syl: string = segs[i];
          const chars: string | undefined = sylMap.get(syl);
          if (chars !== undefined && chars.length > 0) {
            sentence += chars.charAt(0);
            consumed += syl.length;
          } else {
            break;
          }
          i += 1;
        }
      }
      if (sentence.length > 0 && consumed > 0) {
        push(sentence, consumed);
      }

      const maxPrefixSpan: number = (segs.length - 1) < 4 ? (segs.length - 1) : 4;
      for (let span = maxPrefixSpan; span >= 2; span--) {
        let prefixKey: string = '';
        for (let j = 0; j < span; j++) {
          prefixKey += segs[j];
        }
        const prefixHits: string[] | undefined = phrMap.get(prefixKey);
        if (prefixHits !== undefined) {
          for (let k = 0; k < prefixHits.length; k++) {
            push(prefixHits[k], prefixKey.length);
          }
        }
      }
    }

    if (input.length >= 2 && out.length < 8) {
      let fuzzyCount: number = 0;
      phrMap.forEach((vals: string[], key: string) => {
        if (fuzzyCount < 3 && key.indexOf(input) === 0 && key !== input && vals.length > 0) {
          push(vals[0], input.length);
          fuzzyCount += 1;
        }
      });
    }

    const firstSyl: string = segs.length > 0 ? segs[0] : '';
    const firstChars: string | undefined = sylMap.get(firstSyl);
    if (firstChars !== undefined && firstChars.length > 0) {
      for (let i = 0; i < firstChars.length && out.length < limit; i++) {
        push(firstChars.charAt(i), firstSyl.length);
      }
    } else if (firstSyl.length === 1 && VALID_INITIALS.indexOf(firstSyl) >= 0) {
      sylMap.forEach((chars: string, key: string) => {
        if (out.length < limit && key.indexOf(firstSyl) === 0 && chars.length > 0) {
          push(chars.charAt(0), 1);
        }
      });
    }

    return out;
  }
}
