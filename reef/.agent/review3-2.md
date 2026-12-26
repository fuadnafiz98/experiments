# Review 3, area 2
## Confirmed
1. wrong answer (missing rows): grams._REPEATED (grams.py) reads {02}, {2,01}, {<Unicode digit>}, {100000000} as a repetition; RE2 reads them as plain text. test_braces_that_re2_reads_as_plain_text_are_found. Regex "abc{02}def" on text "abc{02}def": expected the row, actual none.
2. wrong answer (400): regex zzz|abc\x{D800}: _Pattern.escape chr(0xD800) -> UnicodeEncodeError in _Compiler.count. test_a_regex_with_a_surrogate_escape_is_answered_as_by_the_scan. Scan gives rows.
3. slow: grams._Compiler.count/parts count up to half of the documents for every trigram of a pattern (200 needs x 24 trigrams), anew for each condition. test_planning_patterns_of_common_trigrams_costs_no_more_than_a_few_scans. 10,000 documents: one 190-way alternation 0.59 s against 0.08 s, an And of 40 of them 19.7 s against 1.1 s.
## Not confirmed / notes
Random searches (scratch rv/2: f1 regex/glob, f2+f4 HTTP writes and queries, f3 half-built sparse sets, copies, aborted writes) found nothing else. Review finished.
