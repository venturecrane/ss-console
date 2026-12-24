# Plumbing

The only code that touches the client's system: their mail, their case files, their library and the request's own row
on their seat. Everything above it (the coordinator, the agents, the finish) asks plumbing, and plumbing asks the seat
through one door, `Seat.call(op, ...)`. Every call, what it takes, what it answers and what keeps it from happening
twice is in the table at the top of `__init__.py`.

## The modules

| Module          | Its one job                                                                                 |
| --------------- | ------------------------------------------------------------------------------------------- |
| `__init__.py`   | the contract: the calls, the shared shapes, the error codes and where things lie. No logic. |
| `seat.py`       | one call to the seat, with its tries                                                        |
| `ops.py`        | each call in the table as a plain function                                                  |
| `reads.py`      | the reads that are more than one command                                                    |
| `scripts.py`    | the programs the seat's calls run                                                           |
| `upload.py`     | a new file, a new version or a large file sent, and read back                               |
| `folders.py`    | the folder a file goes into, found or made once                                             |
| `check.py`      | everything looked at before the first send                                                  |
| `save.py`       | each finished file saved once, its receipt written first                                    |
| `since.py`      | whether the request is still ours, and whether anybody has answered or written since        |
| `reply.py`      | the one reply, the quiet endings, a stated preference kept                                  |
| `strip.py`      | hidden data taken out of a file, and a stop on a Social Security number                     |
| `thread.py`     | the conversation and its files laid out, and new mail counted                               |
| `files.py`      | the matter's files listed and fetched, and their pages as text                              |
| `library.py`    | the firm's own papers, rules and wording, and SMD's notes, laid out                         |
| `cost.py`       | the spend set aside, settled and left                                                       |
| `take.py`       | a new request made into a record                                                            |
| `ready_made.py` | a program named in the settings started, looked at and accepted                             |

The agents' own command, `tool.py`, sits one folder up and only reads.

## The rules

1. No kind of document, legal term or firm is named anywhere: not in code, settings, tests or this page.
2. A write is asked once, and its receipt is on disk before it is sent. After a lost answer, look (folder, name and
   sha256); never send again because the answer did not come.
3. A read may be asked again.
4. The reply and the close are the seat's to do once. A saved file is ours to do once: the seat does not check.
5. Settle the folder before the save. A save that names no folder is refused, and a folder made twice is two.
6. Nothing ends quietly after a file was saved.
7. A row with the old code's receipts (`finish/` in its home) is never saved by this code.
8. A module is at most 300 lines and the whole of `operator/eight`, tests apart, at most 3,000
   (`tests/plumbing/test_size.py`).

## Testing against it

`tests/plumbing/fake_seat.py` is an invented firm behind the same door. It records every call, keeps the promises the
real seat keeps and doubles what the real one would double. `killed_everywhere` runs a function through a death at
every call it makes and fails if anything that must happen once happened twice.
