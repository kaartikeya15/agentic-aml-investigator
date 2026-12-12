"""`make worker`: run queued cases, interactive ones first (spec 12).

Cases a stopped worker left running are queued again and resume from their checkpoint.
A case is only taken while the model servers answer, so one that is still loading
doesn't turn a case into a string of failed calls.
"""

import argparse
import asyncio
import logging
import urllib.request

from aml_agents.data.common import load_yaml
from aml_agents.runner import CONFIG, Runner, open_runner

IDLE_S = 1.0
log = logging.getLogger("aml_agents.worker")


def model_ready() -> bool:
    """Whether every model server answers. llama.cpp says 503 while loading."""
    roles = load_yaml(CONFIG / "models.yaml")["roles"].values()
    for base_url in {r["base_url"] for r in roles}:
        try:
            with urllib.request.urlopen(f"{base_url}/models", timeout=5):
                pass
        except OSError:
            return False
    return True


async def work(runner: Runner, slot: int) -> None:
    waiting = False
    while True:
        if not await asyncio.to_thread(model_ready):
            if not waiting:
                log.info("slot %d: waiting for the model server", slot)
            waiting = True
            await asyncio.sleep(5)
            continue
        waiting = False
        job = await asyncio.to_thread(runner.store.claim)
        if job is None:
            await asyncio.sleep(IDLE_S)
            continue
        log.info("slot %d: %s (%s)", slot, job["case_id"], job["priority"])
        try:
            await runner.run(job["case_id"], job["alert_id"], job["priority"])
        except Exception:  # the runner has marked the case as an error
            log.exception("case %s failed", job["case_id"])


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--concurrency",
        type=int,
        default=1,
        help="cases at a time; each already makes up to three calls in parallel",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    async with open_runner() as runner:
        resumed = await asyncio.to_thread(runner.store.requeue_running)
        if resumed:
            log.info("resuming %s", ", ".join(resumed))
        log.info("waiting for cases")
        await asyncio.gather(*(work(runner, i) for i in range(args.concurrency)))


if __name__ == "__main__":
    asyncio.run(main())
