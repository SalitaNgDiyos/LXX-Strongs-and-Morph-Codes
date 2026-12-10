LXX Strong's & Morphology Modules update (`2026-12-10_1028`):

- `LXX_Brenton_2026-12-10_1028.ot` (91 fixes), `SweteLXX_2026-12-10_1028.ot` (88 fixes), and `LXX_Rahlfs_2026-12-10_1028.ot` (53 fixes): full-OT verb morphology audit fixing **232** unambiguous surface-form vs. morphology-tag mismatches:
  - **Voice mismatches (Middle/Passive tagged as Active):** e.g., `τεκνοποιήσωμαι` in Gen 16:2 (`LXX_Brenton`) and Gen 30:3 (`SweteLXX`) fixed from `V-AAS-2S` to `V-AMS-1S`, plus `κατασοφισώμεθα`, `μαιοῦσθε`, `ἐνοσφίσαντο`, `φάγησθε`, `τέξομαι`, `διελεῖσθε`, `ἰάσομαι`, `πεσοῦνται`, `ἐσόμεθα`, `συλλογισθήσεται`, `ἠκούσθησαν`, `ἐμνήσθησαν`, and others.
  - **Person/number mismatches:** e.g., `-σαν`/`-νται`/`-ντο` 3rd plural forms tagged singular, `εἶπεν`/`ἐγένετο`/`ἦν`/`εἰσί`/`δῷ`/`ἔγνω`/`ἐγενήθη` number mismatches, 1st singular `-α`/`-μαι` tagged as plural, 2nd singular `-σεις`/`-σῃς` tagged as 3S/2P, `-μεθα`/`-σθε` person mismatches.
  - **Mood & tense mismatches:** e.g., `τεκνοποιήσεις` (Gen 16:2 `SweteLXX`, `V-AAS-2S` -> `V-FAI-2S`), `τεκνοποιήσῃ` (Jer 31:8 `SweteLXX`, `V-FAI-3S` -> `V-AAS-3S`), `-σουσι(ν)`/`-σεις` future indicatives tagged subjunctive, `-σωσι(ν)`/`-σῃς`/`-σῃ` aorist subjunctives tagged indicative, `-σθαι` infinitives tagged finite, `-σάτωσαν` imperatives tagged indicative/subjunctive, and `-κα` perfects tagged pluperfect.
- Only verb morphology tags changed; Greek text, Strong's numbers, and lemmas are unchanged. All 232 changes are logged in `change-logs/LXX_morph_fixes_2026-12-10_1028.csv` and reproducible via `tools/fix_verb_morph.py`.
- Verified with `tools/audit_lxx_repo.py` (`0` issues; 100% of updated tags exist in `Packard_s_and_Robinson_s_Morphological_Analysis_Codes_dct`).

Place the updated `.ot` files in your theWord Modules folder alongside `GBL-EPV` (`SalitaNgDiyos/The-Greek-Bible-English-Lexicons`).
