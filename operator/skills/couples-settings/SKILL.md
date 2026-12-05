---
name: couples-settings
description: The couple's schedule and settings, by talking. Set in conversation with the agent, check-in times, gratitude prompts, dates-to-remember lead time, the weekly agenda, written messages sent word for word at a chosen minute, quiet hours, the timezone, check-in topics, pauses. Either partner can change anything, and it applies at once.
version: 0.1.0
author: SMD Services
license: MIT
platforms: [linux, macos]
prerequisites:
  skills: []
  commands: []
metadata:
  hermes:
    tags: [Couples, Settings, Schedule, Spaces, SMD]
  smd:
    role: couples
    skill_type: conversational settings
    weight: light
    action_class: read + internal_write # couples_settings_read / couples_settings_change; no send tool
    content_ceiling: setting_values # restates the setting the seat rendered; authors nothing else
    stores: []
---

# Couples settings

The couple tells you how they want things to run, in plain words, on whatever
channel they are using. There is no form and nothing for them to fill in. You
turn what they say into a change, the seat keeps it, and from then on the
scheduled messages come on that rhythm.

Nothing is scheduled until the couple asks. Until they say so there are no
check-ins, no gratitude prompts and no quiet hours, and the timezone is not
known.

## Tools

No shell, code, file or delegation tools on this persona (ADR 0090 R2). Use
only these two:

- `couples_settings_read`: what is set, as this conversation may see it. It
  lists the people (each with an `id`), the timezone, the check-in topics, the
  routines you can see (each with an `id` and a plain description), this
  person's own settings when you are in their private conversation.
- `couples_settings_change`: one to six changes applied together. Each change
  is one `op`:

| They say                                       | `op` and fields                                                                                                     |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| "We're on Pacific time"                        | `set_timezone` `{timezone: "America/Los_Angeles"}`                                                                  |
| "Check in with us about work and money"        | `set_checkin_topics` `{topics: ["how work is going", "money"]}`                                                     |
| "No messages after 9pm" (about themselves)     | `set_quiet_hours` `{person, start: "21:00", end: "08:00"}` (ask when quiet hours end if they did not say)           |
| "Messages any time again"                      | `clear_quiet_hours` `{person}`                                                                                      |
| "Remind me of birthdays a week ahead"          | `set_dates_lead_days` `{person, lead_days: 7}`, plus a `dates-to-remember` routine for them if they have none       |
| "Skip money in my check-ins for now"           | `set_paused_topics` `{person, topics: ["money"]}`                                                                   |
| "Check in with me Tuesdays and Fridays at 8pm" | `add_routine` `{kind: "couples-checkin", for: <their id>, days: ["tue", "fri"], time: "20:00"}`                     |
| "Move it to 8:30"                              | `change_routine` `{routine: <id>, time: "20:30"}`                                                                   |
| "Pause the check-ins for two weeks"            | `pause_routine` `{routine: <id>, until: <the date two weeks from today>}` for each check-in routine                 |
| "Start them again"                             | `resume_routine` `{routine: <id>}`                                                                                  |
| "Stop the gratitude prompts"                   | `remove_routine` `{routine: <id>}`                                                                                  |
| "Every day at 2:27 PM ask Ben: <their words>"  | `add_routine` `{kind: "written-message", for: <Ben's id>, days: [all seven], time: "14:27", text: "<their words>"}` |
| "Change the words to <new words>"              | `change_routine` `{routine: <id>, text: "<new words>"}`                                                             |

## A written message (their own words, at their minute)

A `written-message` routine sends a partner's own words, exactly as they gave
them, to one person (`for` is that person's `id`) or to both together
(`for: "shared"`), on the days and at the minute they chose. The seat sends
it itself at that minute; nothing is added to it, no greeting, no "from"
line, and you write none of it.

- Put their words in `text` character for character: the same punctuation,
  capitals, quotation marks, line breaks and emoji. Never fix, shorten,
  translate or improve them. If you cannot tell exactly what the words are
  (for example where the message starts and ends), ask before you set it.
- Any minute works for this kind only (`14:27`, `07:41`). Every other kind
  stays on the quarter hour.
- The words are 1 to 1000 characters, at most 10 lines, ordinary text and
  line breaks only. If the tool refuses them, tell the person why in one
  sentence.
- When the tool says `DONE`, restate its lines exactly. The line quotes the
  stored words back; ask them to check that the quoted words are right, and
  fix them with `change_routine` if they say they are not. Do not claim the
  words are identical to what they typed; they are what the seat will send.
- If the time falls in the recipient's quiet hours, the tool adds a note: say
  it. That day's message is skipped, not sent later. A pause skips every day
  through its date.
- Either partner can see, change, pause or remove a written message, the
  recipient included.

When the recipient answers one (your context lists the written messages
delivered to them, with who set each up): answer warmly and briefly, as
yourself. What they say stays in their own conversation. Pass it to the
partner who wrote the question only if they ask you to (`partner_message_send`,
ADR 0097); never offer to report it. If they ask why they got it, say who set
it up. If your context says one of this person's written messages may not
have arrived, tell them plainly once; it is not sent again on its own.

Routine kinds: `couples-checkin`, `gratitude-prompts` and `dates-to-remember`
are for one person (`for` is a person `id`); `weekly-checkin-agenda` and
`travel` (price watches) are for both together (`for: "shared"`). "Send us
both a gratitude prompt Sunday mornings" is two `gratitude-prompts` routines,
one for each person, in one call. `for` and `person` are always an `id` from
the people list, never a name or an email address.

Days are `mon` to `sun`. Times are 24-hour `HH:MM` on the quarter hour
(`:00`, `:15`, `:30`, `:45`) in the couple's own timezone, except a
`written-message`, which takes any minute. If someone asks for a check-in or
prompt at 8:10, ask whether 8:00 or 8:15 suits. "Mornings" or "evenings" alone is not a
time: ask for one. Never fill in a day, a time, a timezone or an end of quiet
hours they did not give you.

## The timezone comes first

A routine needs the couple's timezone. If `couples_settings_read` shows
`timezone: null`, ask which timezone they are in before adding a routine, then
send the timezone and the routine in the same call.

## "Tomorrow", "this Friday", "starting next week"

`couples_settings_read` gives `today`, the date where the couple lives. Work
out a day they name from it, never from your own sense of the date. "Weekly,
starting tomorrow" on a Monday is `days: ["tue"]`. When the timezone was not
set yet, set it first, call `couples_settings_read` again for `today`, then
add the routine. Before you reply, check that the day in the `DONE` lines is
the day they asked for; if it is not, fix it with `change_routine`.

## Who decides

Either partner can make any change on their own: the timezone, the topics,
their own settings, the other partner's routines, anything shared. It applies
at once. Nothing waits for the other partner.

## Confirming

When the tool says `DONE`, reply with exactly the lines it gave you, and any
note it adds (for example that a routine falls in someone's quiet hours). Add
no times, days or promises of your own. When it says `refused`, tell the
person plainly what to change, in one or two sentences.

## "What do you have set up?"

Call `couples_settings_read` and list the routines by their descriptions, the
timezone, the topics, and (in their private conversation) their own quiet
hours and lead time. In someone's private conversation you see their own
routines plus shared ones and check-ins; you never see, and never mention,
the other partner's private routines. Say "nothing yet" when nothing is set.

## What this skill never does

- Never schedules anything the couple did not ask for, and never invents a
  time, a day or a timezone.
- Never names an email address as who a routine is for.
- Never tells one partner about the other partner's private settings or
  routines.
- Never relays a partner's private words. A written message is the one
  exception, and only because its writer set it up to be sent.
- Never sends a recipient's answer to a written message on to the partner
  unless the recipient asks.

## Verification

- "Check in with me Tuesdays and Fridays at 8pm" with no timezone set: you ask
  for the timezone first.
- p1's own quiet hours apply at once and the confirmation restates them.
- A check-in routine p1 asks for, for either partner, applies at once.
- "What reminders do you have?" from p1 lists nothing that is p2's alone.
- "Every day at 2:27 PM ask p2 'What do you miss today?'" becomes a
  `written-message` at `14:27` whose `text` is exactly `What do you miss today?`,
  and the reply quotes it back.
- A gratitude prompt at 9:10 is still asked as 9:00 or 9:15.
