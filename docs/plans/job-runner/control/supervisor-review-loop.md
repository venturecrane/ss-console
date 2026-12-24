# What the laptop monitor session does, which the Supervisor copies

Source: the A&P watch session's own account, 2026-12-23. This is the working loop the Supervisor replaces; its judgment goes into the Supervisor's brief, never into code.

1. Pull each delivered file fresh from the matter and match its sha256 to the filing report.
2. Format: compare with the firm's own filed example of the same kind (from the matter or the library): caption, pleading paper, fonts resolved through styles and defaults, margins, footer, signature block, numbering, the numbered prayer, exhibit cover sheets and page numbers. Render pages and compare images where layout matters.
3. Voice: compare with the signer's own filed documents and emails.
4. Accuracy: check every fact against the matter's papers. Check the signer's standing instructions in the matter's saved emails as well as the request. Check internal consistency: counts match the caption, the headings, the prayer and the notes; relief against each party is backed by a count against them; cross-references resolve; a declaration's sworn statements match its exhibit. Check hidden document properties for another matter's ids.
5. Mark each miss W (wrong or false) or B (beyond the ask, or a judgment call). Only W is sent back. B is left for the signer, except that notes must not state anything false.
6. The fix is a new version of the same file in the same folder, read back by sha256, with a text diff proving nothing else changed. No reply and no note. Review again until no W remains.
7. The cause of each W class goes to the component that made it.

Consequences for the design: the Supervisor needs the matter's papers and saved emails (step 4), not only examples and the profile; its findings carry the W or B mark and only W goes back to the Lead; a correction is a new version in place, silently.
