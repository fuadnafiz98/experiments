# verify-service-b

- Read the A184 to A366 rows, the engineer result and the ten pages (fetched again, no byte differs from the recheck copies). Probe scripts next.
- v1.py: A184 to A302 service rows and both encryption additions probed, all as the map says; roadmap query rows next.
- v2.py: about 100 roadmap rows probed; open: SDK poll_copy_from 404, smartcn segmentation, encryption in the PATCH answer.
- v3.py: SDK poll works; smartcn and kuromoji miss parts of compounds (A246, A247 to partial). Last: 429, named keys, replay.
