"""X poster (SPEC §11): post after a fill, never before; open = new post, close = reply.

Pipeline per event: facts from the trade record → writer (claude-sonnet-5-5) → auditor
(gpt-5.6-terra) → number whitelist → archive and similarity checks → up to three drafts,
then nothing (owner 2026-10-24: X flagged the account for near-identical posts; the
templates that used to catch every failed draft were the duplicates). Templates remain
for dry-run posts, which nobody sees. The post is queued with a random 1–10 minute delay
and sent by ``flush`` from the executor loop. Above ``max_posts_per_day`` closes are
bundled into one daily summary. Dry-run unless ``posting.enabled`` and (live mode or
``post_in_shadow``).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import random
import re
import time
import urllib.parse
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Config, Secrets
from app.db.models import Position, XPostOut, XPostRecord
from app.llm import LLMError, complete, load_prompt
from app.social import templates as tpl
from app.social.whitelist import check

log = logging.getLogger("poster")
MAX_LEN = 270
DRAFTS_MAX = 3  # drafts per post before giving up on it
RECENT_POSTS = 12  # shown to the writer: do not resemble these
SIMILAR_MAX = 0.45  # word-bigram overlap with any recent post, numbers and cashtags masked


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(max_length=280)


class Audit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    violations: list[str] = Field(default_factory=list, max_length=10)


def facts_for(pos: Position, cfg: Config, reason: str | None, paper: bool) -> tpl.TradeFacts:
    hold = None
    if pos.opened_at and pos.closed_at:
        hold = tpl.holding_text((pos.closed_at - pos.opened_at).total_seconds() / 3600)
    return tpl.TradeFacts(
        cashtag=cfg.posting.cashtags.get(pos.asset, f"${pos.asset}"),
        direction=pos.direction,
        entry=pos.entry_price or Decimal(0),
        leverage=pos.leverage,
        stop=pos.stop,
        target=pos.target,
        exit=pos.exit_price,
        pnl_price_pct=pos.pnl_price_pct,
        pnl_margin_pct=pos.pnl_margin_pct,
        holding=hold,
        reason=reason,
        paper=paper,
    )


def is_highlight(kind: str, facts: tpl.TradeFacts, cfg: Config) -> bool:
    return (
        kind == "close"
        and facts.pnl_margin_pct is not None
        and facts.pnl_margin_pct >= cfg.posting.highlight_margin_pct
    )


async def compose(
    kind: str,
    facts: tpl.TradeFacts,
    style: str,
    *,
    use_models: bool = True,
    highlight: bool = False,
    session: Session | None = None,
    cfg: Config | None = None,
) -> tuple[str | None, str, bool, str | None]:
    """Returns (text, source, audit_ok, notes). ``text`` is None when no draft passed:
    the post is skipped, never templated (owner 2026-10-24). Dry-run posts (nobody sees
    them) are templates only: no model spend."""
    if not use_models:
        fallback = tpl.render_open(facts) if kind == "open" else tpl.render_close(facts)
        return fallback, "template", True, "dry-run: template only"
    record = {k: (str(v) if isinstance(v, Decimal) else v) for k, v in facts.__dict__.items()}
    known = known_numbers(facts)
    recent = recent_posts(session, RECENT_POSTS) if session is not None else []
    notes = ""
    try:
        for attempt in range(1, DRAFTS_MAX + 1):
            request: dict[str, object] = {
                "kind": kind,
                "record": record,
                "style": style,
                "highlight": highlight,
                "recent_posts": recent,
                "shape": SHAPES[(len(recent) + attempt) % len(SHAPES)],
            }
            if notes:
                request["previous_draft_rejected_because"] = notes
            draft = await complete(
                "post_writer", Draft, prompt=load_prompt("post_writer"), user_text=str(request)
            )
            text = tpl.enforce_marker(draft.parsed.text.strip(), facts.paper)
            audit = await audit_draft(text, record, cfg, kind=kind)
            wl = check(text, known=known)
            problems = list(audit.violations) + list(wl.problems)
            if len(text) > MAX_LEN:
                problems.append("too long")
            if session is not None and cfg is not None:
                repeated = repeats_archive(session, cfg, text)
                if repeated:
                    problems.append(f"a sentence already used: {repeated!r}")
                alike = resembles_recent(text, recent)
                if alike:
                    problems.append(f"same shape as a recent post: {alike!r}")
            if audit.ok and not problems:
                return text, "writer", True, None if attempt == 1 else f"draft {attempt}: {notes}"
            notes = "; ".join(problems)[:400]
    except LLMError as exc:
        notes = f"writer/auditor failed: {exc}"[:300]
    return None, "skipped", False, f"no draft passed: {notes}"


async def audit_draft(
    text: str, record: dict[str, object], cfg: Config | None, *, kind: str
) -> Audit:
    """The auditor, and when its provider is down (2026-10-15: out of credits for a day,
    eight templated posts went out) the writer's model audits instead, noted as such.
    It is told the kind: without it, it failed closes for an opening's missing stop."""
    user_text = f'{{"kind": {kind!r}, "draft": {text!r}, "record": {record}}}'
    try:
        done = await complete(
            "post_auditor", Audit, prompt=load_prompt("post_auditor"), user_text=user_text
        )
        return done.parsed
    except LLMError as exc:
        if cfg is None:
            raise
        log.warning("post auditor unavailable (%s); the writer's model audits", exc)
        done = await complete(
            "post_auditor",
            Audit,
            prompt=load_prompt("post_auditor"),
            user_text=user_text,
            model=cfg.models.post_writer,
        )
        return done.parsed


SHAPES = (
    "lead with the result, one sentence, then one dry line",
    "lead with what the market did, the result at the end",
    "one line only: the cashtag, the result and a verdict",
    "start from the reason the trade was taken, then how it ended",
    "a question to yourself, answered by the number",
    "an understatement first, the numbers second",
    "the holding time as the story, the result in passing",
    "a comparison to something mundane, then the result",
)


def known_numbers(facts: tpl.TradeFacts) -> set[str]:
    """The record's prices in the spellings a writer uses: plain, with thousands commas,
    trailing zeros trimmed."""
    out: set[str] = set()
    for v in (facts.entry, facts.exit, facts.stop, facts.target):
        if v is None:
            continue
        for t in (f"{v:f}", f"{v:,f}", f"{v:.6g}", f"{v:,.2f}", tpl.fmt(v)):
            t = t.replace(",", "")
            out.add(t)
            if "." in t:
                out.add(t.rstrip("0").rstrip("."))
    return out


def recent_posts(session: Session, n: int) -> list[str]:
    rows = session.scalars(
        select(XPostOut.text)
        .where(XPostOut.x_id.is_not(None), XPostOut.dry_run.is_(False))
        .order_by(XPostOut.id.desc())
        .limit(n)
    ).all()
    return list(rows)


_NUM = re.compile(r"[-+]?\$?\d[\d,]*(?:\.\d+)?%?")
_TAG = re.compile(r"\$[A-Za-z]{2,10}\b")


def _shape(text: str) -> set[tuple[str, str]]:
    """Word bigrams with the numbers and cashtags masked: what is left is the sentence
    shape, which is what X compares."""
    t = _TAG.sub("$x", text.lower())
    t = _NUM.sub("#", t)
    for m in tpl.SHADOW_MARKERS:
        t = t.replace(m, "")
    words = re.findall(r"[a-z#$']+", t)
    return set(zip(words, words[1:], strict=False))


def resembles_recent(text: str, recent: list[str]) -> str | None:
    """The recent post whose shape this draft shares beyond ``SIMILAR_MAX``, if any."""
    mine = _shape(text)
    if len(mine) < 4:
        return None
    for other in recent:
        theirs = _shape(other)
        if not theirs:
            continue
        overlap = len(mine & theirs) / len(mine | theirs)
        if overlap >= SIMILAR_MAX:
            return other
    return None


def opener_x_id(session: Session, position_id: int) -> str | None:
    """The X id of the opening post that actually went out for a position. A position can
    have more than one "open" row (a first draft blocked by the whitelist, then the one
    that was posted); expecting exactly one made the BTC close post fail on 2026-10-11."""
    return session.scalars(
        select(XPostOut.x_id)
        .where(
            XPostOut.position_id == position_id,
            XPostOut.kind == "open",
            XPostOut.x_id.is_not(None),
        )
        .order_by(XPostOut.id.desc())
        .limit(1)
    ).first()


async def enqueue(
    session: Session,
    cfg: Config,
    pos: Position,
    kind: str,
    *,
    reason: str | None,
    style: str,
    dry_run: bool,
    now: datetime | None = None,
) -> XPostOut:
    if pos.mode == "pilot" or pos.track not in ("primary", "live"):
        raise ValueError("only primary/live-track trades are posted; pilot trades never are")
    now = now or datetime.now(UTC)
    paper = pos.mode == "paper"
    facts = facts_for(pos, cfg, reason, paper)
    text, source, audit_ok, notes = await compose(
        kind,
        facts,
        style,
        use_models=not dry_run,
        highlight=is_highlight(kind, facts, cfg),
        session=session,
        cfg=cfg,
    )
    skipped = text is None
    text = tpl.enforce_marker(text or "", paper) if not skipped else ""
    wl = check(text, known=known_numbers(facts))
    if skipped:
        wl = type(wl)(False, ["no draft passed"])
        log.warning("post for position %d skipped: %s", pos.id, notes)
    elif tpl.has_marker(text) != paper:  # belt and braces: never leaks either way
        wl = type(wl)(False, [*wl.problems, "shadow marker mismatch"])
    lo, hi = cfg.posting.delay_minutes
    reply_to = None
    if kind == "close":
        reply_to = opener_x_id(session, pos.id)
    row = XPostOut(
        position_id=pos.id,
        kind=kind,
        text=text,
        source=source,
        audit_ok=audit_ok,
        audit_notes=notes,
        whitelist_ok=wl.ok,
        scheduled_at=now + timedelta(minutes=random.uniform(lo, hi)),
        reply_to_x_id=reply_to,
        dry_run=dry_run,
        created_at=now,
        error="skipped: no draft passed" if skipped else None,
        posted_at=now if skipped else None,  # never due
    )
    session.add(row)
    session.commit()
    return row


_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")
_DECIMAL = re.compile(r"(\d)\.(\d)")


def sentences(text: str) -> set[str]:
    """Sentences of a post, lower-cased; a decimal point is not a sentence end (until
    2026-10-24 "closed $doge at 0.08" split into "closed $doge at 0." and matched)."""
    out = set()
    for s in _SENTENCE.findall(_DECIMAL.sub("\\1\u00b7\\2", text)):
        s = s.replace("\u00b7", ".")
        s = s.strip().lower()
        s = re.sub(r"\s+", " ", s)
        if len(s) >= 20:
            out.add(s)
    return out


def repeats_archive(session: Session, cfg: Config, text: str) -> str | None:
    """A sentence that already appeared in the owner's posts or the bot's own posts fails
    (SPEC §11: no sentence repeats). Returns the offending sentence. The paper marker the
    code appends itself is not the writer's sentence: "still dorking around" is twenty
    characters, counted as one, and failed every draft it was added to."""
    mine = sentences(text) - {m.lower() for m in tpl.SHADOW_MARKERS}
    if not mine:
        return None
    archive = list(
        session.scalars(
            select(XPostRecord.text).where(XPostRecord.author == cfg.posting.handle)
        ).all()
    )
    archive += list(
        session.scalars(select(XPostOut.text).where(XPostOut.posted_at.is_not(None))).all()
    )
    seen: set[str] = set()
    for t in archive:
        seen |= sentences(t)
    hit = mine & seen
    return next(iter(hit)) if hit else None


def posts_today(session: Session, now: datetime) -> int:
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(
        session.execute(
            select(func.count())
            .select_from(XPostOut)
            .where(
                XPostOut.posted_at >= day,
                XPostOut.dry_run.is_(False),
                XPostOut.x_id.is_not(None),  # went out: not blocked, skipped or expired
            )
        ).scalar_one()
    )


# --- X API v2 write (OAuth 1.0a user context) --------------------------------------

# A post that fails is tried again later, never on the next pass. Until 2026-11-13 it was
# retried every ten seconds for as long as it failed: thirteen stuck posts sent X about a
# hundred thousand rejected requests a day for five days.
RETRY_FIRST = timedelta(minutes=5)  # the shortest wait after a failed send
RETRY_MAX = timedelta(hours=6)  # the longest; in between the wait is half the post's age
GIVE_UP_AFTER = timedelta(hours=24)  # a trade post not out within a day is old news
RATE_LIMIT_PAUSE = timedelta(minutes=15)  # X's window: nothing is sent while it lasts
_paused_until: datetime | None = None  # set by a 429; this process sends nothing before it


class RateLimited(RuntimeError):
    """X answered 429. ``reset_at`` is when it says the window reopens, when it says so."""

    def __init__(self, message: str, reset_at: datetime | None = None) -> None:
        super().__init__(message)
        self.reset_at = reset_at


def _reset_at(headers: httpx.Headers) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(headers.get("x-rate-limit-reset", "")), UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _oauth_header(secrets: Secrets, method: str, url: str) -> str:
    params = {
        "oauth_consumer_key": secrets.x_api_key.get_secret_value(),
        "oauth_nonce": uuid.uuid4().hex,
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_token": secrets.x_access_token.get_secret_value(),
        "oauth_version": "1.0",
    }
    base = "&".join(
        urllib.parse.quote(p, safe="")
        for p in (
            method,
            url,
            "&".join(f"{k}={urllib.parse.quote(v, safe='')}" for k, v in sorted(params.items())),
        )
    )
    key = (
        urllib.parse.quote(secrets.x_api_secret.get_secret_value(), safe="")
        + "&"
        + urllib.parse.quote(secrets.x_access_token_secret.get_secret_value(), safe="")
    )
    params["oauth_signature"] = base64.b64encode(
        hmac.new(key.encode(), base.encode(), hashlib.sha1).digest()
    ).decode()
    return "OAuth " + ", ".join(
        f'{k}="{urllib.parse.quote(v, safe="")}"' for k, v in sorted(params.items())
    )


async def upload_media(secrets: Secrets, png: bytes) -> str:
    """X media upload (v1.1, OAuth 1.0a, multipart): the media id for a tweet."""
    url = "https://upload.twitter.com/1.1/media/upload.json"
    async with httpx.AsyncClient(timeout=30) as http:
        r = await http.post(
            url,
            files={"media": ("card.png", png, "image/png")},
            headers={"Authorization": _oauth_header(secrets, "POST", url)},
        )
    if r.status_code not in (200, 201):
        raise RuntimeError(f"X media upload failed: HTTP {r.status_code} {r.text[:200]}")
    return str(r.json()["media_id_string"])


async def send(
    secrets: Secrets, text: str, reply_to: str | None, media_id: str | None = None
) -> str:
    url = "https://api.x.com/2/tweets"
    body: dict[str, object] = {"text": text}
    if reply_to:
        body["reply"] = {"in_reply_to_tweet_id": reply_to}
    if media_id:
        body["media"] = {"media_ids": [media_id]}
    async with httpx.AsyncClient(timeout=20) as http:
        r = await http.post(
            url, json=body, headers={"Authorization": _oauth_header(secrets, "POST", url)}
        )
    if r.status_code == 429:
        raise RateLimited(f"X post failed: HTTP 429 {r.text[:200]}", _reset_at(r.headers))
    if r.status_code not in (200, 201):
        raise RuntimeError(f"X post failed: HTTP {r.status_code} {r.text[:200]}")
    return str(r.json()["data"]["id"])


async def delete(secrets: Secrets, x_id: str) -> None:
    url = f"https://api.x.com/2/tweets/{x_id}"
    async with httpx.AsyncClient(timeout=20) as http:
        r = await http.delete(url, headers={"Authorization": _oauth_header(secrets, "DELETE", url)})
    if r.status_code != 200:
        raise RuntimeError(f"X delete failed: HTTP {r.status_code} {r.text[:200]}")


async def _card_for(session: Session, cfg: Config, secrets: Secrets, row: XPostOut) -> str | None:
    """The trade card's media id for a highlight close; None otherwise or when the upload
    fails (the post still goes out as text)."""
    if row.kind != "close" or row.position_id is None:
        return None
    pos = session.get(Position, row.position_id)
    if pos is None:
        return None
    facts = facts_for(pos, cfg, None, pos.mode == "paper")
    if not is_highlight("close", facts, cfg):
        return None
    try:
        from app.social.card import render

        return await upload_media(secrets, render(facts))
    except Exception as exc:  # the card is a bonus; the text is the post
        log.warning("trade card skipped for post %d: %s", row.id, exc)
        return None


async def flush(
    session: Session, cfg: Config, secrets: Secrets, now: datetime | None = None
) -> int:
    """Send due posts. Dry-run rows are marked posted without a request. Returns sent count.

    A failed send waits before its next try (half the post's age, between five minutes
    and six hours), a 429 stops everything for X's window, and a post that is a day old
    is closed unsent: a week-old trade is not news, and a burst of old posts when a limit
    lifts is what gets an account flagged."""
    global _paused_until
    now = now or datetime.now(UTC)
    if _paused_until is not None and now < _paused_until:
        return 0
    due = session.scalars(
        select(XPostOut)
        .where(XPostOut.posted_at.is_(None), XPostOut.scheduled_at <= now)
        .order_by(XPostOut.id)
    ).all()
    sent = 0
    for row in due:
        if not row.whitelist_ok:
            row.error, row.posted_at = "blocked by whitelist", now  # never leaves the box
            continue
        if row.dry_run:
            row.posted_at, row.x_id = now, f"dry-{row.id}"
            continue
        if now - row.created_at > GIVE_UP_AFTER:
            row.error = f"expired unsent after a day; last answer: {row.error or 'none'}"[:500]
            row.posted_at = now  # closed, with no X id: it never went out
            log.warning("post %d expired unsent", row.id)
            continue
        if row.kind == "close" and posts_today(session, now) >= cfg.posting.max_posts_per_day:
            row.kind, row.error = "summary", "bundled: daily cap reached"
            row.scheduled_at = now.replace(hour=23, minute=55, second=0, microsecond=0)
            continue
        try:
            media_id = await _card_for(session, cfg, secrets, row)
            row.x_id = await send(secrets, row.text, row.reply_to_x_id, media_id)
            row.posted_at = now
            sent += 1
        except Exception as exc:
            row.error = str(exc)[:500]
            wait = min(RETRY_MAX, max(RETRY_FIRST, (now - row.created_at) / 2))
            row.scheduled_at = now + wait
            log.error(
                "post %d failed, next try in %.0f min: %s", row.id, wait.total_seconds() / 60, exc
            )
            if isinstance(exc, RateLimited):
                # One answer is enough: the other due posts would get the same one.
                reset = exc.reset_at if exc.reset_at and exc.reset_at > now else now
                _paused_until = max(now + RATE_LIMIT_PAUSE, min(reset, now + RETRY_MAX))
                log.warning("X rate limit: nothing is sent before %s", _paused_until)
                break
    session.commit()
    return sent
