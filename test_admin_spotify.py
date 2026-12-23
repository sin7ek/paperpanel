"""Admin discovery and PKCE tests, without a real Spotify account."""
import json
import copy
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import paperpanel as pp
import spotify_api as sp
from manager import paperpanel_manager as pm


class SpotifyAdminTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for key, value in (("ROOT",self.root),("CONFIG",self.root/"config.json"),
                           ("HA_TOKEN",self.root/".ha-token"),("SCHEDULE_FILE",self.root/"schedule.json"),("ALARMS_FILE",self.root/"alarms.json")):
            p = patch.object(pp,key,value)
            p.start()
            self.addCleanup(p.stop)
        self.config = {"player":"media_player.room","spotify_player":"media_player.spotify_one",
                       "spotify_source":"Room","ha_url":"http://ha.test:8123",
                       "default_profile_name":"One","max_volume":1}
        self.client_id = "a"*32

    def begin(self, profile="default"):
        return pp.admin_spotify(self.config, {"action":"begin","profile":profile,"client_id":self.client_id})

    def callback(self, flow):
        return sp.REDIRECT+"?"+urlencode({"state":flow,"code":"authorization-code"})

    def action(self, flow, action, **kwargs):
        return pp.admin_spotify(self.config, {"action":action,"profile":"default","flow":flow,**kwargs})

    def test_auto_profile_and_speaker_ids_stable(self):
        result = pp.admin_profiles(self.config, {"action":"add_profile","name":"Two","player":"media_player.room",
                          "spotify_player":"media_player.spotify_two","spotify_source":"Room","max_volume":60,"pin":""})
        pid = result["profiles"][1]["id"]
        self.assertRegex(pid,r"^profile-[a-f0-9]{16}$")
        data = pp.admin_profiles(self.config, {"action":"add_speaker","profile":pid,"name":"Other",
                                "player":"media_player.other","spotify_source":"Other"})
        sid = data["profiles"][1]["speakers"][1]["id"]
        self.assertRegex(sid,r"^speaker-[a-f0-9]{16}$")
        self.assertEqual(pp.admin_profiles(self.config)["profiles"][1]["id"],pid)

    def test_discovery_only_returns_selection_data(self):
        pp.HA_TOKEN.write_text("test_token_not_exposed")
        states = [{"entity_id":"media_player.spotify_one","state":"idle",
                   "attributes":{"friendly_name":"Spotify One","source_list":["Room","Other"],"access_token":"secret"}},
                  {"entity_id":"media_player.room","state":"playing","attributes":{"friendly_name":"Room"}},
                  {"entity_id":"light.room","state":"on","attributes":{"friendly_name":"Room"}}]
        with patch.object(pp.App,"request",return_value=states) as req:
            result = pp.admin_entities(self.config)
        req.assert_called_once_with("/api/states", limit=12_000_000)
        self.assertEqual(len(result["entities"]),2)
        spotify = next(x for x in result["entities"] if x["spotify"])
        self.assertEqual(spotify["sources"],["Room","Other"])
        self.assertNotIn("secret",json.dumps(result))

    def rebind(self, profile="default", previous="media_player.spotify_one", replacement="media_player.spotify_renamed", **kwargs):
        return pp.admin_profiles(self.config, {"action":"rebind_spotify","profile":profile,
            "previous":previous,"spotify_player":replacement,"confirm_same_account":True,**kwargs})

    def test_rebind_preserves_profile_tokens_speakers_and_alarms(self):
        self.config["default_pin_hash"]=pp.make_pin("1234")
        self.config["default_speakers"]=[{"id":"other","name":"Other","player":"media_player.other","spotify_source":"Other"}]
        pp.admin_profiles(self.config, {"action":"add_profile","profile":"two","name":"Two","player":"media_player.room",
                          "spotify_player":"media_player.spotify_two","spotify_source":"Room","max_volume":60,"pin":"5678"})
        original=copy.deepcopy(self.config)
        tokens={
            pp.spotify_token_path("default"):{"client_id":self.client_id,"refresh_token":"one-secret","account":{"name":"One"}},
            pp.spotify_token_path("two"):{"client_id":self.client_id,"refresh_token":"two-secret","account":{"name":"Two"}},
        }
        pp.write_private_json(pp.SCHEDULE_FILE, {"timezone":"Europe/Amsterdam","profiles":{"two":{"role":"child","quiet":["20:30-07:00"],"override":False}}})
        pp.write_private_json(pp.ALARMS_FILE, {"alarms":[{"profile":"default","speaker":"other"}],"defaults":{}})
        for path, data in tokens.items():
            pp.write_private_json(path,data)
        before={path:path.read_bytes() for path in [*tokens,pp.SCHEDULE_FILE,pp.ALARMS_FILE]}
        discovered={"entities":[{"id":"media_player.spotify_renamed","spotify":True},{"id":"media_player.spotify_two_renamed","spotify":True}]}
        with patch.object(pp,"admin_entities",return_value=discovered):
            result=self.rebind()
            self.assertEqual(result["profiles"][0]["spotify_player"],"media_player.spotify_renamed")
            self.assertTrue(result["profiles"][0]["spotify_rebind"])
            self.assertEqual(result["profiles"][0]["id"],"default")
            result=self.rebind("two","media_player.spotify_two","media_player.spotify_two_renamed")
        original["spotify_player"]="media_player.spotify_renamed"
        original["profiles"][0]["spotify_player"]="media_player.spotify_two_renamed"
        self.assertEqual(self.config,original)
        self.assertEqual(json.loads(pp.CONFIG.read_text()),original)
        self.assertEqual(result["profiles"][1]["id"],"two")
        self.assertEqual(result["profiles"][1]["spotify"]["name"],"Two")
        self.assertNotIn("secret",json.dumps(result))
        self.assertEqual({path:path.read_bytes() for path in before},before)

    def test_rebind_rejects_stale_unconfirmed_duplicate_and_physical(self):
        pp.admin_profiles(self.config, {"action":"add_profile","profile":"two","name":"Two","player":"media_player.room",
                          "spotify_player":"media_player.spotify_two","spotify_source":"Room","max_volume":60,"pin":""})
        before=pp.CONFIG.read_bytes()
        original=copy.deepcopy(self.config)
        with patch.object(pp,"admin_entities") as discover:
            for kw in ({"previous":"media_player.stale"}, {"confirm_same_account":False},
                      {"replacement":"media_player.spotify_two"}, {"replacement":"media_player.room"},
                      {"replacement":"media_player.spotify_one"}, {"replacement":"light.room"}):
                with self.subTest(kw=kw), self.assertRaises(pp.Failure):
                    self.rebind(**kw)
            discover.assert_not_called()
        self.assertEqual(pp.CONFIG.read_bytes(),before)
        self.assertEqual(self.config,original)

    def test_rebind_requires_live_spotify_candidate(self):
        pp.write_private_json(pp.CONFIG,self.config)
        before=pp.CONFIG.read_bytes()
        for result in ({"entities":[]},{"entities":[{"id":"media_player.spotify_renamed","spotify":False}]}):
            with patch.object(pp,"admin_entities",return_value=result), self.assertRaises(pp.Failure):
                self.rebind()
            self.assertEqual(pp.CONFIG.read_bytes(),before)
        with patch.object(pp,"admin_entities",side_effect=pp.Failure("HA unavailable")), self.assertRaises(pp.Failure):
            self.rebind()
        self.assertEqual(pp.CONFIG.read_bytes(),before)

    def test_rebind_invalidates_old_pending_flow(self):
        flow=self.begin()["flow"]
        with patch.object(pp,"admin_entities",return_value={"entities":[{"id":"media_player.spotify_renamed","spotify":True}]}):
            self.rebind()
        with patch.object(sp,"token_request") as token, self.assertRaises(pp.Failure):
            self.action(flow,"exchange",callback=self.callback(flow))
        token.assert_not_called()

    def test_pkce_state_and_exact_callback(self):
        result = self.begin()
        query = parse_qs(urlsplit(result["url"]).query)
        self.assertEqual(query["state"],[result["flow"]])
        self.assertEqual(query["code_challenge_method"],["S256"])
        self.assertNotIn("verifier",result)
        with patch.object(sp,"token_request") as token:
            with self.assertRaises(sp.SpotifyFailure):
                self.action(result["flow"],"exchange",callback=self.callback("wrong"))
            token.assert_not_called()
        self.assertFalse(pp.spotify_token_path("default").exists())

    def test_confirm_required_and_token_not_returned(self):
        result = self.begin()
        with patch.object(sp,"token_request",return_value={"access_token":"a-secret","refresh_token":"r-secret","expires_in":3600}), \
             patch.object(sp.SpotifyClient,"request",return_value={"account_id":"user1","display_name":"Iva Gaia"}):
            exchanged = self.action(result["flow"],"exchange",callback=self.callback(result["flow"]))
        self.assertEqual(exchanged,{"account":{"id":"user1","name":"Iva Gaia"}})
        self.assertFalse(pp.spotify_token_path("default").exists())
        with self.assertRaises(pp.Failure):
            self.action("other","confirm")
        saved = self.action(result["flow"],"confirm")
        self.assertNotIn("r-secret",json.dumps(saved))
        self.assertEqual(pp.spotify_link_info("default")["name"],"Iva Gaia")
        self.assertEqual(pp.spotify_token_path("default").stat().st_mode & 0o777,0o600)
        self.assertFalse((self.root/".spotify-pending-default.json").exists())
        with self.assertRaises(pp.Failure):
            self.action(result["flow"],"confirm")

    def test_manager_requires_stopped_music_to_confirm(self):
        manager = pm.Manager(self.root,self.root,"test")
        with patch.object(manager,"service",return_value="active"), patch.object(pm.subprocess,"run") as process:
            self.assertEqual(manager.admin_music("admin-spotify",{"action":"confirm"}),{"error_code":"stop_music"})
            process.assert_not_called()


if __name__ == "__main__":
    unittest.main()
