"""Feeds channel messages to the real SkyborneLeyLineConvergenceMarker/Comm.lua (in lupa, WoW APIs mocked)
and checks sightings (R / S, no phases since 1.5.0), found locations (F / L), vouches and the channel handling.

    python tools/test_comm.py
"""
import sys
from pathlib import Path

import lupa

ROOT = Path(__file__).resolve().parent.parent
COMM = (ROOT / "SkyborneLeyLineConvergenceMarker" / "Comm.lua").read_text(encoding="utf-8")
WATCH = (ROOT / "SkyborneLeyLineConvergenceMarker" / "Watch.lua").read_text(encoding="utf-8")  # dev copy's commands
NOW = 1_800_000_000
ZONE, CONTINENT, PHASE = 1413, 1414, "3301"  # PHASE: an older client's layer in its R / S
TAG = "1.7.3"  # our version, last in each R, L and V we send


def world(sharing=True, before_login=None, dev=True, addon="SLLCM"):
    L = lupa.LuaRuntime(unpack_returned_tuples=True)
    g = L.globals()
    state = {"sent": [], "timers": [], "learned": [], "stamped": [], "retired": [],
             "vouches": [], "merged": [], "last_seen": None, "tags": [], "vtags": []}
    L.execute("""
      _frames = {}
      function CreateFrame()
        local f = {}
        function f:RegisterEvent() end
        function f:SetScript(k, fn) self[k] = fn end
        _frames[#_frames + 1] = f
        return f
      end
      function strsplit(sep, s, limit)
        local out, start = {}, 1
        while true do
          if limit and #out == limit - 1 then out[#out + 1] = s:sub(start) break end
          local i = s:find(sep, start, true)
          if not i then out[#out + 1] = s:sub(start) break end
          out[#out + 1] = s:sub(start, i - 1)
          start = i + 1
        end
        return table.unpack(out)
      end
      function wipe(t) for k in pairs(t) do t[k] = nil end return t end
      format = string.format
      time, date = os.time, os.date
      Enum = { UIMapType = { Continent = 2, Zone = 3 } }
      function CreateVector2D(x, y) return { x = x, y = y } end
    """)
    g.GetServerTime = lambda: NOW
    g.GetTime = lambda: 100.0
    g.Ambiguate = lambda name, mode: name
    g.UnitName = lambda unit: ("Me", "")
    g.C_AddOns = L.table_from({"GetAddOnMetadata": lambda a, f: TAG if f == "Version" else None})
    g.IsInInstance = lambda: False
    g.GetChannelName = lambda name: 5
    g.WorldMapFrame = L.table_from({"IsShown": lambda self: False})
    g.SLLCM_Data = L.eval("{ LeyLines = { [1413] = { { 0.5, 0.5 } } } }")

    def map_info(m):
        if m == ZONE:
            return L.table_from({"mapID": ZONE, "mapType": 3})
        if m == CONTINENT:
            return L.table_from({"mapID": CONTINENT, "mapType": 2})
        return None

    g.C_Map = L.table_from({
        "GetMapInfo": map_info,
        "GetBestMapForUnit": lambda unit: ZONE,
        # the continent point used below sits on our zone node at 0.50, 0.50
        "GetMapInfoAtPosition": lambda m, x, y: map_info(ZONE),
        "GetWorldPosFromMapPos": lambda m, v: (1, L.table_from({"x": 1, "y": 2})),
        "GetMapPosFromWorldPos": lambda c, w, m: (m, L.table_from({"x": 0.5, "y": 0.5})),
    })
    g.C_Timer = L.table_from({
        "After": lambda secs, fn: state["timers"].append(fn),
        "NewTicker": lambda secs, fn: None,
    })

    def send(prefix, msg, kind, target):
        state["sent"].append(msg)
        return 0

    g.C_ChatInfo = L.table_from({"RegisterAddonMessagePrefix": lambda p: None, "SendAddonMessage": send})

    db = L.eval("{ crowd = true, found = { LeyLines = {} }, shared = { LeyLines = {} } }")
    db.crowd = sharing
    ns = L.table_from({})
    ns.GetDB = lambda: db
    ns.Faction = lambda: L.table_from({"key": "LeyLines"})
    ns.Near = lambda m, x1, y1, x2, y2: abs(x1 - x2) < 0.02 and abs(y1 - y2) < 0.02
    ns.ZoneSizeYards = lambda m: (1000, 1000)  # Watch.lua saves zone sizes at login
    ns.LearnShared = lambda m, x, y, tag=None: state["learned"].append((m, x, y)) or state["tags"].append(tag)
    ns.StampSeen = lambda m, x, y, t: state["stamped"].append((m, round(x, 4), round(y, 4), t))
    ns.LastSeen = lambda m, x, y: state["last_seen"]
    ns.IsRetired = lambda k, m, x, y: (m, round(x, 4), round(y, 4)) in state["retired"]
    ns.VouchEntries = lambda: L.table_from(state["vouches"])
    ns.MergeVouch = lambda e, tag=None: (state["merged"].append(e) or state["vtags"].append(tag)
                                         or (False if e.startswith("9") else True))
    ns.Print = lambda *a: None
    ns.Provider = L.table_from({"RefreshAllData": lambda self: None})

    L.eval("function(src, ns, a) assert(load(src, 'Comm.lua'))(a, ns) end")(COMM, ns, addon)
    if dev:
        L.eval("function(src, ns) assert(load(src, 'Watch.lua'))('SLLCM', ns) end")(WATCH, ns)
    events = L.eval("_frames[#_frames]")
    fire = L.eval("function(f, ...) f.OnEvent(f, ...) end")
    if before_login:
        before_login(db, L)
    fire(events, "PLAYER_LOGIN")

    def hear(msg, sender="Other Player"):
        fire(events, "CHAT_MSG_ADDON", "SLLCM", msg, "CHANNEL", sender)

    def sight():  # our own racial confirms a node: stamped, nothing sent (1.7.3)
        ns.OnConfirmed(ZONE, 0.5, 0.5, NOW)

    def ask():  # a dev ask: the one thing a client sends unprompted by another client
        ns.Ask("VQ")

    state["ns"], state["g"], state["sight"], state["ask"], state["L"] = ns, g, sight, ask, L
    return hear, None, state, db


def dev_world(**k):
    return world(addon="SLLCM-Dev", **k)


def R(t, x=5000, y=5000, m=ZONE):
    return "R:1:A:%s:%d:%d:%d:%d" % (PHASE, m, x, y, NOW - t)


def main():
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print("%-4s %s%s" % ("ok" if ok else "FAIL", name, (": " + detail) if not ok else ""))

    # our own sighting is stamped and learned, and not sent (1.7.3: nothing goes out unasked)
    hear, _, state, db = world()
    state["sight"]()
    check("own sighting isn't sent", state["sent"] == [], str(state["sent"]))
    check("...stamped last seen", state["stamped"] == [(ZONE, 0.5, 0.5, NOW)], str(state["stamped"]))
    check("...and learned", state["learned"] == [(ZONE, 0.5, 0.5)], str(state["learned"]))

    hear, _, state, db = world(sharing=False)
    state["sight"]()
    check("sharing off: own sighting stamped", len(state["stamped"]) == 1, str(state["stamped"]))
    check("sharing off: nothing sent", not state["sent"], str(state["sent"]))

    # an older client's R and S carry its layer: read the same as ours, whatever the phase
    hear, _, state, db = dev_world()
    hear(R(300, x=7000, y=6000))
    hear("R:1:A:0:%d:2000:2000:%d" % (ZONE, NOW - 60))
    check("heard R's are stamped, any phase", state["stamped"] == [(ZONE, 0.7, 0.6, NOW - 300),
                                                                   (ZONE, 0.2, 0.2, NOW - 60)], str(state["stamped"]))
    check("...and learned", len(state["learned"]) == 2, str(state["learned"]))
    hear, _, state, db = dev_world()
    hear("S:1:A:%s:%d,5000,5000,%d;%d,7000,7000,%d" % (PHASE, ZONE, NOW - 300, ZONE, NOW - 200))
    check("an older client's S: every entry stamped", len(state["stamped"]) == 2, str(state["stamped"]))
    hear, _, state, db = dev_world()
    hear(R(2 * 3600))
    check("a sighting over 90 min old is ignored", not state["stamped"], str(state["stamped"]))
    hear, _, state, db = dev_world()
    hear(R(300, m=CONTINENT))
    check("a continent R lands on the zone", state["stamped"] == [(ZONE, 0.5, 0.5, NOW - 300)], str(state["stamped"]))
    hear, _, state, db = dev_world()
    hear("R:1:H:%s:%d:5000:5000:%d" % (PHASE, ZONE, NOW))
    check("the other faction's R is ignored", not state["stamped"], str(state["stamped"]))

    # what older clients send that means nothing now
    hear, _, state, db = world()
    hear("Q:1:A:%s" % PHASE)
    hear("XM:1:A:%s:%d:5000:5000:%d" % (PHASE, ZONE, NOW - 60))
    hear("XS:1:A:%s:%d,5000,5000,%d" % (PHASE, ZONE, NOW - 60))
    for fn in list(state["timers"]):
        fn()
    check("a Q is never answered", not state["sent"], str(state["sent"]))
    check("XM / XS are ignored", not state["stamped"] and not state["learned"],
          "stamped=%s learned=%s" % (state["stamped"], state["learned"]))

    # saved per-phase data from before 1.5.0 goes at login
    def old_saved(db, L):
        db.crowdReports = L.eval("{ A = { [1413] = { { phase = '1', x = 0.5, y = 0.5, t = 1 } } } }")
        db.crowdGone, db.crowdQueried = L.eval("{}"), L.eval("{}")
        db.crowdPhase = L.eval("{ phase = '1', mapID = 1413, at = 1 }")
    hear, _, state, db = world(before_login=old_saved)
    check("old per-phase saved data is cleared at login",
          db.crowdReports is None and db.crowdGone is None and db.crowdQueried is None and db.crowdPhase is None)

    # a blip report (LeyLineTest, Scan.lua) is skipped when anyone stamped the node lately
    hear, _, state, db = world()
    state["last_seen"] = NOW - 60
    state["g"].SLLCM_ReportSighting(ZONE, 0.5, 0.5)
    check("blip report skipped within 5 min of a sighting", not state["stamped"], str(state["stamped"]))
    state["last_seen"] = NOW - 600
    state["g"].SLLCM_ReportSighting(ZONE, 0.5, 0.5)
    check("...but stamped after, and not sent", len(state["stamped"]) == 1 and not state["sent"],
          str(state["stamped"]) + str(state["sent"]))

    # an F answer: self-found locations recorded on the continent map go out on the zone, and are checked
    # against Data.lua and the L answers heard meanwhile there (the mock puts any continent point at 0.50, 0.50)
    for name, has_data, heard, want in [
        ("a continent-recorded find goes out on the zone", False, None, ["L:1:A:%d,5000,5000:%s" % (ZONE, TAG)]),
        ("...not if Data.lua has it there", True, None, []),
        ("...even if an L heard meanwhile had it (a release copy ignores L's)", False,
         "L:1:A:%d,5000,5000" % ZONE, ["L:1:A:%d,5000,5000:%s" % (ZONE, TAG)]),
    ]:
        hear, at, state, db = world()
        if not has_data:
            state["g"].SLLCM_Data = state["L"].eval("{ LeyLines = {} }")
        db.found.LeyLines[CONTINENT] = state["L"].eval("{ { 0.3, 0.7 } }")
        hear("F:1:A", sender="Asker")
        if heard:
            hear(heard)
        for fn in list(state["timers"]):
            fn()
        sent = [m for m in state["sent"] if m.startswith("L:")]
        check(name, sent == want, str(sent))

    # last seen: every heard sighting is stamped; a retired find isn't passed on
    hear, at, state, db = dev_world()
    hear(R(300, x=7000, y=6000))
    check("a heard R stamps last seen", state["stamped"] == [(ZONE, 0.7, 0.6, NOW - 300)], str(state["stamped"]))
    hear, at, state, db = world()
    state["g"].SLLCM_Data = state["L"].eval("{ LeyLines = {} }")
    db.found.LeyLines[ZONE] = state["L"].eval("{ { 0.2, 0.2 }, { 0.3, 0.3 } }")
    state["retired"].append((ZONE, 0.2, 0.2))
    hear("F:1:A", sender="Asker")
    for fn in list(state["timers"]):
        fn()
    sent = [m for m in state["sent"] if m.startswith("L:")]
    check("a retired find isn't sent in an F answer", sent == ["L:1:A:%d,3000,3000:%s" % (ZONE, TAG)], str(sent))

    # vouches: answering a VQ sends all of ours, packed under 255 bytes; a heard V is merged entry by entry
    hear, at, state, db = world()
    state["vouches"].extend("%d,9,abc,%s" % (1400 + i, "Q" * 12) for i in range(30))
    hear("F:1:A", sender="Asker")
    for fn in list(state["timers"]):
        fn()
    check("an F alone brings no V", not [m for m in state["sent"] if m.startswith("V:")], str(state["sent"]))
    hear("VQ:1:A", sender="Asker")
    for _ in range(100):  # with the channel echoing, so nothing pauses
        if not state["timers"]:
            break
        state["timers"].pop(0)()
        hear("Z:1:A")
    vs = [m for m in state["sent"] if m.startswith("V:")]
    got = [e for m in vs for e in m[len("V:1:A:"):].rsplit(":", 1)[0].split(";")]
    check("an F is answered with every vouch", got == state["vouches"], "%d of 30" % len(got))
    check("...in V's under 255 bytes", len(vs) > 1 and all(len(m) <= 255 for m in vs), str([len(m) for m in vs]))
    hear2, _, state2, _ = dev_world()
    hear2("VQ:1:A", sender="Asker")
    for m in vs:
        hear2(m, sender="Answerer")
    state["merged"] = state2["merged"]
    check("an answer split over %d V's is merged whole" % len(vs), state["merged"] == state["vouches"],
          "%d of 30" % len(state["merged"]))
    hear, at, state, db = dev_world()
    hear("V:1:A:1413,5,abc,Q")
    check("an unasked V is ignored", not state["merged"], str(state["merged"]))
    hear("VQ:1:A", sender="Asker")
    hear("V:1:A:1413,5,abc,Q;9999,5,abc,Q")
    check("a V after a VQ is merged entry by entry", state["merged"] == ["1413,5,abc,Q", "9999,5,abc,Q"],
          str(state["merged"]))
    state["merged"].clear()
    hear("V:1:A:1414,5,abc,Q;1413,5,abc,Q")
    check("...a sender's later part is merged, its repeated zone skipped", state["merged"] == ["1414,5,abc,Q"],
          str(state["merged"]))
    state["merged"].clear()
    hear("V:1:A:1413,5,abc,Q")
    check("...a repeated V merges nothing", not state["merged"], str(state["merged"]))
    hear("V:1:A:1413,5,abc,Q", sender="Third Player")
    check("...another sender's is merged too", state["merged"] == ["1413,5,abc,Q"], str(state["merged"]))
    state["merged"].clear()
    hear("V:1:H:1413,5,abc,Q", sender="Fourth Player")
    check("...not the other faction's", not state["merged"], str(state["merged"]))
    state["g"].GetTime = lambda: 100.0 + 91
    hear("V:1:A:1413,5,abc,Q", sender="Late Player")
    check("...nor one after the window", not state["merged"], str(state["merged"]))

    # one sender teaches at most 100 new locations a session; a second sender still teaches
    hear, at, state, db = dev_world()
    state["ns"].LearnShared = lambda m, x, y, tag=None: state["learned"].append((m, x, y)) or True
    for i in range(12):
        hear("L:1:A:" + ";".join("%d,%d,%d" % (ZONE, 100 + i * 15 + j, 100) for j in range(15)))
    check("one sender: 100 new locations, then no more", len(state["learned"]) == 100, str(len(state["learned"])))
    hear(R(60, x=9000, y=9000), sender="Someone Else")
    check("...another sender is still heard", len(state["learned"]) == 101, str(len(state["learned"])))
    hear, at, state, db = world()
    hear("VQ:1:A", sender="Asker")
    for fn in list(state["timers"]):
        fn()
    check("no vouches: no V", not [m for m in state["sent"] if m.startswith("V:")], str(state["sent"]))

    # 1.7.3: a release copy reads no reports (R, S, L, V), but still answers F and VQ
    hear, at, state, db = world()
    hear(R(300, x=7000, y=6000))
    hear("S:1:A:%s:%d,5000,5000,%d" % (PHASE, ZONE, NOW - 300))
    hear("L:1:A:%d,2000,2000" % ZONE)
    hear("VQ:1:A", sender="Asker")
    hear("V:1:A:1413,5,abc,Q")
    check("release copy: heard R / S / L / V are ignored",
          not state["stamped"] and not state["learned"] and not state["merged"],
          "stamped=%s learned=%s merged=%s" % (state["stamped"], state["learned"], state["merged"]))
    state["vouches"].append("1413,5,abc,Q")
    for fn in list(state["timers"]):
        fn()
    check("...but a VQ is answered, with our version last", "V:1:A:1413,5,abc,Q:%s" % TAG in state["sent"],
          str(state["sent"]))

    # dev copy: each location and vouch keeps the sender's version, "old" (nil for vouches) without one
    hear, at, state, db = dev_world()
    hear(R(300, x=7000, y=6000))
    hear(R(300, x=2000, y=2000) + ":" + TAG)
    hear("L:1:A:%d,3000,3000" % ZONE)
    hear("L:1:A:%d,4000,4000:%s" % (ZONE, TAG))
    check("dev copy: learned locations keep the sender's version", state["tags"] == ["old", TAG, "old", TAG],
          str(state["tags"]))
    hear("VQ:1:A", sender="Asker")
    hear("V:1:A:1413,5,abc,Q", sender="Old Client")
    hear("V:1:A:1413,5,abc,Q:%s" % TAG, sender="New Client")
    check("...vouches too", state["vtags"] == [None, TAG] and state["merged"] == ["1413,5,abc,Q"] * 2,
          str(state["vtags"]) + str(state["merged"]))

    # a release copy forgets what it learned from others, once; the dev copy keeps it
    def learned_before(db, L):
        db.shared.LeyLines[ZONE] = L.eval("{ { 0.2, 0.2, 1 } }")
    hear, at, state, db = world(before_login=learned_before)
    check("release copy: locations learned from others are cleared at login",
          not list(db.shared.LeyLines.keys()) and db.sharedCleared, str(list(db.shared.LeyLines.keys())))
    hear, at, state, db = world(before_login=lambda db, L: (learned_before(db, L), setattr(db, "sharedCleared", True)))
    check("...only once", list(db.shared.LeyLines.keys()) == [ZONE], str(list(db.shared.LeyLines.keys())))
    hear, at, state, db = dev_world(before_login=learned_before)
    check("...but not in the dev copy", list(db.shared.LeyLines.keys()) == [ZONE], str(list(db.shared.LeyLines.keys())))

    # an ask from a newer version: said once per newer version, account-wide; never by the dev copy
    def notices(state):
        return [p for p in state["printed"] if "is available" in p]

    def notice_world(**k):
        hear, at, state, db = world(**k)
        state["printed"] = []
        state["ns"].Print = lambda fmt, *a: state["printed"].append(fmt % a if a else fmt)
        return hear, state, db
    hear, state, db = notice_world()
    hear("VQ:1:A:1.7.4", sender="Asker")
    hear("F:1:A:1.7.4", sender="Asker")
    check("an ask from a newer version: update notice, once", len(notices(state)) == 1
          and "1.7.4" in notices(state)[0] and TAG in notices(state)[0], str(state["printed"]))
    check("...remembered for the account", db.updateNoticed == "1.7.4", str(db.updateNoticed))
    hear("VQ:1:A:1.7.10", sender="Asker")
    check("...again for a still newer one (1.7.10 > 1.7.4)", len(notices(state)) == 2, str(state["printed"]))
    for tag in ("1.7.3", "1.7.2", "1.7.4-beta", "?"):
        hear, state, db = notice_world()
        hear("VQ:1:A:" + tag, sender="Asker")
        check("no notice for an ask tagged %s" % tag, not notices(state), str(state["printed"]))
    hear, state, db = notice_world()
    hear("VQ:1:A", sender="Old Asker")
    check("no notice for an untagged ask", not notices(state), str(state["printed"]))
    hear, state, db = notice_world(before_login=lambda db, L: setattr(db, "updateNoticed", "1.7.4"))
    hear("VQ:1:A:1.7.4", sender="Asker")
    check("no notice for a version already noticed (another login)", not notices(state), str(state["printed"]))
    hear, state, db = notice_world(addon="SLLCM-Dev")
    hear("VQ:1:A:1.7.4", sender="Other Dev")
    check("the dev copy never shows the notice", not notices(state), str(state["printed"]))

    # the asking commands are the dev copy's (Watch.lua); the release copy has no found / vouch / test
    hear, at, state, db = world()
    state["ns"].SetCrowdEnabled(True)
    state["ns"].ShareCommand("vouch")
    check("dev: share vouch sends a VQ, with our version", "VQ:1:A:%s" % TAG in state["sent"], str(state["sent"]))
    hear, at, state, db = world(dev=False)
    state["ns"].SetCrowdEnabled(True)
    for cmd in ("found", "vouch", "test send", "test clear"):
        state["ns"].ShareCommand(cmd)
    check("release: no found / vouch / test", not [m for m in state["sent"] if m[:2] in ("F:", "VQ")],
          str(state["sent"]))

    # 1.7.3: nothing goes out unasked after login, even with finds Data.lua lacks
    def find_far(db, L):  # a self-found node Data.lua (0.50, 0.50) doesn't have
        db.found.LeyLines[ZONE] = L.eval("{ { 0.2, 0.2 } }")

    def lsent(state):
        return [m for m in state["sent"] if m.startswith("L:")]

    hear, at, state, db = world(before_login=find_far)
    hear(R(60))
    hear("Z:1:A")
    for fn in list(state["timers"]):
        fn()
    check("no unasked L after login", lsent(state) == [], str(lsent(state)))

    # F answers: own finds only
    def with_shared(n):
        def before(db, L):
            find_far(db, L)
            db.shared.LeyLines[ZONE] = L.eval("{ %s }" % ", ".join(
                "{ %.2f, 0.8 }" % (0.05 + i * 0.03) for i in range(n)))
        return before

    def run_all(state, limit=100):  # with the channel echoing: something heard after each step, so no pause
        while state["timers"] and limit > 0:
            state["timers"].pop(0)()
            hear("Z:1:A")
            limit -= 1

    def entries(msgs):
        return [e for m in msgs for e in m.split(":")[3].split(";")]

    hear, at, state, db = world(before_login=with_shared(2))
    hear("F:1:A", sender="Asker")
    run_all(state)
    got = entries(lsent(state))
    check("F answer: own finds only, never locations learned from others", got == ["%d,2000,2000" % ZONE], str(got))

    # 20 own finds: the first L takes 15, the rest go in a second
    def many_finds(db, L):
        db.found.LeyLines[ZONE] = L.eval("{ %s }" % ", ".join("{ %.2f, 0.8 }" % (0.05 + i * 0.03) for i in range(20)))
    hear, at, state, db = world(before_login=many_finds)
    hear("F:1:A", sender="Asker")
    run_all(state)
    parts = [entries([m]) for m in lsent(state)]
    got = [e for part in parts for e in part]
    check("F answer goes in parts of 15", [len(part) for part in parts] == [15, 5], str([len(part) for part in parts]))
    check("...and nothing is sent twice", len(set(got)) == 20, str(got))
    check("...each L under 255 bytes, ending with our version",
          all(len(m) <= 255 and m.endswith(":" + TAG) for m in lsent(state)), str(lsent(state)))
    # the channel: greyed out (still listed, every send refused), then a notice that we left it
    # who_drops: the server answers our /chatwho with INVALID_NAME and the client drops the channel (11 Nov)
    def channel_world(greyed=True, listed=True, who_drops=False):
        hear, at, state, db = world()
        g, L = state["g"], state["L"]
        calls, printed = [], []
        state["calls"], state["printed"], state["result"] = calls, printed, 7
        state["greyed"], state["listed"], state["now"] = greyed, listed, 100.0
        # the one channel of ours the client lists (overflow: SLLCMShareA, A2...), and joins that come up greyed
        state["name"], state["joined"], state["join_greyed"] = "SLLCMShareA", [], False
        g.GetTime = lambda: state["now"]
        g.GetChannelList = lambda: ((1, "General", False, 5, state["name"], state["greyed"]) if state["listed"]
                                    else (1, "General", False))
        g.GetChannelName = lambda name: 5 if state["listed"] and name.lower() == state["name"].lower() else 0
        lua_fn = L.eval("function(f) return function(...) return f(...) end end")  # ChatCall wants Lua functions

        def who(name):
            calls.append("who")
            if who_drops and name.lower() == state["name"].lower():
                state["listed"] = False

        def join(name):
            calls.append("join")
            state["joined"].append(name)
            state["name"], state["listed"], state["greyed"] = name, True, state["join_greyed"]

        g.ListChannelByName = lua_fn(who)
        g.LeaveChannelByName = lua_fn(lambda name: calls.append("leave"))
        g.JoinTemporaryChannel = lua_fn(join)

        def send(prefix, msg, kind, target):
            state["sent"].append(msg)
            return state["result"]
        g.C_ChatInfo = L.table_from({"RegisterAddonMessagePrefix": lambda p: None, "SendAddonMessage": send})
        state["ns"].Print = lambda fmt, *a: printed.append(fmt % a if a else fmt)
        return hear, state

    def run_timers(state, limit=50):
        while state["timers"] and limit > 0:
            state["timers"].pop(0)()
            limit -= 1

    hear, state = channel_world(greyed=True)
    state["ns"].SetCrowdEnabled(True)
    run_timers(state)
    check("a greyed-out channel found on joining is /chatwho'd (the client drops it), and the next one joined",
          state["calls"] == ["who", "join"] and state["joined"] == ["SLLCMShareA2"],
          str(state["calls"]) + str(state["joined"]))

    # every overflow channel greyed: on through all four at once, back to the first at the revive pace
    hear, state = channel_world(greyed=True)
    state["join_greyed"] = True
    state["ns"].SetCrowdEnabled(True)
    run_timers(state)
    check("greyed overflow channels: on through A2-A4, back to the first, and on through A2-A4 again",
          state["joined"] == ["SLLCMShareA2", "SLLCMShareA3", "SLLCMShareA4", "SLLCMShareA",
                              "SLLCMShareA2", "SLLCMShareA3", "SLLCMShareA4"], str(state["joined"]))
    L = state["L"]

    def suspended(name):
        L.eval("function(f, ...) f.OnEvent(f, ...) end")(L.eval("_frames[#_frames]"), "CHAT_MSG_CHANNEL_NOTICE",
                                                          "SUSPENDED", "", "", "5. " + name, "", "", 0, 5, name)
        run_timers(state)

    suspended("SLLCMShareA4")
    check("...but not back to the first again at once", len(state["joined"]) == 7, str(state["joined"][7:]))
    state["now"] += 20
    suspended("SLLCMShareA4")
    check("...only at the revive pace (the second quick one, 15 s)", state["joined"][7:8] == ["SLLCMShareA"],
          str(state["joined"][7:]))

    hear, state = channel_world(greyed=True, who_drops=True)
    state["ns"].SetCrowdEnabled(True)
    notice_args = ("INVALID_NAME", "", "", "5. SLLCMShareA", "", "", 0, 5, "SLLCMShareA")
    L = state["L"]
    L.eval("function(f, ...) f.OnEvent(f, ...) end")(L.eval("_frames[#_frames]"), "CHAT_MSG_CHANNEL_NOTICE_USER",
                                                      *notice_args)  # the server's answer to the /chatwho
    run_timers(state)
    check("greyed, and dropped by the client after the /chatwho: on to the next, no leave", state["calls"] == ["who", "join"],
          str(state["calls"]))

    # greyed at login: moved on to A2 (no revive used), then sends refused there 20 s later: it gets a revive
    hear, state = channel_world(greyed=True)
    state["ns"].SetCrowdEnabled(True)
    run_timers(state)
    state["now"] = 120.0
    state["ask"]()
    run_timers(state)
    check("a move at login uses no revive: the first refused send gets one",
          state["calls"][:2] == ["who", "join"] and "leave" in state["calls"][2:], str(state["calls"]))
    check("...but not a third so soon", any("pausing" in p for p in state["printed"]) or
          any("paused" in p for p in state["printed"]), str(state["printed"]))

    # dev copy: share found goes out in every overflow channel we're properly in, ours through the queue
    hear, _, state, db = world(addon="SLLCM-Dev")
    g, L = state["g"], state["L"]
    chans = {"sllcmsharea": (5, False), "sllcmsharea2": (6, False), "sllcmsharea3": (7, True)}  # A3 greyed
    g.GetChannelName = lambda name: chans.get(name.lower(), (0, False))[0]
    g.GetChannelList = lambda: tuple(x for k, (i, gr) in chans.items() for x in (i, k, gr))
    targets, printed = [], []

    def dev_send(prefix, msg, kind, target):
        targets.append((msg, target))
        return 0
    g.C_ChatInfo = L.table_from({"RegisterAddonMessagePrefix": lambda p: None, "SendAddonMessage": dev_send})
    state["ns"].Print = lambda fmt, *a: printed.append(fmt % a if a else fmt)
    state["ns"].ShareCommand("found")
    check("dev copy: share found asked in every overflow channel we're in, not a greyed one",
          sorted(targets) == [("F:1:A:" + TAG, 5), ("F:1:A:" + TAG, 6)], str(targets) + str(printed))

    # share debug counts the channel's members (/chatwho), never on a greyed-out channel
    hear, state = channel_world(greyed=False)
    state["ns"].SetCrowdEnabled(True)
    run_timers(state)
    state["ns"].ShareCommand("debug")
    L = state["L"]
    fire = L.eval("function(f, ...) f.OnEvent(f, ...) end")
    for part in ("Ann One, Bob Two", "Cat Three"):  # a long list comes in parts
        fire(L.eval("_frames[#_frames]"), "CHAT_MSG_CHANNEL_LIST", part, "", "", "5. SLLCMShareA", "", "", 0, 5,
             "SLLCMShareA")
    run_timers(state)
    check("share debug on: members counted with a /chatwho", state["calls"] == ["who"]
          and any("3 members" in p for p in state["printed"]), str(state["calls"]) + str(state["printed"]))
    hear("R:1:A:0:%d:5000:5000:%d" % (ZONE, NOW))
    check("...not again within 10 min of hearing the channel", state["calls"] == ["who"], str(state["calls"]))
    state["now"] += 601
    hear("R:1:A:0:%d:5000:5000:%d" % (ZONE, NOW))
    check("...but again after", state["calls"] == ["who", "who"], str(state["calls"]))

    hear, state = channel_world(greyed=True)
    state["ns"].ShareCommand("debug")
    check("...and not on a greyed-out channel", state["calls"] == [], str(state["calls"]))

    # /sllcm share found says "asked" only once the F is out, and "not sent" if it's dropped
    hear, state = channel_world(greyed=False)
    state["result"] = 0
    state["ns"].SetCrowdEnabled(True)
    state["ns"].ShareCommand("found")
    check("share found: \"asked\" once the F goes out", any(p.startswith("found: asked") for p in state["printed"])
          and "F:1:A:" + TAG in state["sent"], str(state["printed"]))

    hear, state = channel_world(greyed=True)
    state["ns"].SetCrowdEnabled(True)
    run_timers(state)
    state["greyed"] = True  # still greyed after the revive, and none allowed yet
    state["ns"].ShareCommand("found")
    run_timers(state)
    check("...not \"asked\" when it's refused", not any(p.startswith("found: asked") for p in state["printed"]),
          str(state["printed"]))
    check("...but \"not sent\"", any(p.startswith("found: not sent") for p in state["printed"]),
          str(state["printed"]))
    state["ns"].ShareCommand("found")
    check("...and while paused it says so at once", state["printed"][-1].startswith("found: not sent, sharing is paused"),
          str(state["printed"][-1:]))

    hear, state = channel_world(greyed=False)
    state["ns"].SetCrowdEnabled(True)  # listed and not greyed out: nothing to do
    state["ask"]()  # a VQ goes out, and is refused
    run_timers(state)
    calls = state["calls"]
    check("refused sends revive the channel", calls == ["who", "leave", "join"], str(calls))
    check("...refused again: sharing pauses and says so",
          any("paused" in p for p in state["printed"]), str(state["printed"]))
    check("...and never says to relog", not any("relog" in p.lower() or "log out" in p.lower()
                                                 for p in state["printed"]), str(state["printed"]))
    sent = len(state["sent"])
    state["ask"]()
    run_timers(state)
    check("...nothing is sent while paused", len(state["sent"]) == sent, str(state["sent"][sent:]))
    state["result"] = 0
    state["ns"].SetCrowdEnabled(True)  # turning sharing on again: try now
    state["ask"]()
    check("...turning sharing on again sends at once", state["sent"][-1:] == ["VQ:1:A:" + TAG], str(state["sent"]))
    check("...a Success return alone isn't \"working again\"",
          not any("working again" in p for p in state["printed"]), str(state["printed"]))
    hear(state["sent"][-1], sender="Me")  # our echo
    run_timers(state)
    check("...our echo is", any("working again" in p for p in state["printed"]), str(state["printed"]))

    # Forever's refusal: the send returns Success, then NOT_ALLOWED_IN_CHANNEL, no echo
    def refused_world():
        hear, state = channel_world(greyed=False)
        state["result"] = 0
        state["ns"].SetCrowdEnabled(True)
        return hear, state

    hear, state = refused_world()
    state["ask"]()
    L = state["L"]
    L.eval("function(f, ...) f.OnEvent(f, ...) end")(L.eval("_frames[#_frames]"), "CHAT_MSG_CHANNEL_NOTICE",
                                                      "NOT_ALLOWED_IN_CHANNEL", "", "", "5. SLLCMShareA", "", "", 0, 5,
                                                      "SLLCMShareA")
    run_timers(state)
    check("NOT_ALLOWED_IN_CHANNEL after a send pauses sharing", any("paused" in p for p in state["printed"]),
          str(state["printed"]))
    check("...without leaving or rejoining", not state["calls"], str(state["calls"]))
    sent = len(state["sent"])
    state["ask"]()
    check("...and nothing more is sent", len(state["sent"]) == sent, str(state["sent"][sent:]))
    hear, state = refused_world()
    state["ask"]()
    run_timers(state)  # the echo wait runs out
    check("no echo after a Success send pauses sharing", any("paused" in p for p in state["printed"]),
          str(state["printed"]))

    hear, state = refused_world()
    state["ask"]()
    hear(state["sent"][-1], sender="Me")
    run_timers(state)
    check("...an echo in time doesn't", not any("paused" in p for p in state["printed"]), str(state["printed"]))

    def notice(state, what, base):
        L = state["L"]
        L.eval("function(f, ...) f.OnEvent(f, ...) end")(L.eval("_frames[#_frames]"), "CHAT_MSG_CHANNEL_NOTICE",
                                                          what, "", "", "5. " + base, "", "", 0, 5, base)
        run_timers(state)

    hear, state = channel_world(greyed=False, listed=False)
    state["result"] = 0  # the Q after rejoining goes out
    notice(state, "YOU_LEFT", "SLLCMShareA")
    check("YOU_LEFT on our channel rejoins it", state["calls"] == ["join"], str(state["calls"]))

    hear, state = channel_world(greyed=False, listed=True)
    state["g"].GetChannelName = lambda name: 0  # missed it, but the channel list has it
    state["ns"].SetCrowdEnabled(True)
    run_timers(state)
    check("no join when only GetChannelName misses the channel", "join" not in state["calls"], str(state["calls"]))

    # every channel stays greyed out: 6 rounds back to the first at the usual pace, then still one every 10 min
    hear, state = channel_world(greyed=True, listed=True)
    state["join_greyed"] = True
    state["ns"].SetCrowdEnabled(True)
    run_timers(state)

    def poke(after):
        state["now"] += after
        notice(state, "SUSPENDED", state["name"])
        return state["joined"].count("SLLCMShareA")

    for _ in range(5):
        poke(130)
    check("all channels stuck: 6 rounds", state["joined"].count("SLLCMShareA") == 6, str(state["joined"]))
    check("...then none 2 min later", poke(130) == 6, str(state["joined"].count("SLLCMShareA")))
    check("...but another 10 min after the 6th", poke(480) == 7, str(state["joined"].count("SLLCMShareA")))
    check("...and every 10 min after that", poke(300) == 7 and poke(310) == 8,
          str(state["joined"].count("SLLCMShareA")))

    hear, state = channel_world(greyed=False, listed=False)
    notice(state, "YOU_LEFT", "General")
    check("...not on someone else's", not state["calls"], str(state["calls"]))

    hear, state = channel_world(greyed=False, listed=False)
    state["ns"].GetDB().crowd = False
    notice(state, "YOU_LEFT", "SLLCMShareA")
    check("...nor with sharing off", not state["calls"], str(state["calls"]))

    hear, state = channel_world(greyed=True, listed=True)
    notice(state, "INVALID_NAME", "SLLCMShareA")
    check("INVALID_NAME on a greyed-out channel moves on to the next", state["calls"] == ["who", "join"]
          and state["joined"] == ["SLLCMShareA2"], str(state["calls"]) + str(state["joined"]))

    # debug lines: to the dev copy's debug window when it takes them (on), else chat (ns.Print)
    for label, has_window, takes in [("the debug window when it's on", True, True),
                                     ("chat when it's off", True, False),
                                     ("chat in the release copy (no window)", False, None)]:
        hear, at, state, db = world()
        L = state["L"]
        printed, window = [], []
        state["ns"].Print = lambda fmt, *a: printed.append(fmt % a if a else fmt)
        if has_window:
            state["ns"].DebugWindow = L.table_from({"Add": lambda text: window.append(text) or takes})
        state["ns"].ShareCommand("debug")  # on
        printed.clear()
        hear("R:1:A:0:%d:4000:4000:%d" % (ZONE, NOW))  # "<< Other Player: R:...4000..."
        lines = window if takes else printed
        check("debug lines go to " + label, any("4000" in p for p in lines) and
              not any("4000" in p for p in (printed if takes else [])), "window=%s printed=%s" % (window, printed))

    # share found's lines are a dev tool's: in the debug window when it's on, even with debug off
    hear, at, state, db = world()
    printed, window = [], []
    state["ns"].Print = lambda fmt, *a: printed.append(fmt % a if a else fmt)
    state["ns"].DebugWindow = state["L"].table_from({"Add": lambda text: window.append(text) or True})
    state["ns"].ShareCommand("found")
    check("share found's lines go to the debug window", any(w.startswith("found: asked") for w in window)
          and not any(p.startswith("found") for p in printed), "window=%s printed=%s" % (window, printed))

    ok = all(results)
    print("all passed" if ok else "FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
