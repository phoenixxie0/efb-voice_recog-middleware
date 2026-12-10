# coding: utf-8
"""共识算法：归一化 + 短语音众数 / 长语音相似度中心(medoid)。"""
import re
import unicodedata
import difflib
from collections import Counter


def normalize(s: str) -> str:
    """归一化：去掉 diarize 的“N: ”说话人前缀、统一全半角、去标点/空白、转小写。"""
    s = s or ""
    s = re.sub(r'^\s*\d+\s*[:：]\s*', '', s)
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r'[^\w]', '', s, flags=re.UNICODE)
    return s.lower()


def similarity(a: str, b: str) -> float:
    """两段文本的相似度(0~1)，用 difflib 比率。"""
    return difflib.SequenceMatcher(None, a, b).ratio()


def majority_vote(texts):
    """短语音：归一化后出现次数最多且唯一最高者胜；否则返回 None。"""
    if not texts:
        return None
    norm = [normalize(t) for t in texts]
    cnt = Counter(norm)
    top, cn = cnt.most_common(1)[0]
    if cn >= 2 and list(cnt.values()).count(cn) == 1:
        for t, n in zip(texts, norm):
            if n == top:
                return t
    return None


def medoid(texts):
    """长语音：与其它候选平均相似度最高的那条(最靠近“中心”)。"""
    if not texts:
        return None
    if len(texts) == 1:
        return texts[0]
    best = None
    for i, t in enumerate(texts):
        ti = normalize(t)
        sims = [similarity(ti, normalize(u)) for j, u in enumerate(texts) if j != i]
        s = sum(sims) / len(sims) if sims else 0.0
        if best is None or s > best[0]:
            best = (s, t)
    return best[1]


def choose(texts, short: bool = False):
    """选出一条结论：短语音优先众数(失败则medoid)；长语音用medoid。"""
    texts = [t for t in texts if t and t.strip()]
    if not texts:
        return None
    if len(texts) == 1:
        return texts[0]
    if short:
        w = majority_vote(texts)
        if w:
            return w
    return medoid(texts)
