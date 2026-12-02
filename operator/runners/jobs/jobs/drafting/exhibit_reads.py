"""The paid page readers of the exhibit build, each priced before anything is spent.

WHY (plan 2026-12-01, "The design" steps 2 to 4). ``exhibits.read_pages``
decides every page code can decide at $0. Three kinds of page are left, and
each gets one model reading whose answer is a value from a closed list; code
decides what that value means (``exhibit_stage``):

1. **A page with no usable text layer** (a scan, a photo, a garbled layer):
   its text, read from the page picture by the lane's own transcription
   (``stages/vision``'s prompt and renderer, ``demand/transcribe``'s page
   store, so a page a chronology already read for the same file is free).
   Code then reads that text exactly as it reads a text page. A read that
   does not come back (``FAILED`` or ``REFUSED``) is a ``read_failed`` hold.
2. **What kind of page it is**, for a read scan code still calls a record
   (a typed page's kind is code's narrow rules alone, 2026-12-02): one batch
   request for up to ``classify.BATCH`` pictures, answering per page
   ``sender``, ``addressee`` and ``kind`` from :data:`PARTIES` and
   :data:`KINDS`. Only ``kind`` decides anything, and only a ``blank`` leaves
   a page out (``exhibits.READ_LEAVE_OUT``); every other kind names a kept
   page for review. An answer that does not cover every page asked, or names a
   value off the lists, is asked once more, then is a ``batch_short`` hold.
3. **Whose page**, when code tied a record page to no one: one picture look
   with the chronology's proven prompt (``stages/whose_page``: 15 of 15
   other-person pages caught, 0 of 77 client pages misread), answering a
   ``subject`` from ``whose_page.SUBJECTS``.

Every answer is saved under the page (file id, page), the prompt's hash and
the model, so a resumed job never pays for a page twice. :func:`price` is the
upper bound the stage holds against the job's cost cap before the first call.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Generator, Iterator

from ..limits import LimitHold
from ..stages import whose_page

READS = "exhibit-reads.jsonl"
LOOKS = "exhibit-looks.json"
KINDS_FILE = "exhibit-kinds.json"
#: The ledger stage every exhibit reading is priced under.
STAGE = "exhibits"
CONCURRENCY = 4
#: Each kind batch and each look is asked at most this many times (an answer off
#: the list is asked again); the price counts every one (review 2026-12-02).
TRIES = 2
#: Page pictures rendered at most at once for reads and looks (each up to about
#: 1.5 MB as base64): a fixed bound whatever the matter's size.
CHUNK = CONCURRENCY * 4
PARTIES = ("firm", "provider", "insurer", "defense", "court", "client", "other", "none")
KINDS = (
    "record", "bill", "imaging", "lien", "cover", "request_letter", "authorization", "vendor_index", "blank",
    "correspondence", "recorded_statement", "invoice", "settlement_statement", "unknown",
)  # fmt: skip
#: One page of a kind batch, for the price: a page picture at the classifier's
#: 110 dpi and its label in, one short JSON row out. GUESS until a replay
#: measures it (a letter page at 110 dpi is about 1,500 image tokens).
KIND_IN_TOKENS, KIND_OUT_TOKENS = 1_700, 40
KIND_MAX_TOKENS = 1_600
KIND_SYSTEM = (
    "You are shown pages from a law firm's case file, each labelled. For EACH page answer three values, "
    "each exactly one word from its list.\n"
    f"sender (who wrote or sent the page): {', '.join(PARTIES)}\n"
    f"addressee (who it is written or sent to): {', '.join(PARTIES)}\n"
    f"kind: {', '.join(KINDS)}\n"
    "firm means the law firm named below or its staff. record is a medical or other record of care; bill an "
    "itemized bill or ledger of charges; imaging an imaging report or image; lien a lien notice; cover a fax or "
    "vendor cover sheet; request_letter a letter asking for records; authorization a signed release; "
    "vendor_index a vendor's index or word index of the pages; blank a page with nothing on it; correspondence "
    "any other letter or email; recorded_statement a transcript of a recorded statement; invoice a vendor's or "
    "the firm's invoice; settlement_statement a settlement or disbursement statement; unknown anything else. "
    "A letter or report by a provider about the patient's care, injuries or treatment is record, whoever it is "
    "addressed to. "
    "Never name a person. Reply with one JSON object only, keyed by page label, each value "
    '{"sender": ..., "addressee": ..., "kind": ...}.\nThe law firm: '
)
_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S)

Key = tuple[str, int]


class ReadFailed(RuntimeError):
    """A reading that did not come back: ``code`` is the hold's reason key."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _image(b64: str) -> dict[str, Any]:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}}


def _load(p: Path) -> dict[str, Any]:
    try:
        got = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def _save(p: Path, body: dict[str, Any]) -> None:
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(body, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(p)


# ---- the price ------------------------------------------------------------------------------
def price(
    pricing: Any, usd_per_page: float, look_model: str, kind_model: str, *, reads: int, kinds: int, looks: int
) -> dict[str, Any]:
    """Dollars for at most ``reads`` picture reads, ``kinds`` kind answers and
    ``looks`` whose-page looks. Raises ``budget.BudgetError`` when the rate
    card has no row for a model (never priced at zero)."""

    def usd(model: str, tin: float, tout: float) -> float:
        r = pricing.rate_for(model)
        return (tin * r.input_per_million_cents + tout * r.output_per_million_cents) / 1e8

    parts = {
        "reads": round(reads * usd_per_page, 4),
        "kinds": round(kinds * usd(kind_model, KIND_IN_TOKENS, KIND_OUT_TOKENS), 4),
        "looks": round(looks * usd(look_model, whose_page.LOOK_IN_TOKENS, whose_page.LOOK_OUT_TOKENS), 4),
    }
    return {"pages": {"reads": reads, "kinds": kinds, "looks": looks}, "parts": parts,
            "usd": round(sum(parts.values()), 2)}  # fmt: skip


# ---- the readers ----------------------------------------------------------------------------
class Readers:
    """The three readings for one job, through its paid doorway, each cached
    in the job's data directory. ``sources``: file id -> its pulled file."""

    def __init__(
        self,
        data: Path,
        doorway: Any,
        sources: dict[str, Path],
        *,
        read_model: str,
        kind_model: str,
        look_model: str,
        firm: str,
        matter_id: str = "",
        record_to: Path | None = None,
        log: Callable[[str], None] = print,
        ceiling: Callable[[], None] | None = None,
    ) -> None:
        self.data, self.doorway, self.sources, self.log = Path(data), doorway, sources, log
        self.read_model, self.kind_model, self.look_model, self.firm = read_model, kind_model, look_model, firm
        self.matter_id, self.record_to = matter_id, record_to
        #: Called before every paid call; raises ``ReadFailed`` (``over_price``) once
        #: the readings have spent the exhibits' own price (``exhibit_stage.ceiling``).
        self.ceiling = ceiling or (lambda: None)

    def _pictures(self, pages: list[Key]) -> Generator[tuple[Key, str], None, None]:
        """Each page's picture, rendered as it is asked for, never all at once.
        A page that cannot be rendered is skipped (its reading does not come back)."""
        import pymupdf

        from ..stages.vision import render_page

        for fid in dict.fromkeys(k[0] for k in pages if k[0] in self.sources):
            with pymupdf.open(str(self.sources[fid])) as doc:
                for k in (k for k in pages if k[0] == fid and k[1] <= len(doc)):
                    try:
                        yield k, render_page(doc[k[1] - 1], self.log, fid, k[1])
                    except Exception as exc:  # noqa: BLE001 - a page that will not render is a reading that did not come back
                        self.log(f"  exhibit page {fid} p{k[1]} did not render: {type(exc).__name__}")

    def _each(self, pages: list[Key], one: Callable[[tuple[Key, str]], Any], done: Callable[[Any], None]) -> None:
        """``one`` for each page's picture, :data:`CHUNK` pictures at a time,
        ``CONCURRENCY`` calls at once; ``done`` records every result that came
        back, also when a sibling raised (so a resume never pays for it twice).
        WHY (release review 2026-12-02): every picture rendered up front passed
        the lane's memory on a large matter, and a raised call dropped its
        siblings' finished reads unrecorded."""
        pics = self._pictures(pages)
        err: BaseException | None = None
        with ThreadPoolExecutor(max_workers=CONCURRENCY) as ex:
            while err is None:
                chunk = list(itertools.islice(pics, CHUNK))
                if not chunk:
                    break
                for fut in [ex.submit(one, job) for job in chunk]:
                    try:
                        done(fut.result())
                    except (LimitHold, ReadFailed) as exc:
                        err = err or exc
        pics.close()
        if err is not None:
            raise err

    # -- 1. the text of a page with no usable text layer ------------------------------------
    def stored(self, pages: list[Key]) -> dict[Key, str]:
        """What this job already read, then what the shared page store holds,
        each with its handwriting field removed; nothing paid. A read that did
        not come back is not kept, so a resumed job asks for it again."""
        from ..matter import paid as matter_paid, policy as matter_policy, store as page_store_mod
        from ..stages.vision import FAILED, REFUSED, split_handwriting_field

        want = set(pages)
        out = {k: split_handwriting_field(str(r["text"]))[1] for r in _jsonl(self.data / READS)
               if (k := (str(r["id"]), int(r["page"]))) in want and r["text"] not in (FAILED, REFUSED)}  # fmt: skip
        store = page_store_mod.from_env("drafting", read_only=True, log=self.log)
        if not store.on:
            return out
        method = matter_paid.method(matter_policy.DRAFTING, self.read_model).version
        shas: dict[str, str] = {}
        for k in pages:
            if k in out or k[0] not in self.sources:
                continue
            try:
                shas.setdefault(k[0], matter_paid.sha_file(self.sources[k[0]]))
            except OSError:
                continue
            hit = store.get(shas[k[0]], k[1], method, self.matter_id)
            if hit is not None and hit not in (FAILED, REFUSED):
                out[k] = split_handwriting_field(hit)[1]
        return out

    def _store(self) -> Any:
        from ..demand import transcribe

        return transcribe._Store("drafting", self.read_model, self.matter_id, self.log, self.record_to)

    def _row(self, fid: str) -> dict[str, Any]:
        return {"id": fid, "source_path": str(self.sources[fid]), "name": fid}

    def read(self, pages: list[Key]) -> dict[Key, str]:
        """Each page's text, from this job's reads, the page store, or one paid
        read; raises ``ReadFailed`` (``read_failed``) when one did not come back."""
        from ..stages.vision import FAILED, MAX_TOKENS, REFUSED, SYSTEM, page_item
        from ..stages.vision import split_handwriting_field

        st = self._store()
        have = self.stored(pages)

        def one(job: tuple[Key, str]) -> tuple[Key, str, str | None]:
            (fid, n), b64 = job
            item = page_item(self._row(fid), n, b64)
            self.ceiling()
            try:
                res = self.doorway.call(STAGE, model=self.read_model, system=SYSTEM, messages=item.messages,
                                        max_tokens=MAX_TOKENS, effort="", custom_id=f"exhibit-read-{fid}-p{n}")  # fmt: skip
            except LimitHold:
                raise
            except Exception as exc:  # noqa: BLE001 - a read that did not come back is a hold, never a guess
                self.log(f"  exhibit read {fid} p{n}: {str(exc)[:200]}")
                return (fid, n), FAILED, None
            refused = str(getattr(res, "stop_reason", "") or "") == "refusal"
            return (fid, n), (REFUSED if refused else str(res.text or "")), getattr(res, "stop_reason", None)

        def done(got: tuple[Key, str, str | None]) -> None:
            k, text, stop = got
            _append(self.data / READS, {"id": k[0], "page": k[1], "text": text})
            st.store.put(st.sha(self._row(k[0])), k[1], st.method, text, self.matter_id, stop_reason=stop)
            have[k] = text

        try:
            self._each([k for k in pages if k not in have], one, done)
        finally:
            st.store.flush()
        missing = [k for k in pages if k not in have or have[k] in (FAILED, REFUSED)]
        if missing:
            raise ReadFailed("read_failed", f"{len(missing)} page read(s) did not come back")
        return {k: split_handwriting_field(v)[1] for k, v in have.items()}

    # -- 2. what kind of page a scan is -----------------------------------------------------
    def kinds(self, pages: list[Key]) -> dict[Key, dict[str, str]]:
        """``{sender, addressee, kind}`` per page, each from its closed list.
        Pictures are made one batch at a time (``classify._batches`` takes a generator)."""
        import pymupdf

        from ..stages.classify import _batches, _png

        sha = _sha(KIND_SYSTEM + self.firm)
        cache = _load(self.data / KINDS_FILE)

        def key(k: Key) -> str:
            return f"{k[0]}:{k[1]}:{sha}:{self.kind_model}"

        todo = [k for k in pages if key(k) not in cache]

        def pngs() -> Iterator[tuple[str, str]]:
            for fid in dict.fromkeys(k[0] for k in todo if k[0] in self.sources):
                with pymupdf.open(str(self.sources[fid])) as doc:
                    for k in (k for k in todo if k[0] == fid and k[1] <= len(doc)):
                        yield f"{fid}.{k[1]}", _png(doc, k[1])

        for batch in _batches(pngs()):
            got = self._kind_batch(batch)
            for label, ans in got.items():
                fid, _, n = label.rpartition(".")
                cache[key((fid, int(n)))] = ans
            _save(self.data / KINDS_FILE, cache)
        out = {k: cache[key(k)] for k in pages if key(k) in cache}
        if len(out) != len(pages):
            raise ReadFailed("batch_short", f"{len(pages) - len(out)} page(s) have no kind answer")
        return out

    def _kind_batch(self, batch: list[tuple[str, str]]) -> dict[str, dict[str, str]]:
        content: list[dict[str, Any]] = []
        for label, png in batch:
            content += [{"type": "text", "text": f"page {label}:"}, _image(png)]
        for attempt in range(1, TRIES + 1):
            self.ceiling()
            try:
                r = self.doorway.call(STAGE, model=self.kind_model, system=KIND_SYSTEM + self.firm, max_tokens=KIND_MAX_TOKENS,
                                      messages=[{"role": "user", "content": content}], effort="",
                                      custom_id=f"exhibit-kind-{batch[0][0]}-{attempt}")  # fmt: skip
            except LimitHold:
                raise
            except Exception as exc:
                raise ReadFailed("batch_short", f"a kind request failed: {str(exc)[:200]}") from exc
            got = parse_kinds(str(r.text or ""), [lbl for lbl, _ in batch])
            if got is not None:
                return got
        raise ReadFailed("batch_short", f"a kind answer for {len(batch)} page(s) did not cover them")

    # -- 3. whose page ----------------------------------------------------------------------
    def looks(self, pages: list[Key], client: str, dob: str | None) -> dict[Key, str]:
        """One look per page (``whose_page``'s prompt): its ``subject``."""
        cache = _load(self.data / LOOKS)

        def key(k: Key) -> str:
            return f"{k[0]}:{k[1]}:{whose_page.prompt_sha()}:{self.look_model}"

        said = f"Client: {client}, date of birth {dob or 'not on file'}."

        def one(job: tuple[Key, str]) -> tuple[Key, str | None]:
            (fid, n), b64 = job
            for attempt in range(1, TRIES + 1):
                self.ceiling()
                try:
                    r = self.doorway.call(STAGE, model=self.look_model, system=whose_page.system(),
                                          messages=[{"role": "user", "content": [
                                              {"type": "text", "text": f"{said} Page {n}."}, _image(b64)]}],
                                          max_tokens=whose_page.MAX_TOKENS, custom_id=f"exhibit-look-{fid}-p{n}-{attempt}")  # fmt: skip
                except LimitHold:
                    raise
                except Exception as exc:  # noqa: BLE001 - a look that did not come back is a hold
                    self.log(f"  exhibit look {fid} p{n}: {str(exc)[:200]}")
                    return (fid, n), None
                if str(getattr(r, "stop_reason", "") or "") == "refusal":
                    return (fid, n), None
                got = whose_page.parse(str(r.text or ""))
                if got is not None:
                    return (fid, n), got
            return (fid, n), whose_page.UNREADABLE

        def done(got: tuple[Key, str | None]) -> None:
            if got[1] is not None:
                cache[key(got[0])] = got[1]

        try:
            self._each([k for k in pages if key(k) not in cache], one, done)
        finally:
            _save(self.data / LOOKS, cache)
        out = {k: str(cache[key(k)]) for k in pages if key(k) in cache}
        if len(out) != len(pages):
            raise ReadFailed("look_failed", f"{len(pages) - len(out)} whose-page look(s) did not come back")
        return out


def parse_kinds(text: str, labels: list[str]) -> dict[str, dict[str, str]] | None:
    """The batch's answer for exactly ``labels``, every value from its list; else None."""
    m = _FENCE.match(text or "")
    try:
        got = json.loads(m.group(1) if m else text or "")
    except ValueError:
        return None
    if not isinstance(got, dict):
        return None
    out: dict[str, dict[str, str]] = {}
    for lbl in labels:
        row = got.get(lbl)
        if not isinstance(row, dict):
            return None
        s, a, k = row.get("sender"), row.get("addressee"), row.get("kind")
        if s not in PARTIES or a not in PARTIES or k not in KINDS:
            return None
        out[lbl] = {"sender": str(s), "addressee": str(a), "kind": str(k)}
    return out


def _jsonl(p: Path) -> list[dict[str, Any]]:
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and "id" in row and "page" in row and "text" in row:
            out.append(row)
    return out


def _append(p: Path, row: dict[str, Any]) -> None:
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
