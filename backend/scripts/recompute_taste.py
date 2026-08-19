#!/usr/bin/env python
"""Run the §F5 behavioural nudge.

This is the scheduled entrypoint: it talks to the database directly rather than
calling `POST /internal/taste/recompute`, so the nightly job needs no network
path to the service and no copy of the internal token. The endpoint stays for
the demo case ("recompute me now, I just saved three things").

    python backend/scripts/recompute_taste.py                    # users with new events
    python backend/scripts/recompute_taste.py --user <uuid>      # one user
    python backend/scripts/recompute_taste.py --all              # every profile

Use `--all` after changing the embedder, the document builders, or VECTOR_DIM;
a blend of a stale anchor with fresh behaviour mixes two vector spaces. Note
that `--all` re-embeds taste profiles only — `backfill_embeddings.py --all` is
still what re-embeds deals, and the two must be run together for that case.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.db.base import import_all_models
from backend.app.db.session import get_sessionmaker
from features.profile.backend.recompute import recompute_taste_vectors

import_all_models()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", type=uuid.UUID, default=None, help="one user id")
    parser.add_argument(
        "--all", action="store_true", help="every profile, not just those with new events"
    )
    args = parser.parse_args()

    with get_sessionmaker()() as db:
        examined, moved = recompute_taste_vectors(db, user_id=args.user, force=args.all)
        db.commit()

    print(f"profiles examined    : {examined}")
    print(f"taste vectors moved  : {moved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
