# Plumbing

How the Document Deliverables System's components read the client's system: their mail, their case files, their library and the request's own row
on their seat. `coordinator/finish.py` and the agents' tool ask plumbing, and plumbing asks the seat through one door, `Seat.call(op, ...)`. Every call, what it takes and what it answers is in the table at the top
of `plumbing/__init__.py`.

The calls that change something are marked `ONCE` in that table, and each is asked from one module only: the matter is set
by `matter_file/files.py`, files are saved by `delivery/save.py`, the reply and the endings are `delivery/reply.py`'s, both for
`coordinator/finish.py`. Nothing in `operator/document_deliverables`, tests apart, imports `document_deliverables.support` or a pack.

## The modules

| Module                      | Its one job                                                                                  |
| --------------------------- | -------------------------------------------------------------------------------------------- |
| `plumbing/__init__.py`      | the contract: the calls, the shared shapes, the error codes and where things lie. No logic.  |
| `plumbing/firm.py`          | what the firm's settings say, and what they let one request cost                             |
| `seat/door.py`              | one call to the seat, with its tries                                                         |
| `seat/ops.py`               | each call in the table as a plain function                                                   |
| `seat/reads.py`             | the reads that are more than one command                                                     |
| `seat/scripts.py`           | the programs the seat's calls run                                                            |
| `coordinator/thread.py`     | the conversation and its files laid out, and new mail counted                                |
| `coordinator/take.py`       | a new request, or a scheduled run, made into a record                                        |
| `coordinator/ready_made.py` | a program named in the settings started, one at a time, looked at, and asked to judge a save |
| `matter_file/files.py`      | the matter found and set, its files listed and fetched, and their pages as text              |

The agents' own command, `tool.py`, sits one folder up. It saves nothing on the client's file and sends nothing.

## The rules

1. No kind of document, legal term or firm is named anywhere: not in code, settings, tests or this page.
2. Nothing here decides to save, reply or end a request. `tests/plumbing/test_contract.py` fails if a call that does is
   asked from any module but its own.
3. A read may be asked again. A write is asked once; after a lost answer, look whether it happened.
4. The first copy of a file fetched is on record before anyone can work from it. The finish
   goes by its sha256, so that work made from an older copy never goes over the client's newer words.
5. A request taken here is finished here, whichever way the switch moves since.
6. A module is at most 300 lines, and the whole of `operator/document_deliverables`, tests apart, at most the total in
   `tests/plumbing/test_size.py`, never raised.

## Testing against it

`tests/plumbing/fake_seat.py` is an invented firm behind the same door. It records every call and keeps the promises the
real seat keeps. `tests/test_eight.py` and `tests/test_finish.py` run a request from its claim to its one reply over it.
`killed_everywhere` runs a function through a death at every call it makes and fails if a request was replied to, or a
file saved, twice.
