"""Drive the spike turn across two processes.

    python -m spike.run start            # runs until the turn parks on approval
    python -m spike.run approve <run_id> # fresh process: resume and finish
"""

import asyncio
import sys

from vercel.workflow import get_run, start
from vercel.workflow._internal.world import get_world

from spike.agent_turn import CALLS, Approval, turn


async def main() -> None:
    try:
        if sys.argv[1] == "start":
            run = await start(turn, "s1", "delete task t1")
            print("run", run.run_id)
            for _ in range(100):
                await asyncio.sleep(0.1)
                if "model" in CALLS:
                    break
            await asyncio.sleep(1)
            print("status:", await run.status(), "| steps run in this process:", CALLS)
        else:
            await Approval(approved=True).resume("s1:approve")
            run = get_run(sys.argv[2])
            print("result:", await run.return_value())
            print("steps run in this process:", CALLS)
    finally:
        await get_world().aclose()


asyncio.run(main())
