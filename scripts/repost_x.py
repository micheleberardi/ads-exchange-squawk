"""Publish today's posts of the X account used before on the one used now.

    python3 scripts/repost_x.py             # show what would be posted; publishes nothing
    python3 scripts/repost_x.py --publish   # post it, oldest first, each one only once

Run it after connect_x_account.py. It reads today's #SquawkRadar posts (New York day) of the
earlier account and uses their text with the video saved on this computer. It deletes nothing.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import html
import os
from pathlib import Path
import re
import sys
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
import squawk

KEPT = timedelta(hours=24)      # a video is posted at the latest this long after it was made


def caption(text: str) -> str:
    """The text as it was written: X adds a link to the video and writes & as &amp;."""
    return html.unescape(re.sub(r"\s*https://t\.co/\w+\s*$", "", text))


def video_for(text: str, posted: datetime, reels: Path) -> Path | None:
    """The video of this post: same aircraft and code, the last one made before the post."""
    tags = [tag.lower() for tag in re.findall(r"#([0-9A-Fa-f]{6})\b", text)]
    code = re.search(r"SQUAWK (7[567]00)", text)
    if not tags:
        return None
    found = [(made, path) for path in reels.rglob(f"*{tags[-1]}*.mp4")
             if not path.name.endswith(".partial.mp4") and (not code or path.stem.endswith(code[1]))
             and posted - KEPT <= (made := datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)) <= posted]
    return max(found)[1] if found else None


def earlier_posts(now: datetime) -> list[tuple[str, datetime, str]]:
    """(id, time, text) of today's posts of the earlier account, oldest first."""
    import tweepy
    token = os.environ["OLD_X_ACCESS_TOKEN"]
    client = tweepy.Client(consumer_key=os.environ["X_API_KEY"], consumer_secret=os.environ["X_API_SECRET"],
                           access_token=token, access_token_secret=os.environ["OLD_X_ACCESS_TOKEN_SECRET"])
    midnight = now.astimezone(ZoneInfo("America/New_York")).replace(hour=0, minute=0, second=0, microsecond=0)
    # An access token starts with the number of its account.
    answer = client.get_users_tweets(token.split("-")[0], start_time=midnight.astimezone(timezone.utc), max_results=100,
                                     exclude=["retweets", "replies"], tweet_fields=["created_at"], user_auth=True)
    return sorted(((str(post.id), post.created_at, caption(post.text)) for post in answer.data or []
                   if "#SquawkRadar" in post.text), key=lambda post: post[1])


def main(arguments: list[str] | None = None, data: Path = ROOT / "data") -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args(arguments)
    old, new = os.getenv("OLD_X_ACCESS_TOKEN"), os.getenv("X_ACCESS_TOKEN")
    if not (squawk.configured("x") and old and os.getenv("OLD_X_ACCESS_TOKEN_SECRET")):
        print("Run scripts/connect_x_account.py first.", file=sys.stderr)
        return 2
    if old.split("-")[0] == new.split("-")[0]:
        print("The earlier account and the one in use are the same: nothing to do.", file=sys.stderr)
        return 2
    try:
        posts = earlier_posts(datetime.now(timezone.utc))
    except Exception as exc:
        print(f"X: {squawk.redact(exc)}", file=sys.stderr)
        return 1
    failed = False
    with closing(squawk.open_log(data / "sent.sqlite3")) as db:
        for post_id, posted, text in posts:
            if db.execute("SELECT 1 FROM sent WHERE icao=? AND code='repost'", (post_id,)).fetchone():
                print(f"Already posted again: {post_id}")
                continue
            video = video_for(text, posted, data / "reels")
            print(f"\n--- {posted:%d %b %H:%M} UTC · {video or 'VIDEO NOT FOUND, skipped'}\n{text}")
            if not video:
                failed = True
            elif args.publish:
                try:
                    print(f"Published: {squawk.publish_x(text, video)}")
                except Exception as exc:
                    failed = True
                    print(f"Not published: {squawk.redact(exc)}", file=sys.stderr)
                    continue
                db.execute("INSERT INTO sent VALUES (?, 'repost', 'x', ?)", (post_id, posted.isoformat()))
                db.commit()
    print(f"\n{len(posts)} posts today on the earlier account."
          + ("" if args.publish else " Nothing was published; add --publish to post them."))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
