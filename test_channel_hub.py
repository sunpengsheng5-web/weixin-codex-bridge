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
            adapter=hub.live["telegram"][1]
            if adapter and adapter.ready.wait(.02):
                return adapter
            threading.Event().wait(.01)
        self.fail("Adapter was not started")

    def test_replacement_invalidates_old_callbacks_and_outbox(self):
        hub=self.hub
        hub.configure("telegram",dict(owner_id="owner1",token="PRIVATE_MARKER"))
        bot=self.adapter(hub)
        self.assertNotIn(b"PRIVATE_MARKER",hub.path.read_bytes())
        self.assertEqual(hub.snapshot(),{"telegram":"online"})
        self.assertFalse(bot.receive("other","1","ignored"))
        self.assertTrue(bot.receive("owner1","1","hello"))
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
