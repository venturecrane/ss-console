"""Every way a fetch can go wrong, for everything the Caretaker installs.

Each case puts version one on the Operator, puts version two in the vault with one
thing wrong, lets the installer look twice, puts it right, and lets it look again.
What is written down is what a person could see from outside: what the installer
answered each time, which version was in use after each look, and whether the
second look read the file again.

``fixtures/caretaker_fetch_matrix.json`` is those answers from the four separate
fetch-and-verify paths this one replaced, taken by running this same file against
them (commit 2cf23ac65). It is not regenerated to make a change pass: a cell that
moves is a change in what an Operator does when the vault or the disk fails.
"""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from core.caretaker import firm_library as library_mod
from core.caretaker import kind_proofs as proofs_mod
from core.caretaker.firm_files_loop import SpecPollLoop
from core.caretaker.seat_spec import ImageView, SpecVerifier, key_id_of
from core.caretaker.settings_loop import PollLoop
from core.caretaker.skills_loop import SkillsPollLoop
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tests import test_bundle_installer as tb
from tests import test_config_applier_main as tc
from tests import test_firm_inputs_applier as ti
from tests import test_library_seat_copy as tl
from tests import test_skills_applier as ts
from tests import test_spec_applier as tf
from tests import test_spec_applier_preferences as tp
from tests import test_spec_verifier as tv

GOLDEN = Path(__file__).parent / "fixtures" / "caretaker_fetch_matrix.json"


class NoSuchKey(Exception):
    def __init__(self) -> None:
        super().__init__("no such key")
        self.response = {"Error": {"Code": "NoSuchKey"}}


class IncompleteRead(Exception):
    """What the real client raises when a body stops early. Not an OSError."""


class _Dropped(io.BytesIO):
    """A body whose connection goes while it is being read."""

    def read(self, *args: Any) -> bytes:
        raise IncompleteRead("connection dropped while reading")


class Vault:
    """S3-shaped. ``wrong`` names the one key that misbehaves, and how."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.wrong: tuple[str, str] | None = None
        self.gets: list[str] = []

    def _how(self, key: str) -> str | None:
        return self.wrong[1] if self.wrong and self.wrong[0] == key else None

    def _served(self, key: str) -> bytes:
        how = self._how(key)
        if how == "gone" or key not in self.objects:
            raise NoSuchKey()
        data = self.objects[key]
        if how == "truncated":
            return data[: len(data) // 2]
        if how == "altered":
            return bytes([data[0] ^ 1]) + data[1:]
        if how == "longer":
            return data + b" " * (5 * 1024 * 1024)
        return data

    def head_object(self, *, Bucket: str, Key: str) -> dict:  # noqa: N803 - boto3's names
        if self._how(Key) == "head down":
            raise ConnectionError("vault unreachable")
        return {"ETag": '"' + hashlib.md5(self._served(Key)).hexdigest() + '"'}  # noqa: S324

    def get_object(self, *, Bucket: str, Key: str) -> dict:  # noqa: N803 - boto3's names
        self.gets.append(Key)
        how = self._how(Key)
        if how == "down":
            raise ConnectionError("vault unreachable")
        data = self._served(Key)
        return {"Body": _Dropped(data) if how == "dropped" else io.BytesIO(data)}

    def list_objects_v2(self, *, Bucket: str, Prefix: str, ContinuationToken: str = "") -> dict:  # noqa: N803 - boto3's names
        if self._how(Prefix) == "down":
            raise ConnectionError("vault unreachable")
        found = []
        for key in sorted(self.objects):
            if key.startswith(Prefix) and self._how(key) != "gone":
                etag = hashlib.md5(self._served(key)).hexdigest()  # noqa: S324
                found.append({"Key": key, "ETag": etag})
        return {"Contents": found, "IsTruncated": False}


class Rig:
    """One installer: how to publish a version, look once, and say what is in use."""

    keys: dict[str, str]

    def __init__(self, home: Path) -> None:
        self.home, self.vault = home, Vault()

    def publish(self, n: int) -> None:
        raise NotImplementedError

    def look(self) -> str:
        raise NotImplementedError

    def in_use(self) -> str:
        raise NotImplementedError


def _word(outcome: Any) -> str:
    return str(getattr(outcome, "value", outcome))


def _which(data: bytes | None, one: bytes, two: bytes) -> str:
    return (
        {one: "one", two: "two"}.get(data, "none" if data is None else "other")
        if data is not None
        else "none"
    )


def _read(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


class Skills(Rig):
    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.vault.put = self.vault.objects.__setitem__  # type: ignore[attr-defined]
        self.root = home / "skills-root"
        self.loop = SkillsPollLoop(
            s3_client=self.vault,
            bucket="b",
            slug=ts.SLUG,
            root=self.root,
            hermes_home=str(home),
            customer_yaml=str(home / "c.yaml"),
            image_skills=home / "image",
            capabilities_path=home / "caps.json",
            sync_runner=lambda _args: 0,
        )
        self.keys = {
            "pointer": f"vaults/{ts.SLUG}/skills-pointer.json",
            "manifest": "fleet/skills/v2.json",
            "file": "fleet/skills/objects/" + hashlib.sha256(b"body two\n").hexdigest(),
        }

    def publish(self, n: int) -> None:
        body = b"body one\n" if n == 1 else b"body two\n"
        ts.publish(self.vault, f"v{n}", {"alpha/SKILL.md": body})  # type: ignore[arg-type]

    def look(self) -> str:
        return _word(self.loop.run_once())

    def in_use(self) -> str:
        return _which(
            _read(self.root / "current/skills/alpha/SKILL.md"), b"body one\n", b"body two\n"
        )


class Bundle(Rig):
    """Looked for at boot only, so every look reads the pointer."""

    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.keys = {
            "pointer": tb.pointer_key(tb.SLUG, tb.TASKS.name),
            "manifest": tb.tarball_key(tb.TASKS.name, tb.V2).replace(".tar.zst", ".json"),
            "file": tb.tarball_key(tb.TASKS.name, tb.V2),
        }

    def publish(self, n: int) -> None:
        tb.publish(self.vault, {1: tb.V1, 2: tb.V2}[n])  # type: ignore[arg-type]

    def look(self) -> str:
        try:
            decision = tb.run(self.vault, self.home)
        except Exception:  # noqa: BLE001 - as its command line does: a crash mounts the image's copy
            return "image:none"
        return f"{decision.source}:{ {tb.V1: 'one', tb.V2: 'two'}.get(decision.version or '', 'none') }"

    def in_use(self) -> str:
        return {tb.V1: "one", tb.V2: "two"}.get(tb.current(self.home) or "", "none")


class SeatSpec(Rig):
    """Verified and reported, never installed: "in use" is the spec last named."""

    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.key = Ed25519PrivateKey.from_private_bytes(b"k" * 32)
        other = Ed25519PrivateKey.from_private_bytes(b"o" * 32)
        assert key_id_of(self.key.public_key()) != key_id_of(other.public_key())
        manifest, caps, settings = (home / n for n in ("image.json", "caps.json", "customer.yaml"))
        manifest.write_text(json.dumps({"schema_version": 1, "skills": {"matter-reader": {}}}))
        caps.write_text(json.dumps({"tools": [], "verbs": [], "action_classes": []}))
        settings.write_bytes(b"cfg\n")
        self.now = 1_800_000_000.0
        self.verifier = SpecVerifier(
            s3_client=self.vault,
            bucket="b",
            slug=tv.SLUG,
            running_yaml_path=settings,
            state_path=home / "state/state.json",
            image=ImageView(manifest_path=manifest, capabilities_path=caps),
            public_key_loader=self.key.public_key,
            clock=lambda: self.now,
        )
        self.sha = {n: hashlib.sha256(tv.canonical(self._spec(n))).hexdigest() for n in (1, 2)}
        self.keys = {
            "pointer": f"vaults/{tv.SLUG}/spec-pointer.json",
            "manifest": f"fleet/specs/{tv.SLUG}/{self.sha[2]}.json",
            "file": "fleet/skills/v2.json",
        }

    def _spec(self, n: int) -> dict:
        raw = json.dumps({"version": f"v{n}", "needs": {}, "files": {}}).encode()
        self.vault.objects[f"fleet/skills/v{n}.json"] = raw
        named = {
            "manifest_key": f"fleet/skills/v{n}.json",
            "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        }
        return tv.make_spec(compiled_from=str(n) * 40, skills=named)

    def publish(self, n: int) -> None:
        tv.publish(self.vault.objects, self._spec(n), self.key)

    def look(self) -> str:
        self.now += 15
        verdict = self.verifier.step()
        return "None" if verdict is None else ":".join([verdict.verdict, *verdict.unmet])

    def in_use(self) -> str:
        state = _read(self.home / "state/state.json")
        named = json.loads(state).get("spec_sha256") if state else None
        return {self.sha[1]: "one", self.sha[2]: "two"}.get(named, "none")


class _FirmFiles(Rig):
    slug = "acme"

    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.specs = home / "specs"
        self.loop = SpecPollLoop(
            s3_client=self.vault, bucket="b", slug=self.slug, spec_dir=self.specs
        )


class Forms(_FirmFiles):
    slug = tf.SLUG

    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.keys = {"file": f"vaults/{tf.SLUG}/output-classes.json"}

    def publish(self, n: int) -> None:
        self.vault.objects[self.keys["file"]] = tf._doc({"staff": {"voice": f"Form number {n}."}})

    def look(self) -> str:
        return _word(self.loop.run_once())

    def in_use(self) -> str:
        for path in sorted(self.specs.glob("classes/**/*")):
            text = path.read_text() if path.is_file() else ""
            for n, word in ((1, "one"), (2, "two")):
                if f"Form number {n}." in text:
                    return word
        return "none"


class Library(_FirmFiles):
    slug = tl.SLUG

    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.keys = {
            "list": library_mod.library_prefix(tl.SLUG),
            "manifest": library_mod.ledger_key(tl.SLUG),
            "file": library_mod.copy_key(tl.SLUG, hashlib.sha256(tl.B).hexdigest()),
        }

    def publish(self, n: int) -> None:
        body = {1: tl.A, 2: tl.B}[n]
        self.vault.objects.update(tl._vault((tl._entry("memo", body), body)).objects)

    def look(self) -> str:
        return _word(self.loop._run_library_once())

    def in_use(self) -> str:
        found = [p.read_bytes() for p in self.specs.glob("library/**/*.docx")]
        return _which(found[0] if found else None, tl.A, tl.B)


class Preferences(_FirmFiles):
    slug = tp.SLUG

    def __init__(self, home: Path) -> None:
        super().__init__(home)
        (self.key,) = tp._seed("pat@firm.example")
        self.keys = {"list": self.key.rsplit("/", 1)[0] + "/", "file": self.key}

    def publish(self, n: int) -> None:
        self.vault.objects[self.key] = tp._pref_bytes("pat@firm.example", f"Preference {n}.")

    def look(self) -> str:
        return _word(self.loop._run_preferences_once())

    def in_use(self) -> str:
        text = "".join(p.read_text() for p in self.specs.glob("preferences/*") if p.is_file())
        return "one" if "Preference 1." in text else "two" if "Preference 2." in text else "none"


class Settings(Rig):
    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.keys = {"file": f"vaults/{tc.SLUG}/customer.yaml"}
        self.bodies = {
            1: tc._yaml(internal_write="autonomous"),
            2: tc._yaml(internal_write="refused"),
        }
        self.loop = tc._loop(home, self.vault, tc.FakeAudit())
        assert isinstance(self.loop, PollLoop)

    def publish(self, n: int) -> None:
        self.vault.objects[self.keys["file"]] = self.bodies[n]

    def look(self) -> str:
        return _word(self.loop.run_once())

    def in_use(self) -> str:
        return _which(_read(self.home / "customer.yaml"), self.bodies[1], self.bodies[2])


class KindProofs(Rig):
    BODIES = {
        n: f"schema: 1\nlanes:\n  document-drafter.memo:\n    evidence: vfy_{n}\nrevoked: []\n".encode()
        for n in (1, 2)
    }

    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.keys = {"file": "vaults/acme/kind-proofs.yaml"}
        self.target = home / "kind-proofs.yaml"
        self.step = proofs_mod.WorkKindProofsAdopter(
            s3_client=self.vault, bucket="b", slug="acme", target=self.target, chown=lambda _p: None
        ).step

    def publish(self, n: int) -> None:
        self.vault.objects[self.keys["file"]] = self.BODIES[n]

    def look(self) -> str:
        return _word(self.step())

    def in_use(self) -> str:
        return _which(_read(self.target), self.BODIES[1], self.BODIES[2])


class FirmInputs(Rig):
    def __init__(self, home: Path) -> None:
        super().__init__(home)
        self.applier, *_ = ti.world.__wrapped__(home)  # type: ignore[attr-defined]
        self.applier.s3_client = self.vault
        base = f"vaults/{ti.SLUG}/litigation/"
        self.keys = {
            "pointer": base + "litigation-firm.yaml",
            "list": base,
            "file": base + "prompts/a.txt",
        }

    def publish(self, n: int) -> None:
        self.vault.objects[self.keys["pointer"]] = f"budget: {n}\n".encode()
        self.vault.objects[self.keys["file"]] = b"prompt\n"

    def look(self) -> str:
        return _word(self.applier.tick()["litigation"])

    def in_use(self) -> str:
        kind = next(x for x in self.applier.kinds if x.name == "litigation")
        return _which(
            _read(kind.live(self.applier.config_dir) / kind.marker), b"budget: 1\n", b"budget: 2\n"
        )


RIGS: dict[str, Callable[[Path], Rig]] = {
    "skills": Skills,
    "tasks bundle": Bundle,
    "seat spec": SeatSpec,
    "firm forms": Forms,
    "firm library": Library,
    "firm preferences": Preferences,
    "settings": Settings,
    "kind proofs": KindProofs,
    "firm inputs": FirmInputs,
}
FAULTS = ("head down", "down", "dropped", "gone", "truncated", "altered", "longer")
LISTED = ("down",)


def _look(rig: Rig) -> str:
    try:
        return rig.look()
    except Exception:  # noqa: BLE001 - the loop's catch-all: logged, and the next look is made
        return "raised"


def _leftovers(rig: Rig) -> bool:
    return any(p.name.startswith((".staging-", ".current-", ".tmp")) for p in rig.home.rglob("*"))


def play(rig: Rig, spoil: Callable[[], Callable[[], None]], spoiled: str) -> dict[str, Any]:
    rig.publish(1)
    first = _look(rig)
    assert rig.in_use() == "one", f"version one did not install: {first}"
    rig.publish(2)
    mend = spoil()
    looks = []
    for _ in range(2):
        before = len(rig.vault.gets)
        looks.append([_look(rig), rig.in_use(), spoiled in rig.vault.gets[before:]])
    left = _leftovers(rig)
    mend()
    looks.append([_look(rig), rig.in_use(), None])
    return {
        "first look": looks[0],
        "second look": looks[1],
        "once mended": looks[2][:2],
        "left behind": left,
    }


def _vault_case(make: Callable[[Path], Rig], part: str, fault: str, home: Path) -> dict[str, Any]:
    rig = make(home)

    def spoil() -> Callable[[], None]:
        rig.vault.wrong = (rig.keys[part], fault)
        return lambda: setattr(rig.vault, "wrong", None)

    return play(rig, spoil, rig.keys[part])


def _disk_case(make: Callable[[Path], Rig], home: Path) -> dict[str, Any]:
    rig, patch = make(home), pytest.MonkeyPatch()

    def spoil() -> Callable[[], None]:
        def full(*_args: Any, **_kw: Any) -> None:
            raise OSError(errno.ENOSPC, "No space left on device")

        patch.setattr(os, "replace", full)
        return patch.undo

    try:
        return play(rig, spoil, next(iter(rig.keys.values())))
    finally:
        patch.undo()


def _older_case(make: Callable[[Path], Rig], home: Path) -> dict[str, Any]:
    """Version two is in use and the vault is put back to version one."""
    rig = make(home)
    rig.publish(1)
    _look(rig)
    rig.publish(2)
    _look(rig)
    assert rig.in_use() == "two"
    rig.publish(1)
    return {"look": [_look(rig), rig.in_use()]}


def _signature_case(home: Path) -> dict[str, Any]:
    rig = SeatSpec(home)

    def spoil() -> Callable[[], None]:
        good = rig.vault.objects[rig.keys["pointer"]]
        tv.publish(rig.vault.objects, rig._spec(2), rig.key, sign_bytes=b"other bytes")
        return lambda: rig.vault.objects.__setitem__(rig.keys["pointer"], good)

    return play(rig, spoil, rig.keys["pointer"])


def cases() -> dict[str, Callable[[Path], dict[str, Any]]]:
    table: dict[str, Callable[[Path], dict[str, Any]]] = {}
    parts = {
        "skills": ("pointer", "manifest", "file"),
        "tasks bundle": ("pointer", "manifest", "file"),
        "seat spec": ("pointer", "manifest", "file"),
        "firm forms": ("file",),
        "firm library": ("list", "manifest", "file"),
        "firm preferences": ("list", "file"),
        "settings": ("file",),
        "kind proofs": ("file",),
        "firm inputs": ("pointer", "list", "file"),
    }
    for name, make in RIGS.items():
        for part in parts[name]:
            for fault in LISTED if part == "list" else FAULTS:
                table[f"{name} / {part} / {fault}"] = lambda home, m=make, p=part, f=fault: (
                    _vault_case(m, p, f, home)
                )
        table[f"{name} / disk full"] = lambda home, m=make: _disk_case(m, home)
        table[f"{name} / older version"] = lambda home, m=make: _older_case(m, home)
    table["seat spec / bad signature"] = _signature_case
    return table


#: The only cells that are not what they were: what each changes in the recorded
#: answer. Version one stays in use and version two installs once mended, in all.
_A_FAULT_LIKE_ANY_OTHER = {
    # A connection lost while a body was being read escaped these two as a raw
    # error and ended the whole look, the firm's forms with it. It is now the
    # same fault as an unreachable vault: this source waits, the others go on.
    "first look": ["None", "one", True],
    "second look": ["None", "one", True],
}
MOVED: dict[str, dict[str, Any]] = {
    "firm library / file / dropped": _A_FAULT_LIKE_ANY_OTHER,
    "firm library / manifest / dropped": _A_FAULT_LIKE_ANY_OTHER,
    "firm preferences / file / dropped": _A_FAULT_LIKE_ANY_OTHER,
    # A half-written staging folder waited for the next install to clear it.
    "skills / file / down": {"left behind": False},
    "skills / file / dropped": {"left behind": False},
    # The same lost connection crashed the installer, which then ran the copy
    # built into the image though the version before was whole on the disk.
    "tasks bundle / file / dropped": {
        "first look": ["on-disk:one", "one", True],
        "second look": ["on-disk:one", "one", True],
    },
}

#: Files that carry no digest: what the vault serves is what there is to check.
#: Firm inputs are judged by the kind's own validator, and the rig's stub passes them.
UNSIGNED = {"firm inputs"}

CASES = cases()


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_failed_fetch_ends_as_it_always_has(case: str, tmp_path: Path) -> None:
    got = CASES[case](tmp_path)
    was = json.loads(GOLDEN.read_text("utf-8"))[case]
    assert got == {**was, **MOVED.get(case, {})}


def test_every_recorded_case_is_still_asked() -> None:
    recorded = json.loads(GOLDEN.read_text("utf-8"))
    assert set(recorded) == set(CASES)
    assert all(recorded[case] != {**recorded[case], **change} for case, change in MOVED.items())


def test_nothing_unverified_is_ever_in_use_and_nothing_good_stays_refused() -> None:
    """The two promises, read off the record itself rather than off one case."""
    for case, was in json.loads(GOLDEN.read_text("utf-8")).items():
        if "older version" in case:
            continue
        now = {**was, **MOVED.get(case, {})}
        name, fault = case.split(" / ")[0], case.split(" / ")[-1]
        if name == "seat spec":
            continue  # reported, never installed
        if name not in UNSIGNED and fault in ("truncated", "altered"):
            assert now["first look"][1] == "one", case
        # Judged and refused waits for its pointer to change; a fault never does.
        judged = now["first look"][0] == "rejected"
        assert now["once mended"][1] == "two" or judged, case
