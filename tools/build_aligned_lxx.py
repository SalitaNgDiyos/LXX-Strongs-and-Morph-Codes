#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Edmund Paulino Valdez
"""Aligns all 3 LXX tagged Greek editions (Brenton, Rahlfs, Swete) to
The Bible Maker's internal LXX verse structures (.inc files).

Produces for each edition:
  1. Edition-numbered USFM 3.0 zip (standard \\w tags, TBM book order,
     exact printed labels from TBM's .inc files).
  2. Rebuilt KJV-slotted .ot module (23,145 verse lines + UTF-8 BOM +
     original metadata footer), built directly from the aligned USFM rows
     via each .inc file's KJV slot mapping.
  3. Detailed verification and wording-discrepancy reports (TSV/JSON).
"""

import collections
import difflib
import json
import os
import re
import sys
import unicodedata
import zipfile
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

BOOK_ID_TO_USFM = {
    1: 'GEN', 2: 'EXO', 3: 'LEV', 4: 'NUM', 5: 'DEU', 6: 'JOS', 7: 'JDG', 8: 'RUT',
    9: '1SA', 10: '2SA', 11: '1KI', 12: '2KI', 13: '1CH', 14: '2CH', 15: 'EZR',
    16: 'NEH', 17: 'EST', 18: 'JOB', 19: 'PSA', 20: 'PRO', 21: 'ECC', 22: 'SNG',
    23: 'ISA', 24: 'JER', 25: 'LAM', 26: 'EZK', 27: 'DAN', 28: 'HOS', 29: 'JOL',
    30: 'AMO', 31: 'OBA', 32: 'JON', 33: 'MIC', 34: 'NAM', 35: 'HAB', 36: 'ZEP',
    37: 'HAG', 38: 'ZEC', 39: 'MAL',
    67: '1ES', 68: '2ES', 69: 'TOB', 70: 'JDT', 71: '1MA', 72: '2MA', 73: '3MA',
    74: '4MA', 75: 'MAN', 76: 'WIS', 77: 'SIR', 78: 'BAR', 79: 'LJE', 80: 'S3Y',
    81: 'SUS', 82: 'BEL', 83: 'ESG', 84: 'PS2', 85: 'PSS', 86: 'ODE', 87: 'LAO',
}

DC_CODE_TO_BOOK = {
    '1ES': 67, 'TOB': 69, 'JDT': 70, '1MA': 71, '2MA': 72, '3MA': 73, '4MA': 74,
    'MAN': 75, 'WIS': 76, 'SIR': 77, 'BAR': 78, 'LJE': 79, 'SUS': 81, 'BEL': 82,
}

# Exact handoff counting-rule splitter (plus critical-apparatus symbols ⸀-⸍)
COUNT_SPLIT_RE = re.compile(r'[\s.,;:·!?()\[\]"“”‘’᾽\'*⸀⸁⸂⸃⸄⸅⸆⸇⸈⸉⸊⸋⸌⸍]+')
GREEK_WORD_RE = re.compile(r"[\w\u0370-\u03ff\u1f00-\u1fff\u02bc\u2019\u1fbd\u1fbf]+")


def norm_greek(w: str) -> str:
    w = unicodedata.normalize('NFD', w.lower())
    w = ''.join(c for c in w if not unicodedata.combining(c))
    w = (w.replace('ς', 'σ')
          .replace('\u02bc', '').replace('\u2019', '')
          .replace('\u1fbd', '').replace('\u1fbf', '')
          .replace("'", ''))
    w = w.replace('μφ', 'φ').replace('μψ', 'ψ')
    if len(w) > 3 and w.endswith('ν') and w[-2] in 'ει':
        w = w[:-1]
    return w


def count_words_handoff(text: str) -> List[str]:
    """Exact counting rule from handoff Section 3."""
    s = re.sub(r'<RF[^>]*>.*?<Rf>', ' ', text, flags=re.S)
    s = re.sub(r'<TS[^>]*>.*?<Ts>', ' ', s, flags=re.S)
    s = re.sub(r'<Q [^<]*<q>', ' ', s)
    s = re.sub(r'<[^>]*>', ' ', s)
    s = re.sub(r'\\w\s+([^|\\]*)\|[^\\]*\\w\*', r'\1', s)
    s = re.sub(r'\\[a-z0-9]+\*?', ' ', s)
    return [w for w in COUNT_SPLIT_RE.split(s.strip()) if w]


@dataclass
class Token:
    word: str
    strongs: List[str] = field(default_factory=list)
    morphs: List[str] = field(default_factory=list)
    lemmas: List[str] = field(default_factory=list)
    pre: str = ''
    post: str = ''

    @property
    def norm(self) -> str:
        return norm_greek(self.word)

    def to_usfm(self) -> str:
        attrs = []
        if self.strongs:
            attrs.append(f'strong="{" ".join(self.strongs)}"')
        if self.morphs:
            attrs.append(f'x-morph="{" ".join(self.morphs)}"')
        if self.lemmas:
            lem = ' '.join(self.lemmas) if len(self.lemmas) > 1 else self.lemmas[0]
            attrs.append(f'lemma="{lem}"')
        if attrs:
            core = f'\\w {self.word}|{" ".join(attrs)}\\w*'
        else:
            core = self.word
        return f'{self.pre}{core}{self.post}'

    def to_theword(self, use_wt: bool = False) -> str:
        tags = ''.join(f'<W{s}>' for s in self.strongs)
        for i, m in enumerate(self.morphs):
            lem = ''
            if self.lemmas:
                lem = self.lemmas[i] if i < len(self.lemmas) else self.lemmas[-1]
            if lem:
                tags += f'<WT{m} l="{lem}">'
            else:
                tags += f'<WT{m}>'
        wt = '<wt>' if (use_wt and tags) else ''
        return f'{self.pre}{wt}{self.word}{tags}{self.post}'


def parse_theword_line(line: str, keep_ts: bool = False) -> List[Token]:
    s = re.sub(r'<RF[^>]*>.*?<Rf>', '', line)
    if keep_ts:
        s = re.sub(r'<TS[^>]*>', '', s)
        s = re.sub(r'<Ts>', ' ', s)
    else:
        s = re.sub(r'<TS[^>]*>.*?<Ts>', '', s)
    s = re.sub(r'<Q [^<]*<q>', '', s)
    s = re.sub(r'<v="[^"]*">', '', s)
    s = re.sub(r'<lxx="[^"]*">', '', s)
    s = re.sub(r'<vp="[^"]*">', '', s)
    s = s.replace('<wt>', '')
    parts = re.split(r'(<W[GT][^>]*>)', s)
    tokens: List[Token] = []
    pending_pre = ''
    for p in parts:
        if not p:
            continue
        if p.startswith('<WG'):
            g = p[2:-1].strip()
            if tokens:
                tokens[-1].strongs.append(g)
            continue
        if p.startswith('<WT'):
            inner = p[3:-1].strip()
            m_lem = re.search(r'\s+l="([^"]*)"', inner)
            if m_lem:
                morph = inner[:m_lem.start()].strip()
                lem = m_lem.group(1).strip()
            else:
                morph = inner
                lem = ''
            if tokens:
                if morph:
                    tokens[-1].morphs.append(morph)
                if lem:
                    tokens[-1].lemmas.append(lem)
            continue
        p = re.sub(r'<[^>]*>', '', p)
        pos = 0
        for m in GREEK_WORD_RE.finditer(p):
            between = p[pos:m.start()]
            if tokens:
                m_sp = re.search(r'\s', between)
                if m_sp:
                    tokens[-1].post += between[:m_sp.start()]
                    pending_pre += between[m_sp.end():].lstrip()
                else:
                    tokens[-1].post += between
            else:
                pending_pre += between.strip()
            tok = Token(word=m.group(), pre=pending_pre)
            pending_pre = ''
            tokens.append(tok)
            pos = m.end()
        tail = p[pos:]
        if tail:
            if tokens:
                m_sp = re.search(r'\s', tail)
                if m_sp:
                    tokens[-1].post += tail[:m_sp.start()]
                    pending_pre += tail[m_sp.end():].lstrip()
                else:
                    tokens[-1].post += tail
            else:
                pending_pre += tail.strip()
    if pending_pre and tokens:
        tokens[-1].post += pending_pre
    return tokens


def parse_usfm_verse(text: str) -> List[Token]:
    s = re.sub(r'\\f\s.*?\\f\*', ' ', text, flags=re.S)
    s = re.sub(r'\\x\s.*?\\x\*', ' ', s, flags=re.S)
    tokens: List[Token] = []
    pat = re.compile(r'\\w\s+([^|\\]+)\|([^\\]*)\\w\*')
    pos = 0
    pending_pre = ''
    for m in pat.finditer(s):
        between = re.sub(r'\\[a-z0-9]+\*?', ' ', s[pos:m.start()])
        if tokens:
            m_sp = re.search(r'\s', between)
            if m_sp:
                tokens[-1].post += between[:m_sp.start()]
                pending_pre += between[m_sp.end():].strip()
            else:
                tokens[-1].post += between
        else:
            pending_pre += between.strip()
        word = m.group(1).strip()
        attrs = m.group(2)
        g_m = re.search(r'strong="([^"]*)"', attrs)
        mo_m = re.search(r'(?:x-morph|morph)="([^"]*)"', attrs)
        le_m = re.search(r'lemma="([^"]*)"', attrs)
        strongs = g_m.group(1).split() if g_m and g_m.group(1).strip() else []
        morphs = []
        if mo_m and mo_m.group(1).strip():
            for mc in mo_m.group(1).split():
                if ':' in mc:
                    mc = mc.split(':', 1)[1]
                morphs.append(mc)
        lemmas = []
        if le_m and le_m.group(1).strip():
            raw_l = le_m.group(1).strip()
            lemmas = [raw_l] if len(morphs) <= 1 else raw_l.split()
        # Strip any accidental < or > from pre/post punct so .ot tags stay balanced
        pending_pre = pending_pre.replace('<', '').replace('>', '')
        tokens.append(Token(word=word, strongs=strongs, morphs=morphs, lemmas=lemmas, pre=pending_pre))
        pending_pre = ''
        pos = m.end()
    tail = re.sub(r'\\[a-z0-9]+\*?', ' ', s[pos:]).replace('<', '').replace('>', '')
    if tail.strip():
        if GREEK_WORD_RE.search(tail):
            for wm in GREEK_WORD_RE.finditer(tail):
                tokens.append(Token(word=wm.group()))
        elif tokens:
            tokens[-1].post += tail.strip()
    for t in tokens:
        t.pre = t.pre.replace('<', '').replace('>', '')
        t.post = t.post.replace('<', '').replace('>', '')
    return tokens


def tokens_to_usfm(tokens: List[Token]) -> str:
    return ' '.join(t.to_usfm() for t in tokens)


def tokens_to_theword(tokens: List[Token], use_wt: bool = False) -> str:
    return ' '.join(t.to_theword(use_wt=use_wt) for t in tokens)


def parse_inc(inc_path: str):
    s = open(inc_path, encoding='utf-8').read()
    chs = [tuple(map(int, m)) for m in
           re.findall(r'\(BookID: (\d+); Chapter: (\d+); VerseCount: (\d+)\)', s)]
    labels = {(int(b), int(c), int(i)): l for b, c, i, l in
              re.findall(r"\(BookID: (\d+); Chapter: (\d+); VerseIndex: (\d+); LabelText: '([^']*)'\)", s)}
    ov = {(int(r[0]), int(r[1]), int(r[2])): tuple(map(int, r[3:])) for r in
          re.findall(r'\(BookID: (\d+); Chapter: (\d+); VerseIndex: (\d+); KjvBook: (-?\d+); '
                     r'KjvChapter: (-?\d+); KjvVerse: (-?\d+); KjvPart: (\d+)\)', s)}
    m_ord = re.search(r'BookOrder[^=]*=\s*\(([^)]+)\)', s, re.S)
    book_order = [int(x) for x in re.findall(r'\d+', m_ord.group(1))]
    rows = []
    for b, c, n in chs:
        for i in range(1, n + 1):
            lab = labels.get((b, c, i), str(i))
            kjv = ov.get((b, c, i), (b, c, i, 0))
            rows.append((b, c, i, lab, kjv))
    return book_order, rows


def load_kjv_canon(canon_path: str) -> List[Tuple[int, int, int]]:
    canon = json.load(open(canon_path, encoding='utf-8'))
    return [(b, c, v) for b, (name, chs) in enumerate(canon, 1)
            for c, n in enumerate(chs, 1) for v in range(1, n + 1)]


def load_ot_by_book(ot_path: str, kjv_refs: List[Tuple[int, int, int]],
                    keep_ts: bool = False) -> Tuple[Dict[int, List[Token]], List[str]]:
    raw_lines = open(ot_path, encoding='utf-8-sig', newline='').read().splitlines()
    verse_lines = raw_lines[:23145]
    footer_lines = raw_lines[23145:]
    by_book: Dict[int, List[Token]] = collections.defaultdict(list)
    for (b, c, v), line in zip(kjv_refs, verse_lines):
        if line.strip():
            by_book[b].extend(parse_theword_line(line, keep_ts=keep_ts))
    return by_book, footer_lines


def load_dc_usfm_dir(dc_dir: str):
    by_book: Dict[int, Dict[Tuple[int, str], List[Token]]] = collections.defaultdict(dict)
    by_book_flat: Dict[int, List[Token]] = collections.defaultdict(list)
    s3y: List[Token] = []
    for f in sorted(os.listdir(dc_dir)):
        m = re.match(r'\d+-([0-9A-Z]{3})_', f)
        if not m:
            continue
        code = m.group(1)
        s = open(os.path.join(dc_dir, f), encoding='utf-8-sig').read()
        ch = 0
        cur_lab = None
        cur_txt = ''
        verses = []
        for part in re.split(r'(\\c \S+|\\v \S+)', s):
            mc = re.match(r'\\c (\S+)', part)
            if mc:
                if cur_lab is not None:
                    verses.append((ch, cur_lab, cur_txt))
                    cur_lab, cur_txt = None, ''
                ch = int(mc.group(1))
                continue
            mv = re.match(r'\\v (\S+)', part)
            if mv:
                if cur_lab is not None:
                    verses.append((ch, cur_lab, cur_txt))
                cur_lab = mv.group(1).lower()
                cur_txt = ''
                continue
            if cur_lab is not None:
                cur_txt += part
        if cur_lab is not None:
            verses.append((ch, cur_lab, cur_txt))
        if code == 'S3Y':
            for c, lab, txt in verses:
                s3y.extend(parse_usfm_verse(txt))
        elif code in DC_CODE_TO_BOOK:
            b = DC_CODE_TO_BOOK[code]
            for c, lab, txt in verses:
                toks = parse_usfm_verse(txt)
                by_book[b][(c, lab)] = toks
                by_book_flat[b].extend(toks)
    return by_book, by_book_flat, s3y


def tag_raw_greek(mtxt: str, lex: Dict[str, Token]) -> List[Token]:
    out = []
    for rp in mtxt.split():
        m_w = GREEK_WORD_RE.search(rp)
        if not m_w:
            if out:
                out[-1].post += rp
            continue
        pre = rp[:m_w.start()].replace('<', '').replace('>', '')
        w = m_w.group()
        post = rp[m_w.end():].replace('<', '').replace('>', '')
        ref = lex.get(norm_greek(w))
        if ref:
            out.append(Token(word=w, strongs=list(ref.strongs),
                             morphs=list(ref.morphs), lemmas=list(ref.lemmas),
                             pre=pre, post=post))
        else:
            out.append(Token(word=w, pre=pre, post=post))
    return out


def align_verses_to_stream(
    master_verses: List[Tuple[int, str, str]],
    tagged_tokens: List[Token],
    fallback_verses: Optional[Dict[Tuple[int, str], List[Token]]] = None,
    lex: Optional[Dict[str, Token]] = None,
    prefer_fallback_on_diff: bool = False,
    book_id: int = 0,
    edition: str = '',
) -> Tuple[List[List[Token]], List[dict]]:
    N = 5
    W = [t.norm for t in tagged_tokens]
    gram: Dict[Tuple[str, ...], List[int]] = collections.defaultdict(list)
    for i in range(len(W) - N + 1):
        gram[tuple(W[i:i + N])].append(i)
    used = [False] * len(W)
    last = 0
    out_verses: List[List[Token]] = []
    discrepancies: List[dict] = []

    for c, lab, mtxt in master_verses:
        m_raw_words = count_words_handoff(mtxt)
        ws = [norm_greek(w) for w in m_raw_words]
        if not ws:
            # Master itself is empty (e.g. Swete omitted verse)
            out_verses.append([])
            continue

        hit = None
        cands = set()
        if last < len(W):
            cands.add(last)
        for off in range(0, max(1, min(12, len(ws) - N + 1))):
            for q in gram.get(tuple(ws[off:off + N]), ()):
                if q - off >= 0:
                    cands.add(q - off)
        best = None
        for q in cands:
            sm = difflib.SequenceMatcher(None, ws, W[q:q + len(ws) + 4], autojunk=False)
            score = sum(mb.size for mb in sm.get_matching_blocks())
            if ws and q < len(W) and W[q] == ws[0]:
                score += 1
            if q < len(W) and used[q]:
                score -= 3
            dist = q - last
            key = score - (0 if 0 <= dist <= 3 else 0.5) - min(abs(dist), 4000) / 8000.0
            if best is None or key > best[0]:
                best = (key, q, score)
        if best and best[2] >= max(2, 0.5 * len(ws)):
            hit = best[1]
        if hit is None:
            for rng in (range(max(0, last - 3), min(len(W), last + 300)), range(len(W))):
                for i in rng:
                    if not used[i] and W[i:i + len(ws)] == ws:
                        hit = i
                        break
                if hit is not None:
                    break
        if hit is None and len(ws) <= 4:
            for i in range(max(0, last - 2), min(len(W), last + 40)):
                if not used[i]:
                    sm = difflib.SequenceMatcher(None, ws, W[i:i + len(ws) + 1], autojunk=False)
                    if sum(mb.size for mb in sm.get_matching_blocks()) >= max(1, len(ws) - 1):
                        hit = i
                        break

        fb = fallback_verses.get((c, lab.lower())) if fallback_verses else None
        if hit is not None:
            sm = difflib.SequenceMatcher(None, ws, W[hit:hit + len(ws) + 2], autojunk=False)
            blocks = [mb for mb in sm.get_matching_blocks() if mb.size]
            tail = [mb for mb in blocks if mb.a + mb.size >= len(ws) - 1 and mb.b + mb.size <= len(ws) + 1]
            if tail:
                last_b = tail[-1]
                # Include any trailing unaligned words in ws after last_b
                rem = len(ws) - (last_b.a + last_b.size)
                end = hit + last_b.b + last_b.size + rem
            else:
                end = hit + len(ws)
            end = min(end, len(tagged_tokens))
            slice_toks = tagged_tokens[hit:end]
            t_words = [t.norm for t in slice_toks]

            is_exact = (len(t_words) == len(ws) and t_words[:4] == ws[:4] and t_words[-4:] == ws[-4:])
            if not is_exact and prefer_fallback_on_diff and fb:
                # For Rahlfs: use exact rahlfs_src tagged verse when .ot had recension/word mismatch
                out_verses.append(fb)
                continue

            for i in range(hit, end):
                used[i] = True
            last = end
            out_verses.append(slice_toks)
            if not is_exact:
                discrepancies.append({
                    'edition': edition, 'book': book_id, 'chapter': c, 'label': lab,
                    'reason': 'word_diff' if len(t_words) == len(ws) else 'wc_diff',
                    'master_wc': len(ws), 'tagged_wc': len(t_words),
                    'master_first': ' '.join(m_raw_words[:4]),
                    'tagged_first': ' '.join(t.word for t in slice_toks[:4]),
                    'master_last': ' '.join(m_raw_words[-4:]),
                    'tagged_last': ' '.join(t.word for t in slice_toks[-4:]),
                })
        elif fb:
            out_verses.append(fb)
            if not prefer_fallback_on_diff:
                discrepancies.append({
                    'edition': edition, 'book': book_id, 'chapter': c, 'label': lab,
                    'reason': 'fallback_used',
                    'master_wc': len(ws), 'tagged_wc': len(fb),
                    'master_first': ' '.join(m_raw_words[:4]),
                    'tagged_first': ' '.join(t.word for t in fb[:4]),
                    'master_last': ' '.join(m_raw_words[-4:]),
                    'tagged_last': ' '.join(t.word for t in fb[-4:]),
                })
        else:
            raw_toks = tag_raw_greek(mtxt, lex or {})
            out_verses.append(raw_toks)
            discrepancies.append({
                'edition': edition, 'book': book_id, 'chapter': c, 'label': lab,
                'reason': 'lex_tagged_from_master',
                'master_wc': len(ws), 'tagged_wc': len(raw_toks),
                'master_first': ' '.join(m_raw_words[:4]),
                'tagged_first': ' '.join(t.word for t in raw_toks[:4]),
                'master_last': ' '.join(m_raw_words[-4:]),
                'tagged_last': ' '.join(t.word for t in raw_toks[-4:]),
            })
    return out_verses, discrepancies


# ============================================================================
# Master readers
# ============================================================================

def read_brenton_master(grcbrent_dir: str) -> Dict[int, List[Tuple[int, str, str]]]:
    CODES = {
        'GEN': 1, 'EXO': 2, 'LEV': 3, 'NUM': 4, 'DEU': 5, 'JOS': 6, 'JDG': 7, 'RUT': 8,
        '1SA': 9, '2SA': 10, '1KI': 11, '2KI': 12, '1CH': 13, '2CH': 14, 'EZR': 15,
        'NEH': 16, 'ESG': 17, 'JOB': 18, 'PSA': 19, 'PRO': 20, 'ECC': 21, 'SNG': 22,
        'ISA': 23, 'JER': 24, 'LAM': 25, 'EZK': 26, 'DAG': 27, 'HOS': 28, 'JOL': 29,
        'AMO': 30, 'OBA': 31, 'JON': 32, 'MIC': 33, 'NAM': 34, 'HAB': 35, 'ZEP': 36,
        'HAG': 37, 'ZEC': 38, 'MAL': 39, '1ES': 67, 'TOB': 69, 'JDT': 70, 'WIS': 76,
        'SIR': 77, 'BAR': 78, 'LJE': 79, 'SUS': 81, 'BEL': 82, '1MA': 71, '2MA': 72,
        '3MA': 73, '4MA': 74, 'MAN': 75,
    }
    out = {}
    for f in sorted(os.listdir(grcbrent_dir)):
        m = re.match(r'\d+-([0-9A-Z]{3})grcbrent\.usfm$', f)
        if not m or m.group(1) not in CODES:
            continue
        b = CODES[m.group(1)]
        s = open(os.path.join(grcbrent_dir, f), encoding='utf-8-sig').read()
        s = re.sub(r'\\f .*?\\f\*', ' ', s, flags=re.S)
        s = re.sub(r'\\x .*?\\x\*', ' ', s, flags=re.S)
        vs, ch = [], None
        for part in re.split(r'(\\c \S+|\\v \S+)', s):
            mm = re.match(r'\\c (\S+)', part)
            if mm:
                ch = int(mm.group(1))
                continue
            mm = re.match(r'\\v (\S+)', part)
            if mm:
                vs.append([ch, mm.group(1), ''])
                continue
            if vs:
                vs[-1][2] += re.sub(r'\\[a-z0-9]+\*?', ' ', part)
        vs = [(c, v, ' '.join(t.split())) for c, v, t in vs]
        if b == 15:
            out[15] = [x for x in vs if x[0] <= 10]
            out[16] = [(c - 10, v, t) for c, v, t in vs if c > 10]
        else:
            out[b] = vs
    return out


def read_rahlfs_src(rahlfs_dir: str):
    R_MAP = {
        'Gen': 1, 'Exod': 2, 'Lev': 3, 'Num': 4, 'Deut': 5, 'JoshB': 6, 'JudgB': 7,
        'Ruth': 8, '1Sam': 9, '2Sam': 10, '1Kgs': 11, '2Kgs': 12, '1Chr': 13, '2Chr': 14,
        '1Esdr': 67, '2Esdr': 15, 'Esth': 17, 'Jdt': 70, 'TobBA': 69, '1Macc': 71,
        '2Macc': 72, '3Macc': 73, '4Macc': 74, 'Ps': 19, 'Odes': 86, 'Prov': 20,
        'Eccl': 21, 'Song': 22, 'Job': 18, 'Wis': 76, 'Sir': 77, 'PsSol': 85,
        'Hos': 28, 'Mic': 33, 'Amos': 30, 'Joel': 29, 'Jonah': 32, 'Obad': 31,
        'Nah': 34, 'Hab': 35, 'Zeph': 36, 'Hag': 37, 'Zech': 38, 'Mal': 39,
        'Isa': 23, 'Jer': 24, 'Bar': 78, 'Lam': 25, 'EpJer': 79, 'Ezek': 26,
        'BelTh': 82, 'DanTh': 27, 'SusTh': 81,
    }
    words = [None]
    with open(f'{rahlfs_dir}/01_wordlist_unicode/text_accented.csv', encoding='utf-8') as f:
        for line in f:
            parts = line.rstrip('\r\n').split('\t')
            if len(parts) >= 3:
                words.append(parts[2])
    lemmas = [None]
    with open(f'{rahlfs_dir}/02_lexemes/OSSP_lexemes.csv', encoding='utf-8') as f:
        for line in f:
            parts = line.rstrip('\r\n').split('\t')
            lemmas.append(parts[1] if len(parts) > 1 else '')
    morphs = [None]
    with open(f'{rahlfs_dir}/03a_morphology_with_JTauber_patches/patched_623693.csv', encoding='utf-8') as f:
        for line in f:
            parts = line.rstrip('\r\n').split('\t')
            m = parts[1].replace('.', '-') if len(parts) > 1 else ''
            morphs.append(m)
    strongs = [None]
    with open(f'{rahlfs_dir}/07_StrongNumber/final_Strongs.csv', encoding='utf-8') as f:
        for line in f:
            parts = line.rstrip('\r\n').split('\t')
            s = parts[1].strip() if len(parts) > 1 else ''
            strongs.append(s.split() if s else [])

    vstarts = []
    with open(f'{rahlfs_dir}/08_versification/001_verse_c_modified_KEEP.csv', encoding='utf-8') as f:
        for line in f:
            ref, wid = line.strip().split('\t')
            vstarts.append((ref, int(wid)))
    total_w = len(words) - 1

    out: Dict[int, List[Tuple[int, str, str, List[Token]]]] = collections.defaultdict(list)
    for i, (ref, w0) in enumerate(vstarts):
        w1 = vstarts[i + 1][1] if i + 1 < len(vstarts) else total_w + 1
        parts = ref.split('.')
        bk = parts[0]
        if bk not in R_MAP:
            continue
        b = R_MAP[bk]
        ch = int(parts[1]) if parts[1].isdigit() else 0
        lab = parts[2]
        toks = []
        raw_ws = []
        for idx in range(w0, w1):
            w = words[idx]
            raw_ws.append(w)
            st = strongs[idx]
            mo = [morphs[idx]] if morphs[idx] else []
            le = [lemmas[idx]] if lemmas[idx] else []
            toks.append(Token(word=w, strongs=st, morphs=mo, lemmas=le))
        out[b].append((ch, lab, ' '.join(raw_ws), toks))
    return out


def read_swete_src(swete_dir: str) -> Dict[int, List[Tuple[int, str, str]]]:
    S_MAP = {
        'Gen': 1, 'Exo': 2, 'Lev': 3, 'Num': 4, 'Deu': 5, 'Jos': 6, 'Jdg': 7, 'Rut': 8,
        '1Sa': 9, '2Sa': 10, '1Ki': 11, '2Ki': 12, '1Ch': 13, '2Ch': 14, '1Es': 67,
        'Ezr': 15, 'Neh': 15, 'Psa': 19, 'Pro': 20, 'Ecc': 21, 'Sol': 22, 'Job': 18,
        'Wis': 76, 'Sip': 77, 'Sir': 77, 'Est': 17, 'Jdt': 70, 'Tob': 69,
        'Hos': 28, 'Amo': 30, 'Mic': 33, 'Joe': 29, 'Oba': 31, 'Jon': 32, 'Nah': 34,
        'Hab': 35, 'Zep': 36, 'Hag': 37, 'Zec': 38, 'Mal': 39, 'Isa': 23, 'Jer': 24,
        'Bar': 78, 'Lam': 25, 'Epj': 79, 'Eze': 26, 'Dat': 27, 'Sut': 81, 'Bet': 82,
        '1Ma': 71, '2Ma': 72, '3Ma': 73, '4Ma': 74, 'Pss': 85, 'Ode': 86,
    }
    words = [None]
    with open(f'{swete_dir}/01-Swete_word_with_punctuations.csv', encoding='utf-8') as f:
        for line in f:
            parts = line.rstrip('\r\n').split('\t')
            words.append(parts[1] if len(parts) > 1 else '')
    vstarts = []
    with open(f'{swete_dir}/00-Swete_versification.csv', encoding='utf-8') as f:
        for line in f:
            wid, ref = line.strip().split('\t')
            vstarts.append((ref, int(wid)))
    total_w = len(words) - 1
    out: Dict[int, List[Tuple[int, str, str]]] = collections.defaultdict(list)
    for i, (ref, w0) in enumerate(vstarts):
        w1 = vstarts[i + 1][1] if i + 1 < len(vstarts) else total_w + 1
        abbr, cv = ref.split('.', 1)
        if abbr not in S_MAP:
            continue
        b = S_MAP[abbr]
        c_s, v_s = cv.split(':')
        c = int(c_s)
        if abbr == 'Neh':
            c += 10
        if abbr == 'Sip':
            c = 0
        txt = ' '.join(words[idx] for idx in range(w0, w1) if words[idx])
        out[b].append((c, v_s, txt))
    return out


def ccat_to_robinson(m: str) -> str:
    if not m:
        return ''
    p = m.split('-')
    pos = p[0]
    if pos == 'P':
        return 'PREP'
    if pos == 'C':
        return 'CONJ'
    if pos == 'D':
        return 'ADV'
    if pos == 'I':
        return 'INJ'
    if pos == 'X':
        return 'PRT'
    if pos == 'M':
        return 'N-NUI'
    if pos.startswith('RA'):
        return 'T-' + p[1] if len(p) > 1 else 'T'
    if pos.startswith('N'):
        return 'N-' + p[1] if len(p) > 1 else 'N-PRI'
    if pos.startswith('A'):
        return 'A-' + p[1] if len(p) > 1 else 'A-NUI'
    if pos.startswith('R'):
        r_map = {'RP': 'P', 'RD': 'D', 'RR': 'R', 'RI': 'I', 'RX': 'X', 'RC': 'C'}
        pref = r_map.get(pos[:2], 'P')
        return f'{pref}-{p[1]}' if len(p) > 1 else pref
    if pos.startswith('V') and len(p) > 1:
        code = p[1]
        if len(code) >= 3:
            tense, voice, mood = code[0], code[1], code[2]
            rest = code[3:]
            if mood == 'N':
                return f'V-{tense}{voice}N'
            if mood == 'P':
                return f'V-{tense}{voice}P-{rest}' if rest else f'V-{tense}{voice}P'
            return f'V-{tense}{voice}{mood}-{rest}' if rest else f'V-{tense}{voice}{mood}'
    return m


# ============================================================================
# USFM writer, .ot rebuilder, and 4 mandatory verification checks
# ============================================================================

def write_usfm_zip(
    zip_path: str,
    edition_label: str,
    profile_name: str,
    book_order: List[int],
    inc_rows_by_book: Dict[int, List[Tuple[int, int, int, str, Tuple[int, int, int, int]]]],
    aligned_by_book: Dict[int, List[List[Token]]],
    skip_empty: bool = False,
):
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for idx, b in enumerate(book_order, 1):
            code = BOOK_ID_TO_USFM[b]
            fname = f'{idx:02d}-{code}.usfm'
            lines = [
                f'\\id {code}',
                f'\\rem {edition_label} numbering (TBM {profile_name} layout)',
            ]
            rows = inc_rows_by_book[b]
            toks_list = aligned_by_book[b]
            assert len(rows) == len(toks_list), f'Book {b}: {len(rows)} != {len(toks_list)}'
            cur_c = None
            for (rb, c, vi, lab, kjv), toks in zip(rows, toks_list):
                vtxt = tokens_to_usfm(toks)
                if skip_empty and not vtxt:
                    continue
                if c != cur_c:
                    lines.append(f'\\c {c}')
                    lines.append('\\p')
                    cur_c = c
                lines.append(f'\\v {lab} {vtxt}' if vtxt else f'\\v {lab}')
            zf.writestr(fname, '\n'.join(lines) + '\n')


def rebuild_ot_from_aligned(
    ot_out_path: str,
    edition: str,
    inc_rows: List[Tuple[int, int, int, str, Tuple[int, int, int, int]]],
    aligned_by_key: Dict[Tuple[int, int, int], List[Token]],
    kjv_refs: List[Tuple[int, int, int]],
    footer_lines: List[str],
):
    kjv_set = set(kjv_refs)
    slot_entries: Dict[Tuple[int, int, int], List[Tuple[int, int, str, List[Token]]]] = collections.defaultdict(list)
    last_kjv_in_book: Dict[int, Tuple[int, int, int]] = {}
    for b, c, vi, lab, (kb, kc, kv, kp) in inc_rows:
        if b > 39:
            continue
        toks = aligned_by_key[(b, c, vi)]
        if (kb, kc, kv) in kjv_set:
            slot = (kb, kc, kv)
            last_kjv_in_book[b] = slot
        elif b in last_kjv_in_book:
            slot = last_kjv_in_book[b]
        else:
            continue
        if toks:
            slot_entries[slot].append((b, c, lab, toks))

    use_wt = (edition == 'rahlfs')
    out_lines = []
    for slot in kjv_refs:
        entries = slot_entries.get(slot)
        if not entries:
            out_lines.append('')
            continue
        parts = []
        kb, kc, kv = slot
        for b, c, lab, toks in entries:
            tw = tokens_to_theword(toks, use_wt=use_wt)
            if edition == 'brenton':
                prefix = f'<Q {lab}\u00a0<q>' if c == kc else f'<Q {c}:{lab}\u00a0<q>'
                parts.append(f'{prefix}{tw}')
            elif edition == 'swete':
                if c != kc or lab != str(kv):
                    parts.append(f'<Q {c}:{lab} <q>{tw}')
                else:
                    parts.append(tw)
            else:
                parts.append(tw)
        out_lines.append(' '.join(parts))

    assert len(out_lines) == 23145
    with open(ot_out_path, 'wb') as f:
        f.write(b'\xef\xbb\xbf')
        content = '\r\n'.join(out_lines + footer_lines) + '\r\n'
        f.write(content.encode('utf-8'))
    return out_lines


def verify_edition(
    edition: str,
    zip_path: str,
    ot_path: str,
    inc_rows: List[Tuple[int, int, int, str, Tuple[int, int, int, int]]],
    kjv_refs: List[Tuple[int, int, int]],
    master_by_book: Dict[int, List[Tuple[int, str, str]]],
):
    usfm_verses: Dict[Tuple[int, int, str], str] = {}
    usfm_count = 0
    empty_verses = 0
    master_empty_verses = 0
    unbalanced_usfm = 0
    untagged_words = 0
    total_words = 0

    USFM_TO_BOOK = {v: k for k, v in BOOK_ID_TO_USFM.items()}
    with zipfile.ZipFile(zip_path, 'r') as zf:
        for name in zf.namelist():
            txt = zf.read(name).decode('utf-8')
            m_id = re.search(r'^\\id\s+(\S+)', txt, re.M)
            b = USFM_TO_BOOK[m_id.group(1)]
            cur_c = None
            for line in txt.splitlines():
                if line.startswith('\\c '):
                    cur_c = int(line[3:].strip())
                elif line.startswith('\\v '):
                    usfm_count += 1
                    rest = line[3:]
                    sp = rest.find(' ')
                    lab = rest[:sp] if sp != -1 else rest
                    vtxt = rest[sp + 1:] if sp != -1 else ''
                    if not vtxt.strip():
                        empty_verses += 1
                    if vtxt.count('\\w ') != vtxt.count('\\w*'):
                        unbalanced_usfm += 1
                    # Count total vs tagged words
                    n_tagged = vtxt.count('\\w ')
                    n_all = len(count_words_handoff(vtxt))
                    total_words += n_all
                    if n_all > n_tagged:
                        untagged_words += (n_all - n_tagged)
                    usfm_verses[(b, cur_c, lab)] = vtxt

    exact_match = 0
    same_wc_spell_diff = 0
    wc_diff = 0
    for b, mvs in master_by_book.items():
        for c, lab, mtxt in mvs:
            vtxt = usfm_verses.get((b, c, lab))
            if vtxt is None:
                vtxt = usfm_verses.get((b, c, lab.lower()), '')
            mw = [norm_greek(w) for w in count_words_handoff(mtxt)]
            uw = [norm_greek(w) for w in count_words_handoff(vtxt)]
            if not mw:
                master_empty_verses += 1
            if len(mw) == len(uw) and mw[:4] == uw[:4] and mw[-4:] == uw[-4:]:
                exact_match += 1
            elif len(mw) == len(uw):
                same_wc_spell_diff += 1
            else:
                wc_diff += 1

    # Check 3: rebuild KJV slots from USFM zip and compare word-for-word to .ot
    kjv_set = set(kjv_refs)
    rebuilt_slots: Dict[Tuple[int, int, int], List[str]] = collections.defaultdict(list)
    last_kjv = {}
    for b, c, vi, lab, (kb, kc, kv, kp) in inc_rows:
        if b > 39:
            continue
        if (kb, kc, kv) in kjv_set:
            slot = (kb, kc, kv)
            last_kjv[b] = slot
        elif b in last_kjv:
            slot = last_kjv[b]
        else:
            continue
        vtxt = usfm_verses.get((b, c, lab), '')
        if vtxt.strip():
            rebuilt_slots[slot].append(vtxt)

    raw_ot = open(ot_path, 'rb').read()
    has_bom = raw_ot.startswith(b'\xef\xbb\xbf')
    ot_lines = raw_ot.decode('utf-8-sig').splitlines()
    ot_verse_lines = ot_lines[:23145]
    ot_mismatches = 0
    for idx, slot in enumerate(kjv_refs):
        r_words = count_words_handoff(' '.join(rebuilt_slots.get(slot, [])))
        o_words = count_words_handoff(ot_verse_lines[idx])
        if r_words != o_words:
            ot_mismatches += 1

    # Check 4: balanced tags in .ot (stripping valid <Q ...<q> theWord verse-number markers)
    ot_unbalanced = 0
    for l in ot_verse_lines:
        clean = re.sub(r'<Q [^<]*<q>', '', l)
        if clean.count('<') != clean.count('>'):
            ot_unbalanced += 1

    return {
        'edition': edition,
        'expected_rows': len(inc_rows),
        'usfm_rows': usfm_count,
        'empty_verses': empty_verses,
        'master_empty_verses': master_empty_verses,
        'unbalanced_usfm_tags': unbalanced_usfm,
        'total_words': total_words,
        'untagged_words': untagged_words,
        'master_exact_rows': exact_match,
        'same_wc_spelling_diff_rows': same_wc_spell_diff,
        'wc_diff_rows': wc_diff,
        'ot_has_bom': has_bom,
        'ot_verse_lines': len(ot_verse_lines),
        'ot_total_lines': len(ot_lines),
        'ot_vs_usfm_mismatches': ot_mismatches,
        'ot_unbalanced_tags': ot_unbalanced,
    }


def main():
    ts = sys.argv[1] if len(sys.argv) > 1 else '2026-12-10_1830'
    out_dir = sys.argv[2] if len(sys.argv) > 2 else '/tmp/lxx_aligned_out'
    os.makedirs(out_dir, exist_ok=True)

    kjv_refs = load_kjv_canon('/tmp/lxx_morph_repo/tools/kjv_ot_canon.json')

    print('Loading Rahlfs source (623,693 words)...')
    rahlfs_src = read_rahlfs_src('/tmp/rahlfs_src')

    all_discrepancies = []
    summaries = []

    # ========================================================================
    # 1. BRENTON
    # ========================================================================
    print('\n=== Building LXX_Brenton ===')
    b_order, b_inc_rows = parse_inc('/tmp/tbm_inc/lxx_brenton_defs.inc')
    b_inc_by_book = collections.defaultdict(list)
    for r in b_inc_rows:
        b_inc_by_book[r[0]].append(r)

    b_master = read_brenton_master('/tmp/grcbrent')
    b_ot_by_book, b_footer = load_ot_by_book(
        '/tmp/lxx_morph_repo/modules/LXX_Brenton_2026-12-10_1028.ot', kjv_refs, keep_ts=False
    )
    b_dc_by_book, b_dc_flat, b_s3y = load_dc_usfm_dir('/tmp/ot_dc/USFM/Brenton-Greek')
    # Add S3Y tokens into Daniel (book 27) stream
    b_ot_by_book[27].extend(b_s3y)

    # Also load Swete Sirach Prologue (ch 0, already Robinson/Packard tagged!) for Brenton SIR ch 1 prologue
    s_dc_by_book, s_dc_flat, s_s3y = load_dc_usfm_dir('/tmp/ot_dc/USFM/Swete')
    sir_prolog_toks = []
    for (c, lab), toks in sorted(s_dc_by_book[77].items(), key=lambda kv: (kv[0][0], int(re.sub(r'\D', '', kv[0][1]) or 0))):
        if c == 0:
            sir_prolog_toks.extend(toks)
    b_dc_flat[77] = sir_prolog_toks + b_dc_flat[77]

    # Build Brenton full lexicon for tagging any rare unfound master word
    brenton_lex: Dict[str, Token] = {}
    for b_toks in list(b_ot_by_book.values()) + list(b_dc_flat.values()):
        for t in b_toks:
            if t.strongs and t.norm not in brenton_lex:
                brenton_lex[t.norm] = t

    b_aligned_book: Dict[int, List[List[Token]]] = {}
    b_aligned_key: Dict[Tuple[int, int, int], List[Token]] = {}
    b_disc = []
    for b in b_order:
        rows = b_inc_by_book[b]
        mvs = b_master[b]
        assert len(rows) == len(mvs), f'Brenton book {b}: inc {len(rows)} != master {len(mvs)}'
        stream = b_ot_by_book[b] if b <= 39 else b_dc_flat[b]
        aligned, disc = align_verses_to_stream(
            mvs, stream, lex=brenton_lex, book_id=b, edition='brenton'
        )
        b_aligned_book[b] = aligned
        b_disc.extend(disc)
        for (rb, c, vi, lab, kjv), toks in zip(rows, aligned):
            b_aligned_key[(rb, c, vi)] = toks

    b_zip = os.path.join(out_dir, f'LXX_Brenton_Brenton-numbered_{ts}_USFM.zip')
    b_ot_out = os.path.join(out_dir, f'LXX_Brenton_{ts}.ot')
    write_usfm_zip(b_zip, 'Brenton', 'LXX Brenton', b_order, b_inc_by_book, b_aligned_book)
    rebuild_ot_from_aligned(b_ot_out, 'brenton', b_inc_rows, b_aligned_key, kjv_refs, b_footer)
    b_sum = verify_edition('brenton', b_zip, b_ot_out, b_inc_rows, kjv_refs, b_master)
    summaries.append(b_sum)
    all_discrepancies.extend(b_disc)
    print('Brenton summary:', json.dumps(b_sum))

    # ========================================================================
    # 2. RAHLFS
    # ========================================================================
    print('\n=== Building LXX_Rahlfs ===')
    r_order, r_inc_rows = parse_inc('/tmp/tbm_inc/lxx_rahlfs_defs.inc')
    r_inc_by_book = collections.defaultdict(list)
    for r in r_inc_rows:
        r_inc_by_book[r[0]].append(r)

    r_ot_by_book, r_footer = load_ot_by_book(
        '/tmp/lxx_morph_repo/modules/LXX_Rahlfs_2026-12-10_1028.ot', kjv_refs, keep_ts=False
    )
    r_ot_by_book[15].extend(r_ot_by_book[16])
    r_dc_by_book, _, _ = load_dc_usfm_dir('/tmp/ot_dc/USFM/Rahlfs')

    r_master_txt: Dict[int, List[Tuple[int, str, str]]] = {}
    r_aligned_book: Dict[int, List[List[Token]]] = {}
    r_aligned_key: Dict[Tuple[int, int, int], List[Token]] = {}
    r_disc = []

    for b in r_order:
        rows = r_inc_by_book[b]
        src_vs = rahlfs_src[b]
        assert len(rows) == len(src_vs), f'Rahlfs book {b}: inc {len(rows)} != src {len(src_vs)}'
        mvs = [(c, lab, txt) for (c, lab, txt, _) in src_vs]
        r_master_txt[b] = mvs
        fb_map = {(c, lab.lower()): toks for (c, lab, _, toks) in src_vs}
        if b <= 39:
            aligned, disc = align_verses_to_stream(
                mvs, r_ot_by_book[b], fallback_verses=fb_map,
                prefer_fallback_on_diff=True, book_id=b, edition='rahlfs'
            )
        elif b in r_dc_by_book:
            dc_map = r_dc_by_book[b]
            aligned = [dc_map[(c, lab.lower())] for (_, c, _, lab, _) in rows]
            disc = []
        else:
            aligned = [toks for (_, _, _, toks) in src_vs]
            disc = []
        r_aligned_book[b] = aligned
        r_disc.extend(disc)
        for (rb, c, vi, lab, kjv), toks in zip(rows, aligned):
            r_aligned_key[(rb, c, vi)] = toks

    r_zip = os.path.join(out_dir, f'LXX_Rahlfs_Rahlfs-numbered_{ts}_USFM.zip')
    r_ot_out = os.path.join(out_dir, f'LXX_Rahlfs_{ts}.ot')
    write_usfm_zip(r_zip, 'Rahlfs', 'LXX Rahlfs', r_order, r_inc_by_book, r_aligned_book)
    rebuild_ot_from_aligned(r_ot_out, 'rahlfs', r_inc_rows, r_aligned_key, kjv_refs, r_footer)
    r_sum = verify_edition('rahlfs', r_zip, r_ot_out, r_inc_rows, kjv_refs, r_master_txt)
    summaries.append(r_sum)
    all_discrepancies.extend(r_disc)
    print('Rahlfs summary:', json.dumps(r_sum))

    # ========================================================================
    # 3. SWETE
    # ========================================================================
    print('\n=== Building SweteLXX ===')
    s_order, s_inc_rows = parse_inc('/tmp/tbm_inc/lxx_swete_defs.inc')
    s_inc_by_book = collections.defaultdict(list)
    for r in s_inc_rows:
        s_inc_by_book[r[0]].append(r)

    s_master = read_swete_src('/tmp/swete_src')
    s_ot_by_book, s_footer = load_ot_by_book(
        '/tmp/lxx_morph_repo/modules/SweteLXX_2026-12-10_1028.ot', kjv_refs, keep_ts=True
    )
    s_ot_by_book[15].extend(s_ot_by_book[16])

    swete_lex: Dict[str, Token] = {}
    for b_toks in list(s_ot_by_book.values()) + list(s_dc_flat.values()):
        for t in b_toks:
            if t.strongs and t.norm not in swete_lex:
                swete_lex[t.norm] = t
    # Supplement with Rahlfs converted to Robinson for any rare PSS/ODE words
    for b_vs in rahlfs_src.values():
        for _, _, _, tlist in b_vs:
            for t in tlist:
                if t.strongs and t.norm not in swete_lex:
                    swete_lex[t.norm] = Token(
                        word=t.word, strongs=list(t.strongs),
                        morphs=[ccat_to_robinson(m) for m in t.morphs],
                        lemmas=list(t.lemmas),
                    )

    def tag_swete_from_rahlfs(book_id: int, mvs: List[Tuple[int, str, str]]) -> List[List[Token]]:
        r_lex = {}
        for _, _, _, tlist in rahlfs_src[book_id]:
            for t in tlist:
                if t.strongs and t.norm not in r_lex:
                    r_lex[t.norm] = Token(
                        word=t.word, strongs=list(t.strongs),
                        morphs=[ccat_to_robinson(m) for m in t.morphs],
                        lemmas=list(t.lemmas),
                    )
        merged_lex = dict(swete_lex)
        merged_lex.update(r_lex)
        return [tag_raw_greek(mtxt, merged_lex) if mtxt.strip() else [] for _, _, mtxt in mvs]

    s_aligned_book: Dict[int, List[List[Token]]] = {}
    s_aligned_key: Dict[Tuple[int, int, int], List[Token]] = {}
    s_disc = []
    for b in s_order:
        rows = s_inc_by_book[b]
        mvs = s_master[b]
        assert len(rows) == len(mvs), f'Swete book {b}: inc {len(rows)} != master {len(mvs)}'
        if b <= 39:
            aligned, disc = align_verses_to_stream(
                mvs, s_ot_by_book[b], lex=swete_lex, book_id=b, edition='swete'
            )
        elif b in s_dc_by_book:
            dc_map = s_dc_by_book[b]
            aligned = [dc_map[(c, lab.lower())] for (_, c, _, lab, _) in rows]
            disc = []
        else:
            aligned = tag_swete_from_rahlfs(b, mvs)
            disc = []
        s_aligned_book[b] = aligned
        s_disc.extend(disc)
        for (rb, c, vi, lab, kjv), toks in zip(rows, aligned):
            s_aligned_key[(rb, c, vi)] = toks

    s_zip = os.path.join(out_dir, f'SweteLXX_Swete-numbered_{ts}_USFM.zip')
    s_ot_out = os.path.join(out_dir, f'SweteLXX_{ts}.ot')
    write_usfm_zip(s_zip, 'Swete', 'LXX Swete', s_order, s_inc_by_book, s_aligned_book, skip_empty=True)
    rebuild_ot_from_aligned(s_ot_out, 'swete', s_inc_rows, s_aligned_key, kjv_refs, s_footer)
    s_sum = verify_edition('swete', s_zip, s_ot_out, s_inc_rows, kjv_refs, s_master)
    summaries.append(s_sum)
    all_discrepancies.extend(s_disc)
    print('Swete summary:', json.dumps(s_sum))

    with open(os.path.join(out_dir, f'alignment_summary_{ts}.json'), 'w', encoding='utf-8') as f:
        json.dump(summaries, f, indent=2, ensure_ascii=False)
    with open(os.path.join(out_dir, f'alignment_discrepancies_{ts}.tsv'), 'w', encoding='utf-8') as f:
        f.write('edition\tbook\tchapter\tlabel\treason\tmaster_wc\ttagged_wc\tmaster_first\ttagged_first\tmaster_last\ttagged_last\n')
        for d in all_discrepancies:
            f.write('\t'.join(str(d[k]) for k in (
                'edition', 'book', 'chapter', 'label', 'reason',
                'master_wc', 'tagged_wc', 'master_first', 'tagged_first', 'master_last', 'tagged_last'
            )) + '\n')
    print(f'\nDone! Discrepancies logged: {len(all_discrepancies)}')


def rebuild_ots_from_usfm_zips(ts: str):
    """Fast local rebuild: reads the 3 edition-numbered USFM zips in modules/,
    fetches TBM's 3 .inc versification tables if needed, and rebuilds all 3
    23,145-line KJV-slotted .ot modules directly from the USFM zips."""
    import urllib.request

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    mod_dir = os.path.join(repo_root, 'modules')
    kjv_refs = load_kjv_canon(os.path.join(repo_root, 'tools', 'kjv_ot_canon.json'))
    inc_dir = os.path.join(os.environ.get('TMPDIR', '/tmp'), 'tbm_inc_cache')
    os.makedirs(inc_dir, exist_ok=True)
    USFM_TO_BOOK = {v: k for k, v in BOOK_ID_TO_USFM.items()}

    specs = [
        ('brenton', 'lxx_brenton_defs.inc',
         f'LXX_Brenton_Brenton-numbered_{ts}_USFM.zip',
         'LXX_Brenton_2026-12-10_1028.ot', f'LXX_Brenton_{ts}.ot'),
        ('rahlfs', 'lxx_rahlfs_defs.inc',
         f'LXX_Rahlfs_Rahlfs-numbered_{ts}_USFM.zip',
         'LXX_Rahlfs_2026-12-10_1028.ot', f'LXX_Rahlfs_{ts}.ot'),
        ('swete', 'lxx_swete_defs.inc',
         f'SweteLXX_Swete-numbered_{ts}_USFM.zip',
         'SweteLXX_2026-12-10_1028.ot', f'SweteLXX_{ts}.ot'),
    ]

    for ed, inc_name, zip_name, prev_ot, new_ot in specs:
        inc_path = os.path.join(inc_dir, inc_name)
        if not os.path.isfile(inc_path):
            url = f'https://raw.githubusercontent.com/SalitaNgDiyos/The-Bible-Maker/Neon/include/{inc_name}'
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=30) as resp:
                open(inc_path, 'wb').write(resp.read())
        _, inc_rows = parse_inc(inc_path)
        zip_path = os.path.join(mod_dir, zip_name)
        if not os.path.isfile(zip_path):
            raise FileNotFoundError(f'Missing {zip_path}')
        usfm_toks: Dict[Tuple[int, int, str], List[Token]] = {}
        with zipfile.ZipFile(zip_path, 'r') as zf:
            for fn in zf.namelist():
                txt = zf.read(fn).decode('utf-8')
                m_id = re.search(r'^\\id\s+(\S+)', txt, re.M)
                if not m_id:
                    continue
                b = USFM_TO_BOOK[m_id.group(1)]
                if b > 39:
                    continue
                cur_c = None
                for line in txt.splitlines():
                    if line.startswith('\\c '):
                        cur_c = int(line[3:].strip())
                    elif line.startswith('\\v '):
                        rest = line[3:]
                        sp = rest.find(' ')
                        lab = rest[:sp] if sp != -1 else rest
                        vtxt = rest[sp + 1:] if sp != -1 else ''
                        usfm_toks[(b, cur_c, lab)] = parse_usfm_verse(vtxt)
        aligned_by_key = {}
        for b, c, vi, lab, kjv in inc_rows:
            if b <= 39:
                aligned_by_key[(b, c, vi)] = usfm_toks.get((b, c, lab), [])
        prev_lines = open(os.path.join(mod_dir, prev_ot), encoding='utf-8-sig', newline='').read().splitlines()
        footer_lines = prev_lines[23145:]
        out_path = os.path.join(mod_dir, new_ot)
        rebuild_ot_from_aligned(out_path, ed, inc_rows, aligned_by_key, kjv_refs, footer_lines)
        print(f'Built {new_ot} (23,145 verse lines + {len(footer_lines)} footer lines + UTF-8 BOM)')


if __name__ == '__main__':
    if len(sys.argv) >= 3 and sys.argv[1] == '--from-usfm-zips':
        rebuild_ots_from_usfm_zips(sys.argv[2])
    else:
        main()

