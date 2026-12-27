# recheck-service-a
A1-A38 probed (scratch g1.py): statuses unchanged.
A39-A81 probed (g2.py, g2b.py): statuses unchanged so far; 422 for an unknown filter operator is a candidate new row.
A82-A131 mostly probed (g3.py). Next: g4 guarantees, permissions, encryption.
A130-A162 probed (g4.py). Next: encryption, throughput, recall, 5M delete.
A163-A183 probed (g4b.py). Next: g5 throughput, recall, 5M delete, SDK retries, new rows.
Throughput, recall, warm probed (g5, g6). Last: g7 (5M delete, read-only delete, SDK example).
All A1-A183 done; results returned as structured output.
