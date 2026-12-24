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
    '拜拜': 15000, '快乐': 40000, '生日快乐': 8000, '新年快乐': 8000, '想你': 40000, '我想你': 30000,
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
}

SINGLE_BOOST = {
    '吧': 160000, '哪': 45000, '钱': 45000, '杯': 12000, '写': 35000, '做': 60000, '吃': 40000,
    '看': 70000, '买': 45000, '卖': 22000, '说': 100000, '听': 45000, '给': 90000, '让': 60000,
    '找': 30000, '用': 100000, '走': 45000, '跑': 20000, '睡': 25000, '玩': 40000, '笑': 30000,
    '哭': 15000, '喝': 25000, '穿': 20000, '住': 30000, '学': 50000, '问': 45000, '答': 15000,
    '等': 60000, '帮': 35000, '送': 25000, '忘': 15000, '记': 30000, '爱': 80000, '想': 80000,
    '啊': 60000, '呀': 30000, '哦': 35000, '嗯': 20000, '啦': 25000, '嘛': 15000, '呢': 30000,
    '吗': 60000, '哈': 15000, '你': 300000,
}

EXTRA = {
    '好的呀': 3000, '想你了': 8000, '没有钱': 20000, '没钱': 15000, '有钱': 12000,
    '一杯': 12000, '一起去': 12000, '去吧': 8000, '去哪儿': 15000, '在哪': 15000,
    '在这儿': 8000, '不客气': 15000, '好的吧': 5000,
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

    # 4) 字表：按提升后的字频重排每个音节内的字
    char_lines = []
    for k in sorted(base_syl):
        cs = base_syl[k]
        cs = sorted(cs, key=lambda c: (-single_freq.get(c, 0), cs.index(c)))
        char_lines.append(k + ':' + ','.join('%s%d' % (c, single_freq.get(c, 0)) for c in cs))

    # 5) 词表：jieba Top 词 + 提升词 + 旧词兜底
    selected = []
    for length, topn, floor in ((2, 7000, 100), (3, 3500, 60), (4, 3000, 40), (5, 400, 30), (6, 250, 30)):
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
