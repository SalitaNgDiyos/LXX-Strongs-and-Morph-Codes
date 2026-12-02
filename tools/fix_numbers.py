#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Edmund P. Valdez
"""Corrects GBL-EPV numbers that were filed under the wrong word, and retags the
LXX modules and the deuterocanon USFM sets to match.

usage: fix_numbers.py STAMP BASE_TWM OUT_DIR OT_DIR DC_DIR LIDDELL_TWM TOOLS_DIR

  BASE_TWM     the current GBL-EPV .dct.twm (left unchanged)
  OUT_DIR      where GBL-EPV_<STAMP>.dct.twm and the change logs are written
  OT_DIR       folder with LXX_Rahlfs_*.ot, LXX_Brenton_*.ot, SweteLXX_*.ot (newest is read,
               LXX_*_<STAMP>.ot is written next to it)
  DC_DIR       folder with USFM/Orthodox, USFM/Rahlfs, USFM/Swete, USFM/Brenton-Greek
  LIDDELL_TWM  the LSJ module (Liddell.dct.twm)
  TOOLS_DIR    the dictionary repo tools folder (conv.py, rtf.py)

kjv_ot_canon.json (next to this script) holds the KJV Old Testament verse counts per
chapter, used to turn module line numbers into verse references (from PySword, MIT).
"""
import csv, glob, json, os, re, shutil, sqlite3, sys, unicodedata, zlib

STAMP, BASE, OUT, OTD, DCD, LIDDELL, TOOLS = sys.argv[1:8]
sys.path.insert(0, TOOLS)
import conv  # noqa: E402
from rtf import rtf_text  # noqa: E402

CANON = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kjv_ot_canon.json')


def nfc(s):
    return unicodedata.normalize('NFC', s)


def acl(w):
    w = unicodedata.normalize('NFD', w)
    w = ''.join(ch for ch in w if not unicodedata.combining(ch))
    return re.sub(r'[^\w]', '', w.lower().replace('ς', 'σ'))


# ---------------------------------------------------------------- rules
def rule(form, num, lemma):
    """Returns (new number, new lemma) or None."""
    a = acl(form)
    lemma = nfc(lemma)
    if num == 'G1094' and a.startswith('γερ'):
        return 'G15738', 'γέρας'
    if num == 'G2192' and a in ('ηχω', 'ηχουσ', 'ηχοι'):
        return 'G15739', 'ἠχώ'
    if num == 'G2192' and a.startswith('ηχ'):
        return 'G2278', 'ἠχέω'
    if num in ('G6011', 'G7652') and a.startswith('ερεθισμ'):
        return 'G7652', 'ἐρεθισμός'
    if num == 'G4673' and a.startswith('σωρ'):
        return 'G15740', 'σωρός'
    if num == 'G4673' and a.startswith('σορ') and form[:1].islower() and lemma != 'σορός':
        return 'G4673', 'σορός'
    if num in ('G4170', 'G15733') and re.match(r'(εκπολεμ|εκπεπολεμ|εξεπολεμ)', a):
        return 'G15741', 'ἐκπολεμέω'
    if lemma == 'ἐπολεμέω':
        return num, 'πολεμέω'
    if lemma == 'ἐσκίρτων':
        return num, 'σκιρτάω'
    if num == 'G817' and a == 'ατηρ' and form[:1].isupper():
        return 'G13539', 'Ατηρ'
    if num == 'G2125' and a.startswith('διευλαβ'):
        return 'G11315', 'διευλαβέομαι'
    if num == 'G2125' and lemma == 'διευλαβέομαι':
        return 'G2125', 'εὐλαβέομαι'
    if num == 'G2036' and a.startswith('προσειπ'):
        return 'G8416', 'προσεῖπον'
    return None


# ---------------------------------------------------------------- OT modules
CAN = json.load(open(CANON))
OTBOOKS = [b for b, _ in CAN]
LINES = []
for bi, (bk, chs) in enumerate(CAN):
    for ci, n in enumerate(chs):
        for v in range(1, n + 1):
            LINES.append((bi + 1, ci + 1, v))


def ot_ref(bid):
    b, c, v = bid
    return '%s %d:%d' % (OTBOOKS[b - 1], c, v)


OTMODS = [('R', 'LXX_Rahlfs'), ('Br', 'LXX_Brenton'), ('S', 'SweteLXX')]
moves = []          # (scope, edition, ref key, form, old num, new num, old lemma, new lemma)
ot_occ = {}         # num -> ed -> bid -> count   (after retag)
ot_files = []


def ot_token_sub(ed, bid, m, ot_changes):
    pre, form, sp, wgs, wts = m.group(1) or '', m.group(2), m.group(3), m.group(4), m.group(5)
    nums = re.findall(r'<WG(\d+)>', wgs)
    lems = re.findall(r'l="([^"]*)"', wts)
    if len(nums) == 1 and lems:
        num = 'G' + nums[0]
        r = rule(form, num, lems[0])
        if r and (r[0] != num or r[1] != nfc(lems[0])):
            moves.append(('OT', ed, bid, form, num, r[0], lems[0], r[1]))
            ot_changes.append([ed, ot_ref(bid), form, '%s %s' % (num, lems[0]), '%s %s' % r])
            wgs = '<WG%s>' % r[0][1:]
            wts = wts.replace('l="%s"' % lems[0], 'l="%s"' % r[1], 1)
            num = r[0]
    for n in re.findall(r'<WG(\d+)>', wgs):
        d = ot_occ.setdefault('G' + n, {}).setdefault(ed, {})
        d[bid] = d.get(bid, 0) + 1
    return pre + form + sp + wgs + wts


ot_changes = []
for ed, pfx in OTMODS:
    src = sorted(f for f in glob.glob(os.path.join(OTD, pfx + '_*.ot')) if not f.endswith(STAMP + '.ot'))[-1]
    raw = open(src, 'rb').read()
    bom = raw.startswith(b'\xef\xbb\xbf')
    text = raw.decode('utf-8-sig')
    nl = '\r\n' if '\r\n' in text else '\n'
    L = text.split(nl)
    for i in range(len(LINES)):
        bid = LINES[i]
        L[i] = re.sub(r'(<wt>)?([^\s<>"=]+?)(\s*)((?:<WG\d+>)+)((?:<WT[^>]*>)+)',
                      lambda m: ot_token_sub(ed, bid, m, ot_changes), L[i])
    for i in range(len(LINES), len(L)):
        if L[i].startswith('version.date='):
            L[i] = 'version.date=' + STAMP[:10]
        elif L[i].startswith('version.minor='):
            L[i] = 'version.minor=%d' % (int(L[i].split('=')[1]) + 1)
    dst = os.path.join(OTD, '%s_%s.ot' % (pfx, STAMP))
    out = nl.join(L).encode('utf-8')
    open(dst, 'wb').write((b'\xef\xbb\xbf' if bom else b'') + out)
    # visible text must not change
    strip = lambda s: re.sub(r'<W[GT][^>]*>', '', s)
    a = strip(text.split(nl, len(LINES))[0:len(LINES)].__str__())
    b = strip(nl.join(L).split(nl, len(LINES))[0:len(LINES)].__str__())
    assert a == b, 'visible text changed in ' + dst
    ot_files.append(dst)
    print('OT', ed, os.path.basename(src), '->', os.path.basename(dst))

# ---------------------------------------------------------------- deuterocanon USFM
DCEDS = [('O', 'Orthodox'), ('R', 'Rahlfs'), ('S', 'Swete'), ('B', 'Brenton-Greek')]
DCNAME = {'TOB': 'Tob', 'JDT': 'Jdt', 'WIS': 'Wis', 'SIR': 'Sir', 'BAR': 'Bar', 'LJE': 'Let Jer',
          'S3Y': 'Pr Azar', 'SUS': 'Sus', 'BEL': 'Bel', '1MA': '1 Macc', '2MA': '2 Macc', '3MA': '3 Macc',
          '4MA': '4 Macc', '1ES': '1 Esd', 'MAN': 'Pr Man'}
DCORDER = list(DCNAME)
dc_occ = {}   # num -> ed -> [(book, 'c:v')]
dc_changes = []
dc_files = []
for ed, folder in DCEDS:
    for f in sorted(glob.glob(os.path.join(DCD, 'USFM', folder, '*.usfm'))):
        text = open(f, encoding='utf-8-sig').read()
        book = re.search(r'\\id (\S+)', text).group(1)
        chap, verse = '0', '0'
        out = []
        for line in text.split('\n'):
            m = re.match(r'\\c (\S+)', line)
            if m:
                chap = m.group(1)

            def sub(mo):
                global verse
                if mo.group(1):
                    verse = mo.group(1)
                    return mo.group(0)
                word, attrs = mo.group(2), mo.group(3)
                s = re.search(r'strong="([^"]*)"', attrs)
                lm = re.search(r'lemma="([^"]*)"', attrs)
                ref = (book, '%s:%s' % (chap, verse))
                if s and lm and re.fullmatch(r'G\d+', s.group(1)):
                    num = s.group(1)
                    r = rule(word, num, lm.group(1))
                    if r and (r[0] != num or r[1] != nfc(lm.group(1))):
                        moves.append(('DC', ed, ref, word, num, r[0], lm.group(1), r[1]))
                        dc_changes.append([folder, '%s %s' % (DCNAME.get(book, book), ref[1]), word,
                                           '%s %s' % (num, lm.group(1)), '%s %s' % r])
                        attrs = attrs.replace('strong="%s"' % num, 'strong="%s"' % r[0], 1)
                        attrs = attrs.replace('lemma="%s"' % lm.group(1), 'lemma="%s"' % r[1], 1)
                        num = r[0]
                    dc_occ.setdefault(num, {}).setdefault(ed, []).append(ref)
                return '\\w %s|%s\\w*' % (word, attrs)
            out.append(re.sub(r'\\v (\S+)|\\w ([^|\\]*)\|([^\\]*)\\w\*', sub, line))
        name = re.sub(r'_\d{4}-\d\d-\d\d_\d{4}\.usfm$', '_%s.usfm' % STAMP, os.path.basename(f))
        dst = os.path.join(os.path.dirname(f), name)
        new = '\n'.join(out)
        assert re.sub(r'\|[^\\]*\\w\*', '', new) == re.sub(r'\|[^\\]*\\w\*', '', text), f
        if dst != f:
            os.remove(f)
        open(dst, 'w', encoding='utf-8-sig', newline='\n').write(new)
        dc_files.append(dst)
print('moves', len(moves))

# ---------------------------------------------------------------- dictionary
os.makedirs(OUT, exist_ok=True)
TWM = os.path.join(OUT, 'GBL-EPV_%s.dct.twm' % STAMP)
shutil.copyfile(BASE, TWM)
db = sqlite3.connect(TWM)
db.text_factory = bytes
log = []

lsj = sqlite3.connect('file:%s?mode=ro' % LIDDELL, uri=True)
lsj.text_factory = bytes
LSJ = {}
for tid, s, d in lsj.execute('select t.id,t.subject,c.data from topics t join content c on c.topic_id=t.id'):
    LSJ.setdefault(nfc(s.decode()), (tid, zlib.decompress(d).decode('latin1')))
EP = {}
for tid, sb in db.execute('select id,subject from topics'):
    EP.setdefault(sb.decode(), tid)
for tid, (s, x) in [(v[0], (k, v[1])) for k, v in LSJ.items()]:
    if s in EP:
        conv.SELF[tid] = 'tw://[self]?tid=%d' % EP[s]


def lsj_lines(word):
    return conv.emit(conv.parse(LSJ[word][1]))


esc = conv.esc
HDR = ('{\\rtf1\\ansi\\ansicpg1252\\uc0\\deff0{\\fonttbl{\\f0\\fnil Segoe UI;}{\\f1\\fnil\\fcharset161 Gentium;}'
       '{\\f2\\fnil\\fcharset177 Cardo;}}{\\colortbl;\\red128\\green0\\blue0;\\red0\\green0\\blue128;'
       '\\red0\\green0\\blue255;\\red96\\green96\\blue96;\\red190\\green190\\blue190;}')
P0 = '\\pard\\sb0\\sa120\\li0\\fi0 '
LEGEND = P0 + '{\\plain\\f0\\fs16\\cf4 R = Rahlfs \\u183  S = Swete \\u183  Br = Brenton (marks show which editions have the word where they differ)}\\par'
SEP = '{\\plain\\f0\\fs18 ; }'


def get(tid):
    return db.execute('select data from content where topic_id=?', (tid,)).fetchone()[0].decode('latin1')


def put(tid, rtf):
    db.execute('update content set data=? where topic_id=?', (rtf, tid))
    if db.execute('select 1 from content_search where topic_id=?', (tid,)).fetchone():
        plain = rtf_text(rtf.encode('latin1')).replace('\n', '\r\n')
        db.execute('update content_search set data=? where topic_id=?', (plain.encode('utf-16-le'), tid))


def tid_of(g):
    return db.execute('select id,pid from topics where subject=?', (g,)).fetchone()


# ---- verse lists
def chunk(bid, counts):
    k = max(counts.values())
    eds = [e for e in ('R', 'S', 'Br') if counts.get(e)]
    s = '{\\field{\\*\\fldinst HYPERLINK "tw://bible.*?id=%d.%d.%d"}{\\fldrslt {\\plain\\f0\\fs18\\cf3 %s}}}' % (
        bid + (ot_ref(bid),))
    if k > 1:
        s += '{\\plain\\f0\\fs18  (%d)}' % k
    if len(eds) < 3:
        s += '{\\plain\\f0\\fs18\\cf4\\super  %s}' % '\\u183 '.join(eds)
    return s


def counts_at(num, bid):
    return {e: ot_occ.get(num, {}).get(e, {}).get(bid, 0) for e in ('R', 'S', 'Br')}


def parse_list(par):
    body = par[len(P0):-len('\\par')]
    out = {}
    for ch in body.split(SEP):
        m = re.match(r'\{\\field\{\\\*\\fldinst HYPERLINK "tw://bible\.\*\?id=(\d+)\.(\d+)\.(\d+)"', ch)
        assert m, ch[:80]
        out[tuple(int(x) for x in m.groups())] = ch
    return out


def build_list(d):
    return P0 + SEP.join(d[k] for k in sorted(d)) + '\\par'


def count_line(L):
    return next(i for i, x in enumerate(L) if '\\b OT (LXX) Occurrences: }' in x and 'Deuterocanon' not in x)


def edit_ot_list(g, touched, delta):
    tid, _ = tid_of(g)
    L = get(tid).split('\n')
    i = count_line(L)

    def bump(line):
        def f(m):
            return '%s: %d' % (m.group(1), int(m.group(2)) + delta.get({'Rahlfs': 'R', 'Swete': 'S', 'Brenton': 'Br'}[m.group(1)], 0))
        return re.sub(r'(Rahlfs|Swete|Brenton): (\d+)', f, line)
    L[i] = bump(L[i])
    allt = None
    m = re.search(r'tw://\[self\]\?tid=(\d+)"\}\{\\fldrslt \{[^}]*Show all', '\n'.join(L))
    if m:
        allt = int(m.group(1))
        A = get(allt).split('\n')
        j = count_line(A)
        A[j] = bump(A[j])
        full = parse_list(A[j + 1])
    else:
        full = parse_list(L[i + 1])
    for bid in touched:
        c = counts_at(g, bid)
        if any(c.values()):
            full[bid] = chunk(bid, c)
        else:
            full.pop(bid, None)
    if allt:
        A[j + 1] = build_list(full)
        put(allt, '\n'.join(A))
        keys = sorted(full)[:100]
        L[i + 1] = build_list({k: full[k] for k in keys})
        L[i + 2] = re.sub(r'(First 100 of |Show all )\d+', lambda m: m.group(1) + str(len(full)), L[i + 2])
    else:
        L[i + 1] = build_list(full)
        if '\\super' in L[i + 1] and not any('R = Rahlfs' in x for x in L):
            L.insert(i + 2, LEGEND)
    put(tid, '\n'.join(L))
    return len(full)


def dc_par(num, label):
    eds = dc_occ.get(num, {})
    names = {'O': 'Orthodox text', 'R': 'Rahlfs', 'S': 'Swete', 'B': 'Brenton'}
    cnt = ' \\u183  '.join('%s %d' % (names[e], len(eds.get(e, []))) for e in ('O', 'R', 'S', 'B') if eds.get(e))
    ab = {'O': 'O', 'R': 'R', 'S': 'S', 'B': 'Br'}
    refs = {}
    for e in ('O', 'R', 'S', 'B'):
        for bk, r in eds.get(e, []):
            refs.setdefault((bk, r), set()).add(e)
    parts, marked = {}, False
    for (bk, r) in sorted(refs, key=lambda x: (DCORDER.index(x[0]), [int(n) if n.isdigit() else 0 for n in re.split(r'[:.]', x[1])])):
        have = [e for e in ('O', 'R', 'S', 'B') if e in refs[(bk, r)] and eds.get(e)]
        alled = [e for e in ('O', 'R', 'S', 'B') if eds.get(e)]
        s = r
        if have != alled:
            s += ' ' + '\u00b7'.join(ab[e] for e in have)
            marked = True
        parts.setdefault(bk, []).append(s)
    txt = '; '.join('%s %s' % (DCNAME[bk], ', '.join(v)) for bk, v in parts.items())
    pre = 'Deuterocanon: ' if label.startswith('OT') else ''
    return [P0 + '{\\plain\\f0\\fs20\\b %s}{\\plain\\f0\\fs20 %s%s}\\par' % (label, pre, cnt),
            P0 + '{\\plain\\f0\\fs18\\cf3 %s}\\par' % esc(txt)] + ([P0 + '{\\plain\\f0\\fs16\\cf4 O = Orthodox text \\u183  R = Rahlfs \\u183  S = Swete \\u183  Br = Brenton (marks show which editions have the word where they differ)}\\par'] if marked else [])


def ot_new_pars(num):
    eds = ot_occ.get(num, {})
    bids = sorted(set(b for e in eds.values() for b in e))
    if not bids:
        return []
    tot = {e: sum(eds.get(e, {}).values()) for e in ('R', 'S', 'Br')}
    d = {b: chunk(b, counts_at(num, b)) for b in bids}
    out = [P0 + '{\\plain\\f0\\fs20\\b OT (LXX) Occurrences: }{\\plain\\f0\\fs20 Rahlfs: %d \\u183  Swete: %d \\u183  Brenton: %d}\\par' % (
        tot['R'], tot['S'], tot['Br']), build_list(d)]
    if '\\super' in out[1]:
        out.append(LEGEND)
    return out


# ---- topic tree
roots = [r[0] for r in db.execute('select id from topics where pid=0 order by rel_order')]
subj = {i: s.decode() for i, s in db.execute('select id,subject from topics')}


def key(s):
    return acl(s)


def place(tid, s):
    if tid in roots:
        roots.remove(tid)
    k = key(s)
    start = next(i for i, r in enumerate(roots) if subj[r] == 'Α') + 1  # headwords start here
    for i in range(start, len(roots)):
        if key(subj[roots[i - 1]]) <= k < key(subj[roots[i]]):
            roots.insert(i, tid)
            return
    roots.append(tid)


def wordindex(tid, word, tr):
    db.execute('delete from topics_wordindex where id=?', (tid,))
    rows = [(word, 1), (acl(word), 500)] + ([(tr, 600)] if tr else [])
    for w, p in rows:
        db.execute('insert into topics_wordindex values(?,?,?)', (tid, w, p))


def find_root(s):
    return [r for r in roots if nfc(subj[r]) == nfc(s)]


def drop_topic(tid):
    for t in ('topics', 'content', 'content_search', 'topics_flags', 'bible_link_search'):
        db.execute('delete from %s where %s=?' % (t, 'id' if t in ('topics', 'topics_flags') else 'topic_id'), (tid,))
    db.execute('delete from topics_wordindex where id=?', (tid,))
    if tid in roots:
        roots.remove(tid)


def page_rtf(word, tr, gloss, lines):
    s = [HDR, P0 + '{\\plain\\f1\\fs28\\b\\cf1 %s}{\\plain\\f0\\fs20  }{\\plain\\f0\\fs20\\cf2\\i (%s)}{\\plain\\f0\\fs20  \\u8212  %s}\\par' % (
        esc(word), esc(tr), esc(gloss))]
    for g, w, t, pos in lines:
        s.append('\\pard\\sb0\\sa60\\li360\\fi-360 {\\field{\\*\\fldinst HYPERLINK "tw://[self]?%s"}{\\fldrslt {\\plain\\f0\\fs20\\cf3 %s}}}'
                 '{\\plain\\f0\\fs20  }{\\plain\\f1\\fs24\\cf1 %s}{\\plain\\f0\\fs20  }{\\plain\\f0\\fs20\\cf2\\i (%s)}{\\plain\\f0\\fs20  \\u8212  %s}\\par'
                 % (g, g, esc(w), esc(t), esc(pos)))
    return '\n'.join(s + ['}'])


def head(word, tr):
    return P0 + '{\\plain\\f1\\fs24\\b\\cf1 %s}{\\plain\\f0\\fs20  }{\\plain\\f0\\fs20\\cf2\\i (%s)}\\par' % (esc(word), esc(tr))


def defs(label, items):
    return [P0 + '{\\plain\\f0\\fs20\\b %s:}\\par' % label] + [
        '\\pard\\sb0\\sa120\\li360\\fi-360 {\\plain\\f0\\fs20 %s}\\par' % esc(x) for x in items]


def pos_line(p):
    return P0 + '{\\plain\\f0\\fs20\\b Part of Speech: }{\\plain\\f0\\fs20 %s}\\par' % esc(p)


LSJHEAD = P0 + '{\\plain\\f0\\fs20\\b LSJ Definition:}\\par'
nextid = [db.execute('select max(id) from topics').fetchone()[0]]


def new_id():
    nextid[0] += 1
    return nextid[0]


def add_topic(pid, s, rel, rtf):
    tid = new_id()
    db.execute('insert into topics(id,pid,subject,rel_order,content_type) values(?,?,?,?,?)', (tid, pid, s, rel, 'rtf'))
    db.execute('insert into content(topic_id,data) values(?,?)', (tid, rtf))
    db.execute('insert into content_search(topic_id,data) values(?,?)',
               (tid, rtf_text(rtf.encode('latin1')).replace('\n', '\r\n').encode('utf-16-le')))
    subj[tid] = s
    return tid


# ---- 1. new entries G15738-G15741
NEW = [
    ('G15738', 'γέρας', 'geras', 'noun neuter', 'a gift of honour, prize, privilege', [
        '1) a gift of honour; a prize or reward, as the reward of blameless souls (Wis 2:22)',
        '2) a privilege or due portion, as the share of the holy offerings given to the priests (Num 18:8)',
        '3) a place of honour, as Haman’s rank second in the kingdom (Esth 3:13, Greek addition)']),
    ('G15739', 'ἠχώ', 'ēchō', 'noun feminine', 'echo, sound', [
        '1) an echo, a sound thrown back from the hollows of the mountains (Wis 17:18)',
        '2) a sound or noise in general (Job 4:13)']),
    ('G15740', 'σωρός', 'sōros', 'noun masculine', 'heap, mound', [
        '1) a heap or mound, as of stones raised over the dead (Josh 7:26; 8:29; 2 Sam 18:17)',
        '2) a heap of produce, as of the tithes and offerings brought in (2 Chr 31:6-9)',
        '3) a heap in general, a burial mound or a heap of coals (Job 21:32; 4 Macc 9:20)']),
    ('G15741', 'ἐκπολεμέω', 'ekpolemeō', 'verb', 'to make war on, attack', [
        '1) to make war on, go to war against, attack or besiege (Exod 1:10; Deut 20:10, 19; Josh 10:4; Jdt 5:20; 1 Macc 4:28)',
        '2) in classical Greek also: to provoke someone to war']),
]
for g, w, tr, pos, gloss, items in NEW:
    assert not tid_of(g), g + ' exists'
    for r in find_root(w):
        assert db.execute('select content_type from topics where id=?', (r,)).fetchone()[0] == b'meta', w
        drop_topic(r)  # a hidden redirect to another page
    body = [HDR, head(w, tr), pos_line(pos)] + defs('Definition', items) + [LSJHEAD] + lsj_lines(w)
    body += ot_new_pars(g)
    if dc_occ.get(g):
        body += dc_par(g, 'Deuterocanon Occurrences: ' if ot_occ.get(g) else 'OT (LXX) Occurrences: ')
    page = add_topic(0, w, 0, page_rtf(w, tr, gloss, [(g, w, tr, pos)]))
    place(page, w)
    wordindex(page, w, tr)
    gt = add_topic(page, g, 0, '\n'.join(body + ['}']))
    db.execute('insert into topics_wordindex values(?,?,1)', (gt, g.lower()))
    log.append([g, w, 'new entry', 'Definition, LSJ entry and occurrences; was filed under another number'])

# ---- 2. ἐρέθισμα -> ἐρεθισμός (G7652)
tid, pid = tid_of('G7652')
d = get(tid).split('\n')
d = [x for x in d]
s = '\n'.join(d)
s = s.replace(esc('ἐρέθισμα'), esc('ἐρεθισμός'), 1).replace('(erethisma)', '(erethismos)', 1)
s = s.replace('noun neuter', 'noun masculine', 1)
L = s.split('\n')
a = L.index(LSJHEAD)
b = next(i for i in range(a + 1, len(L)) if '\\b OT (LXX) Occurrences' in L[i])
L[a:b] = defs('Definition', ['1) irritation or inflammation, as a bodily affliction (Deut 28:22)',
                             '2) provocation, rebelliousness, quarrelling (Deut 31:27; Sir 31:29)']) + [LSJHEAD] + lsj_lines('ἐρεθισμός')
put(tid, '\n'.join(L))
subj[pid] = 'ἐρεθισμός'
db.execute('update topics set subject=? where id=?', ('ἐρεθισμός', pid))
put(pid, page_rtf('ἐρεθισμός', 'erethismos', 'irritation; provocation', [('G7652', 'ἐρεθισμός', 'erethismos', 'noun masculine')]))
for r in find_root('ἐρεθισμός'):
    if r != pid:
        drop_topic(r)
place(pid, 'ἐρεθισμός')
wordindex(pid, 'ἐρεθισμός', 'erethismos')
log.append(['G7652', 'ἐρεθισμός', 'headword corrected', 'was ἐρέθισμα; its only verse (Deut 28:22) reads ἐρεθισμῷ; LSJ entry replaced; Deut 31:27 and Sir 31:29 moved here from G6011'])

# ---- 3. κομίζω G2865
tid, oldp = tid_of('G2865')
L = get(tid).split('\n')
L = [x for x in L if not x.startswith(P0 + '{\\plain\\f0\\fs18\\cf4 Form of }')]
s = '\n'.join(L).replace(esc('κολυμβάω'), esc('κομίζω'), 1).replace('(kolymba\\u333 )', '(komiz\\u333 )', 1)
L = s.split('\n')
a = L.index(LSJHEAD)
b = next(i for i in range(a + 1, len(L)) if re.match(r'\\pard\\sb0\\sa120\\li0\\fi0 \{\\plain\\f0\\fs20\\b (Related Word|TDNT|NT Occurrences|OT \(LXX\) Occurrences)', L[i]))
L[a + 1:b] = lsj_lines('κομίζω')
put(tid, '\n'.join(L))
meta = find_root('κομίζω')
assert len(meta) == 1 and db.execute('select content_type from topics where id=?', (meta[0],)).fetchone()[0] == b'meta'
mp = meta[0]
db.execute('update topics set content_type=? where id=?', ('rtf', mp))
db.execute('delete from topics_flags where id=?', (mp,))
db.execute('update content set data=? where topic_id=?', ('', mp))
db.execute('insert or replace into content_search(topic_id,data) values(?,?)', (mp, b''))
put(mp, page_rtf('κομίζω', 'komizō', 'to care for, carry, receive back', [('G2865', 'κομίζω', 'komizō', 'verb')]))
wordindex(mp, 'κομίζω', 'komizō')
db.execute('update topics set pid=?, rel_order=0 where id=?', (mp, tid))
P = get(oldp).split('\n')
P = [x for x in P if '?G2865"' not in x]
put(oldp, '\n'.join(P))
log.append(['G2865', 'κομίζω', 'moved to its own headword', 'was filed under κολυμβάω with κολυμβάω’s LSJ entry; now under κομίζω with the LSJ entry for κομίζω'])


# ---- 4. headword renames
def rename(g, old, new, otr, ntr, keep_redirect, pos=None):
    tid, pid = tid_of(g)
    for t in (tid, pid):
        s = get(t)
        assert esc(old) in s, (g, t)
        s = s.replace(esc(old), esc(new)).replace('(%s)' % esc(otr), '(%s)' % esc(ntr))
        if pos and t == tid and 'Part of Speech' not in s:
            L = s.split('\n')
            k = next(i for i, x in enumerate(L) if esc(new) in x)
            L.insert(k + 1, pos_line(pos))
            s = '\n'.join(L)
        put(t, s)
    red = find_root(new)
    oldrel = roots.index(pid)
    for r in red:
        drop_topic(r)
    db.execute('update topics set subject=? where id=?', (new, pid))
    subj[pid] = new
    place(pid, new)
    wordindex(pid, new, ntr)
    if keep_redirect:
        rid = new_id()
        db.execute('insert into topics(id,pid,subject,rel_order,content_type) values(?,?,?,?,?)', (rid, 0, old, 0, 'meta'))
        db.execute('insert into content(topic_id,data) values(?,?)', (rid, 'meta=_twmgc_\r\ntype=link\r\nid=%d' % pid))
        db.execute('insert into topics_flags values(?,1)', (rid,))
        subj[rid] = old
        roots.insert(min(oldrel, len(roots)), rid)
        wordindex(rid, old, None)
    log.append([g, new, 'headword corrected', 'was %s' % old])


rename('G5909', 'Ἐπέδραμε', 'ἐπιτρέχω', 'Epedrame', 'epitrechō', True, 'verb')
rename('G1853', 'ἔζυπνος', 'ἔξυπνος', 'ezypnos', 'exypnos', False)
rename('G1472', 'ἐγκρίω', 'ἐγχρίω', 'enkriō', 'enchriō', False)

# ---- 5. G12331 καΐἐκεῖνος -> under κἀκεῖνος (G2548)
tid, junk = tid_of('G12331')
_, kp = tid_of('G2548')
s = get(tid).replace(esc('καΐἐκεῖνος'), esc('κἀκεῖνος')).replace('(kaiekeinos)', '(kakeinos)')
assert s.count('{\\plain\\f0\\fs20 conjunction}') == 1
s = s.replace('{\\plain\\f0\\fs20 conjunction}', '{\\plain\\f0\\fs20 pronoun}')
L = s.split('\n')
k = next(i for i, x in enumerate(L) if 'written as one word' in rtf_text(x.encode('latin1')))
L[k] = ('\\pard\\sb0\\sa120\\li360\\fi-360 {\\plain\\f0\\fs20 %s}{\\field{\\*\\fldinst HYPERLINK "tw://[self]?G2548"}{\\fldrslt {\\plain\\f0\\fs20\\cf3 G2548}}}{\\plain\\f0\\fs20 %s}\\par'
        % (esc('Crasis of καί and ἐκεῖνος, “and he, he also, and that one”: the same word as '),
           esc(', numbered separately here where Rahlfs prints it as one fused word (Isa 57:6; 66:5).')))
put(tid, '\n'.join(L))
db.execute('update topics set pid=?, rel_order=1 where id=?', (kp, tid))
drop_topic(junk)
P = get(kp).split('\n')
P.insert(len(P) - 1, '\\pard\\sb0\\sa60\\li360\\fi-360 {\\field{\\*\\fldinst HYPERLINK "tw://[self]?G12331"}{\\fldrslt {\\plain\\f0\\fs20\\cf3 G12331}}}'
         '{\\plain\\f0\\fs20  }{\\plain\\f1\\fs24\\cf1 %s}{\\plain\\f0\\fs20  }{\\plain\\f0\\fs20\\cf2\\i (kakeinos)}{\\plain\\f0\\fs20  \\u8212  %s}\\par'
         % (esc('κἀκεῖνος'), esc('pronoun (as printed in Rahlfs, Isa 57:6; 66:5)')))
put(kp, '\n'.join(P))
log.append(['G12331', 'κἀκεῖνος', 'headword corrected', 'was the fused form καΐἐκεῖνος; now listed under κἀκεῖνος with G2548'])

# ---- 6. verse lists of the entries that lost or gained words
touched, delta = {}, {}
for sc, ed, ref, form, old, new, ol, nl_ in moves:
    if sc != 'OT' or old == new:
        continue
    for g, sgn in ((old, -1), (new, 1)):
        touched.setdefault(g, set()).add(ref)
        delta.setdefault(g, {}).setdefault(ed, 0)
        delta[g][ed] += sgn
newnums = set(x[0] for x in NEW)
for g in sorted(touched):
    if g in newnums:
        continue
    n = edit_ot_list(g, touched[g], delta[g])
    log.append([g, subj[tid_of(g)[1]], 'verse list updated', ', '.join('%s %+d' % (e, v) for e, v in sorted(delta[g].items()) if v) + '; %d verses listed' % n])
for g in ('G7652', 'G11315', 'G8416'):
    tid, _ = tid_of(g)
    L = get(tid).split('\n')
    assert L[-1] == '}'
    L[-1:] = dc_par(g, 'Deuterocanon Occurrences: ') + ['}']
    put(tid, '\n'.join(L))
    log.append([g, subj[tid_of(g)[1]], 'deuterocanon verses added', '; '.join(rtf_text(x.encode('latin1')) for x in dc_par(g, '')[1:])])

# ---- 7. rel_order, notes, config
for i, r in enumerate(roots):
    db.execute('update topics set rel_order=? where id=?', (i, r))


def sub1(tid, old, new):
    s = get(tid)
    assert s.count(old) == 1, (tid, old)
    put(tid, s.replace(old, new))


sub1(24331, 'G13150 to G15737 are the words and names found only in the deuterocanonical books.',
     'G13150 to G15737 are the words and names found only in the deuterocanonical books; G15738 to G15741 are four Septuagint words that had been filed under the numbers of other words.')
s = get(24331).split('\n')
k = max(i for i, x in enumerate(s) if re.search(r'\{\\plain\\f0\\fs20\\b \d+ (November|December): \}', x))
s.insert(k + 1, P0 + '{\\plain\\f0\\fs20\\b 2 December: }{\\plain\\f0\\fs20 %s}\\par' % esc(
    'new entries G15738 γέρας, G15739 ἠχώ, G15740 σωρός and G15741 '
    'ἐκπολεμέω (they had been filed under γῆρας, ἔχω, '
    'σορός and πολεμέω); G7652 corrected to ἐρεθισμός; '
    'G2865 κομίζω given its own headword and LSJ entry; headwords of G1472, G1853, G5909 and G12331 corrected.'))
put(24331, '\n'.join(s))
sub1(24351, 'G5625\\u8211 G15737', 'G5625\\u8211 G15741')
cfg = dict(db.execute('select name,value from config').fetchall())
ab = cfg[b'about'].decode('latin1')
assert ab.count('G15737') == 2
db.execute("update config set value=? where name='about'", (ab.replace('G15737', 'G15741'),))
de = cfg[b'description'].decode('utf-8')
db.execute("update config set value=? where name='description'", (de.replace('G1-G15737', 'G1-G15741').encode('utf-8'),))
ec = cfg[b'editorial.comments'].decode('utf-8').rstrip('\r\n')
ec += ('\r\n12/02/2026\r\n-added G15738 γέρας, G15739 ἠχώ, G15740 σωρός and G15741 '
       'ἐκπολεμέω, which had been tagged with the numbers of other words\r\n'
       '-corrected the headwords of G7652 (ἐρεθισμός), G2865 (κομίζω), '
       'G1472 (ἐγχρίω), G1853 (ἔξυπνος), G5909 (ἐπιτρέχω) '
       'and G12331 (κἀκεῖνος)\r\n-updated the verse lists of the entries that lost or gained these words')
db.execute("update config set value=? where name='editorial.comments'", (ec.encode('utf-8'),))
db.execute("update config set value=? where name='version.date'", (STAMP[:10],))
db.commit()
db.execute('vacuum')
ok = db.execute('pragma integrity_check').fetchone()[0]
db.close()
print('integrity', ok)

with open(os.path.join(OUT, 'GBL-EPV_number_fixes_%s.csv' % STAMP), 'w', newline='', encoding='utf-8-sig') as fh:
    w = csv.writer(fh)
    w.writerow(['Number', 'Headword', 'Change', 'Details'])
    w.writerows(log)
with open(os.path.join(OUT, 'LXX_number_fixes_%s.csv' % STAMP), 'w', newline='', encoding='utf-8-sig') as fh:
    w = csv.writer(fh)
    w.writerow(['Edition', 'Verse', 'Word', 'Before', 'After'])
    w.writerows(ot_changes)
with open(os.path.join(OUT, 'Deuterocanon_number_fixes_%s.csv' % STAMP), 'w', newline='', encoding='utf-8-sig') as fh:
    w = csv.writer(fh)
    w.writerow(['Edition', 'Verse', 'Word', 'Before', 'After'])
    w.writerows(dc_changes)
print('dictionary changes', len(log), 'OT tag changes', len(ot_changes), 'deuterocanon tag changes', len(dc_changes))
