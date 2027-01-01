"""Offline tests: no network, nothing is published.   python -m unittest discover tests"""
from __future__ import annotations

import contextlib
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import requests
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extras
import history
import jets
import map_image
import reel
import reel3d
import slack
import squawk
import voice
from flight_route import airline_name
from photo_commons import model_name

NOW = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
ROUTE = {"origin": {"iata_code": "FCO", "latitude": 41.8, "longitude": 12.25},
         "destination": {"iata_code": "ATH", "latitude": 37.94, "longitude": 23.94},
         "airline": "Example Airlines"}


def plane(code="7700", **extra):
    return {"hex": "4bf26b", "squawk": code, "flight": "TST123", "r": "TC-ABC", "t": "B738",
            "lat": 41.2, "lon": 14.1, "alt_baro": 36000, "gs": 447.2, "track": 120.0, **extra}


os.environ.pop("JETS", None)
os.environ.pop("SLACK_WEBHOOK_URL", None)    # on the server it is real: no test may write to the channel


class LiveRun(unittest.TestCase):
    """run() with the network replaced: `checks` is what each adsb.lol check returns."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.database = Path(self.tmp.name) / "data" / "sent.sqlite3"

    def run_live(self, checks, publish=None, video=None, **options):
        self.posted, self.out, self.err = [], io.StringIO(), io.StringIO()
        checks = iter(checks)
        current = {}

        def fetch(_session, code):
            if code == "7500" or not current.get("all"):
                current["list"], current["all"] = next(checks), True
            return [dict(a) for a in current["list"] if a["squawk"] == code]

        def sleep(_seconds):
            current["all"] = False  # the next fetch belongs to the confirmation check

        def post(message, media, _session):
            self.posted.append(message)
            self.media.append(media.name)
            return "post-1"

        self.media = []
        reel_made = lambda *a: (Path("reel.mp4"), "caption", {})

        with mock.patch.multiple(squawk, fetch_aircraft=fetch, configured=lambda _p: True,
                                 add_details=lambda *a: None, render_image=lambda *a: Path("card.png"),
                                 live_reel=video or reel_made, publish_facebook=publish or post,
                                 publish_facebook_reel=publish or post), \
                mock.patch.object(squawk.time, "sleep", sleep), \
                contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.err):
            return squawk.run(["facebook"], self.database, **{"min_minutes": 0, **options})

    def age_log(self, hours):
        with contextlib.closing(squawk.open_log(self.database)) as db, db:
            for table, column in (("sent", "sent_at"), ("seen", "last_seen")):
                for (when,) in db.execute(f"SELECT {column} FROM {table}").fetchall():
                    older = datetime.fromisoformat(when) - timedelta(hours=hours)
                    db.execute(f"UPDATE {table} SET {column}=?", (older.isoformat(),))

    def test_confirmed_alert_is_posted_once(self):
        self.assertEqual(self.run_live([[plane()], [plane()]]), 0)
        self.assertEqual(len(self.posted), 1)
        self.run_live([[plane()]])
        self.assertEqual(self.posted, [])

    def test_code_is_posted_only_after_five_minutes(self):
        def seen_earlier(since, last):
            ago = lambda m: (datetime.now(timezone.utc) - timedelta(minutes=m)).isoformat()
            with contextlib.closing(squawk.open_log(self.database)) as db, db:
                db.execute("UPDATE active SET since=?, last=?", (ago(since), ago(last)))
        check = lambda: self.run_live([[plane()], [plane()]], min_minutes=squawk.MIN_MINUTES)
        for since, last, posts in ((0, 0, 0), (4, 1, 0), (40, 30, 0), (6, 1, 1)):   # 40, 30: it was away for half an hour
            if since:
                seen_earlier(since, last)
            check()
            self.assertEqual(len(self.posted), posts, (since, last))

    def sent_keys(self):
        with contextlib.closing(squawk.open_log(self.database)) as db:
            return {key for (key,) in db.execute("SELECT platform FROM sent")}

    def test_live_alert_is_a_video_and_counts_as_the_reel_of_the_event(self):
        self.run_live([[plane()], [plane()]])
        self.assertEqual((self.media, self.sent_keys()), (["reel.mp4"], {"facebook", "facebook-reel"}))

    def test_live_alert_uses_the_card_when_the_video_fails_or_is_not_wanted(self):
        broken = mock.Mock(side_effect=RuntimeError("ffmpeg failed"))
        self.assertEqual(self.run_live([[plane()], [plane()]], video=broken), 0)
        self.assertEqual((self.media, self.sent_keys()), (["card.png"], {"facebook"}))
        self.assertIn("using the card", self.err.getvalue())
        self.run_live([[plane(hex="aaaaaa")], [plane(hex="aaaaaa")]], cards=True)
        self.assertEqual(self.media, ["card.png"])

    def test_live_video_is_made_once_and_says_what_it_is(self):
        made = []
        def render(_aircraft, event, _clips, output, *_rest):
            made.append(event)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.touch()
            return output
        clips = self.database.parent / "scene3d"
        clips.mkdir(parents=True)
        for name in ("airliner", "cockpit737-7700"):
            (clips / f"{name}.mp4").touch()
        with mock.patch.object(reel3d, "render_reel", render), mock.patch.object(voice, "available", lambda: True):
            first, again = (squawk.live_reel(plane(t="E145"), "7700", NOW, self.database, None) for _ in range(2))
        self.assertEqual((len(made), first), (1, again))
        self.assertTrue(made[0]["live"])
        self.assertTrue(first[2]["synthetic"])      # Instagram marks it as made with AI

    def test_code_gone_after_a_minute_is_not_posted(self):
        self.assertEqual(self.run_live([[plane()], []]), 0)
        self.assertEqual(self.posted, [])

    def test_7500_is_held_unless_allowed(self):
        self.run_live([[plane("7500")]])
        self.assertEqual(self.posted, [])
        self.assertIn("Held for review", self.out.getvalue())
        self.run_live([[plane("7500")], [plane("7500")]], allow_7500=True)
        self.assertEqual(len(self.posted), 1)

    def test_ground_transmitters_and_parked_aircraft_are_ignored(self):
        self.run_live([[plane(t="TWR"), plane(hex="aaaaaa", alt_baro="ground", gs=0)]])
        self.assertEqual(self.posted, [])

    def test_new_alert_is_possible_after_twelve_hours_away(self):
        self.run_live([[plane()], [plane()]])
        self.age_log(13)
        self.run_live([[plane()], [plane()]])
        self.assertEqual(len(self.posted), 1)

    def test_long_emergency_is_not_reposted(self):
        self.run_live([[plane()], [plane()]])
        for _ in range(3):  # still active 10, 20 and 30 hours later
            self.age_log(10)
            self.run_live([[plane()]])
            self.assertEqual(self.posted, [])

    def test_first_run_after_an_update_does_not_repeat_old_alerts(self):
        self.run_live([[plane()], [plane()]])
        self.age_log(100)
        with contextlib.closing(squawk.open_log(self.database)) as db, db:
            db.execute("DROP TABLE seen")  # as written by the previous version
        self.run_live([[plane()], [plane()]])
        self.assertEqual(self.posted, [])

    def test_failed_post_is_retried_and_hides_the_token(self):
        def fail(*_args):
            raise requests.ConnectionError("url: /photos?access_token=SECRET_TOKEN_1")
        with mock.patch.dict(os.environ, {"FACEBOOK_PAGE_ACCESS_TOKEN": "SECRET_TOKEN_1"}):
            self.assertEqual(self.run_live([[plane()], [plane()]], publish=fail), 1)
        self.assertIn("[hidden]", self.err.getvalue())
        self.assertNotIn("SECRET_TOKEN_1", self.err.getvalue())
        self.run_live([[plane()], [plane()]])
        self.assertEqual(len(self.posted), 1)


    def test_7500_goes_to_slack_once_and_nowhere_else(self):
        sent = []
        with mock.patch.dict(os.environ, SLACK_WEBHOOK_URL="https://slack.invalid/x"), \
                mock.patch.object(slack, "send", lambda text, _s: sent.append(text) or len(sent) > 1):
            for _ in range(4):   # Slack refuses the first message, so it is tried again
                self.run_live([[plane("7500")]])
                self.assertEqual(self.posted, [])
        self.assertEqual(len(sent), 2)
        self.assertIn("not published", sent[1])


class Meta(unittest.TestCase):
    def test_token_is_never_in_the_url(self):
        with self.assertRaises(requests.ConnectionError) as caught:
            with mock.patch.object(squawk, "GRAPH", "http://127.0.0.1:9"):
                squawk.meta_get(requests.Session(), "1", "images", "SECRET_TOKEN_1")
        self.assertNotIn("SECRET_TOKEN_1", str(caught.exception))


class Reply(requests.Response):
    def __init__(self, body, status=200):
        super().__init__()
        self.status_code, self._content, self.url = status, json.dumps(body).encode(), "https://graph.test/x"


class FakeMeta:
    """Stands in for requests.Session: records every call and answers from `answers`."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def _answer(self, method, url, **kwargs):
        data = kwargs.get("data")
        if hasattr(data, "read"):
            data = data.read()
        self.calls.append((method, url, data, kwargs.get("headers") or {}))
        for match, replies in self.answers:
            if match in f"{method} {url} {data if isinstance(data, dict) else ''}":
                reply = replies.pop(0) if len(replies) > 1 else replies[0]
                if isinstance(reply, Exception):
                    raise reply
                return Reply(reply)
        raise AssertionError(f"unexpected call: {method} {url}")

    def post(self, url, **kwargs):
        return self._answer("POST", url, **kwargs)

    def get(self, url, **kwargs):
        return self._answer("GET", url, **kwargs)


class ReelPublishing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.video = Path(tmp.name) / "reel.mp4"
        self.video.write_bytes(b"video-bytes")
        for patcher in (mock.patch.dict(os.environ, {"FACEBOOK_PAGE_ID": "PAGE", "INSTAGRAM_USER_ID": "IG",
                                                     "FACEBOOK_PAGE_ACCESS_TOKEN": "SECRET_TOKEN_1"}),
                        mock.patch.object(squawk.time, "sleep", lambda _s: None)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def instagram(self, publish, status=({"status_code": "IN_PROGRESS"}, {"status_code": "FINISHED"})):
        return FakeMeta([("/IG/media_publish", [publish]), ("/IG/media ", [{"id": "C1"}]),
                         ("ig-api-upload", [{"success": True}]), ("GET", list(status))])

    def test_instagram_reel_is_uploaded_processed_and_published(self):
        meta = self.instagram({"id": "M1"})
        self.assertEqual(squawk.publish_instagram_reel("caption", self.video, meta), "M1")
        create, upload = meta.calls[0], meta.calls[1]
        self.assertEqual((create[2]["media_type"], create[2]["upload_type"], create[2]["is_ai_generated"]),
                         ("REELS", "resumable", "true"))
        self.assertTrue(upload[1].startswith("https://rupload.facebook.com/ig-api-upload/v"))
        self.assertTrue(upload[1].endswith("/C1"))
        self.assertEqual((upload[2], upload[3]["file_size"], upload[3]["offset"]), (b"video-bytes", "11", "0"))
        self.assertFalse(any("SECRET_TOKEN_1" in url for _m, url, _d, _h in meta.calls))

    def test_instagram_lost_answer_does_not_cause_a_second_post(self):
        meta = self.instagram(requests.Timeout("lost"), ({"status_code": "FINISHED"}, {"status_code": "PUBLISHED"}))
        self.assertIn("C1", squawk.publish_instagram_reel("caption", self.video, meta))

    def test_instagram_processing_error_is_not_published(self):
        meta = self.instagram({"id": "M1"}, ({"status_code": "ERROR"},))
        with self.assertRaises(ValueError):
            squawk.publish_instagram_reel("caption", self.video, meta)
        self.assertFalse(any("media_publish" in url for _m, url, _d, _h in meta.calls))

    def facebook(self, status):
        return FakeMeta([("'start'", [{"video_id": "V1"}]), ("video-upload", [{"success": True}]),
                         ("'finish'", [{"success": True}]), ("GET", [{"status": status}])])

    def test_facebook_reel_goes_through_the_three_steps(self):
        meta = self.facebook({"video_status": "ready"})
        self.assertEqual(squawk.publish_facebook_reel("caption", self.video, meta), "V1")
        self.assertEqual(meta.calls[2][2]["video_state"], "PUBLISHED")
        self.assertEqual(meta.calls[2][2]["description"], "caption")

    def test_facebook_processing_error_is_reported(self):
        with self.assertRaises(ValueError):
            squawk.publish_facebook_reel("c", self.video, self.facebook({"processing_phase": {"error": {"message": "x"}}}))


class ReelRun(unittest.TestCase):
    def run_history(self, *options, expected=0, more=(), publish_x=None, **changes):
        """history.main() on one saved event, with rendering and Meta replaced."""
        self.posts, out = [], io.StringIO()
        aircraft, event = reel.demo_flight()
        event = {**event, "flight": "DEMO123", "t": "B738", **changes}
        (self.data / "history").mkdir(exist_ok=True)
        (self.data / "history" / "2026-12-27.json").write_text(
            json.dumps([event, *({**event, **other} for other in more)]))
        self.options = []
        post = lambda kind: lambda *args, **kwargs: (self.posts.append((kind, args[0])), self.options.append(kwargs)) and "id"
        argv = ["history.py", "--date", "2026-12-27", "--database", str(self.data / "sent.sqlite3"), *options]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                mock.patch.object(history, "as_aircraft", lambda *a: dict(aircraft)), \
                mock.patch.object(history, "render", lambda *a: Path("card.png")), \
                mock.patch.object(reel, "render_reel", lambda *a: Path("reel.mp4")), \
                mock.patch.object(reel3d, "render_reel", lambda *a: Path("reel3d.mp4")), \
                mock.patch.object(voice, "available", lambda: True), \
                mock.patch.multiple(squawk, configured=lambda _p: True, publish_instagram=post("card"),
                                    publish_facebook=post("card"), publish_instagram_reel=post("reel"),
                                    publish_facebook_reel=post("reel"), publish_x=publish_x or post("x")):
            self.assertEqual(history.main(), expected)
        return out.getvalue()

    def test_a_platform_that_refuses_does_not_hold_the_other_events_back(self):
        refuse = mock.Mock(side_effect=RuntimeError("402 credits depleted"))
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            self.data = Path(tmp)
            flags = ("--publish-instagram", "--publish-x", "--as-reels")
            two = {"more": [{"hex": "bbbbbb", "flight": "SECOND"}]}
            for _ in range(2):
                self.run_history(*flags, expected=1, publish_x=refuse, **two)
                self.assertEqual([kind for kind, _ in self.posts], ["reel"])   # a new event each run
            for _ in range(2):   # credit is back: the two missing X posts only
                self.run_history(*flags, **two)
                self.assertEqual([kind for kind, _ in self.posts], ["x"])
            self.run_history(*flags, **two)
            self.assertEqual(self.posts, [])

    def test_short_codes_are_not_published_unless_chosen(self):
        now = datetime.now(timezone.utc).timestamp()
        flags, short = ("--publish-instagram", "--as-reels"), {"start": now - 280, "end": now}
        with tempfile.TemporaryDirectory() as tmp:
            self.data = Path(tmp)
            self.run_history(*flags, **short)
            self.assertEqual(self.posts, [])
            self.run_history(*flags, "--min-minutes", "3", "--dry-run", **short)
            self.run_history(*flags, "--only", "DEMO123", **short)
            self.assertEqual([kind for kind, _ in self.posts], ["reel"])

    def test_7500_is_reviewed_on_slack_and_waits_24_hours(self):
        sent, now = [], datetime.now(timezone.utc).timestamp()
        flags = ("--publish-instagram", "--as-reels")
        _, event = reel.demo_flight()
        ago = lambda hours: {"code": "7500", "start": now - hours * 3600 - 300, "end": now - hours * 3600}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, SLACK_WEBHOOK_URL="https://slack.invalid/x"), \
                mock.patch.object(slack, "send", lambda text, _s: not sent.append(text)):
            self.data = Path(tmp)
            for _ in range(2):
                self.run_history(*flags, **ago(23))
            self.assertEqual((len(sent), self.posts), (1, []))
            self.assertIn(f"--only {event['hex']} --allow-7500", sent[0])
            only = ("--only", event["hex"], "--allow-7500")
            self.assertIn("less than 24 hours ago", self.run_history(*flags, *only, **ago(23)))
            self.assertEqual(self.posts, [])
            self.run_history(*flags, *only, **ago(25))
            self.assertEqual([kind for kind, _ in self.posts], ["reel"])
        self.assertEqual(len(sent), 1)

    def test_slack_never_shows_its_address(self):
        session = mock.Mock(post=mock.Mock(side_effect=requests.ConnectionError("https://slack.invalid/SECRET")))
        out = io.StringIO()
        with mock.patch.dict(os.environ, SLACK_WEBHOOK_URL="https://slack.invalid/SECRET"), contextlib.redirect_stdout(out):
            self.assertFalse(slack.send("text", session))
        self.assertNotIn("SECRET", out.getvalue())

    def test_dry_run_then_reel_once_then_card_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.data = Path(tmp)
            flags = ("--publish-instagram", "--as-reels")
            self.assertIn("DRY RUN", self.run_history(*flags, "--dry-run"))
            self.assertEqual(self.posts, [])
            self.run_history(*flags)
            self.assertEqual([kind for kind, _ in self.posts], ["reel"])
            self.assertIn(squawk.DISCLAIMER, self.posts[0][1])
            self.assertNotIn(voice.LABEL, self.posts[0][1])    # it is on the video
            self.run_history(*flags)
            self.assertEqual(self.posts, [])
            self.run_history("--publish-instagram")
            self.assertEqual([kind for kind, _ in self.posts], ["card"])

    def test_3d_reel_is_labelled_credited_and_falls_back_to_the_usual_one(self):
        flags = ("--publish-instagram", "--as-reels", "--reels-3d")
        with tempfile.TemporaryDirectory() as tmp:
            self.data = Path(tmp)
            self.run_history(*flags)  # no clips on this machine
            self.assertNotIn(reel3d.LABEL_3D, self.posts[0][1])
            self.assertNotIn("cover_ms", self.options[0])
        with tempfile.TemporaryDirectory() as tmp:
            self.data = Path(tmp)
            (self.data / "scene3d").mkdir()
            with mock.patch.object(reel3d, "scenes", lambda *a: {"credit": "3D model: X (GPL-2.0)"}):
                self.run_history(*flags)
            self.assertIn(squawk.DISCLAIMER, self.posts[0][1])
            self.assertNotIn("3D", self.posts[0][1])           # it is on the video
            self.assertEqual(self.options[0], {"synthetic": True, "cover_ms": reel3d.COVER_MS})

    def test_an_alert_posted_live_gets_one_post_about_how_it_ended(self):
        _, event = reel.demo_flight()
        flags = ("--publish-instagram", "--publish-x", "--as-reels", "--max-posts", "1")
        ending = {"ending": {"at": event["start"] + 1440, "airport": "Cleveland Hopkins International Airport (CLE), Cleveland", "back": True}}
        live = datetime.fromtimestamp(event["start"] + 600, timezone.utc).isoformat()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            self.data = Path(tmp)
            with closing(squawk.open_log(self.data / "sent.sqlite3")) as db:
                for platform in ("instagram-reel", "x-reel"):
                    db.execute("INSERT INTO sent VALUES (?, '7700', ?, ?)", (event["hex"], platform, live))
                db.commit()
            self.run_history(*flags)                       # where it landed is not known: no second post
            self.assertEqual(self.posts, [])
            two = {**ending, "more": [{"hex": "bbbbbb", "flight": "SECOND"}]}
            refuse = mock.Mock(side_effect=RuntimeError("402"))
            self.run_history(*flags, expected=1, publish_x=refuse, **two)
            self.assertIn("HOW IT ENDED", self.posts[0][1])
            self.run_history(*flags, "--max-posts", "5", **two)   # the other event is not held back
            self.assertNotIn("HOW IT ENDED", self.posts[0][1])
            self.run_history(*flags, **two)                # now the missing one on X
            self.assertEqual([kind for kind, _ in self.posts], ["x"])
            for _ in range(2):                             # the event from the archive gets no follow-up
                self.run_history(*flags, **two)
                self.assertEqual(self.posts, [])

    def test_parked_aircraft_get_no_reel_and_one_flight_can_be_chosen(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(io.StringIO()):
            self.data = Path(tmp)
            flags = ("--publish-instagram", "--as-reels")
            self.run_history(*flags, path=[(44.1, -123.2)] * 5, path_times=[1, 2, 3, 4, 5])
            self.assertEqual(self.posts, [])
            self.run_history(*flags, path_times=[])  # scanned by a version without times
            self.assertEqual(self.posts, [])
            self.run_history(*flags, "--only", "OTHER1", expected=2)
            self.assertEqual(self.posts, [])
            self.run_history(*flags, "--only", "demo123")
            self.assertEqual(len(self.posts), 1)


class Text(unittest.TestCase):
    def test_every_caption_says_unconfirmed(self):
        for code in squawk.CODES:
            self.assertIn(squawk.DISCLAIMER, squawk.facebook_message(plane(code), code, NOW))
            self.assertIn("unconfirmed", squawk.x_message(plane(code), code, NOW))

    def test_x_caption_fits_and_has_no_link(self):
        far = plane(t="B738", r="EI-DCL", hex="4ca9c2", _duration_min=12, _ending="Returned to " + "B" * 90 +
                    " International Airport (SNN), 1 h 24 min after the code appeared", _place={"en": "A" * 200})
        near = {**far, "_place": {"en": "Shannon, County Clare, Ireland"}}
        for code in squawk.CODES:
            for aircraft in (far, near):
                text = squawk.x_message(aircraft, code, NOW, True)
                self.assertIn("HOW IT ENDED", text)
                self.assertIn("Returned to SNN, 1 h 24 min", text)
                self.assertLessEqual(squawk.x_length(text), 280)
                self.assertNotIn("http", text)
                self.assertTrue(text.endswith("#B738 #EIDCL #4CA9C2"), text)
            self.assertIn("Near Shannon", text)
            self.assertIn("Near Shannon, County Clare\n", squawk.x_message({**near, "_ending": None}, code, NOW))

    def test_x_uploads_a_reel_as_video(self):
        keys = {k: "test" for k in ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET")}
        with mock.patch.dict(os.environ, keys), mock.patch("tweepy.API") as api, mock.patch("tweepy.Client") as client:
            upload = api.return_value.media_upload
            upload.return_value = mock.Mock(media_id=7, processing_info={"state": "succeeded"})
            client.return_value.create_tweet.return_value = mock.Mock(data={"id": "99"})
            self.assertEqual(squawk.publish_x("hi", Path("a.mp4")), "99")
            self.assertEqual(upload.call_args.kwargs["media_category"], "tweet_video")
            upload.return_value.processing_info = {"state": "failed"}
            client.return_value.create_tweet.reset_mock()
            with self.assertRaises(RuntimeError):
                squawk.publish_x("hi", Path("a.mp4"))
            client.return_value.create_tweet.assert_not_called()

    def test_caption_ends_with_the_aircraft_hashtags(self):
        for changes, tags in (({"t": "B738", "r": "EI-DCL", "hex": "4ca9c2"}, "#ADSB #B738 #EIDCL #4CA9C2"),
                              ({"t": "C172", "r": None, "hex": "a1b2c3"}, "#ADSB #C172 #A1B2C3"),
                              ({"t": None, "r": "54+32", "hex": "400123"}, "#ADSB"),
                              ({"t": "", "r": "", "hex": "~2a1b"}, "#ADSB")):
            text = squawk.facebook_message(plane(**changes), "7700", NOW)
            self.assertTrue(text.endswith(tags), text[-60:])


class XAccount(unittest.TestCase):
    ENV = "# keys\nX_API_KEY=appkey-123\nX_API_SECRET=appsecret-123\nX_ACCESS_TOKEN=old-token\n" \
          "X_ACCESS_TOKEN_SECRET=old-secret\nJETS=Name One:a835af\n"

    def run_script(self, env, argument, signed_in_as):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        try:
            import connect_x_account
        finally:
            sys.path.pop(0)
        out = io.StringIO()
        with mock.patch("tweepy.OAuth1UserHandler") as handler, mock.patch("tweepy.Client") as client, \
                mock.patch("builtins.input", return_value="1234567"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            handler.return_value.get_authorization_url.return_value = "https://api.twitter.com/oauth/authorize?x"
            handler.return_value.get_access_token.return_value = ("new-token", "new-secret")
            client.return_value.get_me.return_value.data.username = signed_in_as
            result = connect_x_account.main([argument], env)
            client.return_value.create_tweet.assert_not_called()
        for key in ("new-token", "new-secret", "old-token", "old-secret", "appkey-123", "appsecret-123"):
            self.assertNotIn(key, out.getvalue())
        return result

    def test_switches_account_and_back_and_refuses_the_wrong_one(self):
        from dotenv import dotenv_values
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text(self.ENV)
            self.assertEqual(self.run_script(env, "SquawkRadar", "bigmikeusax"), 1)
            self.assertEqual(env.read_text(), self.ENV)
            self.assertEqual(self.run_script(env, "--undo", "bigmikeusax"), 1)
            self.assertEqual(env.read_text(), self.ENV)
            self.assertEqual(self.run_script(env, "@squawkradar", "SquawkRadar"), 0)
            values = dotenv_values(env)
            self.assertEqual((values["X_ACCESS_TOKEN"], values["X_ACCESS_TOKEN_SECRET"]), ("new-token", "new-secret"))
            self.assertEqual((values["X_API_KEY"], values["JETS"]), ("appkey-123", "Name One:a835af"))
            self.assertIn("# keys", env.read_text())
            self.assertEqual(env.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.run_script(env, "--undo", "bigmikeusax"), 0)
            values = dotenv_values(env)
            self.assertEqual((values["X_ACCESS_TOKEN"], values["OLD_X_ACCESS_TOKEN"]), ("old-token", "new-token"))
            self.assertEqual(list(Path(tmp).iterdir()), [env])

    def test_reposts_today_once_with_the_right_video(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        folder = os.getcwd()
        try:
            import repost_x
        finally:
            os.chdir(folder)
            sys.path.remove(str(Path(__file__).resolve().parents[1] / "scripts"))
        posted = datetime(2027, 1, 1, 13, 3, tzinfo=timezone.utc)
        text = "SQUAWK 7700 · A &amp; B\n\n#SquawkRadar #Squawk7700 #B738 #EIEMI #4CA850 https://t.co/abc123"
        post = mock.Mock(id=5, created_at=posted, text=text)
        other = mock.Mock(id=6, created_at=posted, text="Hello from New York")
        keys = {"X_API_KEY": "a", "X_API_SECRET": "b", "X_ACCESS_TOKEN": "2-new", "X_ACCESS_TOKEN_SECRET": "c",
                "OLD_X_ACCESS_TOKEN": "1-old", "OLD_X_ACCESS_TOKEN_SECRET": "d"}
        with tempfile.TemporaryDirectory() as tmp:
            live = Path(tmp) / "reels" / "live"
            live.mkdir(parents=True)
            for name, minutes in (("4ca850-7700.mp4", -1), ("4ca850-7600.mp4", -1), ("abcdef-7700.mp4", -1),
                                  ("20270101-4ca850-7700.mp4", 30)):
                (live / name).touch()
                when = (posted + timedelta(minutes=minutes)).timestamp()
                os.utime(live / name, (when, when))
            with mock.patch.dict(os.environ, keys), mock.patch("tweepy.Client") as client, \
                    mock.patch.object(squawk, "publish_x", return_value="9") as publish, \
                    contextlib.redirect_stdout(io.StringIO()):
                client.return_value.get_users_tweets.return_value.data = [other, post]
                self.assertEqual(repost_x.main([], Path(tmp)), 0)
                publish.assert_not_called()
                self.assertEqual(repost_x.main(["--publish"], Path(tmp)), 0)
                self.assertEqual(repost_x.main(["--publish"], Path(tmp)), 0)
                publish.assert_called_once_with(
                    "SQUAWK 7700 · A & B\n\n#SquawkRadar #Squawk7700 #B738 #EIEMI #4CA850", live / "4ca850-7700.mp4")
                self.assertEqual(client.return_value.get_users_tweets.call_args.args, ("1",))
                with mock.patch.dict(os.environ, {"X_ACCESS_TOKEN": "1-old"}), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(repost_x.main(["--publish"], Path(tmp)), 2)


class Card(unittest.TestCase):
    def test_all_text_stays_inside_the_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "photo.jpg"
            Image.new("RGB", (800, 533)).save(photo)
            credit = {"path": str(photo), "artist": "A", "license": "CC BY-SA 4.0"}
            blank = lambda *args: Image.new("RGB", (map_image.WIDTH, args[-1]))
            for with_photo in (True, False):
                for route in (ROUTE, None):
                    for minutes in (42, None):
                        drawn, original = [], ImageDraw.ImageDraw.text

                        def record(draw, xy, text, *args, **kwargs):
                            drawn.append((text, draw.textbbox(xy, text, font=kwargs["font"])))
                            return original(draw, xy, text, *args, **kwargs)

                        aircraft = plane(_photo=credit if with_photo else None, _route=route, _duration_min=minutes)
                        with self.subTest(photo=with_photo, route=bool(route), minutes=minutes), \
                                mock.patch.object(map_image, "_map_layer", blank), \
                                mock.patch.object(ImageDraw.ImageDraw, "text", record):
                            map_image.render_map(aircraft, "7700", NOW, Path(tmp) / "card.png", Path(tmp))
                            boxes = dict(drawn)
                            self.assertIn(map_image.DISCLAIMER, boxes)
                            self.assertEqual(any("FCO to ATH" in t for t in boxes), bool(route))
                            for text, (left, _top, right, bottom) in drawn:
                                self.assertTrue(0 <= left and right <= map_image.WIDTH, text)
                                limit = map_image.HEIGHT if text == map_image.DISCLAIMER else map_image.DISCLAIMER_TOP
                                self.assertLessEqual(bottom, limit, text)


class Reel(unittest.TestCase):
    def frame(self, event, second):
        blank = lambda _l, _t, _z, width, height, *_: Image.new("RGB", (width, height))
        with mock.patch.object(reel, "street_map", blank):
            scene = reel.Scene(plane(), event, Path("unused"), None)
            return scene, scene.frame(second)

    def test_aircraft_ends_on_the_last_received_position(self):
        _aircraft, event = reel.demo_flight()
        scene, image = self.frame(event, 9.9)
        self.assertEqual(image.size, (1080, 1920))
        self.assertEqual(scene.position(event["path_times"][-1])[1:], scene.points[-1])

    def test_text_stays_clear_of_the_instagram_buttons(self):
        aircraft, event = reel.demo_flight()
        aircraft.update(_airline="A Very Long Airline Name That Goes On And On International",
                        _place={"en": "Westmorland and Furness, England, United Kingdom"})
        drawn, original = [], ImageDraw.ImageDraw.text

        def record(draw, xy, text, *args, **kwargs):
            drawn.append((text, draw.textbbox(xy, text, font=kwargs["font"])))
            return original(draw, xy, text, *args, **kwargs)

        blank = lambda _l, _t, _z, width, height, *_: Image.new("RGB", (width, height))
        for code in squawk.CODES:
            with mock.patch.object(reel, "street_map", blank), mock.patch.object(ImageDraw.ImageDraw, "text", record):
                reel.Scene(aircraft, {**event, "code": code}, Path("unused"), None, narrated=True)
        self.assertGreater(len(drawn), 30)
        for text, (left, top, right, bottom) in drawn:
            self.assertGreaterEqual(left, reel.MARGIN, text)
            self.assertLessEqual(right, reel.RIGHT if bottom > 1150 else reel.SAFE_RIGHT, text)
            self.assertTrue(reel.SAFE_TOP <= top and bottom <= reel.SAFE_BOTTOM, text)

    def test_3d_reel_goes_from_map_to_plane_to_cockpit_to_map(self):
        aircraft, event = reel.demo_flight()
        blank = lambda _l, _t, _z, width, height, *_: Image.new("RGB", (width, height))
        colours = {"plane": (200, 0, 0), "cockpit": (0, 200, 0)}

        class Still:
            def __init__(self, path):
                self.image = Image.new("RGB", (reel.WIDTH, reel.HEIGHT), colours[str(path)])

            def at(self, t):
                assert 0 <= round(t, 6), t
                return self.image

        with mock.patch.object(reel, "street_map", blank), mock.patch.object(reel3d, "Clip", Still):
            tail = reel3d.MapScene(aircraft, event, Path("unused"), None, 10, narrated=True)
            scene = reel3d.Scene3D({"plane": "plane", "cockpit": "cockpit", "shown": "Boeing 737-800",
                                    "credit": "3D model"}, tail)
            middle = [scene.frame(t).getpixel((reel.WIDTH // 2, 800)) for t in (0.5, 4, 9)]
            for n in range(round(12 * reel.FPS)):  # every moment, blends included, has a picture
                if n % 3 == 0:
                    scene.frame(n / reel.FPS)
            last, cover = scene.frame(21), scene.frame(reel3d.COVER_MS / 1000)
            whole = tail.frame(tail.fly_end + reel3d.COVER_MS / 1000)
        self.assertEqual([max(range(3), key=pixel.__getitem__) for pixel in middle], [2, 0, 1])
        self.assertEqual(last.size, (reel.WIDTH, reel.HEIGHT))
        self.assertEqual(cover.tobytes(), whole.tobytes())   # full screen, the whole flight and every figure

    def test_3d_clips_only_for_aircraft_that_look_like_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("airliner", "cessna", "cockpit737-7700", "cockpit172-7700"):
                (Path(tmp) / f"{name}.mp4").touch()
            shown = {t: (reel3d.scenes({"t": t}, "7700", Path(tmp)) or {}).get("shown")
                     for t in ("B738", "A20N", "C172", "C150", "C17", "B744", "A388", "E145", "EC35", "SR20", None)}
            self.assertIsNone(reel3d.scenes({"t": "B738"}, "7600", Path(tmp)))  # clip not made yet
        self.assertEqual({t for t, s in shown.items() if s == "Boeing 737-800"}, set(shown) - {"C172", "C150"})
        self.assertEqual({t for t, s in shown.items() if s == "Cessna 172"}, {"C172", "C150"})

    def test_event_without_path_stays_still(self):
        event = {"code": "7600", "start": 0, "end": 60, "lat": 41.2, "lon": 14.1}
        scene, _image = self.frame(event, 5)
        self.assertEqual(len(scene.points), 1)
        self.assertEqual(scene.position(0), scene.position(60))


class OperatorAndModel(unittest.TestCase):
    def test_model_falls_back_to_the_description(self):
        self.assertEqual(model_name("B738", "BOEING 737-800"), "Boeing 737-800")
        self.assertEqual(model_name("XX99", "BEECH 90 King Air"), "Beech 90 King Air")
        self.assertIsNone(model_name(None, None))

    def test_operator_only_for_airline_callsigns(self):
        class Session:
            calls = 0

            def get(self, *_args, **_kwargs):
                Session.calls += 1
                reply = requests.Response()
                reply.status_code, reply._content = 200, b'{"response":[{"name":"Ryanair UK"}]}'
                return reply
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "airlines.json"
            for private in ("N10944", "GABCD", "", None):
                self.assertIsNone(airline_name(private, cache, Session()))
            self.assertEqual(Session.calls, 0)
            self.assertEqual(airline_name("RUK31TD ", cache, Session()), "Ryanair UK")
            self.assertEqual(airline_name("RUK5", cache, Session()), "Ryanair UK")
            self.assertEqual(Session.calls, 1)


class Narration(unittest.TestCase):
    def test_piper_is_used_when_configured_and_never_swapped_for_another_voice(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(voice.shutil, "which", lambda _n: "/bin/x"):
            model = Path(tmp) / "norman.onnx"
            with mock.patch.dict(os.environ, {"PIPER_MODEL": str(model), "PIPER_PYTHON": "/opt/py"}):
                self.assertFalse(voice.available())
                model.touch()
                Path(f"{model}.json").touch()
                self.assertTrue(voice.available())
                self.assertEqual(voice.speech_command(Path("w"), Path("o"))[:5], ["/opt/py", "-m", "piper_tts", "-m", str(model)])
            with mock.patch.dict(os.environ, {"PIPER_MODEL": ""}):
                self.assertEqual(voice.speech_command(Path("w"), Path("o"))[0], "say")

    def test_a_stuck_voice_command_is_retried_then_reported(self):
        stuck = subprocess.TimeoutExpired("say", 20)
        with mock.patch.object(voice.subprocess, "run", side_effect=[stuck, None]) as run:
            voice._speak(["say"])
            self.assertEqual(run.call_count, 2)
        with mock.patch.object(voice.subprocess, "run", side_effect=stuck), \
                self.assertRaises(subprocess.TimeoutExpired):
            voice._speak(["say"])

    def test_script_states_the_facts_and_never_speaks_as_the_crew(self):
        aircraft = plane(flight="RUK31TD", _airline="Ryanair UK", _model_name="Boeing 737-800", _duration_min=1)
        text = voice.script(aircraft, {"code": "7700"})
        self.assertIn("Romeo Uniform Kilo three one Tango Delta. Ryanair UK. Boeing seven three seven eight hundred.", text)
        self.assertIn("Squawk seven seven zero zero", text)
        self.assertIn("active for 1 minute.", text)
        self.assertIn("Incident not confirmed", text)
        self.assertNotRegex(text.lower(), r"mayday|pan pan|\bwe\b|\bour\b")


class Jets(unittest.TestCase):
    """Private notes on finished flights: Slack only, once each."""
    OAKLAND, LA = (37.7213, -122.2208, 9), (33.9425, -118.4081, 125)

    def leg(self, start, a, b, minutes=60, feet=35000):
        steps = minutes
        return [[start + 60 * n, a[0] + (b[0] - a[0]) * n / steps, a[1] + (b[1] - a[1]) * n / steps,
                 (a if n < 2 else b)[2] + 300 if n < 2 or n > steps - 2 else feet] for n in range(steps + 1)]

    def test_flights_are_split_on_the_ground_not_over_the_ocean(self):
        out, back = self.leg(0, self.OAKLAND, self.LA), self.leg(3 * 3600, self.LA, self.OAKLAND)
        self.assertEqual(len(jets.flights(out + back)), 2)                       # hours without points at the airport
        parked = [[3700, *self.LA[:2], "ground"]]
        self.assertEqual(len(jets.flights(out + parked + self.leg(3900, self.LA, self.OAKLAND))), 2)
        ocean = self.leg(0, self.OAKLAND, (21.32, -157.92, 13), 300)
        self.assertEqual(len(jets.flights(ocean[:60] + ocean[200:])), 1)         # two hours of silence at cruise speed
        self.assertEqual(jets.flights(out[:5]), [])
        self.assertIn("(OAK)", jets.airport(out[0]))
        self.assertIn("(LAX)", jets.airport(out[-1]))
        self.assertIsNone(jets.airport(out[30]))

    def test_each_finished_flight_goes_to_slack_once_and_over_midnight_whole(self):
        day = date(2026, 12, 28)
        noon = datetime(2026, 12, 28, 12, tzinfo=timezone.utc).timestamp()
        one, two = self.leg(noon, self.OAKLAND, self.LA), self.leg(noon + 11.5 * 3600, self.LA, self.OAKLAND)
        keep = lambda track: {"a835af": {"r": "N1", "desc": "GULFSTREAM", "points": track}}
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), \
                closing(squawk.open_log(Path(tmp) / "s.sqlite3")) as db, \
                mock.patch.dict(os.environ, {"JETS": "Tizio <!here>:A835AF, sbagliato:zz", "SLACK_WEBHOOK_URL": "x"}), \
                mock.patch.object(jets.slack, "send", return_value=False) as send:
            jets.save(keep(one + two[:29]), Path(tmp), day)
            jets.report(Path(tmp), day, db, None)                                # Slack refuses it: again later
            send.return_value = True
            for _ in range(2):
                jets.report(Path(tmp), day, db, None)
            self.assertEqual(send.call_count, 2)
            message = send.call_args.args[0]
            for piece in ("Tizio &lt;!here&gt;", "(OAK)", "(LAX)", "1 h 00 min", "Dec 28, 2026 07:00 → 08:00"):
                self.assertIn(piece, message)
            jets.save(keep(two[29:]), Path(tmp), day + timedelta(days=1))
            jets.report(Path(tmp), day + timedelta(days=1), db, None)
            self.assertEqual(send.call_count, 3)
            self.assertIn("1 h 00 min", send.call_args.args[0])

    def test_landing_is_told_only_when_it_was_seen(self):
        out = self.leg(0, self.OAKLAND, self.LA)
        self.assertIn("(LAX)", history.landing(out, 1800, 2400)["airport"])
        self.assertIsNone(history.landing(out[:50], 1800, 2400))                 # lost at cruise height
        half = self.leg(0, self.OAKLAND, (35.8, -120.3, 9), 30)
        back = half[:-2] + [[p[0] + 1740, *p[1:]] for p in self.leg(0, (35.8, -120.3, 9), self.OAKLAND, 30)[2:]]
        down = [back[-1][0] + 60, *self.OAKLAND[:2], "ground"]
        ending = history.landing(back + [down], 1200, 1500)
        self.assertEqual((ending["back"], ending["at"]), (True, down[0]))
        self.assertEqual(history.ending_text({"start": 1200, "ending": {**ending, "at": 1200 + 5040}}).split("), ")[1],
                         "1 h 24 min after the code appeared")

    def test_nothing_without_a_list(self):
        with mock.patch.dict(os.environ, {"JETS": ""}):
            self.assertEqual(jets.watched(), {})


class Extras(unittest.TestCase):
    def trace(self, back=True, kind="B738", registration="N1", callsign="TST12", silence=0):
        """Oakland towards Los Angeles for half an hour, then back or on."""
        out = Jets.leg(None, 0, Jets.OAKLAND, Jets.LA)
        track = out[:31] + [[3600 - p[0] + silence, *p[1:]] for p in reversed(out[:30])] if back else out
        return {"icao": "a00001", "r": registration, "t": kind, "timestamp": 1.79e9,
                "trace": [[*p, 400, 90, 0, 0, {"flight": callsign}] for p in track]}

    def test_return_needs_an_airliner_seen_all_the_way_back(self):
        (story,) = extras.find(self.trace())
        self.assertEqual((extras.code(story["from"]), extras.code(story["to"]), story["kind"]), ("OAK", "OAK", "return"))
        self.assertGreater(story["away"], 200)
        for other in ({"back": False}, {"callsign": "N12345"}, {"silence": 400}):
            self.assertEqual(extras.find(self.trace(**other)), [], other)
        self.assertTrue(extras.wanted(b'{"icao":"a","r":"N1","t":"B738"'))
        self.assertFalse(extras.wanted(b'{"icao":"a","r":"N1","t":"C172"'))

    def test_only_checked_registrations_are_special(self):
        name = lambda r, t="B752": extras.special_name({"r": r, "t": t})
        self.assertEqual((name("N119NA"), name("N350NA", "A320"), name("N531NA", "P28A")), (None, None, None))
        self.assertEqual((name("N42RF"), name("N924NA", "T38"), name("X", "A337")),
                         ("NOAA Hurricane Hunter", extras.NASA_T38, "Airbus BelugaXL"))

    def test_texts_fit_and_claim_no_reason(self):
        story = extras.find(self.trace())[0]
        extra = {"_airline": "A" * 60, "_model_name": "Boeing 737-800", "_place": {"en": "Fresno"}}
        for kind in ({}, {"kind": "special", "name": "NASA WB-57 high-altitude research jet"}):
            text = extras.words({**story, **kind}, extra)
            self.assertLessEqual(squawk.x_length(text["x"]), 280)
            self.assertNotIn("http", text["x"])
            for where in ("caption", "x", "script"):
                self.assertIn("is not known", text[where])

    def test_route_only_filters_and_each_post_goes_out_once(self):
        story = extras.find(self.trace())[0]
        route = lambda a, b: {"origin": {"iata_code": a}, "destination": {"iata_code": b}, "airline": "Example"}
        with mock.patch("flight_route.flight_route", return_value=route("OAK", "LAX")) as lookup:
            self.assertEqual(extras.pick_return([{**story, "flight": "BOE12"}], Path("x"), None), None)
            self.assertEqual(extras.pick_return([story], Path("x"), None)["hex"], "a00001")
            lookup.return_value = route("SFO", "OAK")
            self.assertIsNone(extras.pick_return([story], Path("x"), None))
        special = {**story, "kind": "special", "name": "NASA Super Guppy"}
        refused = []
        def publish(platform, *_):
            if platform == "x" and not refused:
                refused.append(1)
                raise RuntimeError("402")
            posts.append(platform)
            return "id"
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.multiple(squawk, configured=lambda _p: True, publish=publish), \
                mock.patch.object(extras, "make_video", lambda *a: (Path("a.mp4"), "c", "x", {})):
            for day, expected in ((29, ["instagram"]), (29, ["x"]), (29, []), (30, [])):   # the same aircraft: not for a week
                posts = []
                extras.save([special], Path(tmp), date(2026, 12, day))
                with mock.patch.object(sys, "argv", ["extras.py", "special", "--date", f"2026-12-{day}", "--publish-instagram",
                                                     "--publish-x", "--database", f"{tmp}/sent.sqlite3"]):
                    extras.main()
                self.assertEqual(posts, expected)

    def test_week_ends_on_friday_and_never_names_a_7500(self):
        self.assertEqual({extras.week_end(date(2027, 1, d)) for d in range(3, 10)}, {date(2027, 1, 1)})
        event = {"hex": "a1", "code": "7700", "start": 0, "end": 600}
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "history").mkdir()
            (Path(tmp) / "history" / "2027-01-01.json").write_text(json.dumps(
                [event, {**event, "end": 200}, {**event, "code": "7500"}, {**event, "hex": "000001"}]))
            events, missing = extras.week_events(Path(tmp), date(2027, 1, 1))
            self.assertEqual(([e["code"] for e in events], len(missing)), (["7700", "7500"], 6))
            hijack = {"code": "7500", "start": 0, "end": 9000, "hex": "bbbbbb", "flight": "SECRET1", "lat": 10, "lon": 10}
            named = {**hijack, "code": "7700", "end": 600, "flight": "TST1", "ending": None}
            with mock.patch.object(map_image, "street_map", lambda l, t, z, w, h, *_: Image.new("RGB", (w, h))):
                _, caption, x_text, _ = extras.weekly([hijack, named], date(2027, 1, 1), Path(tmp), None)
        for text in (caption, x_text):
            self.assertIn("7500 hijack code: 1 (unverified", text)
            self.assertIn("TST1, 10 min", text)
            self.assertNotIn("SECRET1", text)
        self.assertLessEqual(squawk.x_length(x_text), 280)


class Episodes(unittest.TestCase):
    def trace(self, seconds, code="7700", altitude=30000):
        return {"icao": "4BF26B", "timestamp": 0, "trace": [
            [t, 41 + t / 1e4, 14, altitude, 400 if altitude != "ground" else 0, 90, 0, 0, {"squawk": code}]
            for t in range(0, seconds + 1, 10)]}

    def test_short_and_ground_episodes_are_dropped(self):
        self.assertEqual(len(history.episodes(self.trace(120), 60)), 1)
        self.assertEqual(history.episodes(self.trace(30), 60), [])
        event = history.episodes(self.trace(5000), 60)[0]
        self.assertEqual(len(event["path"]), len(event["path_times"]))
        self.assertEqual(history.episodes(self.trace(120, altitude="ground"), 60), [])
        self.assertEqual(history.episodes(self.trace(120, code="1000"), 60), [])


if __name__ == "__main__":
    unittest.main()
