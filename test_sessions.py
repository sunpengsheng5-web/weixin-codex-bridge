"""Isolated metadata and message fixtures. Never read the workstation's real threads."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from uuid import UUID

from sessions import Catalog


def ident(n):
    return str(UUID(int=n))


class CatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.state = self.home / "state_5.sqlite"
        self.history = self.home / "thread_history_1.sqlite"
        self.cat = Catalog(self.home)
        with closing(sqlite3.connect(self.state)) as db:
            db.execute("CREATE TABLE threads(id TEXT,title TEXT,name TEXT,cwd TEXT,"
                       "updated_at INTEGER,archived INTEGER,source TEXT,rollout_path TEXT)")
            for i in range(1,14):
                db.execute("INSERT INTO threads VALUES(?,?,?,?,?,?,?,?)",
                    (ident(i),"Session #"+str(i),"Short title" if i==5 else None,
                     r"\\?\D:\Example",1700000000+i,i==11,"subagent" if i==13 else "vscode",None))
            db.commit()
        with closing(sqlite3.connect(self.history)) as db:
            db.execute("CREATE TABLE thread_items(thread_id TEXT,item_type TEXT,item_json TEXT,rollout_ordinal INTEGER)")
            db.execute("CREATE TABLE thread_turns(thread_id TEXT,status TEXT,rollout_ordinal INTEGER)")
            db.executemany("INSERT INTO thread_turns VALUES(?,?,?)", [
                (ident(1), "inProgress", 1), (ident(1), "completed", 2),
                (ident(2), "completed", 1), (ident(2), "inProgress", 2)])
            db.commit()

    def seed(self, items):
        with closing(sqlite3.connect(self.history)) as db:
            db.executemany("INSERT INTO thread_items VALUES(?,?,?,?)", [
                (ident(1),msg["type"],json.dumps(msg),i) for i,msg in enumerate(items)])
            db.commit()

    def test_paging_and_lookup(self):
        self.assertEqual([v["id"] for v in self.cat.list()],[ident(i) for i in range(12,4,-1)])
        self.assertEqual(len(self.cat.list("example",2)),4)
        self.assertEqual(self.cat.list("' OR 1=1 --"),[])
        self.assertTrue(self.cat.get(ident(11))["archived"])
        self.assertEqual(self.cat.list("SHORT")[0]["cwd"],r"D:\Example")
        self.assertIsNone(self.cat.get(ident(13)))
        self.assertIsNone(self.cat.get("../secret"))
        self.assertEqual(self.cat.history(ident(13)),"")
        self.assertFalse(self.cat.is_busy(ident(1)))
        self.assertTrue(self.cat.is_busy(ident(2)))
        self.assertIsNone(self.cat.is_busy(ident(3)))

    def test_cached_lists_do_not_mask_directory_changes_or_change_results(self):
        from unittest.mock import patch
        with patch.object(self.cat,"_records",wraps=self.cat._records) as reads:
            first=self.cat.list()
            first[0]["title"]="externally modified"
            self.assertEqual([r["id"] for r in self.cat.list("session #1")],
                             [ident(i) for i in (12,11,10,1)])
            self.assertNotIn("externally",self.cat.list()[0]["title"])
            self.cat.projects()
            self.assertEqual(reads.call_count,1)
            with closing(sqlite3.connect(self.state)) as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("UPDATE threads SET cwd=? WHERE id=?",(r"D:\Moved",ident(12)))
                db.commit()
                self.assertEqual(self.cat.get(ident(12))["cwd"],r"D:\Moved")
                self.assertEqual(self.cat.list("moved")[0]["id"],ident(12))
                self.assertEqual(self.cat.projects()[0],(Path(r"D:\Moved"),1))

    def test_only_the_exact_completed_turn_can_be_recovered(self):
        root=Path(r"D:\Example")
        with closing(sqlite3.connect(self.history)) as db:
            db.execute("ALTER TABLE thread_turns ADD COLUMN turn_id TEXT")
            db.execute("ALTER TABLE thread_turns ADD COLUMN final_agent_item_id TEXT")
            db.execute("ALTER TABLE thread_items ADD COLUMN turn_id TEXT")
            db.execute("ALTER TABLE thread_items ADD COLUMN item_id TEXT")
            for n,state,phase in ((10,"completed","final_answer"),(11,"failed","final_answer"),
                                  (12,"completed","commentary"),(13,"inProgress","final_answer")):
                db.execute("INSERT INTO thread_turns VALUES(?,?,?,?,?)",(ident(1),state,n,ident(n),"final"))
                obj=json.dumps(dict(type="agentMessage",text="result "+str(n),phase=phase))
                db.execute("INSERT INTO thread_items VALUES(?,?,?,?,?,?)",
                           (ident(1),"agentMessage",obj,n,ident(n),"final"))
            db.commit()
        self.assertEqual(self.cat.completed_reply(ident(1),ident(10),root),"result 10")
        for turn in (ident(11),ident(12),ident(13),ident(14),None):
            self.assertIsNone(self.cat.completed_reply(ident(1),turn,root))
        self.assertIsNone(self.cat.completed_reply(ident(2),ident(10),root))
        self.assertIsNone(self.cat.completed_reply(ident(1),ident(10),root.parent))

    def test_only_visible_messages(self):
        self.seed([
            {"type":"userMessage","content":[{"type":"text","text":"hello"},
                                             {"type":"image","text":"hidden"}]},
            {"type":"agentMessage","phase":"commentary","text":"hidden"},
            {"type":"toolOutput","text":"hidden"},
            {"type":"systemMessage","text":"hidden"},
            {"type":"reasoning","text":"hidden"},
            {"type":"userMessage","content":[{"type":"text","text":"<environment_context>hidden"}]},
            {"type":"agentMessage","phase":"final_answer","text":"answer","memoryCitation":"hidden"},
            {"type":"agentMessage","phase":"analysis","text":"hidden"},
        ])
        self.assertEqual(self.cat.history(ident(1)), "你：hello\n\nCodex：answer")
        self.assertEqual(self.cat.history(ident(1),1),"Codex：answer")

    def test_redaction_and_bound(self):
        self.seed([{"type":"agentMessage","text":"密码: example\n测试"*800,
                    "phase":"final_answer"}])
        result=self.cat.history(ident(1))
        self.assertLessEqual(len(result),2800)
        self.assertNotIn("example",result)

    def test_legacy_rollout_guard(self):
        base=self.home/"archived_sessions"
        base.mkdir()
        path=base/f"rollout-example-{ident(11)}.jsonl"
        records=[
            {"type":"session_meta","payload":{"id":ident(11),"source":"cli"}},
            {"type":"event_msg","payload":{"type":"user_message","message":"visible"}},
            {"type":"event_msg","payload":{"type":"agent_reasoning","message":"hidden"}},
            {"type":"response_item","payload":{"type":"message","role":"developer","text":"hidden"}},
            {"type":"event_msg","payload":{"type":"agent_message","message":"reply","phase":"final_answer"}},
        ]
        path.write_text("\n".join(map(json.dumps,records)),encoding="utf-8")
        with closing(sqlite3.connect(self.state)) as db:
            db.execute("UPDATE threads SET rollout_path=?",(str(path),))
            db.commit()
        self.assertEqual(self.cat.history(ident(11)),"你：visible\n\nCodex：reply")
        self.assertEqual(self.cat.history(ident(2)),"")
        outside=self.home/path.name
        path.rename(outside)
        with closing(sqlite3.connect(self.state)) as db:
            db.execute("UPDATE threads SET rollout_path=?",(str(outside),))
            db.commit()
        self.assertEqual(self.cat.history(ident(11)),"")

    def test_reads_do_not_modify_databases(self):
        snapshots=[p.read_bytes() for p in (self.state,self.history)]
        self.cat.list()
        self.cat.get(ident(1))
        self.cat.history(ident(1))
        self.cat.is_busy(ident(1))
        self.assertEqual(snapshots,[p.read_bytes() for p in (self.state,self.history)])


if __name__ == "__main__":
    unittest.main()
