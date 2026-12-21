"""Marks work in a Cosmic Ray session database the way Cosmic Ray's own filters do; copied next to the run, never into
the project, and run by the project's interpreter (where Cosmic Ray is installed).

    python _cosmic_ray_session.py mark SESSION.sqlite MARKS.json     # {job_id: output}: a SKIPPED result per job
    python _cosmic_ray_session.py unmark SESSION.sqlite PREFIX       # remove SKIPPED results whose output starts so

``cosmic-ray exec`` runs only work items without a result, so a marked item is not run, and unmarking it (a resumed
session with a larger budget) makes it pending again. Only Assertiva's own markers (``assertiva:``) are ever removed;
results of executed mutants and of Cosmic Ray's filters are never touched. Only the session file named is opened.
"""

import json
import sys


def main(argv):
    # Cosmic Ray belongs to the project's interpreter, which runs this file; Assertiva's own wheel neither imports this
    # module nor depends on Cosmic Ray, so its declared dependency closure holds (the v1.2.0 and v1.3.0 tag
    # self-qualifications failed on a top-level import here)
    from cosmic_ray.work_db import WorkDB, WorkResultStorage, use_db
    from cosmic_ray.work_item import WorkerOutcome, WorkResult

    command, session = argv[1], argv[2]
    with use_db(session, WorkDB.Mode.open) as db:
        if command == "mark":
            with open(argv[3], encoding="utf-8") as handle:
                marks = json.load(handle)
            by_output = {}
            for job_id, output in marks.items():
                by_output.setdefault(output, []).append(job_id)
            for output, job_ids in by_output.items():  # one transaction per reason, not one per job
                db.set_multiple_results(job_ids, WorkResult(worker_outcome=WorkerOutcome.SKIPPED, output=output))
            print(len(marks))
        elif command == "unmark":
            prefix = argv[3]
            if not prefix.startswith("assertiva:"):
                raise SystemExit("only Assertiva's own markers can be removed")
            with db._session_maker.begin() as session_:
                removed = (session_.query(WorkResultStorage)
                           .filter(WorkResultStorage.worker_outcome == WorkerOutcome.SKIPPED)
                           .filter(WorkResultStorage.output.like(prefix.replace("%", "") + "%"))
                           .delete(synchronize_session=False))
            print(removed)
        elif command == "adopt":  # copy a shard's results for the jobs it owned into this session
            with open(argv[4], encoding="utf-8") as handle:
                owned = set(json.load(handle))
            adopted = 0
            with use_db(argv[3], WorkDB.Mode.open) as shard:
                for job_id, result in shard.results:
                    if job_id in owned and not str(result.output or "").startswith("assertiva:"):
                        db.set_result(job_id, result)
                        adopted += 1
            print(adopted)
        else:
            raise SystemExit("usage: mark SESSION MARKS.json | unmark SESSION PREFIX | adopt SESSION SHARD JOBS.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
