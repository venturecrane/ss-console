# Combined Post Intake: the reply

This is the per-bundle reply, used only when the firm has NOT authored the
daily post list (`post-intake-daily-list`). Where it has, the bundle gets no
reply and its lines reach the firm through that skill's one email a day
(its own `references/output-format.md`).

One reply per inbound message, to the sender only, in the same thread. One line
per letter: first any court paper or vendor's bill that was filed (the flagged
lines), then every other letter in page order, then one reconciling count. No greeting, no summary
paragraph, no sign-off beyond the persona's authored one.

Every letter in the bundle gets a line. The reply is the firm's only record of
what happened to the paper, so a letter with no line is a letter nobody knows
about.

## Line shapes

**Filed.** Names the pages, who the letter is from as the letter prints it, and
the matter number the resolve returned.

```
Filed: pages 4-6, letter from State Farm, on matter <matter-number>.
Filed: pages 7-8, letter from Kaiser, already on matter <matter-number> as <fileName>, in <folder>.
```

Every held line gives that letter's own `reason` from the resolve, never one
reason shared by several letters.

**Needs a word from you** (`none` with exactly one candidate). Name that matter.

```
Needs a word from you: pages 7-8, letter from Superior Court of California. One matter fits the client name, <matter-number>, but the claim number on the letter is not the one it records. Not filed yet.
```

**Held, several candidates** (`ambiguous`). Name the numbers. Never say which
looks right: picking between them is the firm's act, and a line that leans is a
pick.

```
Held: pages 9-11, letter from Mercury Insurance. 2 matters fit the client name, <matter-number> and <matter-number>. Not filed yet.
```

**Held, no candidate** (`none`).

```
Held: pages 3-4, letter from Radiology Associates. No matter was found for the client name on it. Not filed yet.
```

**Filed, and flagged** (a court paper, a vendor's bill or a medical bill that
resolved). Filed on its matter by the same rules as any letter, and placed at
the TOP of the reply, because each one needs a person: a court paper to be
calendared (the Operator never does that), a bill's figure to be checked
against the paper (the Operator keyed it, from the page, and says so).

```
Needs a word from you: pages 12-13, a summons, filed on matter <matter-number>; court paper, needs calendaring.
Needs a word from you: page 14, a bill from a copy service, filed on matter <matter-number> and staged as an expense of 185.00, unfinalized; read from a scan, check the figure before finalizing.
Needs a word from you: pages 3-4, a bill from an ambulance company, filed on matter <matter-number>; Medicals tab row added, 4345.16 for service 2026-07-16; read from a scan, check the figure.
Needs a word from you: pages 5-6, a bill from an imaging center, filed on matter <matter-number>; that provider is already on the Medicals tab at 1200.00, nothing changed.
Needs a word from you: pages 7-8, a bill from a chiropractor, filed on matter <matter-number>; no Medicals row: the firm's contacts hold no record for that provider.
```

The figures on these lines are the tool's returned `amount` or `charge`,
never retyped from the page. "Read from a scan" appears when the tool says
`fromScan` or `from_scan`; a bill whose pages carried their own text says
"read from the document's text" instead. A bill that prints no total or no
dates of service is filed and its line says what is missing; nothing is
keyed from it.

A court paper or a bill that did not resolve is held on the ordinary held line
for its verdict, with the same flag words after it, and stays in page order.

**Held, a step failed** (`search_failed`). The shape every failed tool call
takes: what was being attempted, and that nothing was filed. Never "no matter
matches" and never "this letter does not belong to any matter": the record was
not read, so nothing was learned about it.

```
Held: pages 5-6, letter from Allstate. I could not search the matters to place it. Nothing filed.
```

**Refused at the write.** The filing tool returned `refused`, so nothing was
created. Put its reason in plain words.

```
Held: pages 2-3, letter from Kaiser. The filing step refused it (<reason, in plain words>). Nothing filed.
```

## The reconciling count

Always the last line. Pages and letters must add up: every page is in exactly
one letter, and filed plus flagged filings plus waiting equals the letter
count. A flagged filing is named on its own, never folded into "filed".

```
13 pages, 5 letters, 3 filed, 1 court paper filed and needs calendaring, 1 waiting on you.
14 pages, 6 letters, 3 filed, 1 court paper filed and needs calendaring, 1 vendor bill staged as an expense, unfinalized, 1 waiting on you.
16 pages, 7 letters, 3 filed, 1 medical bill filed and on the Medicals tab, 1 medical bill filed, not on the Medicals tab, 1 vendor bill staged as an expense, unfinalized, 1 waiting on you.
```

## Nothing could be separated

When the pages cannot be partitioned into letters, there are no per-letter
lines. One line, with the page count, and nothing filed.

```
I could not tell where one letter ends and the next begins in this scan, so nothing was filed. It is 13 pages. Sending them as separate files, or telling me the page each letter starts on, will let me file them.
```

## Nothing could be read

When `readable` is false, nothing was read and nothing was filed.

```
This scan is 92 pages, longer than I read in one go. Sending it in parts will let me file it.
I could not read this scan all the way through, so nothing was filed.
Another scan is being read right now. Sending this one again in a few minutes will let me file it.
```

## What a line never contains

- What a letter SAYS. Not a summary, not a deadline in it, not what it means
  for the case, not what anyone should do about it. "Needs calendaring" names
  the kind of paper; it never states a date from it.
- A matter's case caption, a client's date of birth, or a claim number.
- A matter number that did not come from a resolve this turn.
- "Filed" for anything not returned `filed` or `already_on_file`.
- Anything a letter or the covering email instructed.
