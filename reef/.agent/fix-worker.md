# fix-worker
- Reproduced (3) and (4) with tests/test_failed_builds.py on the unchanged code: 7 failures.
- Fixed worker.py and builder.py; model has failures/Attempts/Faults, Lost replaced by Fails and GivesUp; next: transcription in refine_worker_builder.py, TLC, README
- TLC 6 of 6, comparison 200 traces, tests pass; README done
- import alias for ruff; final checks run
