# Rule changes (changelog)

Every change to the keyword rules after the first screening run on the real sample
(Acer 2024, ASUS 2025, Apple 2025). The 9 categories and the scoring formula stay unchanged.
Each fix has a unit test in `tests/test_classify.py` (`test_f1_…` to `test_f9_…`).

Method: 15 claims drawn at random, stratified across categories (seed 42, `results/before/review_sample.csv`),
checked by hand. 6 were rated correctly; 9 were wrong or questionable. Fixes approved by Hugo on 2 Nov 2026.

| # | File | Problem seen (company, page) | Change | Claims affected* |
|---|---|---|---|---|
| F1 | rules.py, classify.py | "Green Cleaners …" (Apple p.70), "Green Source Rider" (Apple p.100) rated red GENERIC – proper names, not praise | "Green" + capitalised word = proper name, ignored for GENERIC | ~31 |
| F2 | rules.py, classify.py | "accelerate its net-zero transformation" (ASUS p.6), "net-zero pathways" (ASUS p.93), "Net zero … is a global consensus" (Acer p.10) rated as neutrality claims | Net zero as target/path/standard is not a neutrality claim; a present-tense neutrality claim needs a stated state ("are carbon neutral", "making … climate neutral", "achieved carbon neutrality") | ~7 |
| F3 | rules.py, classify.py | Offsets "only to address residual emissions" under the SBTi Net-Zero Standard (ASUS p.74) rated red | Offsets limited to residual emissions are not offset-based neutrality | ~3 |
| F4 | rules.py, classify.py | "covered the entire product series … 25%" (ASUS p.65) rated OVERSTATED | "all our products / entire product range" only overstates when no figure backs it up | ~4 |
| F5 | extract.py | Bullet lists glued into one "sentence" (Acer p.13, ASUS p.103 – ASUS renders bullets as "д") | Bullet glyphs (● • ▪ ■ ◆ ➢ д) end a sentence | ~35 |
| F6 | rules.py | "We will continue to monitor …" (Acer p.77) rated as future target | "will continue to" = ongoing work → VAGUE, not a future target | ~7 |
| F7 | extract.py | Headings such as "Green Manufacturing and Logistics" (Acer p.91) rated as claims | Short Title Case lines without end punctuation (≤ 8 words) are skipped | – |
| F8 | rules.py | "lead the green transformation" (Acer p.96), "European Green Deal" (ASUS p.62) rated GENERIC | green transition / transformation / deal / economy / growth / recovery are concepts, not product praise | – |
| F9 | classify.py, pipeline.py | Found while re-checking: after F2, the SBTi net-zero target of ASUS (p.74) was no longer detected, because only "we/our" counted as self-reference, not "ASUS set …" | The company's own name counts as self-reference | +472 detected claims, most of them grey (OTHER) |

\* Rough counts from the first run, before the fixes were combined.

## Before / after scores (rule mode)

| Company | Claims before | Claims after | Score before | Score after | Red before | Red after | Yellow before | Yellow after | Green before | Green after | Grey before | Grey after |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Apple | 809 | 863 | 74.6 | 80.9 | 3.0 % | 1.4 % | 6.6 % | 6.3 % | 15.1 % | 16.0 % | 75.4 % | 76.4 % |
| Acer | 629 | 774 | 40.0 | 46.3 | 13.4 % | 9.7 % | 10.5 % | 9.0 % | 7.2 % | 7.8 % | 69.0 % | 73.5 % |
| ASUS | 561 | 769 | 34.2 | 46.2 | 21.0 % | 11.7 % | 4.8 % | 4.2 % | 9.8 % | 9.8 % | 64.3 % | 74.4 % |

Shares are % of all detected claims. Score = Claim Quality Score (green 100, yellow 50, red 0, mean over rated claims).
Re-rating the 15 review claims with the new rules: all 9 problem cases now get the expected rating; the 6 correct ones are unchanged.

## Open points for the next round

- "Acer has achieved the target of using 60% renewable electricity" (Acer p.13) is still read as a future target ("target of") although it is achieved.
- "Apple's commitment is to use 100 per cent recycled cobalt … by the end of 2025" (Apple p.125) is rated SPECIFIC; "commitment is to" and "by the end of" are not yet future wording.
- Most detected claims are grey (OTHER, 74–76 %). The hand validation (Axel's 50 claims) will show whether the tool is too broad here.
- These are first numbers for 3 of the planned 6–8 companies.
