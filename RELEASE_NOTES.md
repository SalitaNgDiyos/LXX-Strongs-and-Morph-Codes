LXX Strong's & Morphology Modules update (`2026-12-20_1805`):

- **Fixed 75 unambiguous `οἶδα`/`ὁράω` verb morphology mistags** across all three editions (all validated against `Packard_s_and_Robinson_s_Morphological_Analysis_Codes_dct_2026-11-21_2015.dct.twm`, logged in `change-logs/LXX_morph_fixes_2026-12-20_1805.csv`):
  - **Brenton (`26` fixes):** `Ἤδειν`/`ᾔδειν` (`Gen 18:19`, `Gen 28:16`, `Tobit 2:10` → `V-LAI-1S`), `ᾔδεις` (`Ruth 2:11` → `V-LAI-2S`), `ᾔδει` (`Isa 33:19` → `V-LAI-3S`), `εἶδαν` (`1 Sam 19:20` → `V-AAI-3P`), `ὁρῶσα` (`4 Macc 16:3` → `V-PAP-NSF`), and 19 `εἰδώς`/`εἰδότ-` participles → `V-RAP-*`.
  - **Swete (`23` fixes):** `ᾔδειν` (`Gen 18:19`, `Gen 28:16`, `Tobit 2:10`, `PsSol 1:7` → `V-LAI-1S`), `ᾔδει` (`Isa 33:19` → `V-LAI-3S`), `εἶδαν` (`1 Sam 19:20` → `V-AAI-3P`), and 17 `εἰδώς`/`εἰδότ-` participles (including stray `V-XAP-NSM` at `PsSol 17:29`) → `V-RAP-*`.
  - **Rahlfs (`26` fixes):** `ᾔδειν` (`Gen 18:19`, `Gen 28:16`, `Tobit 2:10`, `PsSol 1:7` → `VXI-YAI1S`), `ᾔδεις` (`Ruth 2:11` → `VXI-YAI2S`), `ᾔδει` (`Isa 33:19` → `VXI-YAI3S`), `εἶδαν` (`1 Sam 19:20` → `VBI-AAI3P`), and 19 `εἰδώς`/`εἰδότ-` participles → `VX-XAP*`.
- **Replaced `2026-12-10_1950` files with rebuilt TBM-aligned USFM 3.0 zips and KJV-slotted `.ot` modules:**
  - `LXX_Brenton_Brenton-numbered_2026-12-20_1805_USFM.zip` + `LXX_Brenton_2026-12-20_1805.ot`
  - `LXX_Rahlfs_Rahlfs-numbered_2026-12-20_1805_USFM.zip` + `LXX_Rahlfs_2026-12-20_1805.ot`
  - `SweteLXX_Swete-numbered_2026-12-20_1805_USFM.zip` + `SweteLXX_2026-12-20_1805.ot`
- Preserves all 232 verb morphology fixes from `2026-12-10_1028` and TBM alignment from `2026-12-10_1950`. Verified with `tools/audit_lxx_repo.py` (`0` issues).

**Usage:**
- **The Bible Maker (TBM):** Import the `*_USFM.zip` matching your project layout (Texts & books → Replace text → Source → whole, keep links on).
- **theWord:** Place the `.ot` files in your theWord Modules folder alongside `GBL-EPV` (`SalitaNgDiyos/The-Greek-Bible-English-Lexicons`).
