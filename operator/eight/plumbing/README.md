# Plumbing

How the eight components read the client's system on the standalone route: their mail, their case files, their library
and the request's own row on their seat. The coordinator, the agents' tool and the route ask plumbing, and plumbing asks
the seat through one door, `Seat.call(op, ...)`. Every call, what it takes and what it answers is in the table at the top
of `__init__.py`.

The calls that change something are marked `ONCE` in that table, and each is asked from one module only: the matter is set
by `files.py`, files are saved by `eight/save.py`, the reply and the endings are `eight/reply.py`'s. Those two are used by
`eight/finish_new.py`, which **no request is sent to yet**: a live request is still saved and replied to by today's code
in `operator/workrunner_adapters`, called by `eight/finish.py`, which asks the seat through its own door.

## The modules

| Module          | Its one job                                                                                  |
| --------------- | -------------------------------------------------------------------------------------------- |
| `__init__.py`   | the contract: the calls, the shared shapes, the error codes and where things lie. No logic.  |
| `seat.py`       | one call to the seat, with its tries                                                         |
| `ops.py`        | each call in the table as a plain function                                                   |
| `reads.py`      | the reads that are more than one command                                                     |
| `scripts.py`    | the programs the seat's calls run, today's own text but for one                              |
| `thread.py`     | the conversation and its files laid out, and new mail counted                                |
| `files.py`      | the matter found and set, its files listed and fetched, and their pages as text              |
| `library.py`    | the firm's own papers, rules and wording, the User Profile and SMD's notes, laid out         |
| `cost.py`       | the spend set aside, settled and left                                                        |
| `take.py`       | a new request made into a record                                                             |
| `ready_made.py` | a program named in the settings started, one at a time, looked at, and asked to judge a save |

The agents' own command, `tool.py`, sits one folder up. It saves nothing on the client's file and sends nothing.

## The rules

1. No kind of document, legal term or firm is named anywhere: not in code, settings, tests or this page.
2. Nothing here decides to save, reply or end a request. `tests/plumbing/test_contract.py` fails if a call that does is
   asked from any module but its own.
3. A read may be asked again. A write is asked once; after a lost answer, look whether it happened.
4. The first copy of a file fetched is on record before anyone can work from it. The route gives its sha256 to the
   finish, so that work made from an older copy never goes over the client's newer words.
5. A request is finished on the route it was taken on, whichever way the switch moves since.
6. A module is at most 300 lines, and the whole of `operator/eight`, tests apart, at most the total in
   `tests/plumbing/test_size.py`, never raised.

## Testing against it

`tests/plumbing/fake_seat.py` is an invented firm behind the same door. It records every call and keeps the promises the
real seat keeps. `tests/test_standalone.py` and `tests/test_finish_new.py` run a request from its claim to its one reply
over it. `killed_everywhere` runs a function through a death at every call it makes and fails if a request was replied to,
or a file saved, twice.
