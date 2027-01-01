"""Choose the X account that gets the posts. It keeps the same X app and its credits.

    python3 scripts/connect_x_account.py SquawkRadar   # sign in and switch
    python3 scripts/connect_x_account.py --undo        # back to the account before

It prints a link; approve it while signed in to X as that account, then type the code X
shows. The new keys replace the old ones in .env only when they belong to the account named
here; the old ones stay there as OLD_X_... . It posts nothing and never prints a key.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys
import tempfile

from dotenv import dotenv_values
import tweepy

ENV = Path(__file__).resolve().parents[1] / ".env"
NAMES = ("X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET")


def save(env: Path, changes: dict[str, str]) -> None:
    """Change these values in one step and leave every other line as it is."""
    env = env.resolve()
    lines = env.read_text().splitlines()
    kept = [line for line in lines
            if not any(re.match(rf"\s*(export\s+)?{name}\s*=", line) for name in changes)]
    handle, temporary = tempfile.mkstemp(dir=env.parent, prefix=".env.")
    try:
        with os.fdopen(handle, "w") as out:
            out.write("\n".join(kept + [f"{name}={value}" for name, value in changes.items()]) + "\n")
        owner = env.stat()
        os.chown(temporary, owner.st_uid, owner.st_gid)
        os.chmod(temporary, 0o600)
        os.replace(temporary, env)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def account(values: dict, token: str, secret: str) -> str:
    client = tweepy.Client(consumer_key=values["X_API_KEY"], consumer_secret=values["X_API_SECRET"],
                           access_token=token, access_token_secret=secret)
    return client.get_me(user_auth=True).data.username


def switch(env: Path, values: dict, token: str, secret: str) -> None:
    save(env, {NAMES[0]: token, NAMES[1]: secret,
               **{f"OLD_{name}": values[name] for name in NAMES if values.get(name)}})


def reason(error: Exception, values: dict) -> str:
    """The error without any key in it."""
    text = str(error)
    for name, value in values.items():
        if value and len(value) >= 8 and name.endswith(("_KEY", "_SECRET", "_TOKEN")):
            text = text.replace(value, "[hidden]")
    return re.sub(r"(oauth_\w+=)[^&\s'\"]+", r"\1[hidden]", text)


def main(arguments: list[str], env: Path = ENV) -> int:
    if len(arguments) != 1:
        print(__doc__)
        return 2
    values = dotenv_values(env) if env.exists() else {}
    if not (values.get("X_API_KEY") and values.get("X_API_SECRET")):
        print(f"Missing X_API_KEY or X_API_SECRET in {env}", file=sys.stderr)
        return 2
    try:
        if arguments[0] == "--undo":
            old = [values.get(f"OLD_{name}") for name in NAMES]
            if not all(old):
                print("There is no earlier account to go back to.", file=sys.stderr)
                return 1
            name = account(values, *old)
            switch(env, values, *old)
            print(f"Posts go to @{name} again.")
            return 0
        wanted = arguments[0].lstrip("@")
        sign_in = tweepy.OAuth1UserHandler(values["X_API_KEY"], values["X_API_SECRET"], callback="oob")
        print(f"1. In the browser, sign in to X as @{wanted}.\n2. Open this link and approve:\n\n"
              f"   {sign_in.get_authorization_url()}\n")
        code = input("3. Type the code X shows: ").strip()
        token, secret = sign_in.get_access_token(code)
        name = account(values, token, secret)
    except (tweepy.TweepyException, KeyError) as exc:
        print(f"X refused: {reason(exc, values)}\nNothing was changed.", file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Nothing was changed.", file=sys.stderr)
        return 1
    if name.lower() != wanted.lower():
        print(f"You approved it as @{name}, not @{wanted}. Nothing was changed: switch account on X "
              "and run this again.", file=sys.stderr)
        return 1
    switch(env, values, token, secret)
    print(f"Done: posts now go to @{name}. To go back: python3 scripts/connect_x_account.py --undo")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
