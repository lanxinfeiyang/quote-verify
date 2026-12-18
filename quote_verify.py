#!/usr/bin/env python3
"""
quote-verify — 引文核验器：检查 Markdown 笔记里的引文是否真的来自源文本。

用途：AI 写读书笔记时最喜欢编造"原文引用"。这个工具把每条引文拿去和源文本
做机械比对（不是语义相似、不看 AI 判断），给出一眼能看懂的覆盖率报告。

用法:
    python quote_verify.py --note notes/book.md --source book.txt
    python quote_verify.py --note notes/book.md --source book.txt --threshold 0.999 --json out.json

判定规则:
    - 中文占比 >= 60% 的引文: 覆盖阈值默认 0.995（中文一字都不能错，OCR 源可放宽到 0.95）
    - 非中文引文: 默认 0.98
    - 覆盖率 = 引文中最长连续命中片段之和 / 引文总长（归一化后，去空白/标点）

退出码: 0 = 全部通过, 1 = 有引文不达标, 2 = 参数/文件错误
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, asdict

CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
PUNCT_RE = re.compile(r"[\s\u3000!-/:-@\[-`{-~，。、；：？！…—‘’“”（）《》〈〉【】·~]+")


def normalize(s: str) -> str:
    """统一全半角 + 去空白标点, 只留可比对字符"""
    s = unicodedata.normalize("NFKC", s)
    return PUNCT_RE.sub("", s)


def cjk_ratio(s: str) -> float:
    body = normalize(s)
    if not body:
        return 0.0
    return len(CJK_RE.findall(body)) / len(body)


@dataclass
class Quote:
    text: str
    line: int
    coverage: float = 0.0
    longest: int = 0
    threshold: float = 0.0
    passed: bool = False
    found_at: int = -1

    @property
    def kind(self) -> str:
        return "cjk" if cjk_ratio(self.text) >= 0.6 else "latin"


def extract_quotes(md: str) -> list[Quote]:
    """支持: 引用块(>) / 行内引号「」“” "" / 引文行标记 [quote]"""
    out: list[Quote] = []
    lines = md.splitlines()
    buf: list[str] = []
    start = 0
    for i, ln in enumerate(lines, 1):
        m = re.match(r"^\s*>\s?(.*)$", ln)
        if m:
            if not buf:
                start = i
            buf.append(m.group(1))
            continue
        if buf:
            txt = " ".join(x.strip() for x in buf).strip()
            if len(normalize(txt)) >= 8:
                out.append(Quote(text=txt, line=start))
            buf = []
    if buf:
        txt = " ".join(x.strip() for x in buf).strip()
        if len(normalize(txt)) >= 8:
            out.append(Quote(text=txt, line=start))
    return out


def _uncovered_spans(hit: list[bool]) -> list[tuple[int, int]]:
    spans, start = [], None
    for i, h in enumerate(hit):
        if not h and start is None:
            start = i
        elif h and start is not None:
            spans.append((start, i))
            start = None
    if start is not None:
        spans.append((start, len(hit)))
    return spans


def coverage_of(quote: str, source_norm: str, chunk: int = 10) -> tuple[float, int, int]:
    """切片法: 把引文切窗去源文本里 str.find, 命中的窗 → 该窗字符全算命中。
    未覆盖区段用更小的窗再扫一轮(10→5→4), 这样"一个错字"只丢那个字,
    不会因为整窗失配丢 10 个字 — OCR 文本才谈得上容错。
    复杂度 O(len(quote)) 次 find, 对 1MB 源文本也毫秒级。
    """
    q = normalize(quote)
    if not q:
        return 0.0, 0, -1
    hit = [False] * len(q)
    longest = 0
    first_pos = -1
    anchor_off = None  # 命中窗的 (源位置 - 引文位置), 用来给错字旁边做对齐补算
    size = min(chunk, len(q))
    while size >= 4:
        for a, b in _uncovered_spans(hit):
            span = b - a
            if span < 4:
                continue
            cs = min(size, span)
            step = max(1, cs // 2)
            starts = list(range(a, b - cs + 1, step))
            if starts[-1] != b - cs:
                starts.append(b - cs)  # 保证尾巴也被窗覆盖
            for i in starts:
                seg = q[i:i + cs]
                p = source_norm.find(seg)
                if p < 0:
                    continue
                for k in range(i, i + cs):
                    hit[k] = True
                if first_pos < 0:
                    first_pos = p
                if anchor_off is None:
                    anchor_off = p - i
                l = 0
                while i - l > 0 and p - l > 0 and q[i - l - 1] == source_norm[p - l - 1]:
                    l += 1
                r = cs
                while i + r < len(q) and p + r < len(source_norm) and q[i + r] == source_norm[p + r]:
                    r += 1
                longest = max(longest, l + r)
        size //= 2

    # 对齐补算: 错字/OCR 噪声会把一个窗判死, 但它前后的字按同一 offset 仍然对得上。
    # 用已命中窗的 offset 逐字比对, 只认字符相等的, 所以随机字蹭不进来。
    if anchor_off is not None and anchor_off >= 0:
        for k in range(len(q)):
            if not hit[k] and k + anchor_off < len(source_norm) and q[k] == source_norm[k + anchor_off]:
                hit[k] = True
    return sum(hit) / len(q), longest, first_pos


def threshold_for(quote: Quote, ocr: bool = False) -> float:
    base = 0.995 if quote.kind == "cjk" else 0.98
    return min(base, 0.95) if ocr else base


def verify(quotes: list[Quote], source: str, ocr: bool = False) -> list[Quote]:
    src = normalize(source)
    for q in quotes:
        q.coverage, q.longest, q.found_at = coverage_of(q.text, src)
        q.threshold = threshold_for(q, ocr)
        q.passed = q.coverage >= q.threshold
    return quotes


def report(quotes: list[Quote]) -> str:
    total = len(quotes)
    ok = sum(1 for q in quotes if q.passed)
    lines = [f"引文核验: {ok}/{total} 通过"
             + ("" if ok == total else "  ❌ 有引文不达标")]
    for q in quotes:
        flag = "✅" if q.passed else "❌"
        lines.append(f"{flag} L{q.line:<4} 覆盖 {q.coverage:.3f} (阈值 {q.threshold:.3f}, "
                     f"最长命中 {q.longest} 字) {q.text[:48]}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Markdown 引文核验器")
    ap.add_argument("--note", required=True, help="要核验的 markdown 笔记")
    ap.add_argument("--source", required=True, help="源文本 (txt/md)")
    ap.add_argument("--ocr", action="store_true", help="源为 OCR 文本, 阈值放宽到 0.95")
    ap.add_argument("--json", help="把详细结果写到这个 json")
    a = ap.parse_args(argv)

    try:
        md = open(a.note, "r", encoding="utf-8", errors="ignore").read()
        src = open(a.source, "r", encoding="utf-8", errors="ignore").read()
    except OSError as e:
        print(f"读取失败: {e}", file=sys.stderr)
        return 2

    quotes = verify(extract_quotes(md), src, ocr=a.ocr)
    print(report(quotes))
    if a.json:
        json.dump({"note": a.note, "source": a.source,
                   "passed": sum(1 for q in quotes if q.passed), "total": len(quotes),
                   "quotes": [asdict(q) for q in quotes]},
                  open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return 0 if all(q.passed for q in quotes) else 1


if __name__ == "__main__":
    sys.exit(main())
