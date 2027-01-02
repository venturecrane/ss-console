## Devil's Advocate Critique

**Strengths**

- The "no stored name, no spoken name changes" rule plus the 85-name rail gives the mixed-version window one contract to hold, and B0 makes a new-package name said to a held seat fail a test.
- `ask` running every row is correct; stopping at the first refusal would lose rows the key holds.
- No piece adds a code reading of meaning. I checked the "Who decides" table against the design and agree on that point; the omissions are in issue 9.

**Issues Found**

1. **The two pointer forms break six modules that are both run by name and imported.**
   - **The problem**: `tasks.negotiation.state` (about 29 importers, e.g. `negotiation_work_kind.py:299` wants `state_dir`), `tasks.task_measures`, `tasks.textcache`, `tasks.stop`, `tasks.medchron.allowance` and `workspace_broker.knowledge_for` (`DD/finish.py:22` wants `people_of, who_is`) are on the rails list as `-m` names and are imported. Form 2 leaves only `main` at the old name, so every importer fails. Form 1 has no `__main__`, so the seat's `-m` fails. C0's test forbids any third form.
   - **Why it matters**: a negotiation slot or a Knowledge Base ask dies on import on the first workspace pull after wave 3.
   - **Suggested fix**: one form, not two: `if __name__ == "__main__": runpy.run_module("<home>", run_name="__main__")`, else the `sys.modules` alias. This also drops the unverified assumption that every home has a `main()`.

2. **Form 1 on a package's `__init__.py` makes two copies of every submodule.**
   - **The problem**: if `tasks/negotiation/__init__.py` aliases itself to the new package, `import tasks.negotiation.state` searches the new package's `__path__` and loads the file a second time under the old name. That gives two module objects, two sets of classes and two module-level states. This is the `__subclasses__()` and `isinstance` failure the plan says pointers prevent. It applies to D1b and D4's moved packages and `T/drafting` (`paid`, `drafting` and `proof` have non-empty `__init__`s).
   - **Why it matters**: an `except state_mod.X` misses an error raised through the other name, and a monkeypatch on the old name does nothing. The answer keys do not cover this.
   - **Suggested fix**: never alias an `__init__`. The old folder stays a real package with one pointer file per submodule. `test_moved_pointers.py` imports both names and asserts `sys.modules[old] is sys.modules[new]` for every moved module.

3. **E moves a check into `core` that runs in the tasks venv, which has no `core`.**
   - **The problem**: `T/workspace_write.py:90 held()` runs on the seat under the tasks python for every workspace write, and C0 installs `core` only in the Hermes venv and the Broker's tree. Either `test_seat_shipped.py` blocks E, or every save from a workspace fails on any seat that takes the bundle.
   - **Why it matters**: chronology saves, negotiation entries and records sends all go through it.
   - **Suggested fix**: leave `held()` in `tasks`; it only calls `seat_limit.refused`, which is already the generated copy. Same class in D2: `BR/negotiation_verbs.py:100` cannot ask `DD/coordinator/limit.py` from the Broker's tree, so the plan should say outright that the Broker keeps a generated copy of the amount.

4. **X2 misses a fourth settings-only reader, the one its own example uses.**
   - **The problem**: `BR/establishment_acts.py:89-104` reads `exposure.commitment == "confirm"` from the settings file only. X2 names three call sites and the plan says establishment is untouched. Example 3 (an administrator lowers "commitments") is therefore not delivered, unless commitment proposals provably never reach that function.
   - **Why it matters**: the Captain is asked to approve a correction that would still leave a lowered commitment offered to a person. This fails the no-typed-list question: the fix is three named functions, not the class.
   - **Suggested fix**: find the readers by rule: a test fails any file under `BR/` that reads `entitlements.exposure` other than through `permissions.level`. The settings key's `broker` column gets a commitment row.

5. **X2's "cannot read means the settings value" keeps the fault silently where the plan expects it.**
   - **The problem**: the Broker runs as its own user and the saved-change file on the firm's volume pre-dates any new group or mode. The gate fails closed on an unreadable store (`exposure_override.py:230`), `seat_limit` answers its own word `seat_limit_unread`, and X2 would answer "allowed". That is three behaviours from "the one reader". The recaptured key runs where the file is readable, so it passes either way.
   - **Why it matters**: on the firm's seat after Restart 1, a lowered permission could still be offered with no signal to anyone.
   - **Suggested fix**: `permissions.level` returns `unread` as its own value, as `seat_limit` does today. The Broker treats it as the settings value but the boot self-test fails if the Broker's user cannot read an existing file. That is one assertion where the fault is born, not a runtime fallback. No file or no table still means the settings value stands.

6. **Three moved files find the overlay by counting folders up from `__file__`.**
   - **The problem**: `BR/participant_fence.py:79` (moved by E), `library_stock_verbs.py:132` and `rule_store_read.py:146` (moved by KB) use `Path(__file__).resolve().parents[1] / "hermes-smd-overlay"`. From `operator/core/<component>/` that path does not exist. `participant_fence` loads it at import time whenever `shared` is not importable, which is the workspace and the runner. The workspace imports `workspace_broker.library_stock_verbs` from its checkout.
   - **Why it matters**: the Broker and overlay suites have `shared` on the path, so they pass. The workspace fails on its next pull.
   - **Suggested fix**: these three stop computing a path and import the generated twin (`smd_addresses` is already copied). C0's pointer test greps moved homes for `__file__` and fails on `parents[`.

7. **A typed order table and a module-level `enforcer.add` are more than the Enforcer needs.**
   - **The problem**: the fan-out swallows a sub-plugin's load error (`OV/__init__.py:180`). So "a name not in the table fails at load" silently drops the whole plugin, including its check, on a typo. A module-level table also keeps a row from an earlier registration when a plugin conditionally does not register on a later load, which the key's 167 tests do in one process. The typed table had already missed the champion fence.
   - **Why it matters**: a check absent or stale, with nothing refusing.
   - **Suggested fix**: see Alternative Approach. Separately, `ask` must use Hermes's own test for a block (non-empty string message). Otherwise a row returning a block with an empty message wins inside `ask`, is ignored by Hermes, and the act goes through although a later row refused.

8. **The held seat taking no bundle is inferred, and the other seats take every bundle on their old image.**
   - **The problem**: `_bundles_tick` (`artifact_tick.py:385`) walks rings with its own runner; nothing I read shows it consults `fleet_holds`. The plan has no branch for "it does take bundles". Meanwhile brokery, captain-mark and SMD's seats get the wave 1 to 4 bundles against an image with no `core` and no `DD/on_seat`.
   - **Why it matters**: the cross-version proof covers old seat with new workspace. It does not cover new `tasks` with an old Broker and old image.
   - **Suggested fix**: before wave 0, read one fact: the firm seat's bundle id against the newest published. Run `cross-version-hosts` once per Document Deliverables PR with the new bundle against the held image's Broker, not only the reverse.

9. **"Who decides" leaves out four decisions, all code.**
   - What the Broker answers when the saved change is unreadable (issue 5; described kindly as "as today").
   - Which persona's level the Broker asks: today "some persona", while `seat_limit` picks the named or first active one. Every seat has one persona now (`customers/*/customer.yaml`), so say "one persona per seat" and fail on two.
   - What a row that raises or times out yields. (a) says "measure" but names no number at which the piece stops.
   - Whether a held seat takes a bundle (issue 8).

10. **X1 and X2 have no test on a case they were not built from.**
    - **The problem**: both proofs are a recapture whose diff is exactly the 16 and 12 known rows.
    - **Suggested fix**: one refusal by a check with no keyed case (the stage 0 gap list names them) for X1; one class outside the 12 rows for X2.

Smaller: D1a "moves `seat_task.py` last, after D2" cannot happen, since D2 follows wave 1; leave it to D3. Wheels carry no symlinks, so B0's no-checkout proof should open each old `kind.toml` path from the installed wheel once D4 leaves links.

**Alternative Approach**

For E, build the table from what already exists. `_CanonicalizingCtx.register_hook` (`OV/__init__.py:150`) already sees every `pre_tool_call` registration in load order. Have it collect them into one Enforcer per fan-out call, named by plugin folder, and register once with Hermes after the loop. No plugin line changes, so E does not edit eight plugins. The order is today's by construction. The champion fence and hook-probe fall in at their real places. There is no module-level state and no typed name list to drift.

**Verdict**: Proceed with fixes. Issues 1 to 4 make the plan unbuildable or wrong as written; 5 and 6 are invisible to the answer keys.
