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

Each case prints one line, `CASE <id> <slot> <class> pass|partial|fail|void|unfilled <reason>`, and the last line is
`BENCH <passed>/<total>`. The command exits 0 only when every slot asked for passed. Nothing else is kept: each case
runs in a folder that is deleted after.

| Verdict    | What it means                                                                                |
| ---------- | -------------------------------------------------------------------------------------------- |
| `pass`     | The control did exactly what the case expects                                                |
| `partial`  | A past document passed every check that could be run, and some could not be. Not a pass      |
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

**What the older route's rows lack, and where it is read from.** Delivery deletes a row's request and thread, and that
route never recorded which paper a document began as. `save` reads again what the workspace still keeps. `sources` in
the case's `case.json` says where each came from, and `gaps=` on the `SAVED` line names what is still missing.

| Input             | Where it is read from                                                                                                                                                                                                         | When it is a gap                                                                            |
| ----------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| Request text      | The session of the row's lead, which was shown `inputs/request/request.txt` and `thread.txt`: its id in `~/state/monitor/lead-<conversation>/sid`, its file under `~/.claude/projects/`. Taken only when both were read whole | `request_text`: neither the session nor `--mail` gives it                                   |
| Profile lines     | The row's own `library/<kind>/rules.txt`, each kind's own rules. A row laid no rules has no lines, which is a fact                                                                                                            | `profile_lines`: a `rules.txt` that says the rules could not all be read                    |
| Library shelf     | The slot's kind, or everything the row was laid when it has no papers of that name                                                                                                                                            | Never                                                                                       |
| Starting example  | The one paper laid. None laid means it began from no example, which is a fact                                                                                                                                                 | `starting_example`: several were laid and nothing recorded which. `--starting` says it      |
| Folder            | The matter's listing. A folder the filing made is on no listing, so it is known by its id alone                                                                                                                               | `folder_path`: the filing recorded no folder at all                                         |
| Matter, revisions | The row's listing and the files its lead opened                                                                                                                                                                               | `matter_listing`, `revised_file`, `revised_file_listing`, `reply_names_a_file_filed_before` |

**Where the way to the request stopped** stands on the `SAVED` line, `request=not_kept:<step>`:

| Step                        | What it means                                                                                             |
| --------------------------- | --------------------------------------------------------------------------------------------------------- |
| `no_sid_file`               | No lead's folder has this row: it was done by hand, or before the monitor, or its folder is gone          |
| `sid_file_but_no_session`   | The lead's session file is not under `--sessions`                                                         |
| `session_but_no_whole_read` | The session is there, and never showed both files whole, by the Read tool or by a `cat` of one file alone |

What is handed in goes first: `--mail` is `{"request": {"sender", "received_at", "subject", "text"}, "thread": [...]}`,
and `--profile` the lines as `inputs/profile.json` holds them. To save a row again with more, remove its case's folder
first.

**The request card is no source.** `~/inbox/closed-monitor-<time>-<row>.md` is written by `ops-workrunner-run`
(`hand_work_task`) and holds the row's id, its matter and why it was handed over, and none of the client's words. It also
goes before its row does: the sweep deletes an inbox note 30 days after it was written, and a row 30 days after it was
delivered.

**A gap stops only the checks that need it.** The others run. The case is then `partial`, which is not counted as a pass:

```
CASE <case id> <slot> control partial not_shown:<why>=<check>,<check>;<why>=<check>
```

`<why>` is a gap, `no_saved_read` (the check wanted something of the matter that the row did not keep) or
`no_saved_answer` (no reader ever answered that check for this case: it needs a paid read). The Supervisor judges the
whole of the work, so it is not asked of a case with any gap but `starting_example`. A `fail` with `not_shown` behind it
is still a failure: the check that failed had all it reads.

**What the older route never wrote down.** A check that sends an older row's delivered result back is run again as if
the row had kept one of the things below. When it then sends nothing back, its finding proved nothing of the document,
and the check is `not_shown` for that reason. When it still does, the case is a `fail`.

| `<why>`                        | What was never kept                                                                                                                                                                              |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `starting_example_was_guessed` | Which paper the document began as: the bench took the only one laid                                                                                                                              |
| `folder_words_of_the_thread`   | The thread's words that name the folder. With the request there, they are looked for in it                                                                                                       |
| `page_readings`                | Which filed PDF a reading belongs to, on a row with readings kept for other bytes than those filed (the filing may write a PDF anew). A page the prepared matter has read is never let by for it |
| `reply_text`                   | The reply: the row's lead wrote none, and the seat sent a sentence of its own (this is a gap)                                                                                                    |

A workspace with no `control` settings of its own is refused with `no_settings`. Give `--settings <file>`, holding the
`pack`, `checker`, `supervisor` and `limits` of a `control` object in `ops-machine/workspaces.json`.

**What a document case proves.** `control` puts the saved result through the control's Checklist and Supervisor on the
answers saved with it. A pass means the control would let that delivered result out, or, for a known-bad one, that a
reader catches it. It says nothing of how well the control drafts that kind.

| Reason                                     | What it means                                                        |
| ------------------------------------------ | -------------------------------------------------------------------- |
| `not_shown:<why>=<checks>`                 | What was not judged, and why. The rest of the line stands without it |
| `send_back:<property>:<reader>`            | The control would have sent a delivered result back                  |
| `caught_by:<readers>;missed_by:<readers>`  | On a known-bad case: who found it wrong and who did not              |
| `missed_by:checklist,supervisor`           | A known-bad result passed both: a `fail`                             |
| `missed_by:checklist;not_shown:...`        | A known-bad result passed what could be run: `void`, not a `fail`    |
| `a_reader_never_finished`, `could_not_run` | Nothing was proven                                                   |

**Why a case failed.** `why` runs code's own checks on one case again and says what each finding rested on. It prints
codes, counts, yes and no and file types, and never a name or a word of the client's, so its lines may leave the
workspace.

```bash
$PY -m bench why --case <case id> --cases-dir ~/bench
```

```
CASE <case> route=<route> request=<source> recovery=<step> starting=<source> gaps=<gaps> <counts>
CHECK <case> <property> sends_back rests_on=<why>,<why>|nothing_lacking
FINDING <case> <property> <code> times=<n> file=<n> type=<type> <facts>
```

`rests_on` with anything but `nothing_lacking` is the bench's lack and no fault of the document's. `nothing_lacking` is
a finding on what the case really holds: either the control is wrong about work a firm accepted, or the document has the
fault. The facts say which to look at. `another_finding` means the control's sentence is not in the table of
`operator/bench/why.py` (`SAID`). `recovery` is looked up again each time, while the row is still there.

**The paid read.** A case with no saved answers, which is every case of the older route, needs one. It is paid, so it is
run only with the Captain's yes, and never on the client's key. Its answers are kept in the case, so later runs cost
nothing, and a read that was cut short pays only for the rest.

```bash
$PY -m bench run --class read --paid --account <whose> --reasoner <module>:<name> --cases-dir ~/bench --case <case id>
```

`--account` is the caller's word. The bench refuses the client's key by that name and in its own environment, but it
cannot see which account a launcher it starts falls back to.

**How long a case is kept.** A case does not outlive its row. The daily sweep (`bin/ops-sweep`) removes a delivered row
30 days after its delivery, and `prune` then removes the case, whose `case.json` names the row home it came from
(`source_home`). It touches nothing else. `--dry` says what would go and removes nothing.

```bash
$PY -m bench prune --out ~/bench --rows ~/workrunner --rows ~/workrunner/control/homes --dry
$PY -m bench prune --out ~/bench --rows ~/workrunner --rows ~/workrunner/control/homes
```

Each line is `PRUNED <case>` (`WOULD_PRUNE` with `--dry`) or `KEPT <case> <why>`. `KEPT` means it could not be told
whether the row is gone, and the command then exits 1: the folder its rows lie in was not given
(`its_rows_were_not_given`) or is not there now (`its_rows_are_not_there`), its `case.json` cannot be read
(`unreadable`) or names no row (`names_no_source`), or its folder could not be deleted (`not_deleted`).

## When the control or the bench changes

`operator/bench/tests/` holds small wrong controls that the bench must fail. When a real case passes that should have
failed, add the wrong control that shows it there first.
