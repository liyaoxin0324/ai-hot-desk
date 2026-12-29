import base64, json, os, pathlib, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import credentials_vault as vault

SECRET = "sk-test-SECRET-value-12345"

def fake_encrypt(data):  # 模拟 DPAPI：可逆变换，仅验证标记/流程逻辑
    return b"FAKE:" + data[::-1]

def fake_decrypt(data):
    assert data.startswith(b"FAKE:")
    return data[5:][::-1]

class SensitiveKeyTests(unittest.TestCase):
    def test_known_and_suffix_keys(self):
        for k in ("deepseek_api_key", "weread_cookie", "vision_api_key",
                  "push_wechat_key", "access_token", "db_password",
                  "client_secret", "api_key", "key", "session_cookie"):
            self.assertTrue(vault.is_sensitive_key(k), k)

    def test_non_sensitive_keys_not_matched(self):
        for k in ("keywords", "keyword_enabled", "deepseek_base_url",
                  "deepseek_model", "theme", "author", "monkey", "mps", ""):
            self.assertFalse(vault.is_sensitive_key(k), k)

class DegradedPlatformTests(unittest.TestCase):
    """Linux 上走降级路径：明确不加密、原样返回。"""
    def test_availability_matches_platform(self):
        self.assertEqual(vault.is_encryption_available(), sys.platform == "win32")

    @unittest.skipIf(sys.platform == "win32", "Windows 上有真 DPAPI")
    def test_encrypt_returns_plaintext_unchanged(self):
        self.assertEqual(vault.encrypt_value(SECRET), SECRET)
        self.assertEqual(vault.decrypt_value(SECRET), SECRET)

    @unittest.skipIf(sys.platform == "win32", "Windows 上有真 DPAPI")
    def test_encrypted_value_from_windows_raises_not_leaked(self):
        cipher = vault.ENCRYPTED_PREFIX + base64.b64encode(b"x").decode()
        with self.assertRaises(vault.CredentialsVaultError) as ctx:
            vault.decrypt_value(cipher)
        self.assertNotIn(cipher, str(ctx.exception))

    @unittest.skipIf(sys.platform == "win32", "Windows 上有真 DPAPI")
    def test_migrate_skipped_and_file_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            cfg = {"deepseek_api_key": SECRET, "theme": "dark"}
            with open(p, "w", encoding="utf-8") as f:
                json.dump(cfg, f)
            before = pathlib.Path(p).read_bytes()
            rep = vault.migrate_config_file(p)
            self.assertEqual(rep["status"], "skipped_unavailable")
            self.assertFalse(rep["migrated"])
            self.assertEqual(rep["pending_plaintext_fields"], ["deepseek_api_key"])
            self.assertEqual(pathlib.Path(p).read_bytes(), before)
            self.assertEqual(os.listdir(d), ["config.json"])  # 无备份、无临时文件
            self.assertNotIn(SECRET, json.dumps(rep))

class MockedDpapiTests(unittest.TestCase):
    """mock DPAPI 字节层，验证前缀标记/幂等/迁移/回滚逻辑（与平台无关）。"""
    def setUp(self):
        patchers = [
            mock.patch.object(vault, "is_encryption_available", return_value=True),
            mock.patch.object(vault, "_dpapi_encrypt_bytes", side_effect=fake_encrypt),
            mock.patch.object(vault, "_dpapi_decrypt_bytes", side_effect=fake_decrypt),
        ]
        for p in patchers:
            p.start(); self.addCleanup(p.stop)
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)

    def test_value_roundtrip_and_prefix(self):
        enc = vault.encrypt_value(SECRET)
        self.assertTrue(enc.startswith("dpapi:v1:"))
        self.assertNotIn(SECRET, enc)
        self.assertEqual(vault.decrypt_value(enc), SECRET)

    def test_empty_and_already_encrypted_not_reencrypted(self):
        self.assertEqual(vault.encrypt_value(""), "")
        enc = vault.encrypt_value(SECRET)
        self.assertEqual(vault.encrypt_value(enc), enc)

    def test_plaintext_compatible_read(self):
        self.assertEqual(vault.decrypt_value(SECRET), SECRET)
        self.assertEqual(vault.decrypt_value(""), "")

    def test_corrupt_ciphertext_raises_without_value(self):
        bad = vault.ENCRYPTED_PREFIX + "!!!not-base64!!!"
        with self.assertRaises(vault.CredentialsVaultError) as ctx:
            vault.decrypt_value(bad)
        self.assertNotIn("not-base64", str(ctx.exception))

    def test_config_roundtrip_no_mutation(self):
        cfg = {"deepseek_api_key": SECRET, "weread_cookie": "ck=1",
               "vision_api_key": "", "push_wechat_key": "sendkey",
               "keywords": ["OpenCV"], "keyword_enabled": True, "theme": "dark"}
        enc, rep = vault.encrypt_config_with_report(cfg)
        self.assertEqual(cfg["deepseek_api_key"], SECRET)  # 入参未改
        self.assertTrue(enc["deepseek_api_key"].startswith("dpapi:v1:"))
        self.assertEqual(enc["vision_api_key"], "")
        self.assertEqual(enc["keywords"], ["OpenCV"])
        self.assertEqual(sorted(rep["encrypted"]),
                         ["deepseek_api_key", "push_wechat_key", "weread_cookie"])
        self.assertEqual(rep["skipped_empty"], ["vision_api_key"])
        self.assertNotIn(SECRET, json.dumps(rep))
        self.assertEqual(vault.decrypt_config(enc), cfg)
        # 二次加密幂等
        enc2, rep2 = vault.encrypt_config_with_report(enc)
        self.assertEqual(enc2, enc)
        self.assertEqual(rep2["encrypted"], [])
        self.assertEqual(len(rep2["already_encrypted"]), 3)

    def _write_cfg(self, cfg):
        p = os.path.join(self.tmp.name, "config.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
        return p

    def test_migrate_file_with_backup(self):
        cfg = {"deepseek_api_key": SECRET, "theme": "dark", "vision_api_key": ""}
        p = self._write_cfg(cfg)
        rep = vault.migrate_config_file(p)
        self.assertEqual(rep["status"], "migrated")
        self.assertEqual(rep["encrypted_fields"], ["deepseek_api_key"])
        self.assertNotIn(SECRET, json.dumps(rep))
        self.assertTrue(os.path.exists(rep["backup_path"]))
        self.assertIn(".bak.", rep["backup_path"])
        with open(rep["backup_path"], encoding="utf-8") as f:
            self.assertEqual(json.load(f), cfg)  # 备份是迁移前原值
        with open(p, encoding="utf-8") as f:
            on_disk = json.load(f)
        self.assertTrue(on_disk["deepseek_api_key"].startswith("dpapi:v1:"))
        self.assertEqual(vault.decrypt_config(on_disk), cfg)
        # 再次迁移：无明文待处理，不产生新备份
        rep2 = vault.migrate_config_file(p)
        self.assertEqual(rep2["status"], "no_change")
        self.assertIsNone(rep2["backup_path"])

    def test_migrate_rolls_back_on_verify_failure(self):
        cfg = {"deepseek_api_key": SECRET}
        p = self._write_cfg(cfg)
        original = pathlib.Path(p).read_bytes()
        with mock.patch.object(vault, "decrypt_config", return_value={"tampered": 1}):
            with self.assertRaises(vault.CredentialsVaultError):
                vault.migrate_config_file(p)
        self.assertEqual(pathlib.Path(p).read_bytes(), original)  # 原值未丢

    def test_migrate_invalid_json_untouched(self):
        p = os.path.join(self.tmp.name, "config.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write("{broken")
        with self.assertRaises(ValueError):
            vault.migrate_config_file(p)
        self.assertEqual(pathlib.Path(p).read_text(encoding="utf-8"), "{broken")

    def test_migrate_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            vault.migrate_config_file(os.path.join(self.tmp.name, "nope.json"))

if __name__ == "__main__":
    unittest.main()
