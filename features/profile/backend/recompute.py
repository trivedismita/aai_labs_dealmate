"""The §F5 behavioural nudge, as a job.

`compute_taste_vector` has always accepted behavioural vectors, but the two
places that build a taste profile — onboarding (`taste.py`) and the seed script
— both pass `None`, so in practice the anchor was the whole profile and nothing
a user did afterwards ever reached their own ranking. Their saves showed up in
the *global* popularity term and in *other* people's collaborative boost, and
nowhere in their own vector.

This module is the missing half: read what the user engaged with, embed-average
it, blend it into the anchor at alpha=0.85, write it back.

Why a job and not a write on the event path
-------------------------------------------
`POST /v1/events` is a fire-and-forget beacon that batches up to 20 events, and
re-embedding a profile inside it would put a 200-row query and a vector blend on
the latency path of a scroll. §F5 also wants the anchor to move slowly — a
profile that lurches on every tap is a profile the user cannot predict. Batching
is the design, not a shortcut.

The blend itself lives in `compute_taste_vector`; this module only decides
*whose* vector to recompute and *what* counts as engagement.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.wire import utcnow
from features.deals.backend.models import Deal
from features.feed.backend.models import BehavioralEvent
from features.profile.backend.embedding import (
    compute_explicit_vector,
    compute_taste_vector,
)
from features.profile.backend.implicit import derive_taste
from features.profile.backend.models import TasteProfile

#: What counts as a preference statement. `open` is excluded deliberately:
#: opening a deal is curiosity, and treating a misclick as endorsement is how a
#: profile drifts somewhere the user never asked to go. `hide` is excluded too —
#: it already suppresses the deal outright (§F4), and averaging a rejection into
#: a "what you like" centroid would pull the profile *toward* what was rejected.
NUDGE_ACTIONS = ("save", "vote")

#: Ceiling on how many engaged deals feed one blend. The centroid of 200 deals
#: is already stable; going further costs a wider scan for no movement.
MAX_ENGAGED = 200

#: What makes a profile-less user a candidate for derivation. Wider than
#: NUDGE_ACTIONS because `open` is the only signal some users have produced
#: yet, and a weak profile beats no profile when the alternative is ranking
#: them identically to every other stranger. `implicit.py` weights it at 0.5
#: so it stays weak once better signal arrives.
IMPLICIT_ACTIONS = ("save", "vote", "open")

#: Bound on new profiles per run. A backlog drains over successive runs rather
#: than turning one nightly job into an unbounded table scan.
MAX_COLD_START_PER_RUN = 1000


def recompute_for_profile(db: Session, profile: TasteProfile) -> bool:
    """Rebuild one profile's vectors. Returns whether the taste vector moved.

    Recomputes the anchor as well as the blend: the embedder or the document
    builder may have changed since the profile was written, and a blend of a
    stale anchor with fresh behaviour mixes two vector spaces.
    """
    explicit = compute_explicit_vector(
        list(profile.categories or []),
        list(profile.attributes or []),
        list(profile.brands or []),
        list(profile.merchants or []),
    )

    engaged = db.scalars(
        sa.select(Deal.embedding)
        .join(BehavioralEvent, BehavioralEvent.deal_id == Deal.deal_id)
        .where(
            BehavioralEvent.user_id == profile.user_id,
            BehavioralEvent.action.in_(NUDGE_ACTIONS),
            Deal.embedding.is_not(None),
        )
        .order_by(BehavioralEvent.created_at.desc())
        .limit(MAX_ENGAGED)
    ).all()

    blended = compute_taste_vector(
        explicit, [list(v) for v in engaged if v is not None]
    )

    moved = _differs(profile.taste_vector, blended)
    profile.explicit_vector = explicit
    profile.taste_vector = blended
    # `last_nudged_at`, not `updated_at`: the column exists for exactly this and
    # the two mean different things. `updated_at` moves when the *user* edits
    # their profile, so using it as the watermark would let a job run mask a
    # pending edit — and let an edit suppress the nudge the edit should trigger.
    profile.last_nudged_at = utcnow()
    return moved


def refresh_implicit_profile(db: Session, user_id: uuid.UUID) -> TasteProfile | None:
    """Build or update the derived profile for a user who never onboarded.

    Returns the profile, or None when behaviour is still too thin to claim
    anything. Never touches an explicit profile: answers a user actually gave
    outrank anything inferred from clicks, and silently overwriting them with a
    guess is the one failure mode this whole mechanism must not have.
    """
    existing = db.get(TasteProfile, user_id)
    if existing is not None and existing.source == "explicit":
        return None

    derived = derive_taste(db, user_id)
    if derived is None:
        return None

    if existing is None:
        # The scheduled job and POST /internal/taste/recompute can both be in
        # flight, and `user_id` is the primary key — so two runners that each
        # saw no row would collide on insert and fail the whole run. A
        # savepoint keeps the loss local to this user and lets the loser adopt
        # the row the winner created.
        savepoint = db.begin_nested()
        db.add(TasteProfile(user_id=user_id, source="implicit"))
        try:
            savepoint.commit()
        except IntegrityError:
            savepoint.rollback()
            existing = db.get(TasteProfile, user_id)
            if existing is None or existing.source == "explicit":
                return None
        profile = db.get(TasteProfile, user_id)
    else:
        profile = existing

    profile.categories = derived.categories
    profile.attributes = derived.attributes
    profile.brands = derived.brands
    profile.merchants = derived.merchants
    profile.price_min = derived.price_min
    profile.price_max = derived.price_max
    # The CHECK constraint requires a currency whenever a band is set.
    profile.currency = "USD" if derived.price_max is not None else None
    profile.source = "implicit"
    profile.signal_count = derived.signal_count
    db.flush()

    recompute_for_profile(db, profile)
    return profile


def _cold_start_candidates(
    db: Session, user_id: uuid.UUID | None
) -> list[uuid.UUID]:
    """Users with engagement and no profile row at all.

    These are the people onboarding-skip produces. Without this pass they never
    acquire a profile, and `find_similar_users` only scans `taste_profiles` —
    so they are permanently invisible to collaborative filtering, both as a
    subject and as a neighbour.
    """
    query = (
        sa.select(BehavioralEvent.user_id)
        .outerjoin(TasteProfile, TasteProfile.user_id == BehavioralEvent.user_id)
        .where(
            TasteProfile.user_id.is_(None),
            BehavioralEvent.action.in_(IMPLICIT_ACTIONS),
            # `behavioral_events.user_id` is ON DELETE SET NULL — §4 retention
            # keeps a deleted user's events as anonymous rows. Those rows are
            # nobody's, so they cannot produce a profile, but the outer join
            # matches them and they arrive here as a NULL candidate. Harmless
            # downstream (every lookup on NULL matches nothing) but it wastes a
            # slot against MAX_COLD_START_PER_RUN and makes SQLAlchemy warn
            # about a null primary-key identity on every run.
            BehavioralEvent.user_id.is_not(None),
        )
        .group_by(BehavioralEvent.user_id)
        # Ordered so the cap drains a backlog deterministically. An unordered
        # LIMIT lets Postgres return whichever rows it likes, which can be the
        # same thousand every night while the rest of the queue never runs.
        # Most-recently-active first: they are the users about to look.
        .order_by(sa.func.max(BehavioralEvent.created_at).desc())
        .limit(MAX_COLD_START_PER_RUN)
    )
    if user_id is not None:
        query = query.where(BehavioralEvent.user_id == user_id)
    return list(db.scalars(query).all())


def recompute_taste_vectors(
    db: Session, user_id: uuid.UUID | None = None, force: bool = False
) -> tuple[int, int]:
    """Run the nudge. Returns `(profiles_examined, vectors_updated)`.

    Two populations, because a user can need this job without having a profile
    for it to select:

    1. engagement but no profile — derive one, which is what lets someone who
       skipped onboarding start being ranked and start matching neighbours
    2. an existing profile with new engagement — nudge the vector, and for a
       derived profile re-derive the facets too, since what someone likes moves
       and a stale inference is worse than a stale answer

    Selection, in priority order:

    - `user_id` given → just that user, however recently it ran. The demo path:
      engage with a few deals, call the endpoint, watch the feed change.
    - `force` → every profile, for an embedder or `VECTOR_DIM` change.
    - otherwise → only profiles with a qualifying event newer than their own
      `last_nudged_at`. That is the nightly case, and it keeps a run over a
      quiet night from re-embedding the whole user table.
    """
    examined = moved = 0
    handled: set[uuid.UUID] = set()

    for candidate in _cold_start_candidates(db, user_id):
        handled.add(candidate)
        examined += 1
        if refresh_implicit_profile(db, candidate) is not None:
            moved += 1

    query = sa.select(TasteProfile)
    if user_id is not None:
        query = query.where(TasteProfile.user_id == user_id)
    elif not force:
        # Correlated EXISTS rather than a join, so a user with 500 new events is
        # selected once. Covered by ix_behavioral_events_user_id_created_at.
        # `last_nudged_at IS NULL` is the never-run case: a comparison against
        # NULL is NULL, which is not true, so without it a profile that has
        # never been nudged would never be selected.
        query = query.where(
            sa.exists(
                sa.select(sa.literal(1))
                .select_from(BehavioralEvent)
                .where(
                    BehavioralEvent.user_id == TasteProfile.user_id,
                    BehavioralEvent.action.in_(NUDGE_ACTIONS),
                    sa.or_(
                        TasteProfile.last_nudged_at.is_(None),
                        BehavioralEvent.created_at > TasteProfile.last_nudged_at,
                    ),
                )
            )
        )

    for profile in db.scalars(query).all():
        if profile.user_id in handled:
            continue
        examined += 1
        if profile.source == "implicit":
            if refresh_implicit_profile(db, profile.user_id) is not None:
                moved += 1
            else:
                # Signal fell below the threshold — rare, but the watermark has
                # to advance anyway or this profile is reselected every run.
                recompute_for_profile(db, profile)
        elif recompute_for_profile(db, profile):
            moved += 1
    return examined, moved


def _differs(current, candidate: list[float], tolerance: float = 1e-9) -> bool:
    """Did the vector actually move?

    `current` comes back from pgvector as an array-like, not a list, so this
    normalises before comparing rather than trusting `!=` to do something
    sensible across the two types.
    """
    if current is None:
        return True
    old = list(current)
    if len(old) != len(candidate):
        return True
    return any(abs(a - b) > tolerance for a, b in zip(old, candidate))
