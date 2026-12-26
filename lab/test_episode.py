"""Run from repository root: PATH="$HOME/.local/bin:$PATH" python3 -B -m unittest discover -s lab -v"""
import sqlite3
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from episode import FEEDS, FeedCheck, FakeClient, File, Hold, Watch

EP = "S01E03"
NAME = "Orbit.Seven.S01E03.1080p.mp4"


def rss(*, feed="North Pier", episode=EP, title=None, release="r3", url=None):
    title = title or f"Orbit Seven {episode} 1080p"
    url = url or f"https://{FEEDS[feed]}/{release}.torrent"
    return (f'<rss version="2.0"><channel><item><title>{title}</title>'
            f'<enclosure url="{url}" type="application/x-bittorrent"/>'
            '</item></channel></rss>')


class Episodes(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.base = Path(home.name)
        self.stage = self.base / "quarantine"
        self.stage.mkdir()
        self.client = FakeClient()
        self.reopen(watched_through=2)

    def reopen(self, **initial):
        self.watch = Watch(self.base / "watch.db", **initial)
        self.addCleanup(self.watch.db.close)

    def state(self):
        return self.watch.job(EP)["state"]

    def submit(self, *files):
        self.watch.poll("North Pier", rss())
        return self.watch.begin(EP, {"r3": files}, self.client)

    def test_follow_from_now_skips_initial_backlog_even_after_restart(self):
        self.watch.poll("North Pier", rss(episode="S01E02"), baseline=True)
        self.watch.db.close()
        self.reopen()
        self.watch.poll("Lantern", rss(feed="Lantern", episode="S01E02"))
        self.assertFalse(self.watch.begin("S01E02", {}, self.client))
        self.assertIsNone(self.watch.job("S01E02"))
        self.watch.poll("Lantern", rss(feed="Lantern", episode="S01E01"))
        self.assertFalse(self.watch.begin("S01E01", {}, self.client))
        self.assertTrue(self.submit(File(NAME, 80)))

    def test_poll_retry_preserves_the_last_good_list_and_skips_early_ticks(self):
        feed = "North Pier"
        self.assertEqual(self.watch.check(feed, 0, rss()), [EP])
        self.assertEqual(self.watch.check(feed, 900, "<rss>"), [])
        self.assertEqual(self.watch.check(feed, 901, rss(release="other")), [])
        self.assertEqual(self.watch.schedule(feed), FeedCheck(2, 1, 960, 0, False))
        self.watch.check(feed, 960, None)
        self.assertEqual(self.watch.schedule(feed).due, 1080)
        self.watch.check(feed, 1080, None)
        self.assertEqual(self.watch.schedule(feed).due, 1320)
        self.watch.check(feed, 1320, None)
        self.assertEqual(self.watch.schedule(feed), FeedCheck(5, 4, None, 0, False))
        self.assertEqual(self.watch.db.execute("SELECT release FROM offers").fetchone()[0], "r3")
        self.assertFalse(self.client.rows)

    def test_interrupted_check_rolls_back_notification_offers_and_timer(self):
        self.watch.db.execute("""CREATE TEMP TRIGGER interrupt BEFORE UPDATE ON feeds
                                 BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "simulated write failure"):
            self.watch.check("North Pier", 15, rss())
        self.watch.db.close()
        self.reopen()
        self.assertEqual(self.watch.schedule("North Pier"), FeedCheck(0, 0, 0, None, False))
        self.assertEqual(self.watch.db.execute("SELECT count(*) FROM offers").fetchone()[0], 0)
        self.assertEqual(self.watch.check("North Pier", 20, rss()), [EP])
        self.assertEqual(self.watch.check("Lantern", 21, rss(feed="Lantern")), [])

    def test_retry_success_resets_feed_backoff(self):
        feed = "North Pier"
        self.watch.check(feed, 0, None)
        self.assertEqual(self.watch.check(feed, 60, rss()), [EP])
        self.assertEqual(self.watch.schedule(feed), FeedCheck(2, 0, 960, 60, False))
        self.assertIsNone(self.watch.job(EP))

    def test_reopen_during_outage_then_recover_without_replaying_an_episode(self):
        feed = "North Pier"
        self.assertEqual(self.watch.check(feed, 10, rss()), [EP])
        for failed_at, deadline in [(910,970), (970,1090), (1090,1330), (1330,None)]:
            self.assertEqual(self.watch.check(feed, failed_at, None), [])
            saved = self.watch.schedule(feed)
            self.assertEqual((saved.last_good, saved.due), (10, deadline))
            self.watch.db.close()
            self.reopen()
            self.assertEqual(self.watch.schedule(feed), saved)
            self.assertEqual(self.watch.check(feed, failed_at + 1, rss(episode="S01E04")), [])
            self.assertEqual(self.watch.schedule(feed), saved)
        self.assertEqual(self.watch.check(feed, 5000, rss(episode="S01E04")), [])
        self.watch.resume(feed, 5010)
        self.watch.db.close()
        self.reopen()
        self.assertEqual(self.watch.check(feed, 5010, rss()), [])
        self.assertEqual(self.watch.schedule(feed), FeedCheck(6, 0, 5910, 5010, False))
        self.assertEqual(self.watch.check(feed, 5910, rss(episode="S01E04")), ["S01E04"])

    def test_feeds_recover_independently_and_announce_once_across_restarts(self):
        one, two = FEEDS
        self.assertEqual(self.watch.check(one, 0, "<rss>"), [])
        self.assertEqual(self.watch.check(two, 0, rss(feed=two)), [EP])
        self.watch.db.close()
        self.reopen()
        self.assertEqual(self.watch.schedule(one), FeedCheck(1, 1, 60, None, False))
        self.assertEqual(self.watch.schedule(two), FeedCheck(1, 0, 900, 0, False))
        self.assertEqual(self.watch.check(one, 60, rss()), [])
        self.assertEqual(self.watch.check(two, 900, rss(feed=two, release="other")), [])
        self.assertEqual(self.watch.check(one, 960, rss()), [])
        self.assertEqual(self.watch.db.execute("SELECT COUNT(*) FROM offers").fetchone()[0], 3)
        self.assertEqual(self.watch.db.execute("SELECT COUNT(*) FROM episodes").fetchone()[0], 1)
        self.assertFalse(self.client.rows)

    def test_late_episode_fills_gap_after_reopen_without_duplicate_notifications(self):
        one, two = FEEDS
        self.assertEqual(self.watch.check(one, 0, rss(episode="S01E05", release="r5")), ["S01E05"])
        self.assertEqual(self.watch.gaps(), ["S01E03", "S01E04"])
        self.watch.db.close()
        self.reopen()
        self.assertEqual(self.watch.watched_through, 2)
        self.assertEqual(self.watch.check(two, 1, rss(feed=two, episode="S01E04", release="r4")),
                         ["S01E04"])
        self.assertEqual(self.watch.gaps(), [EP])
        self.assertEqual(self.watch.check(one, 900, rss()), [EP])
        self.assertEqual(self.watch.check(two, 901, rss(feed=two)), [])
        self.assertEqual(self.watch.gaps(), [])
        self.assertFalse(self.client.rows)

    def test_custom_watched_position_and_baseline_survive_failed_first_fetch(self):
        db = self.base / "season.db"
        one, two = FEEDS
        w = Watch(db, watched_through=7, baseline=True)
        self.addCleanup(w.db.close)
        self.assertEqual(w.check(one, 0, None), [])
        self.assertEqual(w.check(two, 0, rss(feed=two, episode="S01E08")), [])
        w.db.close()
        w = Watch(db)
        self.addCleanup(w.db.close)
        self.assertEqual(w.watched_through, 7)
        self.assertTrue(w.schedule(one).baseline_pending)
        self.assertFalse(w.schedule(two).baseline_pending)
        self.assertEqual(w.check(one, 60, rss(episode="S01E10")), [])
        self.assertEqual(w.pending_review(), ["S01E10"])
        self.assertEqual(w.gaps(), ["S01E09"])
        self.assertEqual(w.check(two, 900, rss(feed=two, episode="S01E07")), [])
        self.assertFalse(w.begin("S01E07", {}, self.client))
        self.assertFalse(w.begin("S01E10", {}, self.client))
        self.assertEqual(w.check(one, 960, rss(episode="S01E09")), ["S01E09"])
        self.assertEqual(w.gaps(), [])

    def test_first_poll_outage_needs_one_decision_after_restart(self):
        db = self.base / "decision.db"
        one, two = FEEDS
        w = Watch(db, baseline=True, watched_through=2)
        self.addCleanup(w.db.close)
        for now in (0, 60, 180, 420):
            self.assertEqual(w.check(one, now, None), [])
        w.resume(one, 500)
        self.assertEqual(w.check(one, 500, rss()), [])
        self.assertEqual(w.check(two, 501, rss(feed=two)), [])
        w.db.close()
        w = Watch(db)
        self.addCleanup(w.db.close)
        self.assertEqual(w.pending_review(), [EP])
        manifest = {"r3": [File(NAME, 80)]}
        self.assertFalse(w.begin(EP, manifest, self.client))
        w.resolve_review(EP, include=True)
        self.assertEqual(w.pending_review(), [])
        self.assertFalse(self.client.rows)
        with self.assertRaises(Hold):
            w.resolve_review(EP, include=False)
        self.assertTrue(w.begin(EP, manifest, self.client))
        self.assertEqual(len(self.client.rows), 1)

    def test_recovered_watch_ignores_seen_episodes_and_respects_dismissals(self):
        one, two = FEEDS
        w = Watch(self.base / "dismiss.db", baseline=True, watched_through=2)
        self.addCleanup(w.db.close)
        for feed in FEEDS:
            self.assertEqual(w.check(feed, 0, None), [])
        self.assertEqual(w.check(one, 60, rss(episode="S01E02")), [])
        self.assertEqual(w.pending_review(), [])
        self.assertEqual(w.check(two, 60, rss(feed=two)), [])
        w.resolve_review(EP, include=False)
        self.assertEqual(w.check(one, 960, rss()), [])
        self.assertEqual(w.pending_review(), [])
        self.assertFalse(w.begin(EP, {"r3": [File(NAME, 80)]}, self.client))
        self.assertFalse(self.client.rows)

    def test_delayed_second_baseline_keeps_first_feed_notification(self):
        db = self.base / "fresh.db"
        w = Watch(db, baseline=True)
        self.addCleanup(w.db.close)
        self.assertEqual(w.check("North Pier", 0, rss(episode="S01E02")), [])
        self.assertEqual(w.check("North Pier", 900, rss()), [EP])
        self.assertEqual(w.check("Lantern", 905, rss(feed="Lantern")), [])
        self.assertTrue(w.begin(EP, {"r3": [File(NAME, 80)]}, self.client))
        self.assertEqual(len(self.client.rows), 1)

    def test_invalid_watched_positions(self):
        for bad in (-1, 100, True, "S01E03"):
            with self.subTest(value=bad), self.assertRaises(Hold):
                Watch(self.base / "bad.db", watched_through=bad)

    def test_exact_show_season_episode_and_quality_only(self):
        for title in ("Orbit S01E03 1080p", "Orbit Seven S02E03 1080p",
                      "Orbit Seven S01E03-E04 1080p", "Orbit Seven S01E03 2160p",
                      "Orbit Seven S01E03 1080p</title><title>second title"):
            self.watch.poll("North Pier", rss(title=title))
        self.assertEqual(self.watch.db.execute("SELECT count(*) FROM offers").fetchone()[0], 0)

    def test_owner_sources_only_and_no_unresolved_magnet(self):
        for url in ("https://other.invalid/r3.torrent", "magnet:unresolved", "file:///r3.torrent"):
            self.watch.poll("North Pier", rss(url=url))
        with self.assertRaises(Hold):
            self.watch.poll("Not configured", rss())
        with self.assertRaises(Hold):
            self.watch.poll("North Pier", "<!DOCTYPE rss>" + rss())
        self.assertEqual(self.watch.db.execute("SELECT count(*) FROM offers").fetchone()[0], 0)

    def test_missing_metadata_and_ambiguous_releases_wait(self):
        self.watch.poll("North Pier", rss())
        with self.assertRaises(Hold):
            self.watch.begin(EP, {}, self.client)
        self.watch.poll("Lantern", rss(feed="Lantern", release="other"))
        with self.assertRaises(Hold):
            self.submit(File(NAME, 80))
        self.assertFalse(self.client.rows)

    def test_refuse_unapproved_manifest_before_adding_anything(self):
        bad = ["../" + NAME, "/" + NAME, "x\\" + NAME, NAME + ".exe", NAME + ".zip",
               NAME.replace("03", "04"), NAME.replace("1080p", "720p")]
        for entry in [*(File(name, 10) for name in bad), File(NAME, 0), File(NAME, 10**10),
                      File(NAME, 10, regular=False), File(NAME, 10, index=1)]:
            with self.subTest(entry=entry), self.assertRaises(Hold):
                self.submit(entry)
        with self.assertRaises(Hold):
            self.submit(File(NAME, 80), File("extra.txt", 20))
        self.assertFalse(self.client.rows)
        self.assertFalse(self.client.starts)

    def test_retry_after_lost_ack_rebinds_one_owned_job_across_restart(self):
        self.watch.poll("Lantern", rss(feed="Lantern"))
        self.assertTrue(self.submit(File(NAME, 80)))
        self.watch.db.close()
        self.reopen()
        self.assertFalse(self.submit(File(NAME, 80)))
        self.assertEqual(self.watch.db.execute("SELECT count(*) FROM offers").fetchone()[0], 2)
        self.assertEqual(len(self.client.rows), 1)
        self.assertTrue(self.client.rows[0].stopped)
        self.watch.inspect(EP, self.client, 0)
        self.watch.inspect(EP, self.client, 10)
        self.assertEqual(self.client.starts, ["lab-" + EP])
        self.assertEqual(self.state(), "downloading")

    def test_missing_job_checks_at_1_3_7_minutes_then_stops_without_adding(self):
        self.submit(File(NAME, 80))
        self.client.rows.clear()
        for now, due in [(0, 60), (59, 60), (60, 180), (180, 420), (419, 420)]:
            self.watch.inspect(EP, self.client, now)
            self.assertEqual(self.watch.job(EP)["due"], due)
            self.watch.db.close()
            self.reopen()
        self.watch.inspect(EP, self.client, 420)
        self.assertEqual(self.state(), "owner review")
        self.assertFalse(self.client.rows)
        self.assertFalse(self.client.starts)

    def test_disconnect_during_transfer_finds_same_handle(self):
        self.submit(File(NAME, 80))
        self.watch.inspect(EP, self.client, 0)
        saved = self.client.rows.pop()
        self.watch.inspect(EP, self.client, 1)
        self.watch.db.close()
        self.reopen()
        self.client.rows.append(saved)
        self.watch.inspect(EP, self.client, 61)
        self.assertEqual(self.state(), "downloading")
        self.assertEqual(self.client.starts, ["lab-" + EP])
        self.assertEqual(self.watch.job(EP)["tries"], 0)

    def test_changed_manifest_blocks_start(self):
        self.submit(File(NAME, 80))
        row = self.client.rows[0]
        row.files += (File("extra.bin", 10),)
        with self.assertRaises(Hold):
            self.watch.inspect(EP, self.client, 0)
        self.assertEqual(self.state(), "owner review")
        self.assertFalse(self.client.starts)

    def test_ambiguous_or_unexpected_client_state(self):
        self.submit(File(NAME, 80))
        row = self.client.rows[0]
        for invalid in [[replace(row, release="wrong")], [row, row],
                        [replace(row, priority=0)], [replace(row, stopped=False)]]:
            self.watch.transition(EP, "checking")
            self.client.rows = invalid
            with self.assertRaises(Hold):
                self.watch.inspect(EP, self.client, 0)
            self.assertEqual(self.state(), "owner review")
            self.assertFalse(self.client.starts)

    def complete(self, file):
        self.submit(file)
        self.watch.inspect(EP, self.client, 0)
        with self.assertRaises(Hold):
            self.watch.verify(EP, self.stage)
        self.client.rows[0].completed = True
        self.watch.inspect(EP, self.client, 1)
        self.assertEqual(self.state(), "verifying")
        self.watch.verify(EP, self.stage)
        self.watch.db.close()
        self.reopen()
        return self.state()

    def test_symlink_in_staging_is_quarantined(self):
        target = self.base / "source.mp4"
        target.write_bytes(b"x")
        (self.stage / NAME).symlink_to(target)
        self.assertEqual(self.complete(File(NAME, 1)), "quarantined")

    def sample(self, ext="mp4", label=None, codec="libx264"):
        # All input frames and silence are synthetic, generated locally on CPU.
        temp = self.base / ("sample." + ext)
        subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=64x48:r=4",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "1", "-threads", "1",
            "-c:v", codec, "-c:a", "aac", str(temp)
        ], check=True, timeout=8)
        name = NAME[:-3] + (label or ext)
        temp.rename(self.stage / name)
        return File(name, (self.stage / name).stat().st_size)

    def test_link_to_otherwise_valid_media_is_quarantined(self):
        file = self.sample()
        (self.base / "shared").hardlink_to(self.stage / NAME)
        self.assertEqual(self.complete(file), "quarantined")

    def test_unexpected_size_is_quarantined(self):
        file = self.sample()
        self.assertEqual(self.complete(replace(file, size=file.size + 1)), "quarantined")

    def test_real_mp4_decodes(self):
        self.assertEqual(self.complete(self.sample()), "watchable")

    def test_real_mkv_decodes(self):
        self.assertEqual(self.complete(self.sample("mkv")), "watchable")

    def test_mkv_renamed_mp4_is_quarantined(self):
        self.assertEqual(self.complete(self.sample("mkv", label="mp4")), "quarantined")

    def test_wrong_video_codec_is_quarantined(self):
        self.assertEqual(self.complete(self.sample(codec="mpeg4")), "quarantined")

    def test_fake_mp4_is_quarantined(self):
        (self.stage / NAME).write_bytes(b"plain text")
        self.assertEqual(self.complete(File(NAME, 10)), "quarantined")

    def test_extras_at_final_check_are_quarantined(self):
        file = self.sample()
        (self.stage / "extra.txt").touch()
        self.assertEqual(self.complete(file), "quarantined")
