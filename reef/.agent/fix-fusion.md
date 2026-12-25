# fix-fusion log
Lean and the ranking code agree on 9000 cases: 1500 each of formula pages, vector pages, heap pages, batched pages, exact fusions, rounded fusions
Rounding, not the ID, decided between equal scores in 4 of 1500 rounded fusions
Smallest: legs=[[15, 8, 23, 4, 5, 9, 3, 17, 22, 14, 0, 13, 19, 10, 20, 6, 18, 1], [8, 4, 23, 22, 3, 9, 20, 0, 10, 6, 17, 13]] constant=1 weights=[1, 1]

real	0m9.457s
user	0m5.347s
sys	0m0.382s
E             At index 0 diff: (0, 1.3010426069826053e-18) != (1, 1.3010426069826053e-18)
E             Use -v to get more diff

tests/test_fusion_order.py:61: AssertionError
=========================== short test summary info ============================
FAILED tests/test_fusion_order.py::test_equal_scores_from_other_ranks_are_in_the_order_of_the_ids
FAILED tests/test_fusion_order.py::test_ranks_order_scores_that_round_to_the_same_float
FAILED tests/test_fusion_order.py::test_random_fusions_have_the_exact_order_and_the_rounded_scores[0]
FAILED tests/test_fusion_order.py::test_random_fusions_have_the_exact_order_and_the_rounded_scores[1]
FAILED tests/test_fusion_order.py::test_random_fusions_have_the_exact_order_and_the_rounded_scores[2]
FAILED tests/test_fusion_order.py::test_random_fusions_have_the_exact_order_and_the_rounded_scores[3]
6 failed in 0.06s
......                                                                   [100%]
6 passed in 0.18s
lean ok
Lean and the ranking code agree on 9000 cases: 1500 each of formula pages, vector pages, heap pages, batched pages, exact fusions, rounded fusions
rc=0
Lean and the ranking code agree on 30000 cases: 5000 each of formula pages, vector pages, heap pages, batched pages, exact fusions, rounded fusions
rc=0
207 contract cases passed
{"count":{"p(50)":6.180304,"p(95)":11.4249953,"p(99)":15.735013619999988,"count":163,"errors":0},"ann":{"count":162,"p(50)":8.4959935,"p(95)":13.595076199999998,"p(99)":18.053627549999995,"errors":0},"bm25":{"p(95)":22.57409055,"p(99)":44.24805849999974,"count":162,"p(50)":12.9856825,"errors":0},"metadata":{"p(50)":4.287942,"p(95)":9.713450299999995,"p(99)":15.74823198999995,"count":162,"errors":0},"mixed":{"p(50)":7.359447,"p(95)":17.929633,"p(99)":26.091569959999944,"count":649,"errors":0},"dropped":0}
run 0: valid
.............................................................. [  9%]
........................................................................ [ 20%]
........................................................................ [ 31%]
........................................................................ [ 41%]
........................................................................ [ 52%]
........................................................................ [ 63%]
........................................................................ [ 74%]
........................................................................ [ 85%]
........................................................................ [ 96%]
..........................                                               [100%]
664 passed, 10 subtests passed in 303.28s (0:05:03)
done; report handed back
