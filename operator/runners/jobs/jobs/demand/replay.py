"""``jobs demand-replay``: render a finished demand job's letter again, at $0,
on this code, in the firm's own finished demand's format, and stop there.

For proving a format change on a real job without filing or paying. It copies
the job folder (the original is never written), makes the same choices the job
makes before drafting (``library_pick.select``: the variant read off the file,
the signing attorney, the reference, and the firm's own finished demand from
its Document Library), and renders the letter the job already drafted
(``draft-final.md``) through ``deliver.render_demand``, the seat's own path,
format check and example gate included. No model is asked (the run has no
client: any request would raise), the seat is never opened (filing and
read-back are not run), and the letter is written to ``--out``.

``--example PATH`` names the finished demand directly, for a workspace that
holds the file and not the seat's library ledger; without it the library is
read exactly as the job reads it, and none there is ``example_needed``.

Prints one JSON object: the letter's path, and what still differs from the
firm's own demand (an empty list is the pass). Exit 0 on a letter that follows
it, 1 on a refusal or a hold (its code), 2 on a job folder it cannot read::

    jobs demand-replay JOB_DIR --inputs DIR --out DIR [--example SIGNED.docx]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any


class _NoModel:
    """A run with no model: any request is a bug in the replay, never a spend."""

    def __getattr__(self, name: str) -> Any:
        raise RuntimeError(f"demand-replay asks no model (it reached {name!r})")


class _NoSeat:
    def __getattr__(self, name: str) -> Any:
        raise RuntimeError(f"demand-replay opens no seat (it reached {name!r})")


def replay(
    job_dir: Path, inputs: str | None, out: Path, example: Path | None = None, pricing: str | None = None
) -> dict[str, Any]:
    from . import crosscheck, deliver, library_pick
    from .outcome import DemandFailed, DemandHold
    from .run import FINAL, DemandRun

    with tempfile.TemporaryDirectory(prefix="demand-replay-") as tmp:
        copy = Path(tmp) / job_dir.name
        shutil.copytree(job_dir, copy)
        run = DemandRun(
            copy,
            inputs_dir=inputs,
            pricing=pricing,
            client=_NoModel(),
            seat_factory=_NoSeat,
            log=lambda m: print(m, file=sys.stderr),
        )
        run._seat = _NoSeat()
        state = run.data / "state.json"
        if state.is_file():  # the letter is rendered again: the render mark is not this copy's
            marks = json.loads(state.read_text(encoding="utf-8"))
            marks.pop("render", None)
            state.write_text(json.dumps(marks), encoding="utf-8")
        variant = (run._json("premise.json").get("variant") or {}).get("variant")
        real = library_pick.pick_example
        if example is not None:  # the file the workspace holds, in place of the ledger's
            library_pick.pick_example = lambda _run: example  # type: ignore[assignment]
        try:
            run.firm, ref = library_pick.select(run, str(variant))
            md = (run.data / FINAL).read_text(encoding="utf-8")
            client = crosscheck.matched_client(md, run._json("facts.json"), deliver.front_keys(run.firm))
            path, _notes, _fmt = deliver.render_demand(
                run.firm, md, run.data / "replay", client, ref, example=run._example
            )
        except (DemandHold, DemandFailed) as exc:
            return {"status": "held", "reason": str(exc)[:300]}
        except deliver.FormatRefused as exc:
            return {"status": "refused", "differences": list(exc.fails)}
        finally:
            library_pick.pick_example = real  # type: ignore[assignment]
        out.mkdir(parents=True, exist_ok=True)
        dest = out / path.name
        shutil.copyfile(path, dest)
    return {"status": "rendered", "path": str(dest), "differences": []}


def cmd(args: argparse.Namespace) -> int:
    job = Path(args.job_dir)
    if not (job / "data").is_dir():
        print(json.dumps({"status": "unreadable", "reason": "no data folder in the job"}))
        return 2
    got = replay(job, args.inputs, Path(args.out), Path(args.example) if args.example else None, args.pricing)
    print(json.dumps(got, indent=2, sort_keys=True))
    return 0 if got["status"] == "rendered" else 1


def add(sub: Any) -> None:
    p = sub.add_parser(
        "demand-replay", help="render a demand job's letter again at $0 in the firm's format; files nothing"
    )
    p.add_argument("job_dir")
    p.add_argument("--inputs", default=None, help="the demand firm-inputs dir (default: the demand lane's own)")
    p.add_argument("--out", required=True, help="where the letter is written")
    p.add_argument("--example", default=None, help="the firm's finished demand, in place of the library's")
    p.add_argument("--pricing", default=None)
    p.set_defaults(fn=cmd)


__all__ = ["add", "cmd", "replay"]
