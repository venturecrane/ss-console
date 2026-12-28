# Records orders through the firm's records vendor

The third thing a paralegal asks for when she opens a personal-injury file:
"order the records". The firm orders medical records from a records-retrieval vendor, and this
section is how the Operator does it on the one matter she named, with her
written yes before anything is ordered.

An order is a COMMITMENT: it spends the firm's money with a vendor and starts a
request to a custodian. So it happens in two turns, every time:

1. **Her request.** The Operator builds the order and sends it back to her as
   one `[act ...]` line stating the whole order. Nothing is ordered.
2. **Her yes.** She answers that line in her own words. Only then is the order
   placed, and the reply says what the vendor now shows.

Only a Named Administrator (the firm's `scope.admins`) can ask for an order and
answer the line. A request from anyone else is answered: `A records order has
to come from one of the firm's administrators; nothing was ordered.`

## The lane (read this first)

- **One matter, one order per request.** One order carries every facility she
  listed for the matter. A second matter in the same email is answered, not
  done.
- **Never read a document in the request turn.** `prepare_records_order`
  finds the signed HIPAA authorization on the matter itself. Reading a document
  into the conversation (`read_document`, an attachment read) marks the turn as
  having read outside content, and the seat then refuses to propose the order.
- **Her words decide WHAT; the record decides the VALUES.** She chooses the
  facilities, the years, the record types, and (only if she says so) the
  custodian fee and the authorization file. The client's name, Social Security
  number, date of birth and address are read by the connector from Smokeball
  and never pass through the conversation. Never put any of them in a reply;
  the order shows the SSN's last four digits and nothing more.
- **The connector picks only the obvious listing; you never pick.** When her
  facility matches several directory listings, `prepare_records_order` settles
  it itself only when the listings are one place listed several times, or when
  exactly one main listing sits near the order's other facilities. Each such
  pick comes back in `picked` with its reason, and the reply says it FIRST, so
  she sees it before the order line she approves; her yes to that line is her
  choice, and she can name another listing instead. Anything else (two
  listings near each other, none near, no listing at all) is asked about, and
  so is a matter with several authorization files. Never choose among the
  candidates yourself.
- **How the authorization travels is the firm's setting.** With
  `records_orders.authorization: e_auth` (A&P), no file is used: the vendor emails
  the client its own authorization to sign, and the order's `esign_to` shows
  where, masked. Say so in the reply: `<client> will get an email from the
records vendor to sign the authorization; the records are requested once it is
signed.` Never ask her for an authorization file on an e_auth seat.
- **Never change the order.** Pass `order` to `place_records_order` exactly as
  `prepare_records_order` returned it. An edited order is refused.

## Turn 1: her request

Resolve the one matter exactly as in the main procedure (step 1). Then call
`prepare_records_order` once, with:

- `matter_id`: the matter's id.
- `facilities`: one entry per facility she listed, `{"name": "<as she wrote
it>"}`, plus `zip` only if she gave one. When she gives a facility its own
  range ("5 years for the current clinic"), put `years` on that entry.
- `years` (or `service_start`, written `YYYY-MM-DD`) for the order when she
  gave one range for all of them. The range ends today unless she gave an end.
- `record_types` only if she named them (the vendor's words: Medical, Billing,
  Radiology Image, Radiology Record, EHR, Other). The default is Medical and
  Billing, the firm's usual order.
- `order_by_email`: HER address, the vendor's portal user placing the order.
- `pre_approved_custodian_fee` only if she named an amount. Otherwise the tool
  uses the firm's authored standing fee and returns it as
  `pre_approved_custodian_fee_shown` (e.g. "$100.00"); write that figure in the
  line exactly as shown, so she can change it. If the tool refuses because no
  fee is authored and she named none, say so: `Not ordered: the firm has no
standing limit on the custodian's fee, and your email names none.`

Read the result by `status`:

| status                 | what to do                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ready`                | call `place_records_order(order=<order>)` with the order unchanged. The seat withholds it and hands back the `[act ...]` line; put that line in the reply character for character. When `picked` is not empty, the reply OPENS with one line per pick (see below), then the line.                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `needs_choice`         | open with one line per `picked` entry (see below), then say what could not be told, one line per open item, and ask nothing. A facility: `Not ordered yet: I couldn't tell which <facility> you mean. The records vendor lists <name, address>; <name, address>. I can also order from one it does not list, at the address you have for it.` With no candidates: `Not ordered yet: the records vendor does not list <facility>. I can order from it at the address you have for it.` List at most three candidates, in the order returned. Never write a directory id: the reply gate holds it. The authorization: `Not ordered yet: I couldn't tell which file is the signed HIPAA authorization. The matter has <name> (<date>) and <name> (<date>).` |
| `missing_client_facts` | `Not ordered: the client's contact in Smokeball is missing <the names listed>. Once it is filled in I can place the order; just ask.`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `not_connected`        | `Not ordered: the records vendor is not connected on this seat yet.`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `refused`              | `Not ordered: <reason in plain words>.`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |

A `picked` line, one per entry, in her words and the listing's: `For <facility>
I used <picked>, <address> (<why>).` Never
write `picked_ids` in a reply; they are only for the next prepare.

When she answers a `needs_choice` reply, prepare again with what she chose:
the facility's `custodian_id` from the candidates she picked, or
`new_custodian: true` with the `address` she gave, or `hipaa_file_id`. Every
facility in the earlier result's `picked_ids` she did not change goes back with
that id as its `custodian_id`, so the listing she read is the listing ordered.
When she names a different listing for a picked facility, that is her choice
and replaces the pick.

- **Her words are a pick.** A number, a name, a city or an address that fits
  exactly ONE candidate is her choice ("the hospital in Springfield" picks the
  Springfield hospital when only one candidate is a hospital in Springfield).
  Only when her words fit more than one candidate or none is it still open, and
  then say which words fit which candidates. Never answer a pick with "your reply
  did not choose" (2026-10-14: she named the hospital and its city and was
  asked again).
- **Match a number through the list she answered,** quoted under her reply, by
  name and address. A fresh directory search can return the candidates in a
  different order or count.

## Different dates for different record types

When she gives one range for medical records and another for billing ("medical
5 years to present, billing from 10/10/2026"), that is ONE order with two
entries for the same facility: the same `name` (and `custodian_id` once
picked), one with `record_types: ["Medical"]` and its range, one with
`record_types: ["Billing"]` and its own `service_start`. Never tell her an order
takes one range per facility, and never ask her to choose between her range and
a merged one: she already chose.

## Turn 1, from the gap audit: "yes" to the missing-records question

When she answers a demand package (the gap audit the Operator filed, which the
firm calls the missing-records list) with a plain "yes", "order them", "order
the missing records" or any other words asking for those records to be ordered,
she has not named facilities: the audit has. Never ask her to repeat a set
phrase; her yes in that thread is the ask. Call
`prepare_records_order` once with `matter_id`, `order_by_email` (her address)
and `from_gap_audit: true`, and no `facilities`. The connector reads the
matter's newest filed Gap Audit, keeps only the rows a records vendor can fill
(records, itemized bills, imaging, prior look-backs addressed to a medical
provider), locates each provider from the file's own bills and records and the
vendor's directory, and prepares the orders. It never orders.

Read the result:

- `orders`: at most ONE order per matter, so the reply carries one `[act ...]`
  line and her one yes places it. A `ready` order goes to `place_records_order`
  unchanged, exactly as in the table above; put its line in the reply character
  for character.
- `merged`: say each line as written ("A and B are one location at the vendor
  (C); ordered once"), so she knows why the order has fewer facilities than
  the audit has providers.
- `after_this_order`: an order holds ten facilities; name these as what is
  ordered next, once this order is placed.
- `would_order`: what will be ordered, one line per custodian with its record
  types and dates. Always show it, even when nothing is ready, so she sees what
  the audit turns into.
- `question`: what the file could not settle, already written as one statement.
  Say it as written, once, at the end. Never turn it into a list or a question.
- an order with `missing_client_facts`: say the file need plainly, then the
  list. For example: `<client>'s Smokeball contact has no Social Security
number, which <vendor_name> requires. Once it is on the contact I can order the
missing records; just ask.`
- `rows_not_orderable`: do not recite them. The gap audit already lists them for
  the firm (a question to the client, a payer's paper, a lien, a confirmation).

To act on her answer, do not prepare from the gap audit again: call
`prepare_records_order` with `facilities` for the ones she settled (the `custodian_id` she picked, or `new_custodian: true` with the
address she sent), exactly as in "When she answers a `needs_choice` reply".

## Turn 2: her yes

The seat tells you when her reply confirms the order line and which call to
make. Call `place_records_order` as it says (`vendor_name` is the order's own field); the seat places the order she
read, whatever arguments you pass. Then call
`records_orders_for_matter(matter_id)` and reply:

```
Ordered: order <id> on matter <matter-number>, <n> facilities, with <vendor_name>.
<vendor_name> shows: <name>, <status>, request <request_id or "not assigned yet">.
```

When `place_records_order` fails, the error says what the vendor refused and
that nothing was finished. Reply `Not ordered: <that reason in plain words>.`
Never say a record order was placed unless `place_records_order` returned
`status: placed`.

## Never

- Never place an order without her yes to the `[act ...]` line.
- Never name a client's SSN, date of birth or address in a reply.
- Never order a facility listing she has not seen: every `picked` listing is
  named to her before the line she approves.
- Never choose a facility, an authorization file, a fee, or a date range she did
  not give.
- Never order for a second matter in the same turn.
