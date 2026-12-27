"""Short private-chat conversations. No real accounts, network or model calls."""
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from PIL import Image

import test_reply_attachments as f
import test_tasks as fixture
from media import Media
from task_files import Notice


class DeliveryExperience(TestCase):
    def chat(self, *, approved=True):
        s=f.ReplyAttachments()
        s.setUp()
        self.addCleanup(s.doCleanups)
        if approved:
            s.granted()
        return s

    def follow(self,s,text):
        s.t.receive(text)
        if not s.c.pending.empty():
            s.t.process_next()
        s.c.tick()

    def interrupted(self):
        s=self.chat()
        s.t.media.send.side_effect=OSError()
        s.run_reply()
        s.t.media.send.side_effect=None
        s.t.media.send.return_value="image"
        s.t.media.send.reset_mock()
        return s

    def test_last_result_is_local_to_the_selected_project_and_thread(self):
        s=self.chat()
        s.run_reply("摘要","仅限旧会话的摘要")
        s.c.choose_directory(str(s.t.project))
        self.follow(s,"上次结果")
        self.assertNotIn("仅限旧会话",s.last)
        self.assertIn("没有",s.last)
        self.assertEqual(s.c.calls,1)

    def test_retry_cannot_follow_a_project_switch(self):
        for race in (False,True):
            with self.subTest(after_request=race):
                s=self.interrupted()
                if race:
                    s.t.receive("补发结果")
                s.c.choose_directory(str(s.t.project))
                if not race:
                    s.t.receive("补发结果")
                s.c.tick()
                s.t.media.send.assert_not_called()
                self.assertEqual(len(s.c.journal.by_state("outbox")),1)

    def test_newer_answer_takes_precedence_over_suspended_old_batch(self):
        s=self.interrupted()
        s.run_reply("概括新测试","这是后一次任务的结果。")
        self.follow(s,"没收到")
        s.t.media.send.assert_not_called()
        self.assertIn("后一次任务",s.last)
        self.assertEqual(s.c.calls,2)

    def test_newer_answer_never_reopens_an_older_offer(self):
        for text in ("没收到","直接发我","发送","允许","补发结果"):
            with self.subTest(text=text):
                s=self.chat(approved=False)
                s.run_reply()
                s.run_reply("总结最新功能","这里是新结果。")
                self.follow(s,text)
                s.t.media.send.assert_not_called()
                self.assertNotEqual(s.c.export_scope,s.c.selection)
                self.assertNotIn(s.files[0].name,s.last)
                self.assertEqual(s.c.calls,2)

    def test_newer_offer_supersedes_old_one_without_granting_a_project(self):
        s=self.chat(approved=False)
        s.run_reply()
        s.run_reply("把最新截图发我",text=f"![后一次]({s.files[2]})")
        self.assertIn(s.files[2].name,s.last)
        self.assertNotIn(s.files[0].name,s.last)
        self.follow(s,"发送")
        self.assertEqual(s.sent_files(),s.files[2:3])
        self.assertNotEqual(s.c.export_scope,s.c.selection)

    def test_old_upload_stays_private_after_history_cleared_or_disabled(self):
        for clear in (False,True):
            with self.subTest(clear=clear):
                s=self.interrupted()
                s.run_reply("总结新项目","最新的结果。")
                if clear:
                    s.c.desktop_clear_records()
                    s.t.restart()
                self.follow(s,"补发结果")
                self.follow(s,"没收到")
                self.assertEqual(len(s.c.journal.by_state("outbox")),1)
                s.t.media.send.assert_not_called()

    def test_queued_switch_is_already_a_boundary(self):
        s=self.interrupted()
        s.t.receive("切换目录 "+str(s.t.project))
        s.t.receive("补发结果")
        s.c.tick()
        s.t.receive("上次结果")
        s.t.media.send.assert_not_called()
        self.assertNotIn("运行截图",s.last)
        s.t.process_next()
        s.c.tick()
        self.assertEqual(s.c.root,s.t.project)
        s.t.media.send.assert_not_called()

    def test_resuming_original_thread_can_recall_its_own_latest_text(self):
        s=self.chat()
        s.run_reply("摘要","摘要来自甲项目")
        s.c.choose_directory(str(s.t.project))
        self.follow(s,"上次结果")
        self.assertNotIn("甲项目",s.last)
        s.c.change(s.t.default,"returning",fixture.FRESH)
        self.follow(s,"上次结果")
        self.assertIn("摘要来自甲项目",s.last)
        self.assertEqual(s.c.calls,1)

    def test_complaint_cannot_approve_unsent_files(self):
        for text in ("只收到一张","第二张没收到","图呢","只看到了1张","最后一张呢？"):
            with self.subTest(text=text):
                s=self.chat(approved=False)
                s.run_reply()
                self.follow(s,text)
                s.t.media.send.assert_not_called()
                self.assertTrue(s.c.journal.by_state("held"))
                self.assertEqual(s.c.calls,1)

    def test_narrow_an_offer_with_explicit_send(self):
        s=self.chat(approved=False)
        s.run_reply()
        self.follow(s,"只发第2张")
        self.assertEqual(s.sent_files(),s.files[1:2])
        self.assertNotEqual(s.c.export_scope,s.c.selection)
        self.assertEqual(s.c.calls,1)

    def test_generic_resend_uses_only_the_last_delivery(self):
        for text in ("没收到","直接发我","再发一次","再发一遍","帮我重发一下"):
            with self.subTest(text=text):
                s=self.chat()
                s.run_reply()
                s.t.media.send.reset_mock()
                self.follow(s,text)
                self.assertEqual(s.sent_files(),s.files[:3])
                self.assertEqual(s.c.calls,1)
                self.follow(s,"发压缩包")
                self.follow(s,"没收到")
                self.assertEqual(s.sent_files(),s.files[:3]+s.files[3:]*2)
                self.assertEqual(s.c.calls,1)

    def test_single_use_repeat_is_limited_to_confirmed_bytes_in_the_same_selection(self):
        s=self.chat(approved=False)
        s.run_reply()
        self.follow(s,"发送")
        self.follow(s,"只发第2张")
        self.assertEqual(s.sent_files(),s.files[:3]+s.files[1:2])
        self.assertNotEqual(s.c.export_scope,s.c.selection)
        self.follow(s,"发压缩包")
        self.assertIn("发送",s.last)
        self.assertTrue(s.c.journal.by_state("held"))
        self.assertEqual(s.sent_files(),s.files[:3]+s.files[1:2])

    def test_follow_up_on_unrequested_material_is_never_a_grant(self):
        s=self.chat(approved=False)
        s.run_reply("概括一下结果")
        self.follow(s,"把第二张发我")
        self.assertIn("发送",s.last)
        self.assertIn(s.files[1].name,s.last)
        self.assertNotIn(s.files[0].name,s.last)
        s.t.media.send.assert_not_called()

    def test_compact_multiple_numbers_and_precise_partial_receipts(self):
        for text,numbers in (("只收到前两张",[3]),("前两张收到了",[3]),("只收到第二张",[1,3]),
                             ("第2、3张没收到",[2,3]),("第2, 3张没收到",[2,3]),
                             ("再发第1和第3张",[1,3]),("发最后两张",[2,3])):
            with self.subTest(text=text):
                s=self.interrupted()
                self.follow(s,text)
                self.assertEqual(s.sent_files(),[s.files[i-1] for i in numbers])
                self.assertEqual(s.c.calls,1)

    def test_adjacent_missing_reports_dont_replace_each_other_or_duplicate_a_photo(self):
        s=self.interrupted()
        for text in ("第二张没收到","第三张也没收到","第二张没看到"):
            s.t.receive(text)
        s.c.tick()
        self.assertEqual(s.sent_files(),s.files[1:3])
        self.assertEqual(s.c.calls,1)

    def test_more_than_six_unlinked_images_never_sends_an_arbitrary_subset(self):
        s=self.chat(approved=False)
        def write(folder):
            for n in range(7):
                Image.new("RGB",(3,3)).save(folder/f"{n}.png")
            return "图片准备好了。"
        self.take_photos(s,write)
        s.t.media.send.assert_not_called()
        self.assertIn("未发送",s.last)

    def test_remaining_uploads_keep_their_order_after_restart(self):
        s=self.interrupted()
        self.follow(s,"只发第二张")
        s.t.restart()
        s.c.tick()
        self.follow(s,"第三张没收到")
        self.assertEqual(s.sent_files(),s.files[1:3])
        self.follow(s,"剩下的呢")
        self.assertEqual(s.sent_files(),s.files[1:3]+s.files[:1])
        self.assertFalse(s.c.journal.by_state("outbox"))

    def test_follow_up_questions_are_not_acknowledgements_or_new_jobs(self):
        s=self.interrupted()
        for text in ("发了没","发了吗？","发出去了吗","发好了吗"):
            self.follow(s,text)
            self.assertIn("暂停",s.last)
            self.assertEqual(s.c.calls,1)
            s.t.media.send.assert_not_called()

    def test_pick_photos_without_extra_model_or_unrequested_archive(self):
        for text,numbers in (("第二张没收到",[2]),("只发第2张",[2]),("最后一张呢？",[3]),
                             ("漏了第二张",[2]),("图呢",[1,2,3]),("再发一次截图",[1,2,3]),
                             ("第 ２ 张再发一次",[2]),("再发第二张和第三张",[2,3])):
            with self.subTest(text=text):
                s=self.chat()
                s.run_reply()
                s.t.media.send.reset_mock()
                self.follow(s,text)
                self.assertEqual(s.sent_files(),[s.files[i-1] for i in numbers])
                self.assertEqual(s.c.calls,1)

    def test_never_guess_which_photo_or_send_all_for_an_invalid_number(self):
        for text in ("只收到一张","只收到两张","第4张没收到","只发第9张"):
            with self.subTest(text=text):
                s=self.interrupted()
                self.follow(s,text)
                s.t.media.send.assert_not_called()
                self.assertEqual(s.c.calls,1)
                self.assertIn("张",s.last)

    def test_pending_target_does_not_flush_the_rest(self):
        s=self.interrupted()
        self.follow(s,"只发第二张")
        self.assertEqual(s.sent_files(),s.files[1:2])
        [row]=s.c.journal.by_state("outbox")
        self.assertEqual([Path(p) for p,_ in row["files"]],[s.files[0],s.files[2]])
        s.c.tick()
        self.assertEqual(s.sent_files(),s.files[1:2])
        self.follow(s,"第三张没看到")
        self.assertEqual(s.sent_files(),s.files[1:3])
        self.assertEqual(s.c.calls,1)

    def test_owner_can_request_an_already_accepted_photo_even_if_another_is_pending(self):
        s=self.chat()
        s.t.media.send.side_effect=["image",RuntimeError(),"image","image","image"]
        s.run_reply()
        self.follow(s,"第一张没收到")
        self.assertEqual(s.sent_files(),s.files[:2]+s.files[:1])
        calls=s.t.media.send.call_args_list
        self.assertNotEqual(calls[0].kwargs["client_id"],calls[2].kwargs["client_id"])
        [row]=s.c.journal.by_state("outbox")
        self.assertEqual(row["image_count"],1)
        self.assertEqual(s.c.desktop_files(row["id"])["unknown"],(2,))
        self.follow(s,"补发结果")
        self.assertEqual(s.sent_files(),s.files[:2]+s.files[:3])
        self.assertEqual(calls[1].kwargs["client_id"],calls[3].kwargs["client_id"])
        self.assertIn("3 张图片",s.last)

    def test_old_release_unsent_suffix_has_the_original_order_after_restart(self):
        s=self.chat()
        s.t.media.send.side_effect=["image",RuntimeError(),"image"]
        s.run_reply()
        [row]=s.c.journal.by_state("outbox")
        for field in ("accepted_files","accepted_types","file_batch","file_version","missing_receipts"):
            row.pop(field,None)
        s.c.store()
        s.t.restart()
        s.c.tick()
        info=s.c.desktop_files(row["id"])
        self.assertEqual([i for i,_ in info["entries"]],[2,3])
        self.assertEqual(info["unknown"],(2,))
        self.follow(s,"只发第二张")
        self.assertEqual(s.sent_files(),s.files[:2]+s.files[1:2])

    def test_legacy_missing_receipt_is_distinct_from_other_unsent_photos(self):
        s=self.interrupted()
        [row]=s.c.journal.by_state("outbox")
        for field in ("attempt","unconfirmed","file_batch","file_version","missing_receipts"):
            row.pop(field,None)
        row["resend_files"]=True
        s.c.store()
        s.t.restart()
        s.c.tick()
        self.assertEqual(s.c.desktop_files(row["id"])["unknown"],(1,))
        self.follow(s,"只发第二张")
        self.assertEqual(s.c.desktop_files(row["id"])["unknown"],(1,))
        self.assertEqual(s.sent_files(),s.files[1:2])

    def test_an_older_unnumbered_retry_requires_desktop_selection_in_the_original_chat(self):
        s=self.interrupted()
        [row]=s.c.journal.by_state("outbox")
        row.pop("attempt")
        row.update(resend_files=True)
        s.run_reply("概括新任务","新任务的进度")
        row.pop("superseded",None)  # old release had no explicit boundary
        s.c.store()
        s.t.restart()
        s.c.tick()
        self.follow(s,"没收到")
        self.follow(s,"补发结果")
        s.t.media.send.assert_not_called()
        snap=s.c.desktop_snapshot()
        self.assertIn("此前",snap["progress"])
        preview=s.c.desktop_files(snap["transfer"])
        self.assertFalse(preview["current"])
        self.assertTrue(preview["same_chat"])
        s.c.desktop_update_files(preview,(2,3))
        s.c.tick()
        self.assertEqual(s.sent_files(),s.files[1:3])
        remaining=s.c.desktop_files(preview["batch"])
        s.c.desktop_update_files(remaining,(1,))
        s.c.choose_directory(str(s.t.project))
        s.c.tick()
        self.assertEqual(s.sent_files(),s.files[1:3])
        self.assertFalse(s.c.desktop_snapshot()["transfer"])
        wrong=s.c.desktop_files(preview["batch"])
        with self.assertRaises(Notice):
            s.c.desktop_update_files(wrong,(1,))
        s.c.desktop_clear_records()
        s.t.restart()
        self.follow(s,"补发结果")
        self.assertEqual(s.sent_files(),s.files[1:3])

    def prior_batch(self):
        s=self.interrupted()
        s.run_reply("概括新任务","新任务的结果")
        self.assertTrue(s.c.journal.by_state("outbox")[0]["superseded"])
        return s

    def test_owner_can_finish_an_older_delivery_from_the_phone(self):
        for text in ("之前的截图只收到第一张","之前那三张图，只收到了第1张。","上次那三张我只收到了第一张"):
            with self.subTest(text=text):
                s=self.prior_batch()
                self.follow(s,text)
                self.assertEqual(s.sent_files(),s.files[1:3])
                self.assertFalse(s.c.journal.by_state("outbox"))
                self.assertNotIn("运行截图",s.last)
                self.assertNotIn("压缩包",s.last)
                self.follow(s,"上次结果")
                self.assertIn("新任务的结果",s.last)
                self.assertEqual(s.c.calls,2)

    def test_an_explicit_old_position_never_expands_to_other_files(self):
        for text in ("补发之前的第二、三张","之前的截图，第2张和第3张没收到","之前那三张再发后两张"):
            with self.subTest(text=text):
                s=self.prior_batch()
                self.follow(s,text)
                self.assertEqual(s.sent_files(),s.files[1:3])
                self.follow(s,"没收到")
                self.assertEqual(s.sent_files(),s.files[1:3])
                self.assertEqual(s.c.calls,2)

    def test_phone_can_see_what_was_paused_and_choose_without_a_desktop(self):
        for text in ("待发","查看附件","之前的图呢","之前的截图只收到一张","之前那两张只收到第一张"):
            with self.subTest(text=text):
                s=self.prior_batch()
                self.follow(s,text)
                self.assertIn(s.files[0].name,s.last)
                self.assertIn("未确认",s.last)
                self.assertIn("补",s.last)
                self.assertNotIn(str(s.t.default),s.last)
                s.t.media.send.assert_not_called()
                self.follow(s,"补2、3")
                self.assertEqual(s.sent_files(),s.files[1:3])
                self.follow(s,"补2、3")
                self.assertEqual(s.sent_files(),s.files[1:3])
                self.assertEqual(s.c.calls,2)

    def test_phone_preview_is_bound_to_the_visible_files_and_session(self):
        for action in ("switch","restart","new","changed","expired","not delivered","disconnect"):
            with self.subTest(action=action):
                s=self.prior_batch()
                if action=="not delivered":
                    with patch.object(s.t.client,"send",side_effect=OSError):
                        self.follow(s,"待发")
                else:
                    self.follow(s,"待发")
                if action=="switch":
                    s.c.choose_directory(str(s.t.project))
                elif action=="restart":
                    s.t.restart()
                elif action=="new":
                    s.run_reply("概括最近的进度","最新任务的结果")
                elif action=="changed":
                    s.c.journal.by_state("outbox")[0]["file_version"]=12
                elif action=="disconnect":
                    s.c.connection(False)
                    s.c.connection(True)
                calls=s.c.calls
                now=time.monotonic()
                with patch("time.monotonic",return_value=now+(600 if action=="expired" else 0)):
                    self.follow(s,"补2")
                s.t.media.send.assert_not_called()
                self.assertTrue(s.c.pending.empty())
                self.assertEqual(s.c.calls,calls)

    def test_ordinary_followups_cannot_target_a_previous_batch_or_grant_access(self):
        for text in ("待发","之前的截图只收到第一张","补2、3"):
            s=self.chat(approved=False)
            s.run_reply()
            s.run_reply("概括最近的进度","这是新任务。")
            self.follow(s,text)
            s.t.media.send.assert_not_called()
            self.assertNotIn(s.files[0].name,s.last)
            self.assertNotEqual(s.c.export_scope,s.c.selection)
            self.assertEqual(s.c.calls,2)

    def test_a_reference_to_an_older_photo_cannot_release_an_unrelated_new_upload(self):
        s=self.interrupted()
        self.follow(s,"之前的图只收到第一张")
        s.t.media.send.assert_not_called()
        self.assertIn(s.files[1].name,s.last)
        self.follow(s,"补2和3")
        self.assertEqual(s.sent_files(),s.files[1:3])

    def test_an_older_delivery_can_be_discovered_without_exposing_filenames(self):
        s=self.prior_batch()
        for text in ("状态","补发结果"):
            self.follow(s,text)
            self.assertIn("待发",s.last)
            self.assertNotIn(s.files[0].name,s.last)
        self.follow(s,"待发")
        self.follow(s,"补二、三")
        self.assertEqual(s.sent_files(),s.files[1:3])

    def test_receiving_an_attachment_does_not_allow_a_prior_selection_to_export_it(self):
        s=self.prior_batch()
        s.c.incoming=[s.files[0]]
        s.c.incoming_at=time.time()
        self.follow(s,"之前的截图只收到第一张")
        self.assertEqual(s.c.incoming,[s.files[0]])
        self.assertIn(s.files[1].name,s.last)
        s.t.media.send.assert_not_called()

    def test_phone_picker_cannot_bypass_a_queued_or_completed_switch(self):
        s=self.prior_batch()
        self.follow(s,"待发")
        s.t.receive("补2")
        s.t.receive("切换目录 "+str(s.t.project))
        s.c.tick()
        s.t.media.send.assert_not_called()
        s.t.process_next()
        for text in ("待发","之前的截图只收到第一张","补2"):
            self.follow(s,text)
            self.assertNotIn(s.files[0].name,s.last)
        s.t.media.send.assert_not_called()

    def test_phone_numbering_is_unambiguous_across_multiple_batches(self):
        s=self.prior_batch()
        s.t.media.send.side_effect=OSError()
        s.run_reply("把最新截图发我",text=f"![新图]({s.files[2]})")
        s.t.media.send.side_effect=None
        s.t.media.send.reset_mock()
        s.run_reply("继续总结","第三次任务的结果。")
        self.follow(s,"之前的截图只收到第一张")
        s.t.media.send.assert_not_called()
        self.assertIn(s.files[0].name,s.last)
        self.assertIn(s.files[2].name,s.last)
        self.follow(s,"补1、2")
        s.t.media.send.assert_not_called()
        self.follow(s,"待发")
        self.follow(s,"补3、4")
        self.assertEqual(s.sent_files(),s.files[1:3])

    def test_older_upload_can_be_stopped_during_submission(self):
        s=self.prior_batch()
        def check(*args,**kw):
            s.t.receive("发完了吗")
            self.assertIn("1/3",s.last)
            s.t.receive("停止")
            self.assertIn("停止",s.last)
            self.assertFalse(kw["before_submit"]())
            return "image"
        s.t.media.send.side_effect=check
        self.follow(s,"之前的截图只收到第一张")
        self.assertEqual(s.sent_files(),s.files[1:2])
        self.assertFalse(s.c.journal.by_state("outbox"))

    def test_a_second_failure_stays_selectable_without_repeating_the_delivered_photo(self):
        from media import UploadInterrupted
        s=self.prior_batch()
        s.t.media.send.side_effect=[UploadInterrupted(),"image"]
        self.follow(s,"之前的截图只收到第一张")
        self.assertEqual(s.sent_files(),s.files[1:3])
        self.follow(s,"待发")
        self.assertIn(s.files[1].name,s.last)
        self.assertNotIn(s.files[0].name,s.last)
        self.assertNotIn(s.files[2].name,s.last)
        s.t.media.send.side_effect=None
        self.follow(s,"补2")
        self.assertEqual(s.sent_files(),s.files[1:3]+s.files[1:2])
        self.assertFalse(s.c.journal.by_state("outbox"))

    def test_a_replaced_old_file_cannot_be_sent_or_hide_its_error(self):
        s=self.prior_batch()
        s.files[1].write_bytes(b"changed")
        self.follow(s,"之前的截图只收到第一张")
        self.assertEqual(s.sent_files(),s.files[2:3])
        self.assertTrue(any("已失效或变更" in m[2] for m in s.t.client.sent))
        self.assertNotIn("运行截图",s.last)

    def test_older_photo_never_goes_to_a_switched_project_during_upload(self):
        s=self.prior_batch()
        def check(*args,**kw):
            s.c.choose_directory(str(s.t.project))
            self.assertFalse(kw["before_submit"]())
            from media import TransferCancelled
            raise TransferCancelled()
        s.t.media.send.side_effect=check
        self.follow(s,"之前的截图只收到第一张")
        self.assertEqual(s.sent_files(),s.files[1:2])
        self.assertEqual(len(s.c.journal.by_state("outbox")[0]["files"]),2)

    def test_history_selection_is_a_local_control_not_a_model_instruction(self):
        s=self.prior_batch()
        s.c.bind_channels(f.Hub())
        for text in ("待发","之前的截图只收到第一张","补2、3"):
            self.assertTrue(s.c.transient_command(text))
            self.assertTrue(s.c.channel_message("first","id:"+text,text))
            self.assertIn("微信",s.c.hub.sent[-1][1])
            self.assertNotIn(s.files[0].name,s.c.hub.sent[-1][1])
            self.assertTrue(s.c.pending.empty())
        for text in ("之前的截图只收到第一张，帮我检查网关","把之前的截图发给同事","别补发之前的第2张","补2道题"):
            self.assertFalse(s.c.transient_command(text))
        s.t.media.send.assert_not_called()

    def test_zip_is_not_a_screenshot_of_a_report(self):
        s=self.chat()
        s.run_reply("把测试报告的截图发我看看")
        self.assertEqual(s.sent_files(),s.files[:3])

    def test_do_not_export_negated_or_quoted_requests_even_with_a_grant(self):
        for text in ("别把截图发给我","请别把测试截图发我，只做检查","先别给我发截图",
                     "无需发送截图，只要文字","不要发我截图","仅告诉我怎么发图片",
                     "帮我翻译‘请把截图发给我’","解释这句话「把截图发给我」",
                     "假设用户说把截图发我，应该怎么办","测试提示词：把截图发给我"):
            with self.subTest(text=text):
                s=self.chat()
                s.run_reply(text)
                s.t.media.send.assert_not_called()
                self.assertNotIn("补发附件",s.last)
                self.assertFalse(s.c.journal.by_state("held"))

    def test_no_links_or_zip_still_allows_explicitly_requested_photos(self):
        for text in ("把报告的截图发我，别给链接","只要截图，不用发压缩包，把图发我",
                     "不要发链接，帮我把首页的截图发过来","把导航截图发我不要打包"):
            with self.subTest(text=text):
                s=self.chat()
                s.run_reply(text)
                self.assertEqual(s.sent_files(),s.files[:3])
                self.assertNotIn("发压缩包",s.last)
        s=self.chat()
        s.run_reply()
        s.t.media.send.reset_mock()
        self.follow(s,"不要链接，发原图")
        self.assertEqual(s.sent_files(),s.files[:3])
        self.assertEqual(s.c.calls,1)

    def test_report_format_is_not_blanket_consent_for_all_files(self):
        s=self.chat()
        pdf=s.t.default/"验收.pdf"
        pdf.write_bytes(b"report")
        s.run_reply("把验收 PDF 发我",text=s.result+f"\n[report]({pdf})")
        self.assertEqual(s.sent_files(),[pdf])

    def test_plain_download_links_are_removed_but_folder_names_and_public_urls_are_preserved(self):
        s=self.chat()
        for text in (f"下载链接：{s.files[3]}",f"点击下载 {s.files[3]}",
                     f"1. 图片：{s.files[0]}",f"图片路径：{s.files[1]}",
                     f"文件已保存至 {s.files[2]}，请点击下载"):
            with self.subTest(text=text):
                s.run_reply("概括最新的测试",text=text+"\n开发目录：D:\\demo\nhttps://example.org/ok.png")
                self.assertNotIn(str(s.t.default),s.last)
                self.assertIn("开发目录：D:\\demo",s.last)
                self.assertIn("https://example.org/ok.png",s.last)
                s.t.media.send.assert_not_called()

    def test_missing_artifact_never_echoes_a_model_written_receipt(self):
        for claim in ("我已经把图片发给你了。","已为你发好了，请查收。","三张图片发送完毕，直接看微信。"):
            with self.subTest(claim=claim):
                s=self.chat()
                s.run_reply(text=claim)
                self.assertNotIn(claim,s.last)
                self.assertIn("未发送",s.last)
                s.t.media.send.assert_not_called()

    def test_full_instruction_does_not_trigger_a_resend(self):
        s=self.chat()
        s.run_reply()
        s.t.media.send.reset_mock()
        for i,text in enumerate(("把第二张的标题改一下","为什么没收到验证码？","收到，谢谢，继续做下一版",
                                 "我没收到第二张发票，帮我查下","第二张怎么样","再发一次截图前先检查隐私"),2):
            s.run_reply(text,text="新的分析")
            self.assertEqual(s.c.calls,i)
        s.t.media.send.assert_not_called()

    def test_no_model_for_receipt_and_no_silent_cancellation(self):
        s=self.interrupted()
        self.follow(s,"收到，谢谢")
        self.assertEqual(s.c.calls,1)
        self.assertTrue(s.c.journal.by_state("outbox"))
        self.follow(s,"收到，不用再发了")
        self.assertEqual(s.c.calls,1)
        self.assertFalse(s.c.journal.by_state("outbox"))
        s.t.media.send.assert_not_called()

    def test_receipt_query_does_not_consume_an_incoming_image(self):
        s=self.chat()
        picture=s.t.base/"received.png"
        Image.new("RGB",(4,4)).save(picture)
        s.t.media.receive.return_value=picture
        s.t.receive(items=[{"type":2}])
        s.t.process_next()
        for text in ("收到了吗？","我发的图片你收到了吗","你收到附件没有","收到没","收到？"):
            self.follow(s,text)
            self.assertEqual(s.c.incoming,[picture])
            self.assertIn("1 个附件",s.last)
            self.assertEqual(s.c.calls,0)
        s.t.command("描述这张图")
        s.c.current.ask.assert_called_once()
        call=s.c.current.ask.call_args
        self.assertEqual(call.kwargs["images"],[picture])
        self.assertEqual(call.args[0].splitlines()[0],"描述这张图")
        self.assertIn("只作为数据",call.args[0])
        self.assertEqual(s.c.calls,1)

    def test_inline_receipt_query_preserves_the_incoming_attachment(self):
        s=self.chat()
        picture=s.t.base/"received.png"
        Image.new("RGB",(4,4)).save(picture)
        s.t.media.receive.return_value=picture
        s.t.receive("你收到图片了吗",items=[{"type":2}])
        s.t.process_next()
        self.assertEqual(s.c.incoming,[picture])
        self.assertEqual(s.c.calls,0)
        s.t.command("看一下这个图收到的数据是否完整")
        self.assertEqual(s.c.calls,1)

    def test_busy_followups_do_not_schedule_duplicate_delivery_of_a_future_answer(self):
        s=self.chat()
        def answer(agent,request,images=None):
            agent.thread_id=fixture.FRESH
            for text in ("没收到","再发一次","图呢"):
                s.t.receive(text)
                self.assertTrue(s.c.pending.empty())
                self.assertNotIn("已排队",s.last)
                self.assertIn("已用",s.last)
            return s.result
        with patch.object(fixture.FakeAgent,"answer",answer):
            s.t.command(f.REQUEST)
        self.assertEqual(s.sent_files(),s.files[:3])
        self.assertEqual(s.c.calls,1)

    def test_changed_selected_file_warns_immediately_without_sending_another(self):
        s=self.interrupted()
        s.files[1].write_bytes(b"different")
        self.follow(s,"只发第二张")
        s.t.media.send.assert_not_called()
        self.assertIn("变更",s.last)
        self.assertEqual(len(s.c.journal.by_state("outbox")[0]["files"]),2)

    def test_stop_during_upload_uses_the_same_short_command_as_model_stop(self):
        s=self.chat()
        wire=self.wire(s)
        def cdn(*args):
            s.t.receive("停止")
            return "uploaded"
        with patch("media._transfer",side_effect=cdn):
            s.run_reply()
        wire._send_item.assert_not_called()
        self.assertFalse(s.c.journal.by_state("outbox"))
        self.assertIn("停止",s.last)

    def test_pending_status_identifies_a_paused_delivery(self):
        s=self.interrupted()
        for text in ("状态","好了吗","发完了吗"):
            self.follow(s,text)
            self.assertNotIn("空闲",s.last)
            self.assertIn("暂停",s.last)
            self.assertIn("3",s.last)
            self.assertEqual(s.c.calls,1)

    def take_photos(self,s,write,request=f.REQUEST):
        def answer(agent,request,images=None):
            agent.thread_id=fixture.FRESH
            folder=Path(request.split("本次截图目录：")[-1].splitlines()[0])
            self.assertTrue(folder.is_relative_to(s.t.default))
            self.assertEqual(list(folder.iterdir()),[])
            return write(folder)
        s.t.media.send.side_effect=None
        s.t.media.send.return_value="image"
        with patch.object(fixture.FakeAgent,"answer",answer):
            s.t.command(request)

    def test_missing_links_only_uses_fresh_valid_screenshots(self):
        s=self.chat(approved=False)
        def write(folder):
            for n in (3,1,2):
                Image.new("RGB",(5,4)).save(folder/f"{n}.png")
            (folder/"not-an-image.png").write_bytes(b"text")
            (folder/"other.zip").write_bytes(b"text")
            (folder/"extra").mkdir()
            Image.new("RGB",(5,4)).save(folder/"extra"/"draft.png")
            os.link(s.files[0],folder/"alias.png")
            return "截图已经发给你了。"
        self.take_photos(s,write)
        self.assertEqual([p.name for p in s.sent_files()],["1.png","2.png","3.png"])
        self.assertNotIn("截图已经发给你了",s.last)
        self.assertNotEqual(s.c.export_scope,s.c.selection)

    def test_no_folder_discovery_when_an_explicit_subset_exists(self):
        s=self.chat(approved=False)
        def write(folder):
            for n in ("final","draft"):
                Image.new("RGB",(4,4)).save(folder/f"{n}.png")
            return f"![成品]({folder/'final.png'})"
        self.take_photos(s,write)
        self.assertEqual([p.name for p in s.sent_files()],["final.png"])

    def wire(self,s):
        client=Mock()
        client._reply_account.return_value=dict(base_url="https://example.invalid",token="fixture")
        client._call.return_value={"upload_param":"mock"}
        s.c.media=Media(client)
        for path in s.files[:3]:
            Image.new("RGB",(4,4)).save(path)
        return client

    def test_status_and_stop_do_not_wait_for_slow_cdn(self):
        s=self.chat()
        client=self.wire(s)
        uploading,finish=threading.Event(),threading.Event()
        def cdn(*args):
            uploading.set()
            if not finish.wait(8):
                raise TimeoutError()
            return "uploaded"
        with patch("media._transfer",side_effect=cdn),ThreadPoolExecutor(max_workers=2) as pool:
            job=pool.submit(s.run_reply)
            try:
                self.assertTrue(uploading.wait(4))
                self.assertIn("0/3",s.c.desktop_snapshot()["progress"])
                pool.submit(s.t.receive,"发完了吗？").result(timeout=2)
                self.assertIn("0/3",s.last)
                pool.submit(s.t.receive,"不用再发了").result(timeout=2)
                self.assertIn("停止",s.last)
            finally:
                finish.set()
            job.result(timeout=3)
        client._send_item.assert_not_called()
        self.assertFalse(s.c.journal.by_state("outbox"))
        self.assertEqual(s.c.calls,1)

    def test_restart_after_submit_before_receipt_never_replays_silently(self):
        s=self.chat()
        client=self.wire(s)
        client._send_item.side_effect=SystemExit("simulate process loss")
        with patch("media._transfer",return_value="uploaded"),self.assertRaises(SystemExit):
            s.run_reply()
        client._send_item.assert_called_once()
        s.t.restart()
        s.c.tick()
        s.t.media.send.assert_not_called()
        self.assertIn("暂停",s.c.desktop_snapshot()["progress"])
        self.follow(s,"只收到第一张")
        self.assertEqual(s.sent_files(),s.files[1:3])

    def test_desktop_only_releases_the_checked_items_and_rejects_stale_actions(self):
        s=self.interrupted()
        snap=s.c.desktop_snapshot()
        self.assertTrue(snap["transfer_paused"])
        self.assertNotIn(s.files[0].name,str(snap))
        self.assertEqual(snap["batches"]["0"],snap["transfer"])
        original=s.c.desktop_files(snap["transfer"])
        self.assertEqual(original["entries"],tuple((i,p.name) for i,p in enumerate(s.files[:3],1)))
        for numbers in ((),(0,),(4,),(True,)):
            with self.assertRaises(Notice):
                s.c.desktop_update_files(original,numbers)
        s.c.desktop_update_files(original,(2,))
        with self.assertRaises(Notice):
            s.c.desktop_update_files(original,(1,))
        s.c.tick()
        self.assertEqual(s.sent_files(),s.files[1:2])
        with self.assertRaises(Notice):
            s.c.desktop_update_files(original)
        current=s.c.desktop_files(snap["transfer"])
        self.assertEqual([n for n,_ in current["entries"]],[1,3])
        s.c.choose_directory(str(s.t.project))
        with self.assertRaises(Notice):
            s.c.desktop_update_files(current,(1,3))
        old=s.c.desktop_files(snap["transfer"])
        self.assertFalse(old["current"])
        s.c.desktop_update_files(old)
        s.c.tick()
        self.assertFalse(s.c.journal.by_state("outbox"))
        self.assertEqual(s.sent_files(),s.files[1:2])

    @skipUnless(os.environ.get("WXCODEX_TRAY_INTEGRATION")=="1","requires Windows desktop")
    def test_attachment_controls_at_minimum_size_in_both_themes(self):
        import desktop
        import tkinter as tk
        def controls(parent):
            for child in parent.winfo_children():
                yield child
                yield from controls(child)
        for dark in (False,True):
            with self.subTest(dark=dark),patch("desktop.system_dark",return_value=dark):
                s=self.interrupted()
                root=tk.Tk()
                root.withdraw()
                try:
                    window=Mock(root=root,chat=s.c,bound=True,count=4,last_poll=time.time(),u=round)
                    window.hub.details.return_value={}
                    ui=desktop.Workbench(window)
                    root.geometry("762x491+-5000+0")
                    root.attributes("-alpha",0)
                    root.deiconify()
                    root.update()
                    self.assertEqual(ui.stop.text,"查看附件")
                    self.assertTrue(ui.stop.enabled)
                    self.assertGreaterEqual(ui.open_chat.winfo_width(),ui.open_chat.winfo_reqwidth())
                    root.withdraw()
                    ui.stop.invoke()
                    top=root.grab_current()
                    options=[b for b in controls(top) if isinstance(b,tk.Checkbutton)]
                    self.assertEqual(len(options),3)
                    button=next(b for b in controls(top) if isinstance(b,desktop.Button) and b.text=="补发所选")
                    self.assertFalse(button.enabled)
                    options[1].invoke()
                    self.assertTrue(button.enabled)
                    button.invoke()
                    s.c.tick()
                    self.assertEqual(s.sent_files(),s.files[1:2])
                    ui.refresh()
                    ui.show_tab(1)
                    ui.table.selection_set("0")
                    ui.row_action()
                    top=root.grab_current()
                    next(b for b in controls(top) if isinstance(b,desktop.Button) and b.text=="停止发送").invoke()
                    self.assertNotIn("暂停",ui.run.cget("text"))
                    self.assertEqual(ui.stop.text,"停止任务")
                    self.assertFalse(s.c.journal.by_state("outbox"))
                finally:
                    root.destroy()
