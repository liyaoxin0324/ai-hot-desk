import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import desk_core as core

class V152Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        core.DB_PATH = os.path.join(self.tmp.name, "desk.db")
        core.init_db()
    def tearDown(self):
        self.tmp.cleanup()
    def test_favorite_and_read_flags(self):
        core.insert_articles([{"id":"a:1","source":"s","source_type":"rss","title":"t","url":"https://a.com",
                               "published":"2026-12-29","summary":"x","body":"y",
                               "created_at":core.now_cst().isoformat()}])
        fav, read_at = core.set_article_flag("a:1", favorite=True, read=True)
        self.assertEqual(fav, 1); self.assertTrue(read_at)
    def test_learning_crud_and_share_url(self):
        lid = core.learning_save({"topic":"OpenCV","title":"课","url":"口令 https://v.douyin.com/xyz/ 好"})
        items = core.learning_list("OpenCV")
        self.assertEqual(items[0]["id"], lid)
        self.assertEqual(items[0]["url"], "https://v.douyin.com/xyz/")
        core.learning_delete(lid)
        self.assertEqual(core.learning_list(), [])
    def test_backup_roundtrip_dedupe(self):
        core.learning_save({"topic":"T","title":"A","url":"https://a.com"})
        path = os.path.join(self.tmp.name, "b.json")
        self.assertEqual(core.export_backup(path)[0], 1)
        self.assertEqual(core.import_backup(path), 0)

if __name__ == "__main__":
    unittest.main()
