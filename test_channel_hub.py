"""End-to-end local routing and account changes without network access."""
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from channel_hub import ChannelHub


class LocalAdapter:
    def __init__(self, config):
        self.config=config
        self.ready=threading.Event()
        self.sent=[]

    def run(self,stop,receive,status):
        self.receive=receive
        self.status=status
        status("online")
        self.ready.set()
        stop.wait(10)

    def send(self,text):
        self.sent.append(text)


class HubTests(TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder=Path(folder.name)
        self.chat=Mock(owner_key="test",lock=threading.RLock())
        self.chat.channel_message.return_value=True
        self.emit=Mock()
        self.factory=lambda k:LocalAdapter
        self.hub=self.load()

    def load(self):
        hub=ChannelHub(self.chat,self.emit,self.folder,self.factory)
        self.addCleanup(hub.close)
        return hub

    def adapter(self,hub):
        # Wait for the background adapter to install its callbacks.
        for _ in range(100):
            with hub.lock:
                adapter=None if hub.pending else hub.live.get("telegram",(None,None))[1]
            if adapter and adapter.ready.wait(.02):
                return adapter
            threading.Event().wait(.01)
        self.fail("Adapter was not started")

    def wait_for(self,condition):
        for _ in range(200):
            if condition():
                return
            threading.Event().wait(.01)
        self.fail("Timed out")

    def test_replacement_invalidates_old_callbacks_and_outbox(self):
        hub=self.hub
        hub.configure("telegram",dict(owner_id="owner1",token="PRIVATE_MARKER"))
        bot=self.adapter(hub)
        self.assertNotIn(b"PRIVATE_MARKER",hub.path.read_bytes())
        self.assertEqual(hub.snapshot(),{"telegram":"online"})
        self.assertFalse(bot.receive("other","1","ignored"))
        self.assertTrue(bot.receive("owner1","1","hello"))
        self.wait_for(lambda:self.chat.channel_message.called)
        route=self.chat.channel_message.call_args.args[0]
        hub.send(route,"sent")
        self.assertEqual(bot.sent,["sent"])
        hub.configure("telegram",dict(owner_id="owner2",token="NEW_KEY"))
        new=self.adapter(hub)
        self.assertFalse(bot.receive("owner1","2","stale"))
        with self.assertRaises(RuntimeError):
            hub.send(route,"old result")
        self.assertEqual(new.sent,[])
        self.assertNotIn("PRIVATE_MARKER",str(self.emit.mock_calls))

    def test_restore_remove_and_owner_boundary(self):
        self.hub.configure("telegram",dict(owner_id="me",token="TOKEN"))
        old=self.adapter(self.hub)
        old.receive("me","11","accepted")
        self.wait_for(lambda:self.chat.channel_message.called)
        route=self.chat.channel_message.call_args.args[0]
        self.hub.close()
        restored=self.load()
        self.adapter(restored)
        self.assertTrue(restored.owns(route))
        restored.remove("telegram")
        self.assertFalse(restored.owns(route))
        self.assertEqual(self.load().snapshot(),{})
        self.chat.owner_key="different"
        self.assertEqual(self.load().snapshot(),{})

    def test_damaged_file_is_preserved(self):
        self.hub.close()
        self.hub.path.write_bytes(b"broken")
        broken=self.load()
        with self.assertRaises(RuntimeError):
            broken.configure("telegram",dict(owner_id="me",token="example"))
        self.assertEqual(broken.path.read_bytes(),b"broken")

    def test_failed_switch_preserves_current_account_and_allows_retry(self):
        hub=self.hub
        hub.configure("telegram",dict(owner_id="one",token="old"))
        old=self.adapter(hub)
        route=hub.profiles["telegram"]["route"]
        saved=hub.path.read_bytes()
        entered,release=threading.Event(),threading.Event()
        candidate=LocalAdapter({})
        def reject(stop,receive,status):
            candidate.receive=receive
            entered.set()
            release.wait(2)
            status("error")
            status("online")
        candidate.run=reject
        hub.factory=lambda k:lambda config:candidate
        hub.configure("telegram",dict(owner_id="two",token="new"))
        self.assertTrue(entered.wait(2))
        self.assertFalse(candidate.receive("two","1","ignored"))
        self.assertTrue(hub.details()["telegram"]["verified"])
        self.assertEqual(hub.label(route),"Telegram")
        release.set()
        self.wait_for(lambda:"telegram" in hub.failed)
        self.assertEqual(saved,hub.path.read_bytes())
        self.assertIn("已保留",hub.details()["telegram"]["reason"])
        hub.send(route,"ok")
        self.assertEqual(old.sent,["ok"])
        self.assertTrue(old.receive("one","2","still working"))
        hub.factory=self.factory
        hub.reconnect("telegram")
        self.assertIsNot(old,self.adapter(hub))
        self.assertEqual(hub.label(route),"其他渠道")
        self.assertEqual(hub.details()["telegram"]["reason"],"")

    def test_unverified_profile_not_saved_or_authorized(self):
        hub=self.hub
        class Bad(LocalAdapter):
            def run(self,stop,receive,status):
                self.accepted=receive("one","id","ignored")
                status("error")
        bad=Bad({})
        hub.factory=lambda kind:lambda config:bad
        hub.configure("telegram",dict(owner_id="one",token="new"))
        self.wait_for(lambda:"telegram" in hub.failed)
        self.assertFalse(bad.accepted)
        self.assertFalse(hub.path.exists())
        self.assertFalse(hub.details()["telegram"]["verified"])
        self.assertEqual(hub.snapshot()["telegram"],"error")
        hub.remove("telegram")
        self.assertFalse(hub.details())

    def test_disconnect_excludes_callbacks_and_send_until_online(self):
        hub=self.hub
        hub.configure("telegram",dict(owner_id="one",token="old"))
        bot=self.adapter(hub)
        route=hub.profiles["telegram"]["route"]
        bot.status("error")
        self.assertFalse(bot.receive("one","id","offline"))
        with self.assertRaises(RuntimeError):
            hub.send(route,"offline")
        bot.status("online")
        self.assertTrue(bot.receive("one","id","retry"))
        self.wait_for(lambda:self.chat.channel_message.called)
        hub.remove("telegram")
        bot.status("online")
        self.assertFalse(bot.receive("one","id","removed"))
        self.assertEqual(hub.details(),{})

    def test_no_dispatch_after_remove_even_with_blocked_first_message(self):
        entered,release=threading.Event(),threading.Event()
        self.addCleanup(release.set)
        def slow(*args):
            entered.set()
            release.wait(2)
        self.chat.channel_message.side_effect=slow
        self.hub.configure("telegram",dict(owner_id="one",token="old"))
        bot=self.adapter(self.hub)
        self.assertTrue(bot.receive("one","1","first"))
        self.assertTrue(entered.wait(1))
        self.assertTrue(bot.receive("one","2","second"))
        self.hub.remove("telegram")
        release.set()
        self.assertFalse(bot.receive("one","3","third"))
        self.assertEqual(self.chat.channel_message.call_count,1)

    def test_manual_account_requires_matching_private_code_and_owner(self):
        hub=self.hub
        hub.configure('telegram',dict(owner_id="first",token="old"))
        old=self.adapter(hub)
        origin=hub.profiles['telegram']['route']
        pending=LocalAdapter({})
        hub.factory=lambda _:lambda config:pending
        code=hub.configure("telegram",dict(owner_id="second",token="new"),verify_owner=True)
        self.assertTrue(pending.ready.wait(2))
        self.assertEqual(len(code),6)
        self.assertFalse(pending.receive("first","1",code))
        self.assertFalse(pending.receive("second","2","wrong"))
        self.assertTrue(hub.can_execute(origin))
        self.assertIsNotNone(hub.challenge('telegram'))
        self.chat.stage_channel.assert_not_called()
        self.assertTrue(pending.receive("second","3",code))
        self.assertIsNone(hub.challenge('telegram'))
        self.assertFalse(hub.owns(origin))
        self.assertFalse(old.receive("first","4","继续"))
        self.assertFalse(pending.receive("second","3",code))
        self.chat.stage_channel.assert_not_called()
        self.assertTrue(pending.receive("second","5","新建一个项目"))
        self.wait_for(lambda:self.chat.channel_message.called)
        self.assertNotIn(code,str(self.emit.mock_calls))

    def test_read_only_persists_and_revokes_old_route_immediately(self):
        hub=self.hub
        hub.configure('telegram',dict(owner_id="one",token="old"))
        original=self.adapter(hub)
        route=hub.profiles['telegram']['route']
        self.assertTrue(hub.can_execute(route))
        hub.change_access('telegram','status')
        self.assertFalse(hub.owns(route))
        self.assertFalse(original.receive("one","1","删除"))
        from bridge import dpapi
        import json
        legacy=json.loads(dpapi(hub.path.read_bytes(),True))
        self.assertNotIn("telegram",legacy["profiles"])
        self.assertIn("telegram",legacy["status_profiles"])
        hub.close()
        restored=self.load()
        self.adapter(restored)
        route=restored.profiles['telegram']['route']
        self.assertTrue(restored.owns(route))
        self.assertFalse(restored.can_execute(route))
        self.assertEqual(restored.details()['telegram']['access'],"status")
