#!/usr/bin/env python3
# Copyright (C) 2026 Edmund Paulino Valdez
# License: AGPL-3.0-or-later
"""Audit and fix unambiguous verb morphology mismatches across LXX Brenton, Swete, and Rahlfs."""

import csv
import json
import re
import sqlite3
import sys
import unicodedata
import zipfile
from pathlib import Path

TAG = "2026-12-20_1805"
PREV_TAG = "2026-12-10_1950"

ROOT = Path(__file__).resolve().parent.parent
DICT_PATH = ROOT / "modules/Packard_s_and_Robinson_s_Morphological_Analysis_Codes_dct_2026-11-21_2015.dct.twm"

TAG_RE = re.compile(r'([^\s<>]+?)(?:<WG(\d+)>)?<WT([^ >]+)(\s+l="([^"]*)")?>')
USFM_W_RE = re.compile(r'\\w ([^|]+)\|([^\\]+)\\w\*')

# Load KJV OT verse index for readable verse references in the CSV log
with open(ROOT / "tools/kjv_ot_canon.json", encoding="utf-8") as f:
    CANON = json.load(f)

LINE_TO_REF = {}
_line = 0
for name, chapters in CANON:
    for ch_idx, v_count in enumerate(chapters, 1):
        for v_num in range(1, v_count + 1):
            _line += 1
            LINE_TO_REF[_line] = f"{name} {ch_idx}:{v_num}"


def strip_punct(w: str) -> str:
    return re.sub(r'^[·.,;;’ʼ\'\"()\[\]«»—–-]+|[·.,;;’ʼ\'\"()\[\]«»—–-]+$', '', w)


def norm_greek(w: str) -> str:
    w = unicodedata.normalize('NFC', strip_punct(w).lower())
    nfd = unicodedata.normalize('NFD', w).replace('\u0300', '\u0301')
    return unicodedata.normalize('NFC', nfd)


def strip_diacritics(w: str) -> str:
    nfd = unicodedata.normalize('NFD', w)
    return ''.join(c for c in nfd if not unicodedata.combining(c))


EIDOS_PARTICIPLES = {
    'εἰδώς', 'εἰδός', 'εἰδότος', 'εἰδότι', 'εἰδότα',
    'εἰδότες', 'εἰδότων', 'εἰδόσι', 'εἰδόσιν', 'εἰδότας',
    'εἰδυῖα', 'εἰδυίας', 'εἰδυίᾳ', 'εἰδυῖαν', 'εἰδυῖαι', 'εἰδυιῶν', 'εἰδυίαις',
}


def fix_oida_rmac(w: str, wt: str, lemma: str):
    """Unambiguous οἶδα/ὁράω morphology fixes for RMAC (Brenton/Swete)."""
    m = re.match(r'^V-(2)?([PIFARLX])([AMPEDNOQ])([ISOMNP])(?:-([123][SP]|[NGDAV][SP][MFN]))?(.*)$', wt)
    if not m:
        return None
    aor2, t, v, mood, end, rest = m.groups()
    aor2 = aor2 or ""
    rest = rest or ""
    if not end:
        return None
    orig = norm_greek(w)

    if mood == 'P':
        if orig in EIDOS_PARTICIPLES and (t != 'R' or v != 'A'):
            return (f"V-{aor2}RAP-{end}{rest}", "OIDA_PTC_TENSE")
        if orig == 'ὁρῶσα' and end != 'NSF':
            return (f"V-{aor2}{t}{v}P-NSF{rest}", "HORWSA_CASE")
        return None

    if mood not in ('I', 'S', 'O', 'M'):
        return None
    if orig in ('ᾔδειν', 'ἤδειν') and (t != 'L' or v != 'A' or mood != 'I' or end != '1S'):
        return (f"V-{aor2}LAI-1S{rest}", "OIDA_HDEIN_1S")
    if orig in ('ᾔδεις', 'ἤδεις') and (t != 'L' or v != 'A' or mood != 'I' or end != '2S'):
        return (f"V-{aor2}LAI-2S{rest}", "OIDA_HDEIS_2S")
    if orig in ('ᾔδει', 'ἤδει') and (t != 'L' or v != 'A' or mood != 'I' or end != '3S'):
        return (f"V-{aor2}LAI-3S{rest}", "OIDA_HDEI_3S")
    if orig == 'εἶδαν' and (t != 'A' or v != 'A' or mood != 'I' or end != '3P'):
        return (f"V-{aor2}AAI-3P{rest}", "EIDAN_3P")
    return None


def fix_oida_catss(w: str, wt: str, lemma: str):
    """Unambiguous οἶδα/ὁράω morphology fixes for CATSS (Rahlfs)."""
    m = re.match(r'^(V[^-]*)-([PIFARLXY])([AMPEDNOQ])([ISOMDNP])([123][SP]|[NGDAV][SP][MFN])?(.*)$', wt)
    if not m:
        return None
    prefix, t, v, mood, end, rest = m.groups()
    rest = rest or ""
    if not end:
        return None
    orig = norm_greek(w)

    if mood == 'P':
        if orig in EIDOS_PARTICIPLES and (t != 'X' or v != 'A'):
            return (f"VX-XAP{end}{rest}", "OIDA_PTC_TENSE")
        if orig == 'ὁρῶσα' and end != 'NSF':
            return (f"{prefix}-{t}{v}PNSF{rest}", "HORWSA_CASE")
        return None

    if mood not in ('I', 'S', 'O', 'D'):
        return None
    if orig in ('ᾔδειν', 'ἤδειν') and (t != 'Y' or v != 'A' or mood != 'I' or end != '1S'):
        return (f"VXI-YAI1S{rest}", "OIDA_HDEIN_1S")
    if orig in ('ᾔδεις', 'ἤδεις') and (t != 'Y' or v != 'A' or mood != 'I' or end != '2S'):
        return (f"VXI-YAI2S{rest}", "OIDA_HDEIS_2S")
    if orig in ('ᾔδει', 'ἤδει') and (t != 'Y' or v != 'A' or mood != 'I' or end != '3S'):
        return (f"VXI-YAI3S{rest}", "OIDA_HDEI_3S")
    if orig == 'εἶδαν' and (t != 'A' or v != 'A' or mood != 'I' or end != '3P'):
        return (f"{prefix}-AAI3P{rest}", "EIDAN_3P")
    return None


def fix_rmac(w: str, wt: str, lemma: str):
    """Return (new_wt, rule) if wt unambiguously contradicts surface form w, else None."""
    oida = fix_oida_rmac(w, wt, lemma)
    if oida:
        return oida
    m = re.match(r'^V-(2)?([PIFARLX])([AMPEDNOQ])([ISOMNP])(?:-([123][SP]|[NGDAV][SP][MFN]))?(.*)$', wt)
    if not m:
        return None
    aor2, t, v, mood, end, rest = m.groups()
    aor2 = aor2 or ""
    rest = rest or ""

    orig = norm_greek(w)
    plain = strip_diacritics(orig)
    lem_plain = strip_diacritics(norm_greek(lemma))
    if not plain:
        return None

    # 1. Infinitive -σθαι tagged as finite (I/S/O/M)
    if mood in ('I', 'S', 'O', 'M') and plain.endswith('σθαι'):
        # Perfect mid inf -> V-RMN, Aorist mid inf -> V-AMN, Present -> V-PMN
        new_t = t if t in ('R', 'A', 'P', 'F') else 'A'
        return (f"V-{aor2}{new_t}MN", "INF_AS_FINITE")

    if mood not in ('I', 'S', 'O', 'M') or not end:
        return None

    new_t, new_v, new_mood, new_end = t, v, mood, end
    rules = []

    # 2. Specific high-frequency unambiguous forms
    if plain == 'ειπεν' and new_end != '3S':
        new_end = '3S'
        rules.append('PN_EIPEN')
    elif plain == 'εγενετο' and (new_end != '3S' or new_t != 'A'):
        new_t, new_v, new_mood, new_end = 'A', 'M', 'I', '3S'
        rules.append('EGENETO_ERR')
    elif plain == 'ην' and new_end not in ('3S', '1S'):
        new_end = '3S'
        rules.append('PN_HN')
    elif plain in ('εισι', 'εισιν') and new_end != '3P':
        new_end = '3P'
        rules.append('PN_EISI')
    elif plain == 'εγενηθη' and new_end != '3S':
        new_end = '3S'
        rules.append('EGENHTHH_ERR')
    elif orig == 'δῷ' and new_end != '3S':
        new_end = '3S'
        rules.append('PN_DW')
    elif plain == 'εγνω' and new_end != '3S':
        new_end = '3S'
        rules.append('PN_EGNW')
    else:
        # 3. Voice: unmistakable Middle/Passive endings tagged as Active
        if new_v == 'A':
            if plain.endswith(('ομαι', 'ωμαι', 'αμαι', 'ημαι', 'υμαι', 'μεθα', 'σθε', 'νται', 'ντο', 'σθωσαν')) or \
               (plain.endswith('σθω') and not orig.endswith('σθῶ')) or \
               (plain.endswith('μην') and lem_plain != 'ειμι'):
                new_v = 'M'
                rules.append('MP_AS_ACTIVE')
            elif plain.endswith(('θησεται', 'θησονται', 'θησομαι', 'θησομεθα', 'θησεσθε', 'σθησαν', 'χθησαν', 'φθησαν')):
                new_v = 'P'
                rules.append('PASS_AS_ACTIVE')

        # 4. Person/Number unmistakable contradictions
        if plain.endswith(('ομαι', 'ωμαι', 'αμαι', 'ημαι', 'υμαι')) and new_end != '1S':
            new_end = '1S'
            rules.append('PN_MAI_NOT_1S')
        elif plain.endswith('μεθα') and new_end != '1P':
            new_end = '1P'
            rules.append('PN_METHA_NOT_1P')
        elif plain.endswith('σθε') and new_end != '2P':
            new_end = '2P'
            rules.append('PN_STHE_NOT_2P')
        elif plain.endswith(('νται', 'ντο')) and new_end != '3P':
            if not (new_t == 'R' and lem_plain.endswith(('νω', 'νομαι')) and new_end == '3S'):
                new_end = '3P'
                rules.append('PN_NTAI_NOT_3P')
        elif plain.endswith('σαν') and not plain.endswith(('σατωσαν', 'ετωσαν', 'ιτωσαν', 'υτωσαν', 'σθωσαν')) and new_end != '3P':
            new_end = '3P'
            rules.append('PN_SAN_NOT_3P')
        elif orig.endswith(('σεις', 'σῃς', 'σῆς')) and new_end != '2S':
            new_end = '2S'
            rules.append('PN_2S_ERR')
        elif new_v == 'A' and new_mood == 'I' and new_t in ('A', 'R') and plain.endswith('α') and new_end == '3P':
            new_end = '1S'
            rules.append('PN_1S_A_AS_3P')
        elif orig.endswith('σει') and new_v == 'A' and new_mood == 'I' and new_end == '3P':
            new_end = '3S'
            rules.append('PN_SEI_AS_3P')

        # 5. Mood & Tense contradictions
        if plain.endswith(('σατωσαν', 'ετωσαν', 'ιτωσαν', 'υτωσαν', 'σθωσαν')) and (new_end != '3P' or new_mood != 'M'):
            if new_t == 'F':
                new_t = 'A'
            new_mood = 'M'
            new_end = '3P'
            rules.append('IMP_3P_ERR')
        elif orig.endswith('σεις') and new_mood == 'S':
            new_t, new_mood = 'F', 'I'
            rules.append('MOOD_SEIS_SUBJ')
        elif plain.endswith(('σουσι', 'σουσιν')) and new_mood == 'S':
            new_t, new_mood = 'F', 'I'
            rules.append('MOOD_SOUSIN_SUBJ')
        elif plain.endswith(('σωσι', 'σωσιν')) and new_mood == 'I':
            new_t, new_mood = 'A', 'S'
            rules.append('MOOD_SWSIN_IND')
        elif orig.endswith(('σῃς', 'σῆς')) and new_mood == 'I':
            new_t, new_mood = 'A', 'S'
            rules.append('MOOD_SHS_IND')
        elif orig.endswith(('σῃ', 'σῇ')) and new_mood == 'I' and new_v == 'A' and new_end == '3S':
            new_t, new_mood = 'A', 'S'
            rules.append('MOOD_SH_ACT_IND')
        elif new_mood == 'M' and plain.endswith('εν'):
            new_mood = 'I'
            rules.append('MOOD_EN_AS_IMP')
        elif new_t == 'L' and plain.endswith(('κα', 'κας', 'κε', 'κεν', 'καμεν', 'κατε', 'κασι', 'κασιν')):
            new_t = 'R'
            rules.append('TENSE_PERF_AS_PLUPERF')

    if not rules:
        return None
    new_wt = f"V-{aor2}{new_t}{new_v}{new_mood}-{new_end}{rest}"
    if new_wt == wt:
        return None
    return (new_wt, "+".join(rules))


def fix_catss(w: str, wt: str, lemma: str):
    """Return (new_wt, rule) for CATSS (Rahlfs) tags if wt unambiguously contradicts surface form w."""
    oida = fix_oida_catss(w, wt, lemma)
    if oida:
        return oida
    m = re.match(r'^(V[^-]*)-([PIFARLXY])([AMPEDNOQ])([ISOMDNP])([123][SP]|[NGDAV][SP][MFN])?(.*)$', wt)
    if not m:
        return None
    prefix, t, v, mood, end, rest = m.groups()
    rest = rest or ""
    if mood not in ('I', 'S', 'O', 'D') or not end:
        return None

    orig = norm_greek(w)
    plain = strip_diacritics(orig)
    lem_plain = strip_diacritics(norm_greek(lemma))
    if not plain:
        return None

    new_prefix, new_t, new_v, new_mood, new_end = prefix, t, v, mood, end
    rules = []

    # 1. Voice: unmistakable M/P endings tagged as Active
    if new_v == 'A':
        if plain.endswith(('ομαι', 'ωμαι', 'αμαι', 'ημαι', 'υμαι', 'μεθα', 'σθε', 'νται', 'ντο', 'σθωσαν')) or \
           (plain.endswith('σθω') and not orig.endswith('σθῶ')) or \
           (plain.endswith('μην') and lem_plain != 'ειμι'):
            new_v = 'M'
            rules.append('MP_AS_ACTIVE')
        elif plain.endswith(('θησεται', 'θησονται', 'θησομαι', 'θησομεθα', 'θησεσθε', 'σθησαν', 'χθησαν', 'φθησαν')):
            new_v = 'P'
            rules.append('PASS_AS_ACTIVE')

    # 2. Person/Number unmistakable contradictions
    if plain.endswith(('ομαι', 'ωμαι', 'αμαι', 'ημαι', 'υμαι')) and new_end != '1S':
        new_end = '1S'
        rules.append('PN_MAI_NOT_1S')
    elif plain.endswith('μεθα') and new_end != '1P':
        new_end = '1P'
        rules.append('PN_METHA_NOT_1P')
    elif plain.endswith('σθε') and new_end != '2P':
        new_end = '2P'
        rules.append('PN_STHE_NOT_2P')
    elif plain.endswith(('νται', 'ντο')) and new_end != '3P':
        if not (new_t == 'X' and lem_plain.endswith(('νω', 'νομαι')) and new_end == '3S'):
            new_end = '3P'
            rules.append('PN_NTAI_NOT_3P')
    elif plain.endswith('σαν') and not plain.endswith(('σατωσαν', 'ετωσαν', 'ιτωσαν', 'υτωσαν', 'σθωσαν')) and new_end != '3P':
        new_end = '3P'
        rules.append('PN_SAN_NOT_3P')
    elif orig.endswith(('σεις', 'σῃς', 'σῆς')) and new_end != '2S':
        new_end = '2S'
        rules.append('PN_2S_ERR')

    # 3. Mood contradictions
    if plain.endswith(('σατωσαν', 'ετωσαν', 'ιτωσαν', 'υτωσαν', 'σθωσαν')) and (new_end != '3P' or new_mood != 'D'):
        new_mood = 'D'
        new_end = '3P'
        rules.append('IMP_3P_ERR')
    elif orig.endswith('σεις') and new_mood == 'S':
        new_prefix = 'VF' if new_prefix == 'VA' else new_prefix
        new_t, new_mood = 'F', 'I'
        rules.append('MOOD_SEIS_SUBJ')
    elif plain.endswith(('σωσι', 'σωσιν')) and new_mood == 'I':
        new_prefix = 'VA' if new_prefix == 'VF' else new_prefix
        new_t, new_mood = 'A', 'S'
        rules.append('MOOD_SWSIN_IND')
    elif orig.endswith(('σῃς', 'σῆς')) and new_mood == 'I':
        new_prefix = 'VA' if new_prefix == 'VF' else new_prefix
        new_t, new_mood = 'A', 'S'
        rules.append('MOOD_SHS_IND')

    if not rules:
        return None
    new_wt = f"{new_prefix}-{new_t}{new_v}{new_mood}{new_end}{rest}"
    # Map 3 rare CATSS subtype prefixes missing from PMAD dict to their valid PMAD equivalents
    catss_fallback = {
        "V4-PMI2P": "V1-PMI2P",
        "VEI-AMI1P": "VBI-AMI1P",
        "V1-XMI3P": "VM-XMI3P",
    }
    new_wt = catss_fallback.get(new_wt, new_wt)
    if new_wt == wt:
        return None
    return (new_wt, "+".join(rules))


def main():
    conn = sqlite3.connect(DICT_PATH)
    valid_codes = {r[0] for r in conn.execute("SELECT subject FROM topics")}
    conn.close()

    all_changes = []
    missing_codes = set()

    jobs = [
        (f"LXX_Brenton_{PREV_TAG}.ot", f"LXX_Brenton_{TAG}.ot", False),
        (f"SweteLXX_{PREV_TAG}.ot", f"SweteLXX_{TAG}.ot", False),
        (f"LXX_Rahlfs_{PREV_TAG}.ot", f"LXX_Rahlfs_{TAG}.ot", True),
    ]

    for in_name, out_name, is_catss in jobs:
        in_path = ROOT / "modules" / in_name
        out_path = ROOT / "modules" / out_name
        lines = in_path.read_text(encoding="utf-8").splitlines(keepends=True)
        out_lines = []
        mod_count = 0

        for lineno, line in enumerate(lines, 1):
            def repl(m):
                nonlocal mod_count
                w, wg, wt, lemma_attr, lemma = m.group(1), m.group(2), m.group(3), m.group(4) or "", m.group(5) or ""
                res = fix_catss(w, wt, lemma) if is_catss else fix_rmac(w, wt, lemma)
                if not res:
                    return m.group(0)
                new_wt, rule = res
                if new_wt not in valid_codes:
                    missing_codes.add((out_name, lineno, w, wt, new_wt, rule))
                    return m.group(0)
                mod_count += 1
                ref = LINE_TO_REF.get(lineno, f"Line {lineno}")
                wg_str = f"G{wg}" if wg else ""
                wg_tag = f"<WG{wg}>" if wg else ""
                all_changes.append((out_name, ref, w, wg_str, wt, new_wt, rule, lemma))
                return f"{w}{wg_tag}<WT{new_wt}{lemma_attr}>"

            out_lines.append(TAG_RE.sub(repl, line))

        out_path.write_text("".join(out_lines), encoding="utf-8")
        print(f"{out_name}: {mod_count} morph fixes applied")

    if missing_codes:
        print("WARNING: Some target morph codes were not found in RMAC/PMAD dict:")
        for item in sorted(missing_codes):
            print("  ", item)
        sys.exit(1)

    csv_path = ROOT / "change-logs" / f"LXX_morph_fixes_{TAG}.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["module", "verse", "word", "strongs", "old_morph", "new_morph", "rule", "lemma"])
        w.writerows(all_changes)
    print(f"Total changes logged to {csv_path.name}: {len(all_changes)}")


def run_usfm_and_replace():
    """Apply verified οἶδα/ὁράω morph fixes to all 3 USFM zips (PREV_TAG -> TAG),
    rebuild the 3 KJV-slotted .ot modules from those USFM zips, log all changes
    to CSV, and remove the replaced PREV_TAG USFM zips and .ot files."""
    sys.path.insert(0, str(ROOT / "tools"))
    import build_aligned_lxx

    conn = sqlite3.connect(DICT_PATH)
    valid_codes = {r[0] for r in conn.execute("SELECT subject FROM topics")}
    conn.close()

    usfm_jobs = [
        (f"LXX_Brenton_Brenton-numbered_{PREV_TAG}_USFM.zip",
         f"LXX_Brenton_Brenton-numbered_{TAG}_USFM.zip", False),
        (f"SweteLXX_Swete-numbered_{PREV_TAG}_USFM.zip",
         f"SweteLXX_Swete-numbered_{TAG}_USFM.zip", False),
        (f"LXX_Rahlfs_Rahlfs-numbered_{PREV_TAG}_USFM.zip",
         f"LXX_Rahlfs_Rahlfs-numbered_{TAG}_USFM.zip", True),
    ]

    all_changes = []
    missing_codes = set()

    for in_name, out_name, is_catss in usfm_jobs:
        in_path = ROOT / "modules" / in_name
        out_path = ROOT / "modules" / out_name
        mod_count = 0

        with zipfile.ZipFile(in_path, "r") as zin, zipfile.ZipFile(
            out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
        ) as zout:
            for info in zin.infolist():
                raw = zin.read(info.filename)
                if not info.filename.endswith(".usfm"):
                    zout.writestr(info, raw)
                    continue
                text = raw.decode("utf-8")
                book_code = info.filename.split(".")[0]
                ch = ""
                out_lines = []
                for line in text.splitlines(keepends=True):
                    if line.startswith("\\c "):
                        ch = line.split()[1]
                        out_lines.append(line)
                        continue
                    v = line.split()[1] if line.startswith("\\v ") else ""

                    def repl_w(m):
                        nonlocal mod_count
                        w, attrs = m.group(1), m.group(2)
                        mm = re.search(r'x-morph="([^"]+)"', attrs)
                        if not mm:
                            return m.group(0)
                        wt = mm.group(1)
                        lm = re.search(r'lemma="([^"]*)"', attrs)
                        sm = re.search(r'strong="([^"]*)"', attrs)
                        lemma = lm.group(1) if lm else ""
                        strong = sm.group(1) if sm else ""
                        res = fix_oida_catss(w, wt, lemma) if is_catss else fix_oida_rmac(w, wt, lemma)
                        if not res:
                            return m.group(0)
                        new_wt, rule = res
                        if new_wt not in valid_codes:
                            missing_codes.add((out_name, f"{book_code} {ch}:{v}", w, wt, new_wt, rule))
                            return m.group(0)
                        mod_count += 1
                        all_changes.append((out_name, f"{book_code} {ch}:{v}", w, strong, wt, new_wt, rule, lemma))
                        new_attrs = attrs[:mm.start(1)] + new_wt + attrs[mm.end(1):]
                        return f"\\w {w}|{new_attrs}\\w*"

                    out_lines.append(USFM_W_RE.sub(repl_w, line))
                zout.writestr(info.filename, "".join(out_lines).encode("utf-8"))

        print(f"{out_name}: {mod_count} morph fixes applied")

    if missing_codes:
        print("WARNING: Some target morph codes were not found in RMAC/PMAD dict:")
        for item in sorted(missing_codes):
            print("  ", item)
        sys.exit(1)

    build_aligned_lxx.rebuild_ots_from_usfm_zips(TAG)

    old_files = [
        f"LXX_Brenton_Brenton-numbered_{PREV_TAG}_USFM.zip",
        f"SweteLXX_Swete-numbered_{PREV_TAG}_USFM.zip",
        f"LXX_Rahlfs_Rahlfs-numbered_{PREV_TAG}_USFM.zip",
        f"LXX_Brenton_{PREV_TAG}.ot",
        f"SweteLXX_{PREV_TAG}.ot",
        f"LXX_Rahlfs_{PREV_TAG}.ot",
    ]
    for old_name in old_files:
        p = ROOT / "modules" / old_name
        if p.exists() or p.is_symlink():
            p.unlink()
            print(f"Removed replaced file: modules/{old_name}")

    csv_path = ROOT / "change-logs" / f"LXX_morph_fixes_{TAG}.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["module", "verse", "word", "strongs", "old_morph", "new_morph", "rule", "lemma"])
        w.writerows(all_changes)
    print(f"Total changes logged to {csv_path.name}: {len(all_changes)}")


if __name__ == "__main__":
    if "--usfm-and-replace" in sys.argv:
        run_usfm_and_replace()
    else:
        main()

