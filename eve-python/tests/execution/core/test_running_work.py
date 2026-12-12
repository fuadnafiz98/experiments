"""Port of ``execution/core/running-work.test.ts``."""

from eve_python.execution.core.running_work import read_running_work, write_running_work

CALL = {"callId": "call_1"}
TASK = {"taskId": "task_1"}


def test_keeps_the_calls_when_it_writes_the_tasks_and_the_tasks_when_it_writes_the_calls() -> None:
    with_calls = write_running_work({"app.counter": 1}, calls=[CALL])
    with_both = write_running_work(with_calls, tasks=[TASK])
    assert read_running_work(with_both) == {"calls": [CALL], "tasks": [TASK]}

    replaced = write_running_work(with_both, calls=[{"callId": "call_2"}])
    assert read_running_work(replaced) == {"calls": [{"callId": "call_2"}], "tasks": [TASK]}
    assert replaced is not None
    assert replaced["app.counter"] == 1


def test_clears_one_part_without_the_other_and_drops_the_record_once_both_are_empty() -> None:
    both = write_running_work(None, calls=[CALL], tasks=[TASK])

    tasks_only = write_running_work(both, calls=[])
    assert tasks_only == {"eve.work": {"version": 1, "tasks": [TASK]}}

    assert write_running_work(tasks_only, tasks=[]) is None
    assert write_running_work({"app.counter": 1, **tasks_only}, tasks=[]) == {"app.counter": 1}
