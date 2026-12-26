"""Offline device registration, pairing and desktop appearance regression tests."""
import os
import queue
import unittest
from unittest.mock import Mock, patch

from channel_auth import Registration
from channels_cn import DingTalk
from windows_theme import palette, system_dark


def reply(http_status=200, **data):
    return Mock(status_code=http_status, json=Mock(return_value=data))


def feishu():
    return [reply(supported_auth_methods=["client_secret"]),
            reply(verification_uri_complete="https://open.feishu.cn/demo", device_code="device", interval=2)]


class RegistrationTests(unittest.TestCase):
    def run_flow(self, kind, responses):
        job=Registration(kind)
        with patch("channel_auth.requests.post", side_effect=responses) as post, \
                patch.object(job.stop, "wait", return_value=False) as wait:
            job._run(None)
        events=[]
        while not job.events.empty():
            events.append(job.events.get_nowait())
        for request in post.call_args_list:
            self.assertFalse(request.kwargs["allow_redirects"])
            self.assertIn("timeout",request.kwargs)
        return events,post,wait

    def test_feishu_pending_slow_down_and_identity(self):
        events,post,wait=self.run_flow("feishu",[
            *feishu(),reply(400,error="authorization_pending"),reply(400,error="slow_down"),
            reply(client_id="test",client_secret="test-secret",user_info={"open_id":"ou_demo"})])
        self.assertEqual([k for k,v in events],["qr","confirm"])
        self.assertEqual(post.call_args_list[1].kwargs["data"]["request_user_info"],"open_id")
        self.assertEqual(wait.call_args.args[0],7)
        self.assertEqual(events[-1][1],dict(app_id="test",app_secret="test-secret",owner_id="ou_demo"))

    def test_dingtalk_only_correct_new_private_message_pairs(self):
        async def listen(bot,stop,deliver,status):
            status("online")
            base=dict(conversationType="1",msgtype="text",msgId="other",robotCode="app",
                      senderStaffId="unknown",createAt=bot._since,text={"content":"012345"})
            for change in ({"conversationType":"2"},{"robotCode":"other"},{"createAt":bot._since-1},
                           {"msgtype":"picture"},{"text":{"content":"do work"}},
                           {"text":{"content":"000000"}}):
                deliver(base|change)
                self.assertFalse(stop.is_set())
            deliver(base|{"senderStaffId":"me","msgId":"mine"})
            self.assertTrue(stop.is_set())
            deliver(base|{"msgId":"too-late"})

        with patch.object(DingTalk,"_events",listen),patch("channel_auth.secrets.randbelow",return_value=12345):
            events,post,_=self.run_flow("dingtalk",[
                reply(errcode=0,nonce="nonce"),reply(errcode=0,device_code="device",
                      verification_uri_complete="https://open-dev.dingtalk.com/fake"),
                reply(errcode=0,status="WAITING"),reply(errcode=0,status="SUCCESS",
                      client_id="app",client_secret="test-secret")])
        self.assertEqual(post.call_args.kwargs["json"],{"device_code":"device"})
        self.assertEqual([k for k,v in events],["qr","pairing","code","confirm"])
        self.assertEqual(events[2][1][0],"012345")
        self.assertEqual(events[-1][1]["owner_id"],"me")

    def test_unapproved_links_invalid_responses_and_cancellation(self):
        for link in ("https://open.feishu.cn.example.invalid/test","http://open.feishu.cn/test",
                     "https://user@open.feishu.cn/test"):
            events,_,_=self.run_flow("feishu",[feishu()[0],
                reply(device_code="hidden",verification_uri_complete=link)])
            self.assertEqual([k for k,v in events],["error"])
        for failure in (reply(400,error="expired_token"),reply(400,error="access_denied"),
                        reply(302),reply(client_secret="hidden"),ValueError("hidden")):
            events,_,_=self.run_flow("feishu",[*feishu(),failure])
            self.assertEqual(events[-1][0],"error")
            self.assertNotIn("hidden",str(events))
        job=Registration("feishu")
        job.stop.set()
        with patch("channel_auth.requests.post") as post:
            job._run(None)
            post.assert_not_called()
        self.assertTrue(job.events.empty())

    def test_missing_owner_does_not_grant_first_sender_access(self):
        with patch.object(Registration,"_pair",return_value=None) as pair:
            events,_,_=self.run_flow("feishu",[*feishu(),reply(client_id="app",client_secret="secret")])
        pair.assert_called_once()
        self.assertEqual([k for k,v in events],["qr","pairing"])

    def test_app_mode_registry_read(self):
        for value,expected in ((0,True),(1,False)):
            with patch("windows_theme.winreg.QueryValueEx",return_value=(value,4)) as read:
                self.assertEqual(system_dark(),expected)
                self.assertEqual(read.call_args.args[1],"AppsUseLightTheme")


@unittest.skipUnless(os.environ.get("WXCODEX_TRAY_INTEGRATION")=="1","Requires a Windows desktop")
class AppearanceTests(unittest.TestCase):
    def setUp(self):
        import desktop
        import tkinter as tk
        self.root=root=tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        self.win=Mock(root=root,chat=None,bound=True,count=3,last_poll=0,u=round)
        self.win.hub.details.return_value={}
        self.win.hub.closed=False
        self.ui=desktop.Workbench(self.win)

    def test_theme_repaints_existing_widgets_and_preserves_input(self):
        self.ui.search.set("测试")
        self.ui.form("test",(("app_secret","app secret"),),lambda v:True)
        import tkinter as tk
        dialog=self.root.grab_current()
        entry=next(c for c in dialog.winfo_children()[0].winfo_children() if isinstance(c,tk.Entry))
        entry.insert(0,"demo")
        for dark in (True,False,True):
            with patch("desktop.system_dark",return_value=dark):
                self.ui.refresh()
            colors=palette(dark)
            self.assertEqual(self.root.cget("bg"),colors.BASE)
            self.assertEqual(self.ui.log.cget("bg"),colors.LOG)
            self.assertEqual(self.ui.search.get(),"测试")
            self.assertEqual(self.ui.choose.bg,colors.PANEL)
            self.assertEqual(entry.get(),"demo")
            self.assertEqual(entry.cget("bg"),colors.LOG)
            self.assertEqual(entry.cget("show"),"●")
            self.assertIs(self.root.grab_current(),dialog)

    def test_no_configuration_until_explicit_local_approval(self):
        import desktop
        job=Mock(events=queue.SimpleQueue())
        config=dict(app_id="app",app_secret="secret",owner_id="bound-user")
        job.events.put(("confirm",config))
        with patch("channel_auth.Registration",return_value=job):
            self.ui.channel("feishu")
            self.root.after(300,self.root.quit)
            self.root.mainloop()
            dialog=self.root.grab_current()
            self.win.hub.configure.assert_not_called()
            footer=dialog.winfo_children()[0].winfo_children()[-1]
            self.win.hub.pending_delivery.return_value=0
            self.win.hub.configure.return_value=None
            choose=next(c for c in footer.winfo_children() if isinstance(c,desktop.Button) and c.text=="选择权限")
            with patch("desktop.messagebox.askyesnocancel",side_effect=[None,False]):
                choose.invoke()
                self.win.hub.configure.assert_not_called()
                choose.invoke()
            self.win.hub.configure.assert_called_once_with("feishu",config,access="status",verify_owner=False)
            job.stop.set.assert_called_once()

    def test_close_ignores_late_registration(self):
        job=Mock(events=queue.SimpleQueue())
        with patch("channel_auth.Registration",return_value=job):
            self.ui.channel("dingtalk")
            self.root.grab_current().destroy()
            job.events.put(("confirm",{"owner_id":"not-me"}))
            job.stop.set.assert_called_once()
            self.win.hub.configure.assert_not_called()
