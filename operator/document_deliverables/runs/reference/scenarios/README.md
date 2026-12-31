# The scenario table

Each row is one made-up task and the ending it must reach. The rows were written
before the runner, so the runner is built to them, not the other way round.
Nothing in a row is real: the kinds of work, the inputs, the people and the
systems are all invented.

## Reading a row

- `id` and `title`: the row's name and what it shows, in plain words.
- `kind`: one of four made-up kinds of work (`REFERENCE_KINDS` in `schema.py`).
  `KIND_SKETCHES` says what each kind's declaration must hold: its steps, which
  are paid, which ask a question, which file or send something.
- `inputs`, `level`, `reply_to`: what the task was asked, the level its routine
  runs at (surfaces, prepares, handles), and who hears back. `reply_to` empty
  means a scheduled task: nobody hears anything.
- `cost_cap_micros`, `allowance_micros`: the limits, in millionths of a dollar,
  when the row cares about cost. Every made-up model call costs
  `STANDIN_CALL_MICROS`.
- `world`: how the stand-ins start: the library's examples, the records in the
  client's system, and whether the outside receiver can look a send up, raises
  after applying, or reads back wrong.
- `companions`: other tasks running at the same time.
- `script`: what the harness does to the world, in order: the client answers,
  the approver approves or refuses, the helper clears or steps in, the clock
  moves, the runner is killed, stopped, drained or restarted on a new version,
  the kind is removed, the task is re-run, a record appears, a raw signal
  arrives, or a store write fails once. Each happens when the runner is quiet
  unless its `when` says otherwise (see D19 in `schema.py`).
- `expect`: the ending. The state and its reason code, the exact list of
  events the task records, the responses sent (which one, and the question or
  reason code, never the words), each outside act with how many times it was
  applied and its final state, paid calls per step, the obstacles (step and
  stop code), whether a helper stepped in, the spend range, and where a row
  asks for it the final inputs or the generation.
- `kill_matrix`: when true, the row is also run once with a kill at every crash
  point it reaches, and must end the same way with no response sent twice and
  no act applied twice. `kill_skip` names any point left out, and why is in the
  title.

## The rules the table keeps

The words a builder implements are in `schema.py`: the eight states, the event
names, the stop and reason codes, the crash points, the scripted inputs. The
choices the plan left open are listed at the top of `schema.py` as "DECISIONS
THE TABLE MAKES". `tests/test_scenario_table.py` checks every row against
those lists and checks that every example, risk and listed case of the plan has
a row; it runs today with no runner.

The rows are split by who makes them pass: `lead_rows.py`, `a_rows.py`,
`b_rows.py`, `c_rows.py`.
