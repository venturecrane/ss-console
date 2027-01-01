# msgraph dead letters: what they are, when you are paged, how to replay

**Status:** current, checked against the code 2026-12-16.

The overlay's `shared/msgraph_poller.py` never drops inbound mail silently. When
the gateway does not take an email, the poller HOLDS its cursor and tries it
again every cycle; a held cursor still delivers new mail. Trying again is safe:
the gateway answers `duplicate` for an email it already admitted, whoever sent
it, and the poller counts that as taken.

| What you get                                                                                         | What it means                                                                                                                                                                                                                                                                                                                                             | What happens next                                                                                                                           |
| ---------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| An email `NO REPLY after Nm` whose text says **The Operator has not confirmed taking this email in** | One email per outage with the count and the ids, repeated at most once an hour while it lasts. Sent 5 minutes after the first email was held, counted from the gateway's first answer after a boot and never later than 20 minutes. The gateway is down, frozen or refusing it. Mail it has already admitted never causes this, so a long queue does not. | It keeps trying, and delivers it when it can. Check the gateway. If you answer the person by hand first, mark the email as handled (below). |
| The same email saying **set aside and will not be tried again**                                      | Set aside for good. The reason is in the text. The payload is at `/opt/data/msgraph/dead-letter/<id>.json` and the cursor has moved on.                                                                                                                                                                                                                   | Nothing, until a person acts. Read the reason, then see "Before you replay".                                                                |

Reasons an email is set aside:

- `forward returned HTTP ...`: the gateway ANSWERED it with a refusal in 5 cycles
  in which another email got through. No answer at all (a timeout, a refused
  connection) never counts towards this, so an outage or a freeze sets nothing
  aside.
- `held by an earlier version`: an image older than 2026-12-16 was holding it and
  it is over 30 minutes old, so nobody can say what was done about it by hand.
  Only at that version's first start; a later outage of any length sets nothing
  aside.
- `left the mailbox before the Operator took it in`: it was moved or deleted while
  held. There is no payload; find it in the mailbox.

A held email that has been answered since, has a task, or that the NO REPLY check
already owns is counted as seen and never run, with no alert: nobody is waiting
on it. If the audit ledger cannot be read, the email is simply tried again.

Both go out as request cards (`shared/msgraph_held.py`), which are emailed. The
Sentry messages (`dead-letter written`, `inbound forwarding failing; cursor
held`) are recorded for the triage agent and are not.

## An email whose turn was cut off

The gateway runs an email it admitted but had not started when it died. It runs
knowing who sent it: the router keeps the verified sender of a colleague's email
with the request, and checks it again against the roster as it stands now
(`plugins/hermes-smd-webhook-router/recovered.py`). Anything it cannot settle
runs as a stranger's: fenced, tainted, and with nobody to reply to. One whose
turn had started is never run again, after a kill or a normal stop, because
nobody can know what the dead turn already did. At the next start
`shared/lost_turns.py` finds those and the NO REPLY check takes each within a
minute or two instead of half an hour: the workspace gets it, unless a reply or a
task is already on record.

## A turn that ended and said nothing

When an email's turn ends, the NO REPLY check takes the email a minute later if
it has no reply, no task and no handed request on record, whatever the reason: text
that a Graph seat sends to nobody, a failed tool, a model that stopped. It judges
nothing else, as at half an hour. Text dropped on a Graph seat is counted in the
Hermes log as `turn text dropped: email=... session=... chars=...`, never the
words.

## Before you replay

**A refused email may already have run.** HTTP 503 covers an email the gateway
admitted earlier whose words changed in the mailbox since. Look for its
`webhook:msgraph` session, and for a reply or a handed request, before replaying;
`--message-id` carries a fresh id and WILL run it a second time.

## Marking an email as handled

```bash
python3 -m shared.msgraph_replay --handled <graph message id, or the id in the alert>
```

The poller never runs it from then on, held or not. Nothing is sent.

One more signal, `msgraph poller: dead-letter write failed` (error), means the
volume itself refused the write — the item stays held (never dropped) and the
machine needs attention.

## Replay

On the seat (`fly ssh console -a hermes-<slug>`), as the hermes user:

```bash
python3 -m shared.msgraph_replay /opt/data/msgraph/dead-letter/<file>.json
```

The tool re-normalizes the preserved raw item, rebuilds the byte-exact signed
envelope, and POSTs it through the same fenced webhook door live mail uses —
it grants nothing the poller does not. When the adapter starts a turn
(HTTP 202 `{"status":"accepted"}`) the file is renamed `*.replayed`; on
anything else it is left in place. Exit codes: 0 accepted, 1 rejected,
dropped, or transport failure, 2 bad input.

**A 2xx is not a delivery.** The Hermes webhook adapter answers **HTTP 200
`{"status":"duplicate"}`** and starts no turn when the request id (sha256 of the
Graph message id) is already committed in its durable admission ledger: the
poller, or an earlier attempt whose answer was lost, delivered it. That does not
expire, so replaying again changes nothing. Find that delivery's
`webhook:msgraph` session; if the Operator must answer again, re-wake it (below).
A duplicate, or a 200 `{"status":"ignored"}` filter drop, exits 1 and leaves the
file.

**Confirm a new session row before calling it recovered.** Exit 0 means the
adapter queued a turn, not that the turn ran. Check the seat's Hermes session
store for a new session with chat id `webhook:msgraph:<request id>` started
at the replay time. No new row means the message has still not reached the
agent: leave the incident open.

## Re-waking the Operator on an email it already answered

```bash
python3 -m shared.msgraph_replay --message-id <graph message id>
```

ADR 0102: once a capability the seat lacked has shipped, this has the Operator
answer the original request again, through the same fenced door. A re-wake
signs a fresh re-wake id into the envelope (`smd_rewake`); `event_id` and the
message itself keep the original Graph id, so the reply threads to the
client's own email. The webhook router keys its replay guard on
`<message id>:rewake:<re-wake id>`, so a re-wake is a new event while a second
copy of the same email is still dropped.

**Exit 0 means a turn started.** After the adapter's 2xx the tool waits up to
three minutes for the router's outcome journal
(`/opt/data/smd/rewake-outcomes/<re-wake id>.json`): `turn_started` exits 0
and names the session; `refused` exits 1 with the router's reason; a delivery
the router dispatched but no turn picked up, or no journal entry at all,
exits 1 and says which.

## After every incident

1. **Resolve the Sentry issue** for the constant message you were paged on.
   The captures use constant messages so events group — an unresolved issue
   swallows the NEXT incident's page (alert rules notify on first-seen /
   regression). Resolving is what re-arms the page.
2. Dead-letter files carry **full client mail bodies**. They get mailbox-grade
   handling: never copy contents into transcripts, tickets, or logs; delete
   the `*.replayed` file once the replay is confirmed by the new session row
   above and in the audit feed.

## Sources

- `operator/hermes-smd-overlay/shared/msgraph_poller.py` (hold, poison, dead
  letter), `shared/msgraph_held.py` (alerts, what is never run),
  `shared/lost_turns.py` and `shared/msgraph_replay.py` (the replay tool); tests
  `tests/test_msgraph_poller.py`, `tests/test_held_mail.py`,
  `tests/test_msgraph_replay.py`, and `tests_e2e/test_email_exactly_once.py`
  (a real gateway, frozen and killed)
- `shared/rewake_outcome.py` (the re-wake marker and outcome journal) and
  `plugins/hermes-smd-webhook-router/__init__.py` (the replay guard); test
  `tests/test_rewake_replay_guard.py`
- Hermes `gateway/platforms/webhook.py` at the pin in `operator/templates/Dockerfile`
  (the `{"status":"duplicate"}` answer)
