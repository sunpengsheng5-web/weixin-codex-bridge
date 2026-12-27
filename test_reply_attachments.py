"""Owner-only delivery through the real dispatcher with synthetic transports."""
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

import test_tasks as fixture
from test_task_safety import RelayCase
from test_shared_channels import Hub

REQUEST="把最新三个页面的测试截图发我看看"
FOLLOWUP="下载不了，请直接通过对话发给我"
CLAIM="页面截图已直接发在上面的对话里，点击图片即可查看。"


class ReplyAttachments(RelayCase):
    def setUp(self):
        super().setUp()
        folder=self.t.default/"测试截图 (示例)"
        folder.mkdir()
        self.files=[folder/name for name in ["1-首页.png","2-列表.jpg","3-设置.png","截图.zip"]]
        for file in self.files:
            file.write_bytes(file.name.encode())
        self.t.media.send.side_effect=lambda peer,ctx,p,**kw:"image" if p in self.files[:3] else "file"
        a,b,c,z=self.files
        self.result=(f"运行截图，原图 1920×1080。\n\n![首页]({a.as_posix()})\n"
                     f"![列表](<{b.as_uri()}>)\n![设置]({c})\n"
                     f"**[下载截图压缩包]({quote(z.as_posix(),safe=':/')})**\n"
                     f"![重复]({a.as_posix()})\n<oai-mem-citation>internal</oai-mem-citation>")

    def run_reply(self,cmd=REQUEST,text=None):
        def answer(agent,request,images=None):
            agent.thread_id=fixture.FRESH
            return self.result if text is None else text
        with patch.object(fixture.FakeAgent,"answer",answer):
            self.t.command(cmd)

    def granted(self):
        self.c.export_scope=self.c.selection

    def sent_files(self):
        return [call.args[2] for call in self.t.media.send.call_args_list]

    def test_exact_case_sends_three_images_then_archive_on_request(self):
        self.granted()
        self.run_reply()
        self.assertEqual(self.sent_files(),self.files[:3])
        self.assertIn("3 张图片",self.last)
        self.assertIn("压缩包",self.last)
        for private in (str(self.t.default),self.t.default.as_posix(),"file:","![","internal","下载截图"):
            self.assertNotIn(private,self.last)
        self.t.command("发压缩包")
        self.assertEqual(self.sent_files(),self.files)
        self.assertIn("1 个文件",self.last)
        self.assertEqual(self.c.calls,1)

    def test_permission_is_after_generation_only_and_survives_restart(self):
        self.run_reply()
        self.assertIn("允许",self.last)
        self.assertIn(self.files[0].name,self.last)
        self.assertNotIn(self.files[-1].name,self.last)
        self.t.media.send.assert_not_called()
        self.t.restart()
        self.c.tick()
        self.t.command("允许")
        self.assertEqual(self.sent_files(),self.files[:3])
        self.assertEqual(self.c.export_scope,self.c.selection)
        self.t.agent.assert_called_once()
        self.assertEqual(len(self.c.ledger.completed),1)

    def test_direct_follow_up_to_a_pending_offer_is_single_use(self):
        self.run_reply()
        self.t.command(FOLLOWUP)
        self.assertEqual(self.sent_files(),self.files[:3])
        self.assertNotEqual(self.c.export_scope,self.c.selection)
        self.t.agent.assert_called_once()

    def test_no_approval_before_list_delivered_or_after_switch(self):
        with patch.object(self.t.client,"send",side_effect=OSError):
            self.run_reply()
        self.t.receive("发送")
        self.t.media.send.assert_not_called()
        self.c.choose_directory(str(self.t.project))
        self.t.receive("发送")
        self.t.media.send.assert_not_called()
        self.assertIn("变更",self.last)

    def test_retry_of_rc2_result_is_scoped_and_never_restarts_inference(self):
        self.c.thread_id=fixture.FRESH
        for n,response in [(2,CLAIM),(1,self.result)]:
            self.c.ledger.completed.append(dict(provider="codex",scope="weixin",thread=fixture.FRESH,
                root=str(self.t.default),number=n,outcome="ok",result=response))
        self.t.command(FOLLOWUP)
        self.t.media.send.assert_not_called()
        self.assertIn("发送",self.last)
        self.t.command("发送")
        self.assertEqual(self.sent_files(),self.files)
        self.t.agent.assert_not_called()

    def test_text_with_unrequested_links_never_exports_and_can_be_recalled(self):
        self.granted()
        self.run_reply("上次的页面怎么样")
        self.t.media.send.assert_not_called()
        self.assertNotIn("](",self.last)
        self.t.command(FOLLOWUP)
        self.assertEqual(self.sent_files(),self.files)
        self.t.agent.assert_called_once()

    def test_changed_file_and_wrong_session_cannot_be_recovered(self):
        self.granted()
        self.run_reply("介绍项目")
        self.files[0].write_text("changed")
        self.t.command("发原图")
        self.assertEqual(self.sent_files(),self.files[1:3])
        self.assertIn("已失效",self.last)
        self.c.choose_directory(str(self.t.project))
        self.t.command(FOLLOWUP)
        self.assertEqual(self.sent_files(),self.files[1:3])
        self.assertIn("没有",self.last)
        self.t.agent.assert_called_once()

    def test_attachments_need_actual_ack_and_partial_retry_never_repeats_first(self):
        self.granted()
        self.t.media.send.side_effect=["image",OSError(),"image","image"]
        self.run_reply()
        self.assertEqual(self.sent_files(),self.files[:2])
        self.assertNotIn("已发送",self.last)
        self.assertIn("暂停重发",self.last)
        self.t.receive("补发结果")
        self.c.tick()
        self.assertEqual(self.sent_files(),self.files[:2]+self.files[1:3])
        self.assertIn("3 张图片",self.last)
        self.assertFalse(self.c.journal.by_state("outbox"))
        self.assertEqual(self.c.calls,1)

    def test_do_not_send_local_paths_without_a_file_or_copy_a_fake_receipt(self):
        self.granted()
        self.run_reply(text=CLAIM)
        self.assertNotIn("点击图片",self.last)
        self.assertIn("未发送",self.last)
        self.t.media.send.assert_not_called()

    def test_external_urls_stay_links_and_unsafe_files_never_leave(self):
        self.granted()
        outside=self.t.project/"else.png"
        outside.write_bytes(b"x")
        private=self.t.default/".ssh"/"private.png"
        private.parent.mkdir()
        private.write_bytes(b"secret")
        report=(f"![越界]({outside}) [凭据]({private}) [遗失](./missing.png)\n"
                "[网页](https://example.org/ok.png) [网络](file://host/share/x.png)")
        self.run_reply(text=report)
        self.t.media.send.assert_not_called()
        self.assertIn("https://example.org/ok.png",self.last)
        self.assertNotIn("file://",self.last)
        self.assertNotIn(str(outside),self.last)
        self.assertIn("未发送",self.last)

    def test_other_private_chat_cannot_access_wechat_file_candidates(self):
        self.granted()
        self.run_reply("进度汇总")
        self.c.bind_channels(Hub())
        self.c.channel_message("first","m1",FOLLOWUP)
        if self.c.pending.qsize():
            self.t.process_next()
        self.t.media.send.assert_not_called()
        self.assertIn("微信",self.c.hub.sent[-1][1])
        self.assertEqual(self.c.calls,1)

    def test_cancel_drops_attachment_offer_and_does_not_grant_project(self):
        self.run_reply()
        self.t.receive("取消")
        self.assertIn("已取消附件",self.last)
        self.assertNotEqual(self.c.export_scope,self.c.selection)
        self.assertFalse(self.c.journal.by_state("held"))
        self.t.media.send.assert_not_called()
        self.t.agent.assert_called_once()

    def test_honor_no_export_even_for_an_authorized_project(self):
        self.granted()
        self.run_reply("只检查图片，不要发给我")
        self.t.media.send.assert_not_called()
        self.assertNotIn("补发附件",self.last)
        self.assertNotIn("](",self.last)

    def test_short_image_request_ignores_other_outputs(self):
        self.granted()
        self.run_reply("截个图发来")
        self.assertEqual(self.sent_files(),self.files[:3])

    def test_missing_receipt_retries_only_unconfirmed_item_with_same_id(self):
        self.granted()
        self.t.media.send.side_effect=["image",None,"image","image"]
        self.run_reply()
        self.assertNotIn("已发送",self.last)
        self.t.receive("补发图片")
        self.c.tick()
        self.assertEqual(self.sent_files(),self.files[:2]+self.files[1:3])
        calls=self.t.media.send.call_args_list
        self.assertEqual(calls[1].kwargs["client_id"],calls[2].kwargs["client_id"])
        self.assertEqual(self.c.calls,1)

    def test_no_receipt_from_generic_model_claim_or_quoted_path(self):
        self.granted()
        self.run_reply(text="已经发给你了。")
        self.assertNotIn("已经发给你",self.last)
        self.assertIn("未发送附件",self.last)
        self.t.media.send.assert_not_called()
        self.run_reply(text="下载图片 \x60"+str(self.files[0])+"\x60")
        self.assertNotIn(str(self.files[0]),self.last)
        self.assertEqual(self.sent_files(),self.files[:1])

    def test_no_history_no_stale_files_after_new_answer(self):
        self.granted()
        self.run_reply("汇总结果")
        self.run_reply("再检查一下",text="测试已通过。")
        self.t.command("补发附件")
        self.t.media.send.assert_not_called()
        self.assertIn("没有",self.last)
        self.assertEqual(self.c.calls,2)

    def test_standalone_download_path_and_code_block_are_distinct(self):
        self.granted()
        self.run_reply("把测试结果压缩包发我",text=f"下载链接：{self.files[-1].as_uri()}\n"
                       f"\x60\x60\x60text\n![示例]({self.files[0]})\n\x60\x60\x60")
        self.assertNotIn("file://",self.last)
        self.assertEqual(self.sent_files(),self.files[-1:])

    def test_no_promise_of_recall_with_history_disabled(self):
        self.granted()
        self.c.ledger.data["keep"]=False
        self.run_reply()
        self.assertNotIn("发压缩包",self.last)
        self.t.command("补发附件")
        self.assertIn("没有",self.last)
        self.assertEqual(self.sent_files(),self.files[:3])
        self.assertFalse(self.c.ledger.completed)

    def test_colloquial_request_resumes_instead_of_queuing_a_new_model_run(self):
        self.run_reply()
        self.t.media.send.side_effect=["image",OSError(),"image","image"]
        self.t.command("发送")
        self.assertEqual(self.sent_files(),self.files[:2])
        self.t.receive("抓紧我要的发过来")
        self.assertEqual(self.c.pending.qsize(),0)
        self.c.tick()
        self.assertEqual(self.sent_files(),self.files[:2]+self.files[1:3])
        self.assertEqual(self.c.calls,1)
        self.assertFalse(self.c.journal.by_state("outbox"))
        self.assertNotEqual(self.c.export_scope,self.c.selection)

    def test_missing_retrieves_previous_links_and_does_not_confirm_a_hidden_offer(self):
        self.run_reply("整理测试结果")
        self.t.command("没收到")
        self.assertEqual(self.c.calls,1)
        self.assertIn("发送",self.last)
        self.t.receive("还是没收到")
        self.t.media.send.assert_not_called()
        self.assertFalse(self.c.pending.qsize())
        self.t.command("只发图片")
        self.assertEqual(self.sent_files(),self.files[:3])

    def test_new_instruction_with_missing_keyword_is_not_a_retry(self):
        self.granted()
        self.run_reply("汇总结果")
        self.run_reply("没收到验证码，检查一下登录页",text="我检查了登录页。")
        self.assertEqual(self.c.calls,2)
        self.t.media.send.assert_not_called()

    def test_report_of_partial_receipt_sends_only_the_two_remaining_images(self):
        self.granted()
        self.t.media.send.side_effect=[RuntimeError(),"image","image"]
        self.run_reply()
        self.t.receive("只收到第一张，剩下的呢？")
        self.c.tick()
        self.assertEqual(self.sent_files(),self.files[:3])
        self.assertFalse(self.c.journal.by_state("outbox"))
        self.assertEqual(self.c.calls,1)

    def test_upload_retry_sends_the_rest_then_retries_the_missing_image_automatically(self):
        from media import UploadInterrupted
        self.granted()
        self.t.media.send.side_effect=["image",UploadInterrupted(),"image","image"]
        self.run_reply()
        self.assertEqual(self.sent_files(),self.files[:3])
        [pending]=self.c.journal.by_state("outbox")
        self.assertEqual(len(pending["files"]),1)
        self.assertGreater(pending["retry_at"],0)
        pending["retry_at"]=0
        self.c.tick()
        self.assertEqual(self.sent_files(),self.files[:3]+self.files[1:2])
        self.assertFalse(self.c.journal.by_state("outbox"))
        self.assertEqual(self.c.calls,1)

    def test_ambiguous_receipt_survives_reconnect_without_automatic_duplicate(self):
        self.granted()
        self.t.media.send.side_effect=[RuntimeError(),"image","image"]
        self.run_reply()
        self.c.connection(False)
        self.c.connection(True)
        self.c.tick()
        self.assertEqual(self.sent_files(),self.files[:1])
        self.t.receive("只收到第一张")
        self.c.tick()
        self.assertEqual(self.sent_files(),self.files[:3])

    def test_missing_while_agent_busy_resumes_delivery_in_same_chat(self):
        self.granted()
        self.t.media.send.side_effect=["image",RuntimeError(),"image","image"]
        self.run_reply()
        with patch.object(self.c,"active",object()):
            self.t.receive("还没收到")
            self.c.tick()
        self.assertEqual(self.sent_files(),self.files[:2]+self.files[1:3])
        self.assertFalse(self.c.pending.qsize())
        self.assertEqual(self.c.calls,1)

    def test_explicit_screenshot_request_sends_only_this_turn_without_grant(self):
        def answer(agent,request,images=None):
            agent.thread_id=fixture.FRESH
            folder=Path(request.split("本次截图目录：")[-1].splitlines()[0])
            self.assertTrue(folder.is_relative_to(self.t.default))
            self.assertEqual(list(folder.iterdir()),[])
            import shutil
            from PIL import Image
            self.addCleanup(shutil.rmtree,folder,ignore_errors=True)
            self.files[:3]=[folder/f"demo-{i}.png" for i in range(3)]
            for p in self.files[:3]:
                Image.new("RGB",(4,4)).save(p)
            return "\n".join(f"![示例]({p})" for p in self.files[:3])+f"\n[下载]({self.files[-1]})"
        with patch.object(fixture.FakeAgent,"answer",answer):
            self.t.command(REQUEST)
        self.assertEqual(self.sent_files(),self.files[:3])
        self.assertNotEqual(self.c.export_scope,self.c.selection)
        self.assertFalse(self.c.journal.by_state("held"))
        self.t.command("发压缩包")
        self.assertIn("发送",self.last)
        self.assertEqual(self.sent_files(),self.files[:3])

    def test_asking_how_to_send_does_not_authorize_a_transfer(self):
        self.granted()
        self.run_reply("怎么把测试截图发给我？")
        self.t.media.send.assert_not_called()

    def test_yes_on_a_visible_file_offer_grants_only_once(self):
        self.run_reply()
        self.t.command("好，发吧")
        self.assertEqual(self.sent_files(),self.files[:3])
        self.assertNotEqual(self.c.export_scope,self.c.selection)
        self.assertEqual(self.c.calls,1)

    def test_bare_yes_after_status_does_not_send_an_older_offer(self):
        self.run_reply()
        self.t.receive("状态")
        self.t.receive("好")
        self.t.media.send.assert_not_called()
        self.assertIn("发送",self.last)
        self.assertFalse(self.c.pending.qsize())

    def test_rc3_ambiguous_outbox_not_replayed_on_upgrade(self):
        self.granted()
        self.t.media.send.side_effect=RuntimeError()
        self.run_reply()
        [row]=self.c.journal.by_state("outbox")
        row.pop("unconfirmed",None)
        self.c.store()
        self.t.restart()
        self.c.tick()
        self.assertEqual(self.sent_files(),self.files[:1])
        self.assertTrue(self.c.journal.by_state("outbox"))

    def test_upload_retries_are_bounded_and_preserve_client_id(self):
        from media import UploadInterrupted
        self.granted()
        self.t.media.send.side_effect=UploadInterrupted()
        self.run_reply(text=f"![demo]({self.files[0]})")
        [row]=self.c.journal.by_state("outbox")
        for _ in range(3):
            row["retry_at"]=0
            self.c.tick()
        self.c.tick()
        self.assertEqual(self.t.media.send.call_count,4)
        self.assertEqual(len({c.kwargs["client_id"] for c in self.t.media.send.call_args_list}),1)
        self.assertNotIn("retry_at",row)
        self.assertIn("上传失败",self.last)
        self.assertEqual(self.c.calls,1)
