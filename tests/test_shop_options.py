"""Backups rotation, the optional write password, proxy trust, rate-limit memory, input bounds,
the materials table and machine packs."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from test_api import Base, server  # noqa: F401  (Base starts a server per test class)


def touch_backup(name):
    d = server.backup_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(b"")


class BackupRotationTest(unittest.TestCase):
    def setUp(self):
        self._old = server.DATA_DIR
        server.DATA_DIR = Path(tempfile.mkdtemp())

    def tearDown(self):
        server.DATA_DIR = self._old

    def names(self):
        return sorted(f.name for f in server.backup_dir().iterdir())

    def test_safety_snapshots_survive_a_burst_of_routine_backups(self):
        for i in range(7):
            touch_backup(f"shop-202601{i + 1:02d}-120000-preimport.sqlite3")
        touch_backup("shop-20260108-120000-prerestore.sqlite3")
        for i in range(40):
            touch_backup(f"shop-20260301-1{i:02d}000-manual.sqlite3")
        server.rotate_backups()
        kept = self.names()
        safety = [n for n in kept if server.backup_tag(n) in server.SAFETY_TAGS]
        self.assertEqual(len(safety), 5)                                    # newest 5 of their own kind ...
        self.assertIn("shop-20260108-120000-prerestore.sqlite3", safety)    # ... however old they are
        self.assertNotIn("shop-20260101-120000-preimport.sqlite3", safety)
        self.assertEqual(len([n for n in kept if server.backup_tag(n) == "manual"]), 20)

    def test_seven_daily_copies_are_kept(self):
        for day in range(1, 11):                      # ten older days, three snapshots each
            for hh in ("08", "12", "18"):
                touch_backup(f"shop-202602{day:02d}-{hh}0000-auto.sqlite3")
        for i in range(25):                           # then a busy day pushes them out of the newest-20 window
            touch_backup(f"shop-20260220-{10 + i // 6:02d}{(i % 6) * 10:02d}00-startup.sqlite3")
        server.rotate_backups()
        kept = self.names()
        days = sorted({n[5:13] for n in kept})
        self.assertEqual(days, ["20260204", "20260205", "20260206", "20260207", "20260208", "20260209", "20260210", "20260220"][-7:])
        for d in days[:-1]:                           # each older day keeps its newest snapshot
            self.assertIn(f"shop-{d}-180000-auto.sqlite3", kept)
        self.assertEqual(len([n for n in kept if n[5:13] == "20260220"]), 20)

    def test_rotation_keeps_everything_when_there_is_little(self):
        for n in ("shop-20260101-000000-startup.sqlite3", "shop-20260101-000000-preimport.sqlite3"):
            touch_backup(n)
        server.rotate_backups()
        self.assertEqual(len(self.names()), 2)


class ManualBackupCapTest(Base):
    def test_manual_backups_are_capped_per_hour(self):
        for _ in range(server.MANUAL_BACKUPS_PER_HOUR):
            self.assertEqual(self.req("POST", "/api/backups", {})[0], 201)   # same-second names get a suffix and count too
        st, out, _ = self.req("POST", "/api/backups", {})
        self.assertEqual(st, 429)
        self.assertIn("manual backups", out["error"])
        # safety snapshots are not limited: an import still takes its pre-import backup
        exported = self.req("GET", "/api/export")[1]
        self.assertEqual(self.req("POST", "/api/import", exported)[0], 200)
        self.assertTrue(any(server.backup_tag(b["name"]) == "preimport" for b in server.list_backups()))


class WritePasswordTest(Base):
    def setUp(self):
        self._pw = server.SHOP_WRITE_PASSWORD
        server.SHOP_WRITE_PASSWORD = "correct horse"
        server._login_rate.clear()

    def tearDown(self):
        server.SHOP_WRITE_PASSWORD = self._pw

    def login(self, password, **headers):
        return self.req("POST", "/api/login", {"password": password}, headers=headers)

    def test_writes_need_a_sign_in_reads_do_not(self):
        st, out, _ = self.req("POST", "/api/inventory", {"name": "bolts"})
        self.assertEqual(st, 401)
        self.assertIn("password", out["error"])
        state = self.state()
        self.assertEqual(state["auth"], {"required": True, "signed_in": False})
        self.assertIn("tools", state)
        self.assertEqual(self.req("GET", "/api/export")[0], 200)

        self.assertEqual(self.login("wrong")[0], 403)
        st, _, hdrs = self.login("correct horse")
        self.assertEqual(st, 200)
        cookie = hdrs["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertNotIn("correct horse", cookie)
        jar = {"Cookie": cookie.split(";")[0]}
        self.assertEqual(self.req("POST", "/api/inventory", {"name": "bolts"}, headers=jar)[0], 201)
        self.assertEqual(self.req("GET", "/api/state", headers=jar)[1]["auth"], {"required": True, "signed_in": True})

        server.SHOP_WRITE_PASSWORD = "new password"     # changing the password signs everyone out
        self.assertEqual(self.req("POST", "/api/inventory", {"name": "nuts"}, headers=jar)[0], 401)

        st, _, hdrs = self.req("POST", "/api/logout", {})
        self.assertIn("Max-Age=0", hdrs["Set-Cookie"])

    def test_forged_cookie_and_cross_site_login_are_refused(self):
        self.assertEqual(self.req("POST", "/api/tools", {}, headers={"Cookie": "shop_write=" + "0" * 64})[0], 401)
        self.assertEqual(self.login("correct horse", Origin="https://evil.example")[0], 403)

    def test_odd_cookie_values_are_refused_not_crashed(self):
        for value in ("caf\u00e9", "\u00ff" * 64, "123." + "g" * 64, "1." + "0" * 64, "x"):
            self.assertEqual(self.req("POST", "/api/tools", {}, headers={"Cookie": "shop_write=" + value})[0], 401, value)

    def test_sign_in_expires_on_the_server(self):
        now = server.time.time()
        fresh = server.auth_token()
        self.assertTrue(server.auth_token_ok(fresh))
        old = server.auth_token(issued=now - server.AUTH_MAX_AGE - 10)
        self.assertFalse(server.auth_token_ok(old))                                   # older than 30 days
        self.assertFalse(server.auth_token_ok(server.auth_token(issued=now + 3600)))  # from the future
        stamp, sig = fresh.split(".")
        self.assertFalse(server.auth_token_ok(f"{int(stamp) + 1}.{sig}"))           # issue time can't be edited
        self.assertEqual(self.req("POST", "/api/tools", {}, headers={"Cookie": "shop_write=" + old})[0], 401)

    def test_cookie_secure_flag(self):
        _, _, hdrs = self.login("correct horse")
        self.assertNotIn("Secure", hdrs["Set-Cookie"])
        _, _, hdrs = self.login("correct horse", **{"X-Forwarded-Proto": "https"})
        self.assertIn("Secure", hdrs["Set-Cookie"])
        server.COOKIE_SECURE = True
        try:
            _, _, hdrs = self.login("correct horse")
            self.assertIn("; Secure", hdrs["Set-Cookie"])
        finally:
            server.COOKIE_SECURE = False

    def test_password_guessing_is_rate_limited(self):
        codes = [self.login("guess")[0] for _ in range(server.LOGIN_CAP + 2)]
        self.assertEqual(codes[:server.LOGIN_CAP], [403] * server.LOGIN_CAP)
        self.assertEqual(codes[-1], 429)

    def test_no_password_means_open_as_before(self):
        server.SHOP_WRITE_PASSWORD = ""
        self.assertEqual(self.state()["auth"], {"required": False, "signed_in": False})
        self.assertEqual(self.req("POST", "/api/inventory", {"name": "open"})[0], 201)


class ProxyAndRateTest(unittest.TestCase):
    def tearDown(self):
        server.TRUST_PROXY = True
        server.RATE_MAX_IPS = 5000
        server._rate.clear()

    def test_trust_proxy_default_keeps_old_behavior_and_can_be_turned_off(self):
        self.assertTrue(server.TRUST_PROXY)
        self.assertEqual(server.client_ip("10.0.0.2", "203.0.113.9"), "203.0.113.9")
        self.assertEqual(server.client_ip("8.8.8.8", "203.0.113.9"), "8.8.8.8")       # a public peer can't claim another address
        self.assertEqual(server.client_ip("10.0.0.2", "junk"), "10.0.0.2")
        server.TRUST_PROXY = False
        self.assertEqual(server.client_ip("10.0.0.2", "203.0.113.9"), "10.0.0.2")

    def test_trusted_proxies_can_be_narrowed(self):
        saved = server.TRUSTED_PROXIES
        try:
            server.TRUSTED_PROXIES, bad = server.parse_networks("127.0.0.1, 172.17.0.1/32, nonsense")
            self.assertEqual(bad, ["nonsense"])
            self.assertEqual(server.client_ip("127.0.0.1", "203.0.113.9"), "203.0.113.9")
            self.assertEqual(server.client_ip("172.17.0.1", "203.0.113.9"), "203.0.113.9")
            self.assertEqual(server.client_ip("::ffff:172.17.0.1", "203.0.113.9"), "203.0.113.9")
            self.assertEqual(server.client_ip("10.0.0.2", "203.0.113.9"), "10.0.0.2")   # private but not listed
        finally:
            server.TRUSTED_PROXIES = saved

    def test_auto_backup_runs_once_when_writes_race(self):
        import threading
        saved_dir, saved_last = server.DATA_DIR, server._last_backup[0]
        server.DATA_DIR = Path(tempfile.mkdtemp())
        try:
            server.init_db(backup=False)
            server._last_backup[0] = 0.0
            threads = [threading.Thread(target=server.maybe_auto_backup) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(30)
            self.assertEqual(len([f for f in server.backup_dir().iterdir() if f.name.endswith("-auto.sqlite3")]), 1)
        finally:
            server.DATA_DIR, server._last_backup[0] = saved_dir, saved_last

    def test_env_flag_parsing(self):
        for raw, want in (("", True), ("1", True), ("true", True), ("yes", True), ("0", False), ("false", False),
                          ("OFF", False), ("no", False)):
            os.environ["SHOP_TEST_FLAG"] = raw
            self.assertEqual(server._env_flag("SHOP_TEST_FLAG", True), want, raw)
        del os.environ["SHOP_TEST_FLAG"]

    def test_rate_limiter_forgets_the_oldest_address_not_everyone(self):
        server.RATE_MAX_IPS = 3
        cap, refill = server.RATE_CAP, server.RATE_REFILL
        try:
            server.RATE_CAP, server.RATE_REFILL = 2, 0.0001
            self.assertTrue(server.allow_write("a"))
            self.assertTrue(server.allow_write("a"))
            self.assertFalse(server.allow_write("a"))           # a is out of tokens
            for ip in ("b", "c", "d"):
                server.allow_write(ip)
            self.assertNotIn("a", server._rate)                 # the least recently seen address was dropped
            self.assertEqual(list(server._rate), ["b", "c", "d"])
            server.allow_write("d")
            self.assertFalse(server.allow_write("d"))           # and d's own limit was not wiped by the overflow
            server.allow_write("e")
            self.assertFalse(server.allow_write("d"))
        finally:
            server.RATE_CAP, server.RATE_REFILL = cap, refill

    def test_allowed_hosts_warning(self):
        old = set(server.ALLOWED_HOSTS)
        try:
            server.ALLOWED_HOSTS.clear()
            self.assertTrue(any("ALLOWED_HOSTS" in w for w in server.startup_warnings()))
            server.ALLOWED_HOSTS.add("shop.example.org")
            self.assertEqual(server.startup_warnings(), [])
        finally:
            server.ALLOWED_HOSTS.clear()
            server.ALLOWED_HOSTS.update(old)


class BoundsTest(Base):
    def test_offsets_ids_and_references_are_bounded(self):
        self.assertEqual(self.req("GET", "/api/tools?offset=" + "9" * 40)[0], 200)
        self.assertEqual(self.req("GET", "/api/tools?limit=" + "9" * 40)[0], 200)
        self.assertEqual(self.req("GET", "/api/tools?offset=-5")[0], 200)
        for tid in (2**31, 2**63, 2**70, -1):
            self.assertEqual(self.req("POST", "/api/recipes", dict(tool_id=tid, material="aluminum", op="slot"))[0], 400, tid)
            self.assertEqual(self.req("POST", "/api/joblog", dict(name="x", tool_id=tid))[0], 400, tid)
        self.assertEqual(self.req("PUT", "/api/tools/" + "9" * 11, {})[0], 404)
        self.assertEqual(self.req("PUT", "/api/tools/" + "9" * 30, {})[0], 405)
        exported = self.req("GET", "/api/export")[1]
        exported["tools"][0]["id"] = 2**40
        self.assertEqual(self.req("POST", "/api/import", exported)[0], 400)


class MaterialsTest(Base):
    def setUp(self):
        for suffix in ("", "-wal", "-shm"):
            Path(str(server.db_path()) + suffix).unlink(missing_ok=True)
        server.init_db()

    def material(self, **kw):
        body = dict(key="delrin", name="Delrin", kind="cut", sfm_carbide=900, fz=0.03)
        body.update(kw)
        return self.req("POST", "/api/materials", body)

    def test_seeded_materials_match_the_calculator(self):
        mats = {m["key"]: m for m in self.state()["materials"]}
        self.assertEqual(list(mats), ["aluminum", "polycarbonate", "spoilboard"])
        self.assertEqual((mats["aluminum"]["sfm_carbide"], mats["aluminum"]["fz"], mats["aluminum"]["kc"]), (1150, 0.01565, 700))
        self.assertAlmostEqual(mats["polycarbonate"]["doc"], 3.175 / 4.6)
        self.assertEqual(mats["spoilboard"]["kind"], "surface")

    def test_custom_material_can_be_used_and_is_protected_while_used(self):
        st, out, _ = self.material()
        self.assertEqual(st, 201, out)
        mid = out["id"]
        tid = self.tool(name="delrin tool")
        self.assertEqual(self.req("POST", "/api/recipes", dict(tool_id=tid, material="delrin", op="slot", rpm=18000, feed_mm=2000))[0], 201)
        self.assertEqual(self.req("POST", "/api/joblog", dict(name="Spacer", material="delrin"))[0], 201)
        st, out, _ = self.req("DELETE", f"/api/materials/{mid}")
        self.assertEqual(st, 400)
        self.assertIn("used by 2", out["error"])
        self.assertEqual(self.req("PUT", f"/api/materials/{mid}", {"key": "acetal"})[0], 400)       # key is fixed
        self.assertEqual(self.req("PUT", f"/api/materials/{mid}", {"name": "Delrin (acetal)"})[0], 200)
        self.assertEqual(self.material()[0], 409)                                                    # duplicate key
        for bad in ("Bad Key", "", "-x", "a" * 41, "ünï"):
            self.assertEqual(self.material(key=bad)[0], 400, bad)
        self.assertEqual(self.req("POST", "/api/recipes", dict(tool_id=tid, material="steel", op="slot"))[0], 400)

    def test_unused_material_can_be_deleted_and_stays_deleted(self):
        st, out, _ = self.material(key="foam", name="Foam")
        self.assertEqual(self.req("DELETE", f"/api/materials/{out['id']}")[0], 200)
        sb = next(m for m in self.state()["materials"] if m["key"] == "spoilboard")
        with server.connect() as c:
            c.execute("DELETE FROM recipes WHERE material='spoilboard'")
        self.assertEqual(self.req("DELETE", f"/api/materials/{sb['id']}")[0], 200)
        server.init_db()
        self.assertNotIn("spoilboard", [m["key"] for m in self.state()["materials"]])   # seeding happens once

    def test_export_import_round_trip_and_older_files(self):
        self.material()
        exported = self.req("GET", "/api/export")[1]
        self.assertIn("delrin", [m["key"] for m in exported["materials"]])
        self.assertEqual(self.req("POST", "/api/import", exported)[0], 200)
        self.assertIn("delrin", [m["key"] for m in self.state()["materials"]])
        # a file from 2.0 has no materials table: the current materials are kept
        old = dict(exported)
        del old["materials"]
        self.assertEqual(self.req("POST", "/api/import", old)[0], 200)
        self.assertIn("delrin", [m["key"] for m in self.state()["materials"]])
        # a file whose records name a material that exists nowhere is refused
        bad = dict(old, recipes=[dict(exported["recipes"][0], material="unobtainium")])
        st, out, _ = self.req("POST", "/api/import", bad)
        self.assertEqual(st, 400)
        self.assertIn("unobtainium", out["error"])


class MachinePackTest(Base):
    def setUp(self):
        self._default = server.SETTINGS_DEFAULTS["machine_pack"]
        for suffix in ("", "-wal", "-shm"):
            Path(str(server.db_path()) + suffix).unlink(missing_ok=True)

    def tearDown(self):
        server.SETTINGS_DEFAULTS["machine_pack"] = self._default

    def test_default_pack_is_the_omio_x8(self):
        server.init_db()
        st = self.state()
        self.assertEqual(st["settings"]["machine_pack"], "omio-x8")
        self.assertTrue(st["settings"]["frc_pages"])
        self.assertEqual(len(st["tools"]), 6)
        self.assertEqual({m["machine"] for m in st["maintenance"]}, {"OMIO X8"})
        self.assertEqual(self.req("POST", "/api/maintenance", {"task": "Oil"})[1]["id"] > 0, True)
        self.assertEqual(self.req("GET", "/api/maintenance")[1][-1]["machine"], "OMIO X8")

    def test_none_pack_starts_without_omio_data(self):
        server.SETTINGS_DEFAULTS["machine_pack"] = "none"     # what MACHINE_PACK=none does
        server.init_db()
        st = self.state()
        self.assertEqual(st["settings"]["machine_pack"], "none")
        self.assertEqual((st["tools"], st["recipes"]), ([], []))
        self.assertEqual([m["key"] for m in st["materials"]], ["aluminum", "polycarbonate", "spoilboard"])
        self.assertEqual(len(st["maintenance"]), 6)
        self.assertFalse([m for m in st["maintenance"] if "OMIO" in m["notes"] + m["task"] + m["machine"] or "ER20" in m["task"]])
        self.req("POST", "/api/maintenance", {"task": "Oil"})
        self.assertEqual(self.req("GET", "/api/maintenance")[1][-1]["machine"], "")
        self.assertEqual(self.req("POST", "/api/restore-defaults", {})[0], 200)
        self.assertEqual(self.state()["tools"], [])
        # switching to the OMIO pack later and restoring the built-ins adds its tools and tested settings
        self.assertEqual(self.req("PUT", "/api/settings", {"machine_pack": "omio-x8"})[0], 200)
        self.req("POST", "/api/restore-defaults", {})
        st = self.state()
        self.assertEqual((len(st["tools"]), len(st["recipes"])), (6, 12))

    def test_settings_validate_pack_and_frc_switch(self):
        server.init_db()
        self.assertEqual(self.req("PUT", "/api/settings", {"machine_pack": "haas"})[0], 400)
        for bad in ("yes", None, 2):
            self.assertEqual(self.req("PUT", "/api/settings", {"frc_pages": bad})[0], 400, bad)
        self.assertEqual(self.req("PUT", "/api/settings", {"frc_pages": False})[0], 200)
        self.assertFalse(self.state()["settings"]["frc_pages"])
        self.assertEqual(self.req("PUT", "/api/settings", {"max_rpm": 20000})[0], 200)   # other saves keep the switch
        self.assertFalse(self.state()["settings"]["frc_pages"])
        self.assertEqual(self.req("PUT", "/api/settings", {"frc_pages": True})[0], 200)
        self.assertTrue(self.state()["settings"]["frc_pages"])

    def test_existing_database_keeps_its_data_and_names(self):
        server.init_db()
        tid = self.tool(name="keep me")
        self.req("POST", "/api/recipes", dict(tool_id=tid, material="polycarbonate", op="slot", rpm=20000, feed_mm=2000))
        server.init_db()   # a restart after the upgrade
        st = self.state()
        self.assertIn("keep me", [t["name"] for t in st["tools"]])
        self.assertIn("polycarbonate", [r["material"] for r in st["recipes"]])
        self.assertEqual(len(st["materials"]), 3)



class WebManagerManifestTest(unittest.TestCase):
    def test_no_variables_webmanager_sets_itself(self):
        import json
        wm = json.loads((Path(__file__).resolve().parent.parent / "webmanager.json").read_text())
        names = [e["name"] for e in wm.get("env", [])]
        for reserved in ("PORT", "HOST", "DATA_DIR", "PUBLIC_URL", "TRUST_PROXY", "WEBMANAGER_APP_ID"):
            self.assertNotIn(reserved, names)
        self.assertIn("SHOP_WRITE_PASSWORD", names)


if __name__ == "__main__":
    unittest.main()
