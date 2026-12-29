---
title: Sample Medical Records and Chronologies
section: product
order: 7
owner: captain
review_every: 90
last_reviewed: "2026-12-12"
summary: Three fictional personal-injury record sets on SMD's demo tenant, and why their generator and sample chronology were removed on 2026-12-12.
sources:
  - label: The case specs (one per matter)
    href: operator/customers/pilot-smokeball/seed/records/whitfield-pi104.yaml
  - label: The uploader for the demo tenant
    href: operator/bin/seed-staging-matter.py
---

## What this is

SMD's own Smokeball demo tenant (`pilot-smokeball`, the fictional firm Brannock & Ferreira
LLP) holds three personal-injury matters with full medical record sets. Every person,
provider, number and address in them is invented, every page carries a `[SEED]` footer, and
nothing is drawn from any client's records.

| Matter | Case | Pages | What it shows |
|---|---|---|---|
| 2026-PI-104 | Whitfield v. Pacific Freight Lines (truck rear-end, three lienholders) | about 1,470 | A long production: emergency chart, primary care, MRI, spine consult and injection, 20 therapy visits, claim forms, EOBs and three lien itemizations |
| 2026-PI-102 | Chen v. Sunrise Plaza (slip and fall, wrist surgery) | about 670 | Emergency care, surgery, orthopedic follow-up, imaging, 24 therapy visits |
| 2026-PI-103 | Ramirez v. Ortiz (a child's dog bite) | about 150 | A small set with a treatment gap |

About 70% of the pages are image-only scans (faxed, a little crooked, with a fax header and
speckle), a few forms are filled in by hand, and about a fifth of the pages arrive twice
because a provider re-sent them. The sets carry deliberate problems a real file has: a
missing ambulance bill, a therapy note and its bill on different dates, one page nobody can
read, another patient's page filed in the wrong chart, a prior injury mentioned in a note,
and a 63-day gap in treatment.

Each matter has a committed case spec in `operator/customers/pilot-smokeball/seed/records/`.
The spec states every document and every page, and for every sentence of the chronology it
states the page that proves it and a phrase printed on that page. The PDFs are built from
the spec; they are never committed.

## The generator and the sample chronology were removed (2026-12-12)

Until 2026-12-12 a generator (`python -m tasks.medchron.sample`) built each record set from its
spec and ran the seat's old chronology pipeline over it to make a sample chronology. Both went
with that pipeline: every chronology is now made in the firm's workspace, in the firm's own
short form (`docs/runbooks/operator/chronology-short-form.md`), and the old pipeline's sample
was neither that format nor the method a firm now gets, so it could not be shown as "exactly
what a firm receives".

What remains: the three matters and their record PDFs already on the demo tenant, and the
case specs in `operator/customers/pilot-smokeball/seed/records/`. `operator/bin/seed-staging-matter.py`
still uploads a records folder that holds exactly a spec's set, but nothing in the repository
builds those PDFs any more. If the tenant is reset, the records are rebuilt by hand or by a
new generator, and a sample chronology for prospects is made in the workspace like any other.
