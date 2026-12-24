# Plumbing

How the eight components read the client's system on the standalone route: their mail, their case files, their library
and the request's own row on their seat. The coordinator, the agents' tool and the route ask plumbing, and plumbing asks
the seat through one door, `Seat.call(op, ...)`. Every call, what it takes and what it answers is in the table at the top
of `__init__.py`.

Every call reads but one: `handover_matter`, which sets the request's matter. **Saving, replying and every other ending
are not here.** They are today's code in `operator/workrunner_adapters`, called by `eight/finish.py`, and they ask the
seat through their own door.

## The modules

| Module          | Its one job                                                                                 |
| --------------- | ------------------------------------------------------------------------------------------- |
| `__init__.py`   | the contract: the calls, the shared shapes, the error codes and where things lie. No logic. |
| `seat.py`       | one call to the seat, with its tries                                                        |
| `ops.py`        | each call in the table as a plain function                                                  |
| `reads.py`      | the reads that are more than one command                                                    |
| `scripts.py`    | the programs the seat's calls run, each today's own text                                    |
| `thread.py`     | the conversation and its files laid out, and new mail counted                               |
| `files.py`      | the matter found and set, its files listed and fetched, and their pages as text             |
| `library.py`    | the firm's own papers, rules and wording, the User Profile and SMD's notes, laid out        |
| `cost.py`       | the spend set aside, settled and left                                                       |
| `take.py`       | a new request made into a record                                                            |
| `ready_made.py` | a program named in the settings started, one at a time, and looked at                       |

The agents' own command, `tool.py`, sits one folder up. It saves nothing on the client's file and sends nothing.

## The rules

1. No kind of document, legal term or firm is named anywhere: not in code, settings, tests or this page.
2. Nothing here saves, replies or ends a request. `tests/plumbing/test_contract.py` fails if a call that does is added.
3. A read may be asked again. The one write is asked once; after a lost answer, look whether it was set.
4. The first copy of a file fetched is on record before anyone can work from it. The route gives its sha256 to the
   finish, so that work made from an older copy never goes over the client's newer words.
5. A request is finished on the route it was taken on, whichever way the switch moves since.
6. A module is at most 300 lines, and the whole of `operator/eight`, tests apart, at most the total in
   `tests/plumbing/test_size.py`: what it was when it shipped, never raised.

## Testing against it

`tests/plumbing/fake_seat.py` is an invented firm behind the same door. It records every call and keeps the promises the
real seat keeps. It also takes the four calls today's finish asks, so `tests/test_standalone.py` can run a request from
its claim to its one reply over it. `killed_everywhere` runs a function through a death at every call it makes and fails
if a request was replied to twice.
