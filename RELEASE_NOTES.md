LXX Strong's & Morphology Modules update (`2026-12-10_1950`):

- **New TBM-aligned edition-numbered USFM 3.0 archives** (standard `\w word|strong="..." x-morph="..." lemma="..."\w*`, 53 books in TBM's exact internal profile order, **0 empty verses**, including Deuterocanonical books):
  - `LXX_Brenton_Brenton-numbered_2026-12-10_1950_USFM.zip` (53 books, **28,597** rows; includes Deuterocanon + Song of the Three in Daniel 3:24–90)
  - `LXX_Rahlfs_Rahlfs-numbered_2026-12-10_1950_USFM.zip` (53 books, **29,204** rows; includes Esdras B 1–23, Sirach ch. 0 Prologue, Lam 0:1, Deuterocanon, Psalms of Solomon `PSS`, and Odes `ODE`)
  - `SweteLXX_Swete-numbered_2026-12-10_1950_USFM.zip` (53 books, **28,887** non-empty rows; includes Esdras B 1–23, Sirach ch. 0 Prologue, Deuterocanon, `PSS`, and `ODE`, with the 523 zero-word padding rows omitted)
- **Rebuilt KJV-slotted `.ot` modules** (23,145 verse lines + UTF-8 BOM, built directly from the aligned USFM rows via TBM's KJV slot maps so `.ot` and USFM hold the exact same words with no verse-break shifts or duplicate shared-slot lines):
  - `LXX_Brenton_2026-12-10_1950.ot`
  - `LXX_Rahlfs_2026-12-10_1950.ot` (now uses Judges B and restores missing Jeremiah and Daniel 3:24–90 passages)
  - `SweteLXX_2026-12-10_1950.ot`
- Preserves all 232 verb morphology fixes from `2026-12-10_1028`. Verified with `tools/audit_lxx_repo.py` (`0` issues).

**Usage:**
- **The Bible Maker (TBM):** Import the `*_USFM.zip` matching your project layout (Texts & books → Replace text → Source → whole, keep links on).
- **theWord:** Place the `.ot` files in your theWord Modules folder alongside `GBL-EPV` (`SalitaNgDiyos/The-Greek-Bible-English-Lexicons`).
