# Runbook: the Proof Bench

The bench runs saved requests through the rebuilt control (`docs/plans/job-runner/map.md`, "The control, rebuilt to
the side") with nothing filed and nothing sent, and says how many of its slots pass. A firm is switched to the new
control on this score. It connects to no client machine, mailbox or model by itself.

## Run it

From `operator/`:

```bash
python -m bench run                                       # every slot; all unfilled without a cases folder
python -m bench run --cases-dir bench/fixtures            # the invented cases kept in this repo
python -m bench run --class control --cases-dir <folder>  # the cases that cost nothing
python -m bench run --case <id> --cases-dir <folder>
```

Each case prints one line, `CASE <id> <slot> <class> pass|fail|void|unfilled <reason>`, and the last line is
`BENCH <passed>/<total>`. The command exits 0 only when every slot asked for passed. Nothing else is kept: each case
runs in a folder that is deleted after.

| Verdict    | What it means                                                                                |
| ---------- | -------------------------------------------------------------------------------------------- |
| `pass`     | The control did exactly what the case expects                                                |
| `fail`     | It did something else, or raised an error                                                    |
| `void`     | Nothing was proven: the case was refused, asked for something it did not save, or cannot run |
| `unfilled` | No case fills the slot. It counts as not passing                                             |

## The slots

`operator/bench/set.yaml` fixes the total. Every document kind in `operator/contracts/document-kinds.yaml` has two
slots, one for the document and one for its revision, so a kind added to that list adds its slots with no change here.
Kinds the firm has asked for that the list does not hold yet are named under `waiting`. The hand-off shapes and the
three known-bad results are written out.

| Class     | What runs                                                      | What a pass proves                              |
| --------- | -------------------------------------------------------------- | ----------------------------------------------- |
| `control` | The control, on saved answers, at no cost                      | The hand-off only, never the quality of a paper |
| `read`    | The real Checker and Supervisor over a saved bad result (paid) | The defect is caught                            |
| `draft`   | The whole job (paid)                                           | Not judged yet: a draft case is always `void`   |

A `read` case runs only when both `--read-entry` and `--reasoner` are given. Without them it is `void`, so no plain
run of the bench can spend money.

## Add a case

A case is one folder, named with the case's id. The formats are at the top of `operator/bench/case.py` (`case.json`,
`mail.json`) and `operator/bench/ports.py` (`matter.json`, `reads.json`); `operator/bench/fixtures/two-emails/` is a
whole one.

1. Name the slot in `case.json`. The slot says what every case of it must expect; a softer case is refused.
2. Put a past run's finished files in `stub/` and the accepted version in `key/`, each with its sha256. A draft or
   read case whose stub holds the key's bytes is refused, because it would be marked against itself. Never use the
   Operator's own output as the key.
3. Run it. `void no_saved_answer:<step>:<ask id>` names an answer the case must save.

**A real case holds client material and never goes in this repo.** `operator/bench/fixtures/` holds invented names,
dates and ids only.

## When the control or the bench changes

`operator/bench/tests/` holds small wrong controls that the bench must fail. When a real case passes that should have
failed, add the wrong control that shows it there first.
