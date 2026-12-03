"""The paid page readers of the exhibit build, each priced before anything is spent.

WHY (plan 2026-12-01, "The design"; cost redesign after rehearsal 2,
2026-12-02). ``exhibits.read_pages`` decides every page code can decide at
$0. Two readings are left, each a value code acts on:

1. **A page with no usable text layer** (a scan, a photo, a garbled layer)
   that is not blank to code (``exhibits._ink``): its text, read from the page
   picture by the lane's own transcription (``stages/vision``'s prompt and
   renderer, ``demand/transcribe``'s page store, so a page a chronology
   already read for the same file is free). Code then reads that text exactly
   as it reads a typed page: its kind by the same narrow rules and the firm's
   page rules, whose page it is by the same dates of birth, names, record
   numbers and neighbours. A read that does not come back (``FAILED`` or
   ``REFUSED``) is a ``read_failed`` hold.
2. **Whose page**, only for a page code still ties to no one: one picture
   look with the chronology's proven prompt (``stages/whose_page``: 15 of 15
   other-person pages caught, 0 of 77 client pages misread), answering a
   ``subject`` from ``whose_page.SUBJECTS``.

There is no third, kind reading. WHY (rehearsal 2, 2026-12-02): a scanned
page paid for a read, a kind answer and a look, asked twice each, 14 to 46 USD
a matter against a 10 USD cap; the kind answer left out only blank pages,
which code now finds at $0 from the picture's ink. The transcription is never
told the client, so it cannot write the client's date of birth and name onto
another person's page: code confirms a read page as the client's only from
what the page shows, and every page it cannot confirm is looked at.

Every answer is saved under the page (file id, page), the prompt's hash and
the model, so a resumed job never pays for a page twice. :func:`price` is the
one-try price the stage holds against the job's cost cap before the first
call; a second ask (an answer off the list) is made only inside that price
(``exhibit_stage.ceiling``), so the cap is never passed.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Generator

from ..limits import LimitHold
from ..stages import whose_page

READS = "exhibit-reads.jsonl"
LOOKS = "exhibit-looks.json"
#: The ledger stage every exhibit reading is priced under.
STAGE = "exhibits"
CONCURRENCY = 4
#: Each look is asked this many times, as priced. An answer off the list is
#: ``UNREADABLE``: the page stays unconfirmed, kept and named. WHY (review round
#: 8, 2026-12-02): a second ask past a one-ask price could spend and then hold.
TRIES = 1
#: Page pictures rendered at most at once for reads and looks (each up to about
#: 1.5 MB as base64): a fixed bound whatever the matter's size.
CHUNK = CONCURRENCY * 4
#: The readings log their progress every this many pages (counts only).
PROGRESS_EVERY = 100

Key = tuple[str, int]


class ReadFailed(RuntimeError):
    """A reading that did not come back: ``code`` is the hold's reason key."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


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
def look_usd(pricing: Any, look_model: str) -> float:
    """One whose-page look. Raises ``budget.BudgetError`` when the rate card
    has no row for the model (never priced at zero)."""
    r = pricing.rate_for(look_model)
    return (whose_page.LOOK_IN_TOKENS * r.input_per_million_cents
            + whose_page.LOOK_OUT_TOKENS * r.output_per_million_cents) / 1e8  # fmt: skip


#: One picture read's tokens: the page's picture (1,800, the chronology's own
#: per-picture figure, ``medchron/update/review_pages.PAGE_TOKENS``) with the
#: read's instructions in, one dense page's transcription out. NOT measured on
#: the exhibit reads: it keeps a read model dearer than the firm's scanned-page
#: rate from being priced at that rate.
READ_IN_TOKENS, READ_OUT_TOKENS = 2_100, 800


def read_usd(pricing: Any, usd_per_page: float, read_model: str | None) -> float:
    """One picture read: the firm's scanned-page rate or the read model's rate
    card price, whichever is larger. The firm's rate alone when the card has no
    row for the model (as before). WHY (review r32, 2026-12-02): a read priced at
    the firm's rate under a dearer model spent past the exhibits' price."""
    from ..budget import BudgetError

    if not read_model:
        return usd_per_page
    try:
        r = pricing.rate_for(read_model)
    except BudgetError:
        return usd_per_page
    card = (READ_IN_TOKENS * r.input_per_million_cents + READ_OUT_TOKENS * r.output_per_million_cents) / 1e8
    return max(usd_per_page, card)


def price(pricing: Any, usd_per_page: float, look_model: str, *, reads: int, looks: int,
          read_model: str | None = None) -> dict[str, Any]:  # fmt: skip
    """Dollars for ``reads`` picture reads (:func:`read_usd`) and ``looks``
    whose-page looks, each asked once."""
    per = read_usd(pricing, usd_per_page, read_model)
    parts = {"reads": round(reads * per, 4), "looks": round(looks * look_usd(pricing, look_model), 4)}
    return {"pages": {"reads": reads, "looks": looks}, "parts": parts, "usd": round(sum(parts.values()), 2)}


# ---- the readers ----------------------------------------------------------------------------
class Readers:
    """The two readings for one job, through its paid doorway, each cached
    in the job's data directory. ``sources``: file id -> its pulled file."""

    def __init__(
        self,
        data: Path,
        doorway: Any,
        sources: dict[str, Path],
        *,
        read_model: str,
        look_model: str,
        matter_id: str = "",
        record_to: Path | None = None,
        log: Callable[[str], None] = print,
        ceiling: Callable[[float], None] | None = None,
        call_usd: tuple[float, float] = (0.0, 0.0),
    ) -> None:
        self.data, self.doorway, self.sources, self.log = Path(data), doorway, sources, log
        self.read_model, self.look_model = read_model, look_model
        self.matter_id, self.record_to = matter_id, record_to
        #: Called before every paid call with the dollars reserved for the calls in
        #: flight, this one included; raises ``ReadFailed`` (``over_price``) once the
        #: spend plus those would pass the exhibits' own price (``exhibit_stage.ceiling``).
        self.ceiling = ceiling or (lambda _reserved: None)
        #: One read's and one look's price, as priced (:func:`read_usd`, :func:`look_usd`).
        self.call_usd = call_usd
        self._lock = threading.Lock()
        self._inflight = 0.0
        self._sha: str | None = None

    @contextlib.contextmanager
    def _reserved(self, usd: float) -> Generator[None, None, None]:
        """The ceiling checked with every call in flight counted, then this call's
        price held until it returns. WHY (review r32, 2026-12-02): four calls at
        once each passed the check before any of their costs landed, so the
        readings could spend up to four calls past their price."""
        with self._lock:
            self.ceiling(self._inflight + usd)
            self._inflight += usd
        try:
            yield
        finally:
            with self._lock:
                self._inflight -= usd

    def _pictures(self, pages: list[Key]) -> Generator[tuple[Key, str], None, None]:
        """Each page's picture, rendered as it is asked for, never all at once.
        A page that cannot be rendered is skipped (its reading does not come back)."""
        import pymupdf

        from ..stages.vision import render_page

        per: dict[str, list[Key]] = {}
        for k in pages:
            if k[0] in self.sources:
                per.setdefault(k[0], []).append(k)
        for fid, mine in per.items():
            with pymupdf.open(str(self.sources[fid])) as doc:
                for k in (k for k in mine if k[1] <= len(doc)):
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
        n = said = 0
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
                n += len(chunk)
                if n - said >= PROGRESS_EVERY:
                    said = n
                    self.log(f"  exhibit readings: {n} of {len(pages)} page(s) asked")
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
            try:
                with self._reserved(self.call_usd[0]):
                    res = self.doorway.call(STAGE, model=self.read_model, system=SYSTEM, messages=item.messages,
                                            max_tokens=MAX_TOKENS, effort="", custom_id=f"exhibit-read-{fid}-p{n}")  # fmt: skip
            except (LimitHold, ReadFailed):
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

    # -- 2. whose page ----------------------------------------------------------------------
    def _look_key(self, k: Key) -> str:
        if self._sha is None:
            self._sha = whose_page.prompt_sha()  # the prompt is fixed: hashed once, not once a page
        return f"{k[0]}:{k[1]}:{self._sha}:{self.look_model}"

    def looked(self, pages: list[Key]) -> dict[Key, str]:
        """The looks this job already has, nothing paid (a replay's answers)."""
        cache = _load(self.data / LOOKS)
        return {k: str(cache[self._look_key(k)]) for k in pages if self._look_key(k) in cache}

    def looks(self, pages: list[Key], client: str, dob: str | None) -> dict[Key, str]:
        """One look per page (``whose_page``'s prompt): its ``subject``."""
        cache = _load(self.data / LOOKS)
        key = self._look_key

        said = f"Client: {client}, date of birth {dob or 'not on file'}."

        def one(job: tuple[Key, str]) -> tuple[Key, str | None]:
            (fid, n), b64 = job
            for attempt in range(1, TRIES + 1):
                try:
                    with self._reserved(self.call_usd[1]):
                        r = self.doorway.call(STAGE, model=self.look_model, system=whose_page.system(),
                                              messages=[{"role": "user", "content": [
                                                  {"type": "text", "text": f"{said} Page {n}."}, _image(b64)]}],
                                              max_tokens=whose_page.MAX_TOKENS, custom_id=f"exhibit-look-{fid}-p{n}-{attempt}")  # fmt: skip
                except (LimitHold, ReadFailed):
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
