import os
import json
import threading
import unittest
import tempfile
from unittest.mock import patch
import paperpanel
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from pathlib import Path
from paperpanel import App, Handler, Failure, playlist_id

PID = "1234567890123456789012"
W = "media_player.kinderkamer"
S = "media_player.spotify_family"

class MockHA(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer test-secret":
            self.send_error(401); return
        if self.path == "/api/states/" + W:
            data = {"state":self.server.local_state,"attributes":{"media_title":"Liedje","media_artist":"Artiest","entity_picture":"/api/media_player_proxy/test?token=x","source":"Spotify","media_duration":180,"media_position":43,"volume_level":.4,"supported_features":self.server.local_features}}
        elif self.path == "/api/states/" + S:
            data = {"state":self.server.spotify_state,"attributes":{"source":self.server.source,"source_list":self.server.source_list,"media_title":"Liedje","media_artist":"Artiest","media_duration":180,"media_position":43,"shuffle":False,"repeat":"off","supported_features":294914}}
        elif self.path.startswith("/api/media_player_proxy/"):
            self.send_response(200);self.send_header("Content-Type","image/png");self.end_headers();self.wfile.write(b"image-data");return
        else:
            self.send_error(404); return
        self.send_response(200);self.end_headers();self.wfile.write(json.dumps(data).encode())
    def do_POST(self):
        if self.headers.get("Authorization") != "Bearer test-secret":
            self.send_error(401);return
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.startswith("/api/services/media_player/browse_media"):
            if data.get("entity_id")!=S:
                self.send_error(400);return
            if data.get("media_content_id")=="current_user_playlists":
                result={"children":[{"title":"Imported","media_content_id":"spotify:playlist:ABCDEFGHIJKLMNOPQRSTUV","media_content_type":"spotify://playlist","can_play":True,"thumbnail":"https://i.scdn.co/image/test"}]}
            elif "media_content_id" not in data:
                result={"children":[{"title":"Playlists","media_content_type":"spotify://current_user_playlists","media_content_id":"current_user_playlists"}]}
            else:
                result={"children":[]}
            self.send_response(200);self.end_headers();self.wfile.write(json.dumps({"service_response":{S:result},"changed_states":[]}).encode());return
        self.server.calls.append((self.path,data))
        if self.path.endswith("/turn_on"):
            self.server.local_state = "idle"
        if self.path.endswith("/update_entity"):
            self.server.refresh_count += 1
            if self.server.discover_on_refresh and self.server.refresh_count >= self.server.discover_on_refresh and self.server.local_state == "idle":
                self.server.source_list = ["Kinderkamer","Woonkamer"]
        if self.path.endswith("/select_source") and not self.server.ignore_transfer:
            self.server.source = data["source"]
        self.send_response(200);self.end_headers();self.wfile.write(b"[]")

class Tests(unittest.TestCase):
    def setUp(self):
        self.ha = ThreadingHTTPServer(("127.0.0.1",0), MockHA)
        self.ha.source, self.ha.source_list, self.ha.calls = "Kinderkamer", ["Kinderkamer","Woonkamer"], []
        self.ha.local_state, self.ha.spotify_state = "playing", "playing"
        self.ha.local_features = 6
        self.ha.discover_on_refresh = 0
        self.ha.refresh_count = 0
        self.ha.ignore_transfer = False
        self.ha_thread = threading.Thread(target=self.ha.serve_forever,daemon=True); self.ha_thread.start()
        self.app = App({"ha_url":"http://127.0.0.1:"+str(self.ha.server_port),"player":W,"spotify_player":S,"spotify_source":"Kinderkamer","playlists":[{"id":PID,"title":"Test","cover":None}],"poll_seconds":4}, "test-secret")
        self.web = ThreadingHTTPServer(("127.0.0.1",0), Handler)
        self.web.app = self.app
        self.web_thread = threading.Thread(target=self.web.serve_forever,daemon=True);self.web_thread.start()
        self.base = "http://127.0.0.1:"+str(self.web.server_port)
    def tearDown(self):
        self.web.shutdown();self.ha.shutdown();self.web.server_close();self.ha.server_close()
        self.web_thread.join();self.ha_thread.join()
    def get(self,path):
        with urlopen(self.base+path) as res:return res.read()
    def post(self,data,header=True):
        headers={"Content-Type":"application/json"}
        if header:headers["X-PaperPanel"]="1"
        with urlopen(Request(self.base+"/api/command",data=json.dumps(data).encode(),headers=headers)) as res:return json.loads(res.read())
    def test_status_and_art(self):
        s=json.loads(self.get("/api/status"))
        self.assertEqual(s["title"],"Liedje")
        self.assertEqual(self.get(s["art"]),b"image-data")
        self.assertNotIn(b"test-secret",self.get("/api/config"))
        self.assertNotIn(b"test-secret",self.get("/"))
    def test_missing_spotify_entity_has_explicit_error_and_never_plays(self):
        old = self.app.c["spotify_player"]
        self.app.c["spotify_player"] = "media_player.missing_spotify"
        try:
            with self.assertRaises(paperpanel.EntityNotFound) as e:
                self.app.state(self.app.c["spotify_player"])
            self.assertIn("media_player.missing_spotify", str(e.exception))
            self.assertTrue(json.loads(self.get("/api/profiles"))["profiles"])
            with self.assertRaises(HTTPError) as error:
                self.post({"command":"playlist","playlist":PID})
            self.assertEqual(error.exception.code,409)
            self.assertIn(b"media_player.missing_spotify",error.exception.read())
            self.assertEqual(self.ha.calls,[])
        finally:
            self.app.c["spotify_player"] = old

    def test_controls(self):
        for cmd in ("play","pause","previous","next"):
            self.assertTrue(self.post({"command":cmd})["ok"])
        self.assertEqual([x[0].split("/")[-1] for x in self.ha.calls],["media_play","media_pause","media_previous_track","media_next_track"])
        self.assertTrue(all(x[1]["entity_id"]==W for x in self.ha.calls))
    def test_playlist_selects_source(self):
        self.ha.source="Woonkamer"
        self.assertTrue(self.post({"command":"playlist","playlist":PID})["ok"])
        self.assertEqual([x[0].split("/")[-1] for x in self.ha.calls],["select_source","play_media"])
        self.assertEqual(self.ha.calls[-1][1]["entity_id"],S)
        self.assertEqual(self.ha.calls[-1][1]["media_content_id"],"spotify:playlist:"+PID)
    def test_refuses_unavailable_room(self):
        self.ha.source="Woonkamer";self.ha.source_list=["Woonkamer"]
        with patch("paperpanel.time.sleep"), self.assertRaises(HTTPError) as e:
            self.post({"command":"playlist","playlist":PID})
        self.assertEqual(e.exception.code,409)
        self.assertEqual([x[0].split("/")[-1] for x in self.ha.calls],["update_entity"]*3)
        self.assertTrue(all(x[1]["entity_id"]==S for x in self.ha.calls))

    def test_wakes_supported_speaker_then_discovers_and_plays(self):
        self.ha.local_state = "off"
        self.ha.local_features |= 128
        self.ha.source, self.ha.source_list = "Woonkamer", ["Woonkamer"]
        self.ha.discover_on_refresh = True
        self.assertTrue(self.post({"command":"playlist","playlist":PID})["ok"])
        self.assertEqual([x[0].split("/")[-1] for x in self.ha.calls],
                         ["turn_on","update_entity","select_source","play_media"])
        self.assertEqual([x[1]["entity_id"] for x in self.ha.calls],[W,S,S,S])

    def test_idle_wake_waits_for_late_discovery(self):
        self.ha.local_state = "idle"
        self.ha.local_features |= 128
        self.ha.source, self.ha.source_list = "Woonkamer", ["Woonkamer"]
        self.ha.discover_on_refresh = 2
        with patch("paperpanel.time.sleep"):
            self.assertTrue(self.post({"command":"playlist","playlist":PID})["ok"])
        self.assertEqual([x[0].split("/")[-1] for x in self.ha.calls],
                         ["turn_on","update_entity","update_entity","select_source","play_media"])

    def test_expired_playback_deadline_never_transfers(self):
        self.ha.source = "Woonkamer"
        with self.assertRaises(Failure):
            self.app.select_spotify_source(0)
        self.assertEqual(self.ha.calls,[])

    def test_refreshes_stale_source_without_power_support(self):
        self.ha.local_state = "idle"
        self.ha.source, self.ha.source_list = "Woonkamer", ["Woonkamer"]
        self.ha.discover_on_refresh = True
        self.assertTrue(self.post({"command":"playlist","playlist":PID})["ok"])
        self.assertEqual([x[0].split("/")[-1] for x in self.ha.calls],
                         ["update_entity","select_source","play_media"])

    def test_stale_matching_source_does_not_play_when_asleep(self):
        self.ha.local_state = "standby"
        self.ha.source_list = ["Woonkamer"]
        with patch("paperpanel.time.sleep"), self.assertRaises(HTTPError) as e:
            self.post({"command":"playlist","playlist":PID})
        self.assertEqual(e.exception.code,409)
        self.assertEqual([x[0].split("/")[-1] for x in self.ha.calls],["update_entity"]*3)

    def test_no_play_if_transfer_unconfirmed(self):
        self.ha.source = "Woonkamer"
        self.ha.ignore_transfer = True
        with patch("paperpanel.time.sleep"), self.assertRaises(HTTPError) as e:
            self.post({"command":"playlist","playlist":PID})
        self.assertEqual(e.exception.code,409)
        self.assertEqual([x[0].split("/")[-1] for x in self.ha.calls],["select_source","update_entity"])

    def test_wake_not_attempted_during_quiet_hours(self):
        self.ha.local_state = "off"
        self.ha.local_features |= 128
        with patch.object(self.app,"check_quiet", side_effect=Failure("Stille uren")):
            with self.assertRaises(HTTPError) as e:
                self.post({"command":"playlist","playlist":PID})
        self.assertEqual(e.exception.code,409)
        self.assertEqual(self.ha.calls,[])

    def test_no_transfer_if_quiet_hours_begin_during_discovery(self):
        self.ha.local_state = "off"
        self.ha.local_features |= 128
        self.ha.source, self.ha.source_list = "Woonkamer", ["Woonkamer"]
        self.ha.discover_on_refresh = True
        with patch.object(self.app,"check_quiet", side_effect=[None,None,None,None,Failure("Stille uren")]):
            with self.assertRaises(HTTPError) as e:
                self.post({"command":"playlist","playlist":PID})
        self.assertEqual(e.exception.code,409)
        self.assertEqual([x[0].split("/")[-1] for x in self.ha.calls],["turn_on","update_entity"])

    def test_refuses_unknown_playlist_and_cross_origin(self):
        for data, header, code in [({"command":"playlist","playlist":"other"},True,409),({"command":"play"},False,403),({"command":"set_volume"},True,409)]:
            with self.assertRaises(HTTPError) as e:self.post(data,header)
            self.assertEqual(e.exception.code,code)
        self.assertEqual(self.ha.calls,[])
    def test_idle_uses_matching_spotify(self):
        self.ha.local_state="idle"
        state=json.loads(self.get("/api/status"))
        self.assertEqual(state["state"],"playing")
        self.assertEqual(state["local_state"],"idle")
        self.assertEqual(state["spotify_state"],"playing")
        self.assertTrue(self.post({"command":"pause"})["ok"])
        self.assertEqual(self.ha.calls[-1][1]["entity_id"],S)
        self.ha.source="Woonkamer"
        state=json.loads(self.get("/api/status"))
        self.assertEqual(state["state"],"idle")
        self.assertIsNone(state["spotify_state"])
    def test_new_controls(self):
        state=json.loads(self.get("/api/status"))
        self.assertTrue(state["can_shuffle"] and state["can_repeat"] and state["can_volume"] and state["can_seek"])
        for request in [{"command":"shuffle"}, {"command":"repeat"}, {"command":"volume","value":.9}, {"command":"seek","value":95}]:
            self.assertTrue(self.post(request)["ok"])
        self.assertEqual(self.ha.calls[0][1],{"entity_id":S,"shuffle":True})
        self.assertEqual(self.ha.calls[1][1],{"entity_id":S,"repeat":"all"})
        self.assertEqual(self.ha.calls[2][1],{"entity_id":W,"volume_level":.9})
        self.assertEqual(self.ha.calls[3][1],{"entity_id":W,"seek_position":95})
    def test_volume_maximum(self):
        for v in (0, 1):
            self.assertTrue(self.post({"command":"volume","value":v})["ok"])
            self.assertEqual(self.ha.calls[-1][1]["volume_level"],v)
        self.app.c["max_volume"]=.6
        self.assertTrue(self.post({"command":"volume","value":1})["ok"])
        self.assertEqual(self.ha.calls[-1][1]["volume_level"],.6)

    def test_reject_cross_room_shuffle(self):
        self.ha.source="Woonkamer"
        with self.assertRaises(HTTPError) as e:self.post({"command":"shuffle"})
        self.assertEqual(e.exception.code,409)
        self.assertEqual(self.ha.calls,[])
    def test_automatic_playlist_import_and_play(self):
        library=json.loads(self.get("/api/library?category=playlists"))
        self.assertEqual(len(library["items"]),2)
        item=library["items"][1]
        self.assertEqual(item["title"],"Imported")
        self.assertTrue(item["cover"].startswith("/media-cover/"))
        self.assertTrue(self.post({"command":"media","uri":item["uri"]})["ok"])
        self.assertEqual(self.ha.calls[-1][1]["media_content_id"],item["uri"])
        with self.assertRaises(HTTPError):self.post({"command":"media","uri":"spotify:track:ABCDEFGHIJKLMNOPQRSTUV"})
    def test_search_and_real_favorites(self):
        catalog=self.app.catalog
        class MockSpotify:
            linked=True
            def __init__(self):self.actions=[]
            def search(self,q,kind,offset):
                return {"items":[{"name":"Song","uri":"spotify:track:ABCDEFGHIJKLMNOPQRSTUV","explicit":False,"artists":[{"name":"Singer"}]},{"name":"Explicit","uri":"spotify:track:ABCDEFGHIJKLMNOPQRSTUW","explicit":True}],"next":None}
            def contains(self,uris):return {u:False for u in uris}
            def favorite(self,target,save):self.actions.append((target,save));return save
        catalog.spotify=MockSpotify()
        result=json.loads(self.get("/api/search?kind=track&q=Song"))
        self.assertEqual(len(result["items"]),1)
        self.assertEqual(result["items"][0]["subtitle"],"Singer")
        self.assertFalse(result["items"][0]["favorite"])
        target=result["items"][0]["uri"]
        req=Request(self.base+"/api/favorite",data=json.dumps({"uri":target,"save":True}).encode(),headers={"Content-Type":"application/json","X-PaperPanel":"1"})
        with urlopen(req) as res:self.assertTrue(json.loads(res.read())["favorite"])
        self.assertEqual(catalog.spotify.actions,[(target,True)])
        self.assertTrue(self.post({"command":"media","uri":target})["ok"])
        self.assertEqual(self.ha.calls[-1][1]["media_content_type"],"track")
    def test_bad_favorite_rejected(self):
        from spotify_api import SpotifyClient, SpotifyFailure
        s=SpotifyClient("/nonexistent")
        for bad in (None,"https://malicious.example/x","spotify:track:x"):
            with self.assertRaises(SpotifyFailure):s.favorite(bad,True)
        with self.assertRaises(SpotifyFailure):s.favorite("spotify:track:ABCDEFGHIJKLMNOPQRSTUV","yes")
    def test_api_routes_and_polling(self):
        self.assertEqual(json.loads(self.get("/api/config"))["poll_seconds"],1.5)
        self.assertFalse(json.loads(self.get("/api/config"))["spotify_linked"])
        with self.assertRaises(HTTPError) as e:
            self.get("/api/search?kind=track&q=Test")
        self.assertEqual(e.exception.code,503)
    def test_profiles_speaker_and_pin_isolation(self):
        parent_cfg=dict(self.app.c,profile_id="parent",profile_name="Ouder",
                        spotify_player="media_player.parent_spotify",pin_hash=paperpanel.make_pin("1234"))
        parent=App(parent_cfg,"test-secret")
        living=App(dict(parent_cfg,player="media_player.woonkamer",speaker_id="living"),"test-secret")
        self.web.apps={"default":self.app,"parent":parent}
        self.web.outputs={"default":{"default":self.app},"parent":{"default":parent,"living":living}}
        self.web.sessions={};self.web.pin_attempts={};self.web.session_lock=threading.Lock()
        data=json.loads(self.get("/api/profiles"))
        self.assertEqual(len(data["profiles"]),2)
        self.assertTrue(data["profiles"][1]["pin"])
        self.assertNotIn("pin_hash", str(data))
        with self.assertRaises(HTTPError): self.get("/api/config?profile=default&speaker=living")
        with self.assertRaises(HTTPError): self.get("/api/config?profile=parent")
        with self.assertRaises(HTTPError): self.get("/api/config?profile=unknown")
        def unlock(pin):
            req=Request(self.base+"/api/unlock",data=json.dumps({"profile":"parent","pin":pin}).encode(),headers={"Content-Type":"application/json","X-PaperPanel":"1"})
            return urlopen(req)
        with self.assertRaises(HTTPError): unlock("9999")
        with unlock("1234") as res: cookie=res.headers["Set-Cookie"].split(";")[0]
        with patch.object(living,"command") as command:
            req=Request(self.base+"/api/command?profile=parent&speaker=living",data=b'{"command":"next"}',headers={"Content-Type":"application/json","X-PaperPanel":"1","Cookie":cookie})
            with urlopen(req) as res: self.assertTrue(json.loads(res.read())["ok"])
            command.assert_called_once_with("next",None,None,None)
        req=Request(self.base+"/api/lock",data=b'{}',headers={"Content-Type":"application/json","X-PaperPanel":"1","Cookie":cookie})
        with urlopen(req) as res: self.assertTrue(json.loads(res.read())["ok"])
        req=Request(self.base+"/api/config?profile=parent",headers={"Cookie":cookie})
        with self.assertRaises(HTTPError): urlopen(req)
        self.assertNotEqual(parent.catalog.spotify.path,self.app.catalog.spotify.path)

    def test_profile_validation(self):
        cfg=dict(self.app.c,profiles=[{"id":"parent","name":"Ouder","spotify_player":"media_player.parent_spotify","speakers":[{"id":"living","name":"Woonkamer","player":"media_player.woonkamer","spotify_source":"Woonkamer"}]}])
        pcs=paperpanel.profile_configs(cfg)
        self.assertEqual(set(paperpanel.outputs(pcs["default"])),{"default"})
        self.assertEqual(set(paperpanel.outputs(pcs["parent"])),{"default","living"})
        cfg["profiles"][0]["spotify_player"]=S
        with self.assertRaises(Failure):paperpanel.profile_configs(cfg)

    def test_playlist_uri(self):
        self.assertEqual(playlist_id("https://open.spotify.com/playlist/"+PID+"?si=abc"), PID)
        self.assertEqual(playlist_id("spotify:playlist:"+PID), PID)

class TokenTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / ".ha-token"
        self.cfg = {"player": W, "spotify_player": S}
        self.token_patch = patch.object(paperpanel, "HA_TOKEN", self.path)
        self.env_patch = patch.dict(os.environ, {}, clear=True)
        self.app_patch = patch.object(paperpanel, "App")
        for p in (self.token_patch, self.env_patch, self.app_patch):
            p.start()
            self.addCleanup(p.stop)
        paperpanel.App.return_value.state.return_value = {"state": "playing"}

    def test_persistence_and_reuse(self):
        with patch.object(paperpanel.getpass, "getpass", return_value="  mock-secret  ") as prompt:
            paperpanel.verified_app(self.cfg)
            self.assertEqual(self.path.read_text(), "mock-secret\n")
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            paperpanel.verified_app(self.cfg)
            prompt.assert_called_once()
            paperpanel.App.assert_called_with(self.cfg, "mock-secret")

    def test_rejected_new_token_preserves_previous(self):
        paperpanel.save_ha_token("previous")
        paperpanel.App.return_value.state.side_effect = Failure("HTTP 403")
        with patch.object(paperpanel.getpass, "getpass", return_value="invalid"):
            with self.assertRaises(Failure):
                paperpanel.verified_app(self.cfg, force_login=True)
        self.assertEqual(self.path.read_text(), "previous\n")

    def test_saved_token_missing_default_spotify_does_not_prevent_startup(self):
        paperpanel.save_ha_token("previous")
        paperpanel.App.return_value.state.side_effect = [
            {"state": "playing"}, paperpanel.EntityNotFound(S)
        ]
        self.assertIs(paperpanel.verified_app(self.cfg),paperpanel.App.return_value)
        self.assertEqual(self.path.read_text(), "previous\n")
        paperpanel.App.return_value.request.assert_not_called()

    def test_both_missing_entities_require_authenticated_api(self):
        paperpanel.save_ha_token("previous")
        paperpanel.App.return_value.state.side_effect = paperpanel.EntityNotFound(W)
        paperpanel.App.return_value.request.return_value = {"message":"API running."}
        self.assertIs(paperpanel.verified_app(self.cfg),paperpanel.App.return_value)
        paperpanel.App.return_value.request.assert_called_once_with("/api/")
        paperpanel.App.return_value.request.side_effect = Failure("HTTP 403")
        with self.assertRaises(Failure):
            paperpanel.verified_app(self.cfg)

    def test_existing_token_auth_failure_still_prevents_startup(self):
        paperpanel.save_ha_token("previous")
        paperpanel.App.return_value.state.side_effect = Failure("HTTP 401")
        with self.assertRaises(Failure):
            paperpanel.verified_app(self.cfg)

    def test_new_token_missing_entity_does_not_overwrite_old(self):
        paperpanel.save_ha_token("previous")
        paperpanel.App.return_value.state.side_effect = paperpanel.EntityNotFound(W)
        with patch.object(paperpanel.getpass, "getpass", return_value="replacement"):
            with self.assertRaises(Failure):
                paperpanel.verified_app(self.cfg, force_login=True)
        self.assertEqual(self.path.read_text(), "previous\n")

    def test_environment_token_not_saved(self):
        os.environ["PAPERPANEL_HA_TOKEN"] = "injected"
        with patch.object(paperpanel.getpass, "getpass") as prompt:
            paperpanel.verified_app(self.cfg)
            prompt.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_explicit_replacement(self):
        paperpanel.save_ha_token("previous")
        with patch.object(paperpanel.getpass, "getpass", return_value="replacement"):
            paperpanel.verified_app(self.cfg, force_login=True)
        self.assertEqual(self.path.read_text(), "replacement\n")


if __name__=="__main__":unittest.main()
