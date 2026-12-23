"""No actual playback: deterministic clock, temporary persistent state, fake speaker."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock

import paperpanel as pp

T = "spotify:playlist:ABCDEFGHIJKLMNOPQRSTUV"
PLAYER = "media_player.room"
S1 = "media_player.spotify_one"
S2 = "media_player.spotify_two"


class FakeApp:
    def __init__(self, pid, spotify, player=PLAYER):
        self.c = {"profile_id": pid, "speaker_id": "default", "player": player,
                  "spotify_player": spotify, "spotify_source": "Room", "max_volume": .6}
        self.command_lock = threading.RLock()
        self.catalog = Mock()
        self.catalog.is_playable.side_effect = lambda value: value == T
        self.calls = []
        self.level = .5
        self.playing = False
        self.source = "Room"
        self.fail_zero = False
        self.high_after_start = False
        self.direct_marker = None

    def state(self, entity):
        if entity == self.c["player"]:
            return {"state": "playing" if self.playing else "idle", "attributes": {"volume_level": self.level, "supported_features": 4, "media_content_id": self.direct_marker}}
        return {"state": "playing" if self.playing else "paused", "attributes": {"source": self.source}}

    def sources(self):
        return self.state(self.c["player"]), self.state(self.c["spotify_player"]) if self.source == "Room" else {}

    def feature_player(self, *_):
        return self.c["player"], {}

    def call(self, operation, entity, **data):
        self.calls.append((operation, entity, data))
        if operation == "volume_set":
            if not self.fail_zero:
                self.level = data["volume_level"]
        elif operation in ("play_media", "media_play"):
            self.playing = True
            if self.high_after_start:
                self.level = .5
        elif operation == "media_pause":
            self.playing = False

    def play_extra(self, item, unattended=False):
        self.direct_marker = item["content_id"]
        self.call("play_media", self.c["player"], media_content_id=item["content_id"])

    def confirm_zero(self):
        if self.level != 0:
            raise pp.Failure("No zero")


def fields(**custom):
    return dict({"name": "Wekker", "time": "07:00", "days": list(range(7)),
                 "target": T, "ramp": 10, "duration": 30, "snooze": 10, "volume": 20,
                 "enabled": True}, **custom)


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.a, self.b = FakeApp("default", S1), FakeApp("second", S2)
        self.profiles = {
            "default": dict(self.a.c, profile_name="One", extra_speakers=[], pin_hash=None),
            "second": dict(self.b.c, profile_name="Two", extra_speakers=[], pin_hash="protected")
        }
        self.rules = pp.schedule_settings(self.profiles, {"timezone": "Europe/Amsterdam"})
        self.now = datetime(2026, 12, 23, 5, 59, 50, tzinfo=timezone.utc) # 06:59:50 local
        self.scheduler = pp.AlarmScheduler(self.profiles, {"default":{"default":self.a}, "second":{"default":self.b}}, self.path/"alarms.json", policy=lambda: self.rules, clock=lambda:self.now)
        self.scheduler.last_quiet = float("inf") # independent quiet watcher is tested separately

    def add(self, app, **kwargs):
        raw = fields(**kwargs)
        preview = self.scheduler.edit(app, {"action":"preview","alarm":raw})
        res = self.scheduler.edit(app, {"action":"save","alarm":raw,"confirm":preview["warnings"]})
        self.assertTrue(res["ok"])
        return self.scheduler.load()["alarms"][-1]

    def at(self, hour, minute, second=0):
        self.now = datetime(2026, 12, 23, hour-1 if hour else 23, minute, second, tzinfo=timezone.utc)
        self.scheduler.tick(self.now)

    def test_legacy_alarm_stays_recurring_and_load_does_not_rewrite(self):
        old = dict(fields(), id="1"*32, profile="default", speaker="default", created=1)
        pp.write_private_json(self.scheduler.path, {"alarms":[old],"claims":{},"results":{},"defaults":{}})
        before = self.scheduler.path.read_bytes()
        alarm = self.scheduler.load()["alarms"][0]
        self.assertTrue(alarm["repeat"])
        self.assertIsNone(alarm["date"])
        self.assertEqual(self.scheduler.path.read_bytes(), before)

    def test_once_on_date_snooze_and_terminal_disable(self):
        alarm = self.add(self.a, repeat=False, date="2026-12-23", days=[])
        self.at(7,0)
        self.assertTrue(self.a.playing)
        self.assertTrue(self.scheduler.load()["alarms"][0]["enabled"])
        self.scheduler.alarm_control(self.a, alarm["id"], "snooze")
        self.assertTrue(self.scheduler.load()["alarms"][0]["enabled"])
        self.now += timedelta(minutes=10)
        self.scheduler.process_snoozes(self.now)
        self.assertTrue(self.a.playing)
        self.scheduler.alarm_control(self.a, alarm["id"], "stop")
        self.assertFalse(self.scheduler.load()["alarms"][0]["enabled"])
        self.now += timedelta(days=1,minutes=-10)
        self.scheduler.last_tick = self.now - timedelta(seconds=2)
        self.scheduler.tick(self.now)
        self.assertEqual(sum(call[0]=="play_media" for call in self.a.calls),2)

    def test_once_expired_after_restart_and_no_other_date_conflict(self):
        one = self.add(self.a, repeat=False, date="2026-12-24", days=[])
        other = self.add(self.b, repeat=False, date="2026-12-23", days=[])
        self.assertEqual(pp.conflict_offsets(one, other), [])
        self.at(7,0)
        self.assertFalse(self.a.calls)
        self.assertTrue(self.b.playing)
        self.now += timedelta(days=1,minutes=1)
        self.scheduler.active.clear()
        self.scheduler.tick(self.now)
        self.assertFalse(self.scheduler.load()["alarms"][0]["enabled"])
        self.assertFalse(self.a.calls)

    def test_once_quiet_rejected_or_expired(self):
        one = self.add(self.a, repeat=False, date="2026-12-23", days=[], time="23:00")
        self.now = datetime(2026,12,23,21,59,58,tzinfo=timezone.utc)
        self.scheduler.last_tick = self.now
        self.now += timedelta(seconds=2)
        self.scheduler.tick(self.now)
        self.assertFalse(self.a.calls)
        self.assertFalse(self.scheduler.load()["alarms"][0]["enabled"])
        with self.assertRaises(pp.Failure):
            self.add(self.a, repeat=False, date="2026-12-22",days=[])

    def test_sources_require_admin_curated_profile_and_speaker(self):
        source = {"id":"radio", "title":"Test Radio", "kind":"radio",
                  "content_id":"media-source://radio_browser/963ccae5-0601-11e8-ae97-52543be04c81",
                  "profiles":["default"], "speakers":[PLAYER]}
        self.rules = pp.schedule_settings(self.profiles, {"sources":[source]})
        self.assertEqual(self.scheduler.source_items(self.a)[0]["uri"],"pp:source:radio")
        self.assertEqual(self.scheduler.source_items(self.b),[])
        with self.assertRaises(pp.Failure):
            self.add(self.b, target="pp:source:radio")
        self.scheduler.edit(self.a, {"action":"default","target":"pp:source:radio"})
        self.assertEqual(self.scheduler.list_for(self.a)["default_target"],"pp:source:radio")
        with self.assertRaises(pp.Failure):
            pp.schedule_settings(self.profiles, {"sources":[dict(source,content_id="http://example.test/stream")]})

    def test_direct_alarm_zero_volume_and_source_change(self):
        source = {"id":"rain", "title":"Rain", "kind":"local",
                  "content_id":"media-source://media_source/local/rain.wav",
                  "profiles":["default"], "speakers":[PLAYER]}
        self.rules = pp.schedule_settings(self.profiles, {"sources":[source]})
        self.add(self.a,target="pp:source:rain")
        self.at(7,0)
        self.assertEqual(self.a.calls[0],("volume_set",PLAYER,{"volume_level":0}))
        self.assertEqual(self.a.calls[1][1],PLAYER)
        self.now += timedelta(minutes=5)
        self.scheduler.advance(self.now)
        self.assertEqual(self.a.level,.1)
        self.a.direct_marker = "different content"
        self.now += timedelta(minutes=1)
        self.scheduler.advance(self.now)
        self.assertEqual(self.a.level,.1)
        self.assertFalse(self.scheduler.active)

    def test_direct_alarm_quiet_no_start(self):
        source = {"id":"rain", "title":"Rain", "kind":"local",
                  "content_id":"media-source://media_source/local/rain.wav",
                  "profiles":["default"], "speakers":[PLAYER]}
        self.rules = pp.schedule_settings(self.profiles, {"sources":[source]})
        self.add(self.a,target="pp:source:rain",time="23:00")
        self.now = datetime(2026,12,23,21,59,58,tzinfo=timezone.utc)
        self.scheduler.last_tick = self.now
        self.now += timedelta(seconds=2)
        self.scheduler.tick(self.now)
        self.assertFalse(self.a.calls)

    def test_profile_admin_does_not_export_pin_and_keeps_profiles(self):
        config = {"player":PLAYER,"spotify_player":S1,"spotify_source":"Room","max_volume":1}
        with patch.object(pp,"CONFIG",self.path/"config.json"), patch.object(pp,"SCHEDULE_FILE",self.path/"schedule.json"), patch.object(pp,"ALARMS_FILE",self.path/"alarms.json"):
            created = pp.admin_profiles(config, {"action":"add_profile","profile":"two","name":"Two","player":PLAYER,"spotify_player":S2,"spotify_source":"Room","max_volume":60,"pin":"1234"})
            self.assertTrue(created["profiles"][1]["pin"])
            self.assertNotIn("pin_hash", str(created))
            self.assertNotIn("1234", str(created))
            pp.admin_profiles(config, {"action":"edit_profile","profile":"default","name":"One","max_volume":45,"pin":"","remove_pin":False})
            self.assertEqual(pp.profile_configs(config)["two"]["max_volume"],.6)

    def test_quiet_default_and_opt_in_speaker(self):
        night = datetime(2026, 12, 23, 1, tzinfo=timezone.utc)
        self.assertTrue(pp.quiet_reason(self.profiles, self.rules, "default", PLAYER, night))
        rules = pp.schedule_settings(self.profiles, {"profiles":{"second":{"role":"parent","quiet":[]}}})
        self.assertIsNone(pp.quiet_reason(self.profiles, rules, "second", PLAYER, night))
        rules["protected_speakers"][PLAYER] = ["22:00-07:00"]
        self.assertTrue(pp.quiet_reason(self.profiles, rules, "second", PLAYER, night))
        rules["profiles"]["second"]["override"] = True
        self.assertIsNone(pp.quiet_reason(self.profiles, rules, "second", PLAYER, night))
        with self.assertRaises(pp.Failure):
            pp.schedule_settings(self.profiles, {"profiles":{"default":{"role":"parent","override":True}}})
        with self.assertRaises(pp.Failure):
            pp.schedule_settings(self.profiles, {"protected_speakers":{"media_player.unknown":["20:30-07:00"]}})

    def test_default_and_profile_isolation(self):
        with self.assertRaises(pp.Failure):
            self.add(self.a, target="default")
        self.scheduler.edit(self.a, {"action":"default","target":T})
        alarm = self.add(self.a, target="default")
        with self.assertRaises(pp.Failure):
            self.scheduler.edit(self.b, {"action":"delete","id":alarm["id"]})
        self.assertFalse(self.scheduler.list_for(self.b)["alarms"])
        self.assertIsNone(self.scheduler.list_for(self.b)["default_target"])
        self.assertEqual(self.scheduler.list_for(self.a)["default_target"], T)
        self.assertEqual((self.path/"alarms.json").stat().st_mode & 0o777, 0o600)

    def test_warning_25_minutes_earlier_and_overlap_priority(self):
        first = self.add(self.a, time="07:00")
        later = self.add(self.b, time="07:25")
        warnings = self.scheduler.conflict_text(later, self.scheduler.load()["alarms"])
        self.assertTrue(any("25 min eerder" in w for w in warnings))
        self.assertFalse(self.scheduler.prior_conflict(later, [first,later], datetime(2026,12,23,7,25)))
        overlapping = self.add(self.b, time="07:05", name="Overlap")
        self.assertTrue(self.scheduler.prior_conflict(overlapping, [first,overlapping], datetime(2026,12,23,7,5)))
        same = self.add(self.b, time="07:00", name="Simultaan")
        self.assertTrue(self.scheduler.prior_conflict(same, [first,same], datetime(2026,12,23,7,0)))

    def test_preview_conflict_requires_ack(self):
        self.add(self.a, time="07:00")
        response = self.scheduler.edit(self.b, {"action":"save","alarm":fields(time="07:05"),"confirm":[]})
        self.assertFalse(response["ok"])
        self.assertEqual(len(self.scheduler.load()["alarms"]),1)

    def test_stable_ramp_and_no_autoplay_on_start(self):
        a = self.add(self.a)
        self.assertEqual(self.a.calls, [])
        self.at(7,0)
        self.assertEqual([x[0] for x in self.a.calls], ["volume_set","play_media"])
        self.assertEqual(self.a.calls[0][2]["volume_level"], 0)
        self.now += timedelta(minutes=5)
        self.scheduler.advance(self.now)
        self.assertEqual(self.a.level,.1)
        self.now += timedelta(minutes=5)
        self.scheduler.advance(self.now)
        self.assertEqual(self.a.level,.2)
        self.now += timedelta(minutes=20)
        self.scheduler.advance(self.now)
        self.assertFalse(self.a.playing)

    def test_no_start_quiet_or_missed_or_bad_volume(self):
        self.add(self.a, time="06:45")
        self.now = datetime(2026,12,23,5,44,55,tzinfo=timezone.utc)
        self.scheduler.last_tick=self.now
        self.at(6,45)
        self.assertEqual(self.a.calls, [])
        self.add(self.a, time="07:00")
        self.scheduler.last_tick=self.now # 06:45, long jump, missed
        self.at(7,0)
        self.assertEqual(self.a.calls, [])
        self.add(self.a, time="07:01")
        self.now += timedelta(seconds=55)
        self.scheduler.last_tick=self.now
        self.a.fail_zero=True
        self.at(7,1)
        self.assertNotIn("play_media", [x[0] for x in self.a.calls])

    def test_abort_if_playback_restores_volume(self):
        self.add(self.a)
        self.a.high_after_start = True
        self.at(7,0)
        self.assertEqual([x[0] for x in self.a.calls], ["volume_set","play_media","media_pause"])
        self.assertFalse(self.scheduler.active)

    def test_wrong_source_never_selects_or_plays(self):
        self.add(self.a)
        self.a.source="Other"
        self.at(7,0)
        self.assertFalse(self.a.calls)

    def test_snooze_reserves_then_restarts_once(self):
        alarm = self.add(self.a)
        other = self.add(self.b, time="07:12")
        self.at(7,0)
        self.scheduler.alarm_control(self.a, alarm["id"], "snooze")
        self.assertFalse(self.a.playing)
        self.assertIn(alarm["id"], self.scheduler.snoozed)
        self.now += timedelta(minutes=10)
        self.scheduler.process_snoozes(self.now)
        self.assertTrue(self.a.playing)
        self.scheduler.start(other, self.b, self.now)
        self.assertFalse(self.b.calls)

    def test_duplicate_occurrence_not_replayed(self):
        self.add(self.a)
        self.at(7,0)
        self.scheduler.active.clear()
        self.a.playing=False
        self.scheduler.last_tick=self.now-timedelta(seconds=5)
        self.scheduler.tick(self.now)
        self.assertEqual(sum(call[0]=="play_media" for call in self.a.calls),1)

    def test_snooze_not_replayed_after_restart(self):
        alarm=self.add(self.a)
        self.at(7,0)
        self.scheduler.alarm_control(self.a, alarm["id"], "snooze")
        fresh=pp.AlarmScheduler(self.profiles,self.scheduler.apps,self.scheduler.path,policy=lambda:self.rules,clock=lambda:self.now)
        self.now+=timedelta(minutes=10)
        fresh.last_quiet=float("inf")
        fresh.tick(self.now)
        self.assertFalse(self.a.playing)

    def test_protected_speaker_pauses_not_starts(self):
        self.rules["protected_speakers"][PLAYER]=["20:30-07:00"]
        self.a.playing=True
        self.scheduler.enforce_quiet(self.now,self.rules)
        self.assertEqual([x[0] for x in self.a.calls],["media_pause"])

    def test_no_override_without_pin(self):
        with self.assertRaises(pp.Failure):
            pp.schedule_settings(self.profiles,{"profiles":{"default":{"role":"parent","override":True}}})


if __name__ == "__main__":
    unittest.main()
