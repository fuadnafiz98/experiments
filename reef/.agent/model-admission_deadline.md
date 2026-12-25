# model-admission_deadline
- 16:15 read code, designed one TLA+ module with explicit sleep/notify, deterministic thread scheduler for refinement
- 16:30 tla/QueryAdmission*.{tla,cfg} written; mixed config (4x bigger flags) passed 755104 states; reduced configs running; writing scripts/refine_admission_deadline.py
- 16:36 refinement found a model error (a wait of 0 still releases the lock once), fixed; 300 traces pass. Next: faults, tla/QueryWatchdog.tla + scripts/refine_query_watchdog.py, READMEs
- 16:45 watchdog model + check written
- 16:42 both checks pass at 4000 traces; TLC configs pass; planting faults in scratch copy
- 16:52 12 of 12 faults caught (fault 8 first missed, check tightened); 6 of 6 spec mutations caught; writing README
- 16:55 finished: both checks pass (seed 20261225; admission also seed 7), README written
