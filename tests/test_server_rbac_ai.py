#!/usr/bin/env python3
"""구독형 AI ERP MVP 자동화 테스트 (RBAC · 감사 로그 · 한도 · 증빙 OCR · 사전 점검 · 할 일 추출)."""
import base64
import http.cookiejar
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import ai_service
import server


class HttpClient:
    def __init__(self, base_url):
        self.base_url = base_url
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def request(self, method, path, data=None, headers=None):
        req_headers = dict(headers or {})
        body = None
        if isinstance(data, (dict, list)):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json; charset=utf-8")
        elif isinstance(data, str):
            body = data.encode("utf-8")
        elif isinstance(data, bytes):
            body = data
        req = urllib.request.Request(self.base_url + path, data=body, headers=req_headers, method=method)
        try:
            with self.opener.open(req, timeout=10) as res:
                raw = res.read()
                ctype = res.headers.get("Content-Type", "")
                parsed = json.loads(raw.decode("utf-8")) if "json" in ctype else raw
                return res.status, parsed, res.headers
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            ctype = exc.headers.get("Content-Type", "")
            try:
                parsed = json.loads(raw.decode("utf-8")) if "json" in ctype else raw.decode("utf-8", "replace")
            except ValueError:
                parsed = raw.decode("utf-8", "replace")
            return exc.code, parsed, exc.headers


class AiServiceUnitTests(unittest.TestCase):
    def test_mask_pii(self):
        src = "홍길동 010-1234-5678 test@example.com 900101-1234567 계좌 110-123-456789"
        masked = ai_service.mask_pii(src)
        self.assertNotIn("010-1234-5678", masked)
        self.assertNotIn("test@example.com", masked)
        self.assertNotIn("900101-1234567", masked)
        self.assertNotIn("110-123-456789", masked)

    def test_mock_ocr_parses_korean_tax_invoice_text(self):
        sample = (
            "전자세금계산서\n"
            "공급자: (주)한빛디자인\n"
            "사업자등록번호: 120-86-54321\n"
            "작성일자: 2026-12-10\n"
            "품목: 웹 디자인 외주 용역\n"
            "공급가액: 1,000,000원\n"
            "부가세: 100,000원\n"
            "합계금액: 1,100,000원\n"
        ).encode("utf-8")
        extractor = ai_service.MockDocumentExtractor()
        draft = extractor.extract("tax_invoice_hanbit.txt", sample, "text/plain", scope="receipt")
        self.assertTrue(draft["isMock"])
        self.assertEqual(draft["provider"], "mock")
        self.assertEqual(draft["bizNo"], "1208654321")
        self.assertEqual(draft["date"], "2026-12-10")
        self.assertEqual(draft["amount"], 1100000)
        self.assertEqual(draft["supplyAmount"], 1000000)
        self.assertEqual(draft["vatAmount"], 100000)
        self.assertEqual(draft["evidence"], "tax_invoice")
        self.assertEqual(draft["category"], "outsourcing")
        self.assertEqual(draft["voucherKind"], "purchase")
        self.assertEqual(draft["account"], "외주용역비")
        self.assertIn("한빛디자인", draft["partner"])

    def test_extract_todo_adjusts_holiday_and_weekend(self):
        holidays = [{"date": "2026-12-25", "name": "성탄절"}]
        draft = ai_service.extract_todo_draft(
            text="안녕하세요, 2026-12-25까지 김철수 전표 검수 긴급 부탁드립니다",
            active_members=[{"name": "김철수"}, {"name": "이영희"}],
            holiday_days=holidays,
            today_str="2026-12-22",
            requester="대표",
        )
        self.assertEqual(draft["dueDate"], "2026-12-24")
        self.assertEqual(draft["type"], "urgent")
        self.assertEqual(draft["assignee"], "김철수")
        self.assertIn("성탄절", draft["holidayNote"])

    def test_precheck_respects_cost_access_isolation(self):
        receipts = [
            {"id": "v1", "no": "JV-2026-0001", "date": "2026-12-10", "kind": "purchase", "account": "외주용역비", "partner": "(주)한빛", "amount": 500000, "status": "pending"},
            {"id": "v2", "no": "JV-2026-0002", "date": "2026-12-12", "kind": "purchase", "account": "외주용역비", "partner": "(주)한빛", "amount": 500000, "status": "approved"},
        ]
        cost_data = {
            "expenses": [
                {"id": "e1", "date": "2026-12-10", "item": "시크릿 경비", "vendor": "대표사비", "amount": 900000, "method": "personal", "settled": False, "evidence": "none"}
            ]
        }
        member_res = ai_service.run_precheck(receipts=receipts, cost_data=cost_data, can_access_cost=False, scope="all")
        self.assertTrue(any(a["code"] == "duplicate" for a in member_res["alerts"]))
        self.assertFalse(any(a["targetType"] == "expense" for a in member_res["alerts"]))
        self.assertNotIn("unsettledPersonalCount", member_res["summary"])

        admin_res = ai_service.run_precheck(receipts=receipts, cost_data=cost_data, can_access_cost=True, scope="all")
        self.assertTrue(any(a["targetType"] == "expense" and a["code"] == "missing_evidence" for a in admin_res["alerts"]))
        self.assertEqual(admin_res["summary"]["unsettledPersonalCount"], 1)


class ServerRbacAndAiIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="gw_test_")
        self._orig_paths = (
            server.DATA_DIR, server.DB_PATH, server.DATA_GO_KR_KEY_FILE,
            server.HOLIDAY_DIR, server.ATTACHMENTS_DIR, server.LEGACY_JSON, server.BACKUP_DIR,
        )
        server.DATA_DIR = self.tmpdir
        server.DB_PATH = os.path.join(self.tmpdir, "groupware.db")
        server.DATA_GO_KR_KEY_FILE = os.path.join(self.tmpdir, "data-go-kr.key")
        server.HOLIDAY_DIR = os.path.join(self.tmpdir, "holidays")
        server.ATTACHMENTS_DIR = os.path.join(self.tmpdir, "attachments")
        server.LEGACY_JSON = os.path.join(self.tmpdir, "store.json")
        server.BACKUP_DIR = os.path.join(self.tmpdir, "backups")
        server.fails.clear()
        server.signup_hits.clear()
        server.reset_hits.clear()
        server.biz_hits.clear()
        server.init_db()

        # 테스트용 마스터 · 관리자 · 일반 회원 시드
        members = [
            {"id": "m-master", "name": "대표마스터", "title": "대표", "role": "master", "active": True},
            {"id": "m-admin", "name": "김관리", "title": "팀장", "role": "admin", "active": True},
            {"id": "m-member", "name": "이사원", "title": "사원", "role": "member", "active": True},
        ]
        server.put_entry("ai-groupware-members", {"v": 1, "value": json.dumps(members, ensure_ascii=False)})
        server.set_user("m-master", "master1", "MasterPass123!")
        server.set_user("m-admin", "admin1", "AdminPass123!")
        server.set_user("m-member", "member1", "MemberPass123!")

        cost_seed = {
            "settings": {"capital": 100000000, "startDate": "2026-01-01", "budgets": {}},
            "expenses": [
                {"id": "exp-1", "date": "2026-12-10", "amount": 50000, "item": "간이영수증 식대", "category": "welfare", "vendor": "식당A", "method": "personal", "settled": False, "evidence": "simple", "kind": "op"},
                {"id": "exp-2", "date": "2026-12-11", "amount": 200000, "item": "증빙 미수취 장비", "category": "equipment", "vendor": "업체B", "method": "corp_card", "settled": False, "evidence": "none", "kind": "once"},
            ],
            "recurring": [], "funding": [], "plan": {"months": 12, "reservePct": 10, "insurancePct": 10, "items": []},
        }
        receipts_seed = [
            {"id": "v1", "no": "JV-2026-0001", "date": "2026-12-01", "kind": "purchase", "account": "외주용역비", "partner": "(주)한빛디자인", "summary": "디자인 1차", "amount": 1000000, "status": "approved", "writer": "김관리", "memo": ""},
            {"id": "v2", "no": "JV-2026-0002", "date": "2026-12-05", "kind": "purchase", "account": "외주용역비", "partner": "(주)한빛디자인", "summary": "디자인 2차", "amount": 1000000, "status": "pending", "writer": "이사원", "memo": ""},
            {"id": "v3", "no": "JV-2026-0003", "date": "2026-12-08", "kind": "general", "account": "소모품비", "partner": "폐업상사", "bizNo": "1112233333", "bizStatus": "03", "bizStatusName": "폐업자", "summary": "소모품", "amount": 120000, "status": "pending", "writer": "김관리", "memo": ""},
        ]
        projects_seed = [
            {"id": "p1", "no": "PJ-2026-0001", "partner": "(주)대한상사", "name": "ERP 구축", "amount": 15000000, "status": "billing", "progress": 100, "orderDate": "2026-11-01", "dueDate": "2026-12-20", "manager": "이사원"},
        ]
        server.put_entry("ai-groupware-cost-v1", {"v": 1, "value": json.dumps(cost_seed, ensure_ascii=False)})
        server.put_entry("ai-groupware-receipts", {"v": 1, "value": json.dumps(receipts_seed, ensure_ascii=False)})
        server.put_entry("ai-groupware-projects", {"v": 1, "value": json.dumps(projects_seed, ensure_ascii=False)})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        port = self.httpd.server_address[1]
        self.base_url = "http://127.0.0.1:%d" % port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

        self.master = HttpClient(self.base_url)
        self.admin = HttpClient(self.base_url)
        self.member = HttpClient(self.base_url)
        self.assertEqual(self.master.request("POST", "/api/login", {"username": "master1", "password": "MasterPass123!"})[0], 200)
        self.assertEqual(self.admin.request("POST", "/api/login", {"username": "admin1", "password": "AdminPass123!"})[0], 200)
        self.assertEqual(self.member.request("POST", "/api/login", {"username": "member1", "password": "MemberPass123!"})[0], 200)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        (
            server.DATA_DIR, server.DB_PATH, server.DATA_GO_KR_KEY_FILE,
            server.HOLIDAY_DIR, server.ATTACHMENTS_DIR, server.LEGACY_JSON, server.BACKUP_DIR,
        ) = self._orig_paths
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_server_rbac_blocks_cost_for_member_and_allows_admin(self):
        status, store_m, _ = self.member.request("GET", "/api/store")
        self.assertEqual(status, 200)
        self.assertNotIn("ai-groupware-cost-v1", store_m)
        self.assertIn("ai-groupware-receipts", store_m)

        status, store_a, _ = self.admin.request("GET", "/api/store")
        self.assertEqual(status, 200)
        self.assertIn("ai-groupware-cost-v1", store_a)

        # 일반 회원이 cost-v1 쓰기·삭제 시도 → 403
        st_put, _, _ = self.member.request("PUT", "/api/store/ai-groupware-cost-v1", "{}")
        self.assertEqual(st_put, 403)
        st_del, _, _ = self.member.request("DELETE", "/api/store/ai-groupware-cost-v1")
        self.assertEqual(st_del, 403)

    def test_server_rbac_receipt_approval_and_project_deletion(self):
        _, store_m, _ = self.member.request("GET", "/api/store")
        receipts = json.loads(store_m["ai-groupware-receipts"]["value"])

        # 1) 일반 회원이 본인 pending 전표를 approved로 변경 시도 → 403
        tampered = json.loads(json.dumps(receipts))
        tampered[1]["status"] = "approved"
        st, _, _ = self.member.request("PUT", "/api/store/ai-groupware-receipts", json.dumps(tampered, ensure_ascii=False))
        self.assertEqual(st, 403)

        # 2) 일반 회원이 신규 전표를 approved로 직접 등록 시도 → 403
        tampered_new = json.loads(json.dumps(receipts))
        tampered_new.append({"id": "v99", "no": "JV-2026-0099", "date": "2026-12-20", "kind": "general", "summary": "임의승인", "amount": 10000, "status": "approved", "writer": "이사원"})
        st, _, _ = self.member.request("PUT", "/api/store/ai-groupware-receipts", json.dumps(tampered_new, ensure_ascii=False))
        self.assertEqual(st, 403)

        # 3) 일반 회원이 타인 전표 삭제 시도 → 403
        tampered_del = [v for v in receipts if v["id"] != "v3"]
        st, _, _ = self.member.request("PUT", "/api/store/ai-groupware-receipts", json.dumps(tampered_del, ensure_ascii=False))
        self.assertEqual(st, 403)

        # 4) 일반 회원이 본인 신규 pending 전표 등록 → 200 허용
        valid_new = json.loads(json.dumps(receipts))
        valid_new.append({"id": "v10", "no": "JV-2026-0010", "date": "2026-12-20", "kind": "general", "summary": "정상등록", "amount": 25000, "status": "pending", "writer": "이사원", "linkedProjectId": "p1"})
        st, _, _ = self.member.request("PUT", "/api/store/ai-groupware-receipts", json.dumps(valid_new, ensure_ascii=False))
        self.assertEqual(st, 200)

        # 5) 관리자가 전표 승인 → 200 허용
        valid_new[1]["status"] = "approved"
        st, _, _ = self.admin.request("PUT", "/api/store/ai-groupware-receipts", json.dumps(valid_new, ensure_ascii=False))
        self.assertEqual(st, 200)

        # 6) 일반 회원이 프로젝트 삭제 시도 → 403
        st_pj_del, _, _ = self.member.request("PUT", "/api/store/ai-groupware-projects", "[]")
        self.assertEqual(st_pj_del, 403)

    def test_static_security_blocks_python_and_docs(self):
        for blocked_path in ("/server.py", "/ai_service.py", "/tests/test_server_rbac_ai.py", "/docs/prd/subscription-ai-erp-mvp-prd.md"):
            st, _, _ = self.master.request("GET", blocked_path)
            self.assertEqual(st, 404, "Expected 404 for " + blocked_path)

    def test_attachment_rbac_and_ocr_draft_audit_confirm_and_quota(self):
        # 1) 관리자가 cost 범위 증빙 업로드 → 일반 회원은 다운로드 403, 관리자는 200
        receipt_txt = "세금계산서\n상호: (주)테크솔루션\n사업자등록번호: 211-87-12345\n작성일자: 2026-12-18\n품목: 노트북 구매\n합계금액: 2,200,000원\n".encode("utf-8")
        b64 = base64.b64encode(receipt_txt).decode("ascii")
        st, ocr_res, _ = self.admin.request("POST", "/api/ai/ocr-draft", {
            "scope": "cost", "filename": "laptop_invoice.txt", "contentType": "text/plain", "dataBase64": b64,
        })
        self.assertEqual(st, 200)
        self.assertTrue(ocr_res["isMock"])
        self.assertEqual(ocr_res["draft"]["amount"], 2200000)
        self.assertEqual(ocr_res["draft"]["category"], "equipment")
        att_id = ocr_res["attachmentId"]
        run_id = ocr_res["aiRunId"]

        st_m_att, _, _ = self.member.request("GET", "/api/attachments/" + att_id)
        self.assertEqual(st_m_att, 403)
        st_a_att, raw_bytes, _ = self.admin.request("GET", "/api/attachments/" + att_id)
        self.assertEqual(st_a_att, 200)
        self.assertEqual(raw_bytes, receipt_txt)

        # 2) 사람 확인 후 감사 로그 확정 (금액 수정 시 edited_accepted 기록)
        st_conf, conf_res, _ = self.admin.request("POST", "/api/ai/audit/" + run_id + "/confirm", {
            "targetType": "expense", "targetId": "exp-new",
            "finalData": {"date": "2026-12-18", "amount": 2250000, "vendor": "(주)테크솔루션"},
        })
        self.assertEqual(st_conf, 200)
        self.assertTrue(conf_res["humanVerified"])
        self.assertEqual(conf_res["status"], "edited_accepted")
        self.assertIn("amount", conf_res["editedFields"])

        # 3) 일반 회원은 감사 로그 열람·구독 정책 변경 불가(403), 마스터/관리자는 열람 가능
        self.assertEqual(self.member.request("GET", "/api/ai/audit")[0], 403)
        self.assertEqual(self.admin.request("POST", "/api/ai/settings", {"plan": "growth"})[0], 403)
        st_aud, aud_data, _ = self.master.request("GET", "/api/ai/audit")
        self.assertEqual(st_aud, 200)
        self.assertEqual(aud_data["stats"]["verifiedCount"], 1)
        self.assertEqual(len(aud_data["logs"]), 1)
        log_item = aud_data["logs"][0]
        self.assertEqual(log_item["verifiedByName"], "김관리")
        self.assertEqual(log_item["suggestedData"]["amount"], 2200000)
        self.assertEqual(log_item["finalData"]["amount"], 2250000)
        self.assertIn("amount", log_item["editedFields"])

        # 4) 마스터가 한도를 1회로 낮추면 다음 OCR 호출은 429 한도 초과 차단
        st_set, _, _ = self.master.request("POST", "/api/ai/settings", {"plan": "free", "monthlyLimit": 1})
        self.assertEqual(st_set, 200)
        st_429, err_429, _ = self.member.request("POST", "/api/ai/ocr-draft", {
            "scope": "receipt", "filename": "second.txt", "contentType": "text/plain", "dataBase64": b64,
        })
        self.assertEqual(st_429, 429)
        self.assertIn("한도", err_429["error"])

    def test_precheck_and_todo_extract_endpoints(self):
        # 1) 일반 회원 precheck: 전표 중복/휴폐업 경고는 보이지만 cost 경비 경고는 미포함
        st_m, res_m, _ = self.member.request("POST", "/api/ai/precheck", {"scope": "all"})
        self.assertEqual(st_m, 200)
        self.assertEqual(res_m["checkedScopes"], ["receipt"])
        codes_m = {a["code"] for a in res_m["alerts"]}
        self.assertIn("duplicate", codes_m)
        self.assertIn("closed_partner", codes_m)
        self.assertNotIn("unsettled_personal", codes_m)

        # 일반 회원이 scope=cost 직접 요청 시 403
        self.assertEqual(self.member.request("POST", "/api/ai/precheck", {"scope": "cost"})[0], 403)

        # 2) 관리자 precheck: cost 미수취/간이영수증/미정산까지 모두 탐지
        st_a, res_a, _ = self.admin.request("POST", "/api/ai/precheck", {"scope": "all"})
        self.assertEqual(st_a, 200)
        self.assertEqual(set(res_a["checkedScopes"]), {"receipt", "cost"})
        codes_a = {a["code"] for a in res_a["alerts"]}
        self.assertIn("weak_evidence", codes_a)
        self.assertIn("missing_evidence", codes_a)
        self.assertIn("unsettled_personal", codes_a)

        # 3) 할 일 추출 엔드포인트
        st_t, res_t, _ = self.member.request("POST", "/api/ai/extract-todo", {
            "text": "이번 주 금요일까지 김관리 전표 검토 부탁드립니다",
            "today": "2026-12-22",
            "requester": "이사원",
        })
        self.assertEqual(st_t, 200)
        self.assertEqual(res_t["draft"]["assignee"], "김관리")
        self.assertTrue(res_t["aiRunId"].startswith("airun-"))

    def test_dynamic_menu_permissions_binary_ocr_and_amount_spike(self):
        # 1) 동적 메뉴 권한 변경(마스터가 일반 회원에게 receipt 접근 회수) → 즉시 서버 반영
        st_perm, _, _ = self.master.request(
            "PUT",
            "/api/store/ai-groupware-menu-permissions",
            json.dumps({"cost": ["master", "admin"], "receipt": ["master", "admin"]}, ensure_ascii=False),
        )
        self.assertEqual(st_perm, 200)
        st_s, store_m, _ = self.member.request("GET", "/api/store")
        self.assertEqual(st_s, 200)
        self.assertNotIn("ai-groupware-receipts", store_m)
        self.assertEqual(self.member.request("POST", "/api/ai/precheck", {"scope": "receipt"})[0], 403)

        # 2) 미지원 확장자(.html) 첨부 차단(400) 및 바이너리 이미지 Mock OCR 동작 확인
        bad_b64 = base64.b64encode(b"<script>alert(1)</script>").decode("ascii")
        self.assertEqual(
            self.admin.request("POST", "/api/attachments", {"scope": "receipt", "filename": "evil.html", "contentType": "text/html", "dataBase64": bad_b64})[0],
            400,
        )
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        st_img, res_img, _ = self.admin.request("POST", "/api/ai/ocr-draft", {
            "scope": "receipt", "filename": "coffee_receipt.png", "contentType": "image/png",
            "dataBase64": base64.b64encode(png_bytes).decode("ascii"),
        })
        self.assertEqual(st_img, 200)
        self.assertTrue(res_img["isMock"])
        self.assertGreater(res_img["draft"]["amount"], 0)

        # 3) 이상 금액 급증(>= 2.5배) 탐지
        spike_res = ai_service.run_precheck(
            receipts=[
                {"id": "s1", "no": "JV-2026-0101", "date": "2026-10-01", "kind": "general", "account": "복리후생비", "partner": "본죽", "amount": 100000, "status": "approved"},
                {"id": "s2", "no": "JV-2026-0102", "date": "2026-11-01", "kind": "general", "account": "복리후생비", "partner": "본죽", "amount": 120000, "status": "approved"},
                {"id": "s3", "no": "JV-2026-0103", "date": "2026-12-01", "kind": "general", "account": "복리후생비", "partner": "본죽", "amount": 500000, "status": "pending"},
            ],
            can_access_cost=False,
            scope="receipt",
        )
        self.assertTrue(any(a["code"] == "amount_spike" and a["targetId"] == "s3" for a in spike_res["alerts"]))


if __name__ == "__main__":
    unittest.main()
