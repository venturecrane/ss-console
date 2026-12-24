"""Per-seat checks that run before anything on the seat is touched.

1. REQUIRED ENV. The release image's REQUIRED_ENV (generated from
   operator/contracts/env-consumption.yaml into _env-arrays.generated.sh, and
   uploaded by `fleet build` as required-env.json) must all be present on the
   seat: as a deployed Fly secret NAME, or in the rendered fly.toml [env]. A
   missing one would boot the new image into its own env check and a crash loop.

2. STAGED SECRETS. `fly deploy` applies staged secrets with the new release
   (provision-customer.sh step 7's ordering rule). A staged secret nobody told
   this release about would ride it silently, so it is refused unless the
   release DECLARES it (`fleet build --declare-secret NAME`).

3. LANE INPUTS. The runner lanes validate firm inputs staged in R2 against the
   image's schema modules. `fleet build` records a digest of those modules
   (lane-inputs.json). If the seat's current image recorded different digests,
   or recorded none (an image from before fleet build), for a lane the seat
   authors, the staged inputs were validated against another schema: refused,
   naming `operator/bin/reprovision.sh <slug>` (which re-validates and
   re-stages), unless --accept-lane-inputs, or unless a person DECLARED the
   change in the repo: operator/fleet/lane-inputs-accepted.yaml lists, per
   commit the schema modules changed at (`since`), the lanes whose staged
   inputs still fit, with who and why. A declaration applies when the release
   was built at or after `since` and the seat's current image before it; the
   refusal becomes a note naming the call. That is the tick's path (it never
   passes --accept-lane-inputs, ADR 0096): a person's call, merged once and
   read from the checkout by every seat's preflight, instead of a hand release
   per seat or a laptop command. Added 2026-11-04 when ADR 0103 renamed the
   runner's package and every lane's digest changed with its env names and
   import lines while the schemas accepted exactly what they did; the tick
   halted at staging. The stage-*-inputs.sh files are
   NOT called from here: they are sourced fragments of provision-customer.sh
   that require its whole shell context and the engagements checkout, so
   driving them from a rollout would be a second provisioner.

   Since 2026-11-05 the digest only says WHEN to look. For a lane whose digest
   differs and no declaration covers, the release's own validator is asked
   about the seat's staged marker (lane_validate.LaneValidator: the marker from
   the vault, ``validate()`` from the runner tree at the release's commit). It
   passes: the lane passes with a note and nobody declares anything. It finds
   problems: refused, by count. It could not be asked: the refusal above
   stands. Two harmless edits in two days (the rename; #3774's import line)
   each refused every seat on the bytes alone.

   A refusal that halted the release clears itself (2026-11-05): a rollout row
   `failed` whose detail is nothing but lane refusals deployed nothing, so the
   tick keeps asking, on every run, whether the declarations now on main cover
   every refused lane for that release and that seat's current image
   (``refused_lanes``, ``PreflightChecker.refusal_now_declared``). When they do,
   the seat is pending again and its ring rolls it, preflight passing with the
   declaration's note; until then, and for any other failure, the halt stands
   for a person. Added when #3774 moved every lane's digest by one import line,
   a hand release marked the client seat failed, and the declaration merged
   minutes later (#3775) could not move the halted release without a person
   running `fleet release <id> --only <seat>` from a laptop.

4. THE FIRM'S RULES. The seat's spec applier reads the whole rules document in
   the vault (``vaults/<slug>/output-classes.json``) on every install and
   refuses all of it on a fault it does not accept. The release's own reader is
   asked about the document the seat holds now (rules_validate.RulesValidator,
   added 2026-12-23): a release that refuses a document the seat's current
   release reads, or that could not be asked, is refused, so no release (a
   rollback above all) reaches a seat where every rule the firm states would
   stop reaching its documents. One the current release refuses too is
   reported, not blocking: the seat already refuses it today. A reader that
   could not be asked raises a ToolingError: the seat stalls as tooling_error
   and the next tick asks again, never a halt.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

from .. import job_lanes
from . import ids
from .d1 import decode_json_list
from .fly import Fly
from .lane_validate import LaneValidator
from .r2 import R2, image_key
from .rules_validate import RulesValidator
from .runner import ToolingError

# lane -> what in vaults/<slug>/ shows the seat authors it: the one file of a
# file lane, the prefix of a dir lane (operator/contracts/job-lanes.yaml).
LANE_VAULT_MARKERS: dict[str, str] = {
    lane: f"{lane}-firm.yaml" if lane in job_lanes.FIRM_INPUT_FILE_LANES else f"{lane}/"
    for lane in job_lanes.FIRM_INPUT_LANES
}


ACCEPTED_LANE_INPUTS_PATH = "operator/fleet/lane-inputs-accepted.yaml"

REFUSED_PREFIX = "preflight refused: "
# One lane refusal as check_lanes words it (any of its three reasons); the seat slug ends it.
LANE_REFUSAL_RE = re.compile(
    r"lane (?P<lane>[a-z]+): (?:the lane's firm-input schema changed|"
    r"the seat's current image recorded no lane-input digests|"
    r"the seat's staged inputs do not pass this release's validator"
    r"); re-stage with operator/bin/reprovision\.sh \S+"
)


def refused_lanes(detail: str | None) -> set[str] | None:
    """The lanes a rollout's ``preflight refused: ...`` detail names, when EVERY problem in it is a
    lane-input refusal; None for anything else (an env or secret problem, a deploy or self-test
    failure, a rollback), which stays a person's halt. The ledger note after `` | `` is ignored."""
    if not detail or not detail.startswith(REFUSED_PREFIX):
        return None
    body = detail[len(REFUSED_PREFIX) :].split(" | ", 1)[0]
    lanes = {m.group("lane") for m in LANE_REFUSAL_RE.finditer(body)}
    if not lanes:
        return None
    rest = LANE_REFUSAL_RE.sub("", body).replace(";", "").strip()
    return lanes if not rest else None


def accepted_lanes(declaration: dict[str, Any] | None) -> set[str]:
    """The lanes a declaration covers: a set of lane keys, ``{"*"}`` for every lane, or an
    empty set when there is no usable declaration."""
    if not isinstance(declaration, dict):
        return set()
    lanes = declaration.get("lanes")
    if lanes == "*":
        return {"*"}
    if isinstance(lanes, list):
        return {str(x) for x in lanes}
    return set()


def covers(declarations: list[dict[str, Any]], lane: str) -> dict[str, Any] | None:
    for d in declarations:
        lanes = accepted_lanes(d)
        if lane in lanes or "*" in lanes:
            return d
    return None


class LaneInputDeclarations:
    """operator/fleet/lane-inputs-accepted.yaml, read from the checkout the release runs in.

    Each entry: ``since`` (the full commit the schema modules changed at), ``lanes``
    (``"*"`` or a list), ``why``, ``by``, ``date``. An entry applies to a seat when the
    release was built at or after ``since`` and the seat's current image before it
    (ancestry asked of git; a commit this clone has never seen is "not after").
    """

    def __init__(self, runner: Any, repo: Path) -> None:
        self.runner = runner
        self.repo = repo

    def load(self) -> list[dict[str, Any]]:
        path = self.repo / ACCEPTED_LANE_INPUTS_PATH
        if not path.is_file():
            return []
        doc = yaml.safe_load(path.read_text()) or []
        return [d for d in doc if isinstance(d, dict) and ids.SHA_RE.match(str(d.get("since", "")))]

    def _at_or_after(self, older: str, newer: str) -> bool | None:
        """Whether ``older`` is ``newer`` or one of its ancestors; None when either commit is
        one this clone has never seen (then nothing is declared: unknown is not "before")."""
        if older == newer:
            return True
        for sha in (older, newer):
            present = self.runner.run(["git", "-C", str(self.repo), "cat-file", "-e", f"{sha}^{{commit}}"], timeout=60)
            if present.rc != 0:
                return None
        res = self.runner.run(["git", "-C", str(self.repo), "merge-base", "--is-ancestor", older, newer], timeout=60)
        return res.rc == 0

    def applying(self, target_sha: str | None, current_sha: str | None) -> list[dict[str, Any]]:
        if not target_sha or not current_sha or not ids.SHA_RE.match(target_sha) or not ids.SHA_RE.match(current_sha):
            return []
        out = []
        for d in self.load():
            since = str(d["since"])
            if self._at_or_after(since, target_sha) is True and self._at_or_after(since, current_sha) is False:
                out.append(d)
        return out


@dataclass
class Preflight:
    ok: bool
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def toml_env_names(rendered_toml: str) -> set[str]:
    try:
        doc = tomllib.loads(rendered_toml)
    except tomllib.TOMLDecodeError:
        return set()
    env = doc.get("env") or {}
    return {str(k) for k in env} if isinstance(env, dict) else set()


def check_env(required: list[str], deployed: set[str], env_names: set[str]) -> list[str]:
    missing = sorted(set(required) - deployed - env_names)
    return [f"required env missing on the seat: {', '.join(missing)}"] if missing else []


def check_staged(staged: set[str], declared: list[str]) -> list[str]:
    undeclared = sorted(staged - set(declared))
    if undeclared:
        return [
            f"secrets are STAGED on the seat and this release does not declare them: {', '.join(undeclared)} (fleet build --declare-secret NAME, or apply them first)"
        ]
    return []


def check_lanes(
    seat: str,
    target: dict[str, Any] | None,
    current: dict[str, Any] | None,
    authored: list[str],
    accept: bool,
    declarations: list[dict[str, Any]] | None = None,
    validated: Callable[[str], bool | None] | None = None,
) -> tuple[list[str], list[str]]:
    """``validated(lane)`` is the release's own validator asked about the seat's staged marker
    (lane_validate.LaneValidator): True passes the lane with a note, False refuses it, None (it
    could not be asked) leaves the refusal this gate always gave."""
    problems, notes = [], []
    for lane in authored:
        want = (target or {}).get(lane)
        have = (current or {}).get(lane)
        if want and have and want == have:
            continue
        declaration = covers(declarations or [], lane) if want else None
        if declaration is not None:
            notes.append(
                f"lane {lane}: its firm-input digest differs from the seat's image; declared unchanged since "
                f"{str(declaration['since'])[:8]} by {declaration.get('by', '?')} ({declaration.get('date', '?')}): "
                f"{declaration.get('why', '')}"
            )
            continue
        if want and not have and isinstance(current, dict) and current:
            # A lane the current image recorded other lanes' digests beside but
            # never ran (casefile, 2026-10-26): no old-schema input can be read
            # by the new image, and its inputs were validated when staged.
            notes.append(f"lane {lane}: new on this release; staged inputs taken as they are")
            continue
        verdict = validated(lane) if (validated is not None and want and not accept) else None
        if verdict is True:
            notes.append(
                f"lane {lane}: its schema module differs from the seat's image; the seat's staged marker passes "
                "this release's own validator (the marker only: pinned files are checked when the lane boots)"
            )
            continue
        why = (
            "the seat's staged inputs do not pass this release's validator"
            if verdict is False
            else "the seat's current image recorded no lane-input digests"
            if not have
            else "the lane's firm-input schema changed"
        )
        msg = f"lane {lane}: {why}; re-stage with operator/bin/reprovision.sh {seat}"
        (notes if accept else problems).append(msg + (" (accepted by --accept-lane-inputs)" if accept else ""))
    return problems, notes


class PreflightChecker:
    def __init__(
        self,
        fly: Fly,
        r2: R2,
        declarations: LaneInputDeclarations | None = None,
        lane_validator: LaneValidator | None = None,
        rules_validator: RulesValidator | None = None,
    ) -> None:
        self.fly = fly
        self.r2 = r2
        self.declarations = declarations
        self.lane_validator = lane_validator
        self.rules_validator = rules_validator

    @classmethod
    def for_ctx(cls, ctx: Any) -> "PreflightChecker":
        """The checker a real run uses: the repo's declarations and the release's own validator."""
        return cls(
            ctx.fly,
            ctx.r2,
            LaneInputDeclarations(ctx.runner, ctx.repo),
            LaneValidator(ctx.runner, ctx.repo, ctx.r2),
            RulesValidator(ctx.runner, ctx.repo, ctx.r2),
        )

    def authored_lanes(self, seat: str) -> list[str]:
        out = []
        for lane, marker in LANE_VAULT_MARKERS.items():
            key = f"vaults/{ids.slug(seat)}/{marker}"
            present = self.r2.exists_prefix(key) if marker.endswith("/") else self.r2.head(key) is not None
            if present:
                out.append(lane)
        return out

    def refusal_now_declared(
        self, seat: str, release: dict[str, Any], detail: str | None, current_sha: str | None
    ) -> bool:
        """A `failed` rollout row of ``release`` on ``seat`` was a pure lane-input refusal, and every
        refused lane is answered now: a declaration on disk covers it, or the seat's staged marker
        passes the release's validator (the firm's inputs were corrected and republished, or the
        validator could not be asked the first time). The tick may then retry the seat instead of
        standing halted. False for any other failure, or while one lane is still unanswered."""
        lanes = refused_lanes(detail)
        if not lanes:
            return False
        sha = release.get("ss_console_sha")
        target_sha = str(sha) if sha else None
        declared = self.declarations.applying(target_sha, current_sha) if self.declarations is not None else []
        for lane in sorted(lanes):
            if covers(declared, lane) is not None:
                continue
            if self.lane_validator is not None and self.lane_validator.validates(seat, lane, target_sha) is True:
                continue
            return False
        return True

    def run(
        self,
        seat: str,
        release: dict[str, Any],
        rendered_toml: str,
        current_digest: str | None,
        accept_lanes: bool,
        current_sha: str | None = None,
    ) -> Preflight:
        digest = release.get("image_digest")
        required = (self.r2.get_json(image_key(digest, "required-env.json")) or {}).get("required") if digest else None
        if required is None:
            return Preflight(
                False, ["the release has no required-env.json in R2 (fleet build did not finish); refusing"]
            )
        deployed, staged = self.fly.secret_names(ids.app_name(seat))
        problems = check_env(required, deployed, toml_env_names(rendered_toml))
        problems += check_staged(staged, decode_json_list(release.get("declared_secrets")))
        target_lanes = self.r2.get_json(image_key(str(digest), "lane-inputs.json"))
        current_lanes = self.r2.get_json(image_key(current_digest, "lane-inputs.json")) if current_digest else None
        target_sha = release.get("ss_console_sha")
        declared = (
            self.declarations.applying(str(target_sha) if target_sha else None, current_sha)
            if self.declarations is not None
            else []
        )
        validator = self.lane_validator
        sha = str(target_sha) if target_sha else None
        lane_problems, notes = check_lanes(
            seat,
            target_lanes,
            current_lanes,
            self.authored_lanes(seat),
            accept_lanes,
            declared,
            (lambda lane: validator.validates(seat, lane, sha)) if validator is not None else None,
        )
        problems += lane_problems
        if self.rules_validator is not None:
            rules = self.rules_validator.verdict(seat, sha, current_sha)
            problems += rules.problems
            notes = [*notes, *rules.notes]
            if rules.unasked and not problems:
                # Ours and usually passing: stalled for the next tick (rollout's ToolingError path), never a halt.
                raise ToolingError("preflight: " + "; ".join(rules.unasked))
            notes += rules.unasked
        return Preflight(not problems, problems, notes)
