#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 iOS 键盘词库 ``mobile/ios/ManggoKeyboard/PinyinLexicon.swift``。

数据来源（均为开发期离线生成，运行时零依赖）：
- 词频 / 字频：jieba ``dict.txt``（MIT）
- 多音字词读音：pypinyin（MIT，``--pypinyin-src`` 指向其仓库根目录或上级目录，
  使其可 ``import pypinyin``）
- 字表音节归属 & 旧版实用短语：``--existing`` 指向当前 ``PinyinLexicon.swift``
  （保留既有字表成员与旧词，保证重新生成不回退）
- 口语词频提升表：见下方 ``BOOST`` / ``SINGLE_BOOST`` / ``EXTRA``（新闻语料里
  你好 / 快乐 / 晚安 等口语词权重偏低，适当抬高）

用法：
    python3 tools/ios-pinyin/gen_lexicon.py \\
        --jieba-dict /path/to/jieba/dict.txt \\
        --pypinyin-src /path/to/python-pinyin \\
        --existing mobile/ios/ManggoKeyboard/PinyinLexicon.swift \\
        --out mobile/ios/ManggoKeyboard/PinyinLexicon.swift
"""
import argparse
import os
import re
import sys
import unicodedata

BOOST = {
    '你好': 80000, '您好': 30000, '谢谢': 50000, '谢谢你': 30000, '好的': 60000, '好吧': 25000,
    '哈哈': 60000, '哈哈哈': 50000, '嘿嘿': 12000, '呵呵': 15000, '晚安': 30000, '早安': 12000,
    '拜拜': 15000, '再见': 28000, '快乐': 40000, '生日快乐': 8000, '新年快乐': 8000, '想你': 40000, '我想你': 30000,
    '我爱你': 20000, '喜欢你': 18000, '喜欢': 40000, '爱你': 15000, '不客气': 15000, '对不起': 30000,
    '没关系': 25000, '没事': 35000, '没问题': 30000, '不好意思': 25000, '麻烦你': 10000,
    '在吗': 15000, '在不在': 6000, '干嘛': 15000, '咋了': 12000, '啥意思': 10000, '为什么呢': 8000,
    '真的吗': 10000, '太好了': 18000, '辛苦了': 15000, '加油': 25000, '么么哒': 6000, '是的': 35000,
    '对的': 25000, '嗯嗯': 15000, '可以': 90000, '可以的': 12000, '行吧': 8000, '好的吧': 5000,
    '天气': 15000, '周末': 12000, '周末愉快': 5000, '外卖': 12000, '奶茶': 10000, '火锅': 8000,
    '打车': 8000, '电影': 18000, '游戏': 18000, '充电': 8000, '充电宝': 5000, '截图': 8000,
    '表情包': 5000, '红包': 10000, '快递': 12000, '高铁': 12000, '地铁': 12000, '机场': 10000,
    '酒店': 12000, '餐厅': 10000, '超市': 12000, '商场': 8000, '吃饭': 25000, '睡觉': 25000,
    '起床': 12000, '上班': 18000, '下班': 18000, '加班': 12000, '休息': 18000, '旅游': 15000,
    '旅行': 15000, '放假': 10000, '开会': 12000, '感觉': 30000, '觉得': 35000, '应该': 30000,
    '知道': 50000, '好像': 25000, '有点': 25000, '一点': 25000, '真的': 35000, '其实': 25000,
    '帮我': 15000, '看看': 22000, '等一下': 12000, '等会儿': 8000, '怎么样': 25000, '怎么办': 15000,
    '为什么': 35000, '什么时候': 15000, '多少钱': 20000, '哪儿': 12000,
    '微信': 25000, '支付宝': 15000, '抖音': 12000, '淘宝': 12000, '美团': 8000, '拼多多': 8000,
    '小红书': 6000, '输入法': 10000, '键盘': 10000, '翻译': 15000, '剪贴板': 5000, '芒果': 3000,
    '在家': 20000, '等你': 15000, '我在': 15000, '我的': 60000, '你的': 40000, '我们': 120000,
    '你们': 50000, '他们': 60000, '她们': 20000, '大家': 40000, '一下': 40000, '一会儿': 12000,
    '最近': 15000, '下午': 15000, '上午': 12000, '晚上': 20000, '中午': 12000, '早上': 12000,
    '明天': 25000, '今天': 40000, '昨天': 18000, '后天': 5000, '现在': 60000, '刚才': 10000,
    '请问': 15000, '哪里': 15000, '那里': 15000, '这里': 20000, '这样': 30000,
    '那样': 15000, '这个': 50000, '那个': 30000, '这些': 25000, '那些': 15000, '哪个': 12000,
    '什么': 70000, '怎么': 50000, '多少': 20000, '非常': 30000, '特别': 25000,
    # 日常生活 / 证件 / 账单 / 金融 / 通信 / 出行 / 办公高频现代词（弥补新闻语料偏低）
    '证件': 12000, '身份证': 18000, '驾照': 12000, '驾驶证': 8000, '护照': 12000, '签证': 8000,
    '绿卡': 6000, '工卡': 5000, '税号': 5000, '社保': 10000, '医保': 10000, '公积金': 8000,
    '住址': 12000, '地址': 22000, '收货': 8000, '收货地址': 10000, '邮编': 5000, '门牌号': 4000,
    '缴费': 12000, '账单': 12000, '水电': 10000, '燃气': 10000, '水费': 8000, '电费': 10000,
    '燃气费': 8000, '水电费': 10000, '物业费': 8000, '话费': 8000, '网费': 6000, '房租': 10000,
    '押金': 8000, '发票': 12000, '报销': 10000, '转账': 12000, '提现': 10000, '充值': 10000,
    '退款': 10000, '付款': 12000, '收款': 10000, '余额': 10000, '账单日': 4000, '还款': 10000,
    '银行卡': 14000, '信用卡': 14000, '储蓄卡': 8000, '借记卡': 8000, '卡号': 8000, '开户行': 5000,
    '验证码': 12000, '微信号': 10000, '手机号': 12000, '电话号': 8000, '账号': 16000, '账户': 16000,
    '密码': 16000, '登录': 14000, '注册': 14000, '注销': 8000, '认证': 12000, '实名': 10000,
    '实名认证': 8000, '审核': 12000, '通过': 25000, '驳回': 6000, '提交': 14000, '上传': 12000,
    '下载': 14000, '安装': 12000, '卸载': 8000, '更新': 14000, '升级': 12000, '重启': 10000,
    '扫码': 10000, '二维码': 12000, '小程序': 10000, '朋友圈': 10000, '公众号': 10000, '视频号': 6000,
    '录屏': 8000, '投屏': 6000, '网盘': 8000, '云盘': 6000, '蓝牙': 8000, '耳机': 10000,
    '充电器': 8000, '数据线': 8000, '路由器': 8000, '流量': 12000, '信号': 10000, '断网': 6000,
    '下单': 10000, '发货': 12000, '退货': 10000, '换货': 8000, '客服': 14000, '售后': 10000,
    '好评': 8000, '差评': 6000, '拼车': 6000, '代驾': 8000, '网约车': 8000, '顺风车': 6000,
    '新能源': 10000, '电动车': 10000, '充电桩': 6000, '停车费': 6000, '高速费': 5000,
    '登机牌': 6000, '行李箱': 8000, '预约': 12000, '挂号': 8000, '体检': 8000, '疫苗': 8000,
    '合同': 12000, '签字': 10000, '盖章': 6000, '打印': 10000, '复印': 8000, '扫描': 10000,
    '大模型': 8000, '人工智能': 10000, '程序员': 10000, '代码': 14000, '接口': 12000, '服务器': 12000,
    '数据库': 10000, '报错': 8000, '弹窗': 8000, '输入框': 8000, '候选词': 8000, '快捷键': 8000,
    '试试': 15000, '实施': 12000, '实时': 12000, '事实': 16000, '时事': 6000, '逝世': 6000,
}

SINGLE_BOOST = {
    '吧': 160000, '哪': 45000, '钱': 45000, '杯': 12000, '写': 35000, '做': 60000, '吃': 40000,
    '看': 70000, '买': 45000, '卖': 22000, '说': 100000, '听': 45000, '给': 90000, '让': 60000,
    '找': 30000, '用': 100000, '走': 45000, '跑': 20000, '睡': 25000, '玩': 40000, '笑': 30000,
    '哭': 15000, '喝': 25000, '穿': 20000, '住': 30000, '学': 50000, '问': 45000, '答': 15000,
    '等': 60000, '帮': 35000, '送': 25000, '忘': 15000, '记': 30000, '爱': 80000, '想': 80000,
    '啊': 60000, '呀': 30000, '哦': 35000, '嗯': 20000, '啦': 25000, '嘛': 15000, '呢': 30000,
    '吗': 60000, '哈': 15000, '你': 300000, '驾': 12000, '缴': 8000, '址': 8000, '证': 25000,
    '账': 12000, '燃': 8000, '呗': 10000, '咱': 12000, '啥': 20000, '咋': 15000,
}

EXTRA = {
    '好的呀': 3000, '想你了': 8000, '没有钱': 20000, '没钱': 15000, '有钱': 12000,
    '一杯': 12000, '一起去': 12000, '去吧': 8000, '去哪儿': 15000, '在哪': 15000,
    '在这儿': 8000, '不客气': 15000, '好的吧': 5000, '水电燃气': 8000, '水电煤': 6000,
    '快递单号': 6000, '深色模式': 6000, '浅色模式': 6000, '缴费单': 6000, '居住证': 8000,
    '行驶证': 8000, '结婚证': 6000, '毕业证': 6000, '学生证': 6000, '工作证': 6000,
    '信用卡账单': 5000, '水电账单': 6000, '手机号码': 10000, '身份证号': 10000,
}


def norm_syllable(p):
    for a, b in [('ü', 'v'), ('ǖ', 'v'), ('ǘ', 'v'), ('ǚ', 'v'), ('ǜ', 'v'), ('ê', 'e')]:
        p = p.replace(a, b)
    p = unicodedata.normalize('NFD', p)
    p = ''.join(ch for ch in p if unicodedata.category(ch) != 'Mn')
    return re.sub(r'[^a-z]', '', p.lower())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--jieba-dict', required=True)
    ap.add_argument('--pypinyin-src', required=True)
    ap.add_argument('--existing', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()

    sys.path.insert(0, args.pypinyin_src)
    from pypinyin import lazy_pinyin, Style

    # 1) 读取现有字表成员（音节 -> 字形集合）与旧词（保持向后兼容）
    with open(args.existing, encoding='utf-8') as f:
        existing = f.read()
    cm = re.search(r'static let charLexicon = """\n(.*?)\n"""', existing, re.S)
    wm = re.search(r'static let wordLexicon = """\n(.*?)\n"""', existing, re.S)
    base_syl = {}
    for line in cm.group(1).split('\n'):
        if ':' not in line:
            continue
        k, v = line.split(':', 1)
        base_syl[k] = [tok[0] for tok in v.split(',') if tok]
    legacy_words = set()
    if wm:
        for line in wm.group(1).split('\n'):
            parts = line.split(' ')
            if len(parts) >= 2:
                legacy_words.add(parts[1])

    # 2) jieba 词频 / 字频
    single_freq, word_freq = {}, {}
    with open(args.jieba_dict, encoding='utf-8') as f:
        for line in f:
            parts = line.split()
            if len(parts) < 2:
                continue
            w = parts[0]
            try:
                freq = int(parts[1])
            except ValueError:
                continue
            if not all('\u4e00' <= c <= '\u9fff' for c in w):
                continue
            if len(w) == 1:
                single_freq[w] = max(single_freq.get(w, 0), freq)
            else:
                word_freq[w] = max(word_freq.get(w, 0), freq)
    total_char = sum(single_freq.values())
    total_word = sum(word_freq.values())

    # 3) 口语词频提升
    for w, floor in list(BOOST.items()) + list(EXTRA.items()):
        word_freq[w] = max(word_freq.get(w, 0), floor)
    for w, floor in SINGLE_BOOST.items():
        single_freq[w] = max(single_freq.get(w, 0), floor)

    # 4) 字表：先补齐高频缺字（如 呗/喔/呃/怼 等），再按提升后的字频重排每个音节内的字
    for ch, freq in single_freq.items():
        if freq < 25 and ch not in SINGLE_BOOST:
            continue
        ps = [norm_syllable(x) for x in lazy_pinyin(ch, style=Style.NORMAL)]
        if len(ps) == 1 and ps[0] in base_syl and ch not in base_syl[ps[0]]:
            base_syl[ps[0]].append(ch)
    char_lines = []
    for k in sorted(base_syl):
        cs = base_syl[k]
        cs = sorted(cs, key=lambda c: (-single_freq.get(c, 0), cs.index(c)))
        char_lines.append(k + ':' + ','.join('%s%d' % (c, single_freq.get(c, 0)) for c in cs))

    # 5) 词表：大幅扩大覆盖至 ~5.8 万高频现代词（二字词 3.8 万 + 三字词 1.2 万 + 四字词 8000）+ 提升词 + 旧词兜底
    selected = []
    for length, topn, floor in ((2, 38000, 15), (3, 12000, 25), (4, 8000, 25), (5, 400, 30), (6, 250, 30)):
        ws = sorted([(w, f) for w, f in word_freq.items() if len(w) == length], key=lambda x: -x[1])
        selected.extend([(w, f) for w, f in ws[:topn] if f >= floor])
    priority = {w for w in list(BOOST.keys()) + list(EXTRA.keys()) if len(w) >= 2} | legacy_words

    words, seen = [], set()

    def add_word(w, freq, min_freq=None):
        if not w or w in seen or len(w) > 6 or w == '今天天气':
            return
        ps = [norm_syllable(x) for x in lazy_pinyin(w, style=Style.NORMAL)]
        if len(ps) != len(w) or any(s not in base_syl for s in ps):
            return
        seen.add(w)
        words.append((''.join(ps), "'".join(ps), w, int(freq)))

    for w, f in selected:
        add_word(w, word_freq.get(w, f))
    for w, floor in list(BOOST.items()) + list(EXTRA.items()):
        if len(w) >= 2:
            add_word(w, word_freq.get(w, floor))
    for w in legacy_words:
        # 旧版手工短语保底 1500 词频，避免被语料低频词挤到后面
        add_word(w, max(word_freq.get(w, 0), 1500))

    words.sort(key=lambda x: (x[0], -x[3]))
    word_lines = ['%s %s %d' % (disp, w, fr) for _, disp, w, fr in words]

    # 词库文本直接嵌进 Swift 多行字符串：不允许出现结束定界符或转义符
    body = '\n'.join(char_lines) + '\n'.join(word_lines)
    assert '"""' not in body and '\\' not in body
    out = '''// Auto-generated pinyin lexicon data for ManggoKeyboard (do not edit by hand).
// Regenerate with tools/ios-pinyin/gen_lexicon.py
// Char table: syllable -> frequency-ranked chars with corpus frequency.
// Word table: syllable-apostrophe pinyin, word, frequency (jieba + spoken boost).
enum PinyinLexiconData {
    static let totalCharFreq: Double = %d
    static let totalWordFreq: Double = %d

    static let charLexicon = """
%s
"""

    static let wordLexicon = """
%s
"""
}
''' % (total_char, total_word, '\n'.join(char_lines), '\n'.join(word_lines))
    with open(args.out, 'w', encoding='utf-8') as f:
        f.write(out)
    print('wrote %s: %d chars, %d words, %d bytes' % (args.out, len(base_syl), len(words), len(out.encode('utf-8'))))


if __name__ == '__main__':
    main()
