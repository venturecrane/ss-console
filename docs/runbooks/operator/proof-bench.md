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

Every run of the bench is a rehearsal: it sets `OPS_REHEARSAL_CASE`, and every live reader of the control refuses to
start. The one exception is `--class read --paid --account <whose>` with `--reasoner` given. It is refused when the
account is `client-key`, or when a metered key is in the environment. A `read` case without all of that is `void`.

## Add a case

A case is one folder, named with the case's id. The formats are at the top of `operator/bench/case.py` (`case.json`,
`mail.json`) and `operator/bench/ports.py` (`matter.json`, `reads.json`); `operator/bench/fixtures/two-emails/` is a
whole one.

1. Name the slot in `case.json`. The slot says what every case of it must expect; a softer case is refused.
2. Put a past run's finished files in `stub/` and the accepted version in `key/`, each with its sha256. A draft or
   read case whose stub holds the key's bytes is refused, because it would be marked against itself. Never use the
   Operator's own output as the key.
3. Run it. `void no_saved_answer:<step>:<ask id>` names an answer the case must save.

Real cases of documents are not written by hand: see the next section.

**A real case holds client material and never goes in this repo.** `operator/bench/fixtures/` holds invented names,
dates and ids only.

## Fill the document slots from past requests

This is done **on the firm's ops workspace, by its `ops` user**. The cases stay there, under `~/bench`. The commands
print row codes, slots, dates, counts, file types and sha256s, and never a name, a subject or any text. A folder whose
name is not a row code is told by a hash.

Set up the shell once, as `ops-machine/bin/ops-control` does, without its secrets:

```bash
cd ~/dev/ss-console/operator
export PYTHONPATH="$PWD:$PWD/runners/jobs"
PY=runners/jobs/.venv/bin/python
```

1. See which rows there are. The older route's are in `~/workrunner`, the control's in `~/workrunner/control/homes`.

   ```bash
   $PY -m bench list ~/workrunner --out ~/bench
   $PY -m bench list ~/workrunner/control/homes --out ~/bench
   ```

   Each line is `ROW <row> <route> delivered <date>|open - files=<n> types=<type>:<n> case=yes|no slot=<slot>|-`.

2. Read the row's task on the workspace, decide which slot it fills, and say so. The tool never guesses a kind.

   ```bash
   $PY -m bench classify <row> <slot> --out ~/bench
   ```

3. Save it. The slot is the one classified unless `--slot <slot>` is given.

   ```bash
   $PY -m bench save ~/workrunner/control/homes/<row> --out ~/bench
   $PY -m bench save ~/workrunner/<row> --mail mail.json --profile profile.json --starting library/<kind>/examples/<file> --out ~/bench
   ```

   A result found wrong goes in one of the known-bad slots, delivered or not. `--property` names the Checklist
   property that must catch it. Without it, anything that stops the result counts as a catch.

   ```bash
   $PY -m bench save <row home> --slot <known-bad slot> --known-bad <why_code> --property <property id> --out ~/bench
   ```

4. Run it at no cost.

   ```bash
   $PY -m bench run --class control --cases-dir ~/bench
   $PY -m bench run --class control --cases-dir ~/bench --case <case id>
   ```

**What a row is read from.** An older route's delivered row has no `result.json`: its files are the entries of
`finish/finish-filed.json`, their bytes the one file in `checked/<sha256>/`, its reply `message` in
`finish/record-sent.json`. Those two records are kept with the case under `key/`. `kinds=` in the list is the Library
folders the row's lead asked for: a help in choosing the slot, never the choice. A row listed as `job` is the older job
frame's and is refused (`a_job_row_is_not_a_document_request`).

**What the older route's rows lack.** Delivery deletes a row's request and the rules it was served, and that route never
recorded which paper a document began as. The `SAVED` line names what is missing in `gaps=`, and the case is
`void case_lacks:<gaps>` until it is saved again with it. Remove the case's folder first.

| Gap                               | What fills it                                                                                       |
| --------------------------------- | --------------------------------------------------------------------------------------------------- |
| `request_text`                    | `--mail`: `{"request": {"sender", "received_at", "subject", "text"}, "thread": [...]}`              |
| `profile_lines`                   | `--profile`: the lines as `inputs/profile.json` holds them. Give `[]` only when none were served    |
| `starting_example`                | `--starting`: the paper on the row's own shelf. Not needed when the shelf holds one                 |
| `matter_listing`, `folder_path`   | Nothing by hand: the row did not keep where the matter's files are, or the filing made a new folder |
| `reply_names_a_file_filed_before` | Nothing by hand: the reply names a file that an earlier finish filed                                |
| `revised_file`, `library_shelf`   | Nothing by hand: the replaced file was not kept, or several kinds were laid and none is the slot's  |
| `revised_file_listing`            | Nothing by hand: the replaced file is not in the row's listing                                      |

A workspace with no `control` settings of its own is refused with `no_settings`. Give `--settings <file>`, holding the
`pack`, `checker`, `supervisor` and `limits` of a `control` object in `ops-machine/workspaces.json`.

**What a document case proves.** `control` puts the saved result through the control's Checklist and Supervisor on the
answers saved with it. A pass means the control would let that delivered result out, or, for a known-bad one, that a
reader catches it. It says nothing of how well the control drafts that kind.

| Reason                                     | What it means                                                               |
| ------------------------------------------ | --------------------------------------------------------------------------- |
| `no_saved_answer:<step>:<ask id>`          | The readers never answered this question for the case: it needs a paid read |
| `no_saved_read:<call>`                     | The check wanted something of the matter that the row did not keep          |
| `send_back:<property>:<reader>`            | The control would have sent a delivered result back                         |
| `caught_by:<readers>;missed_by:<readers>`  | On a known-bad case: who found it wrong and who did not                     |
| `missed_by:checklist,supervisor`           | A known-bad result passed both: a `fail`                                    |
| `a_reader_never_finished`, `could_not_run` | Nothing was proven                                                          |

**The paid read.** A case with no saved answers, which is every case of the older route, needs one. It is paid, so it is
run only with the Captain's yes, and never on the client's key. Its answers are kept in the case, so later runs cost
nothing, and a read that was cut short pays only for the rest.

```bash
$PY -m bench run --class read --paid --account <whose> --reasoner <module>:<name> --cases-dir ~/bench --case <case id>
```

`--account` is the caller's word. The bench refuses the client's key by that name and in its own environment, but it
cannot see which account a launcher it starts falls back to.

**How long a case is kept.** The workspace removes a delivered row 30 days after its delivery (`bin/ops-sweep`). A case
is outside that sweep: it says when its row was delivered (`delivered_at`) and saved (`saved_at`), and stays until
somebody removes its folder.

## When the control or the bench changes

`operator/bench/tests/` holds small wrong controls that the bench must fail. When a real case passes that should have
failed, add the wrong control that shows it there first.
