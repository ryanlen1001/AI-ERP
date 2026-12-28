#!/usr/bin/env python3
"""AI ERP MVP 서비스 레이어 (표준 라이브러리 전용).

- 교체 가능한 문서 OCR/초안 추출 인터페이스(BaseDocumentExtractor)와 Mock/OpenAI 호환 구현
- PII 마스킹(mask_pii)
- 전표·지출 이상/누락 사전 점검 엔진(run_precheck, 100% 권고 전용·자동 승인/반려 금지)
- 팀 메시지/업무 요청 → 할 일 초안 추출(extract_todo_draft, 공휴일 영업일 보정 포함)
"""
import base64
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from datetime import date, timedelta

# ---------- PII 마스킹 ----------
RRN_RE = re.compile(r"\b\d{6}-[1-4]\d{6}\b")
PHONE_RE = re.compile(r"\b01[016789]-?\d{3,4}-?\d{4}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
ACCOUNT_RE = re.compile(r"\b\d{3,4}-\d{2,6}-\d{4,7}\b")


def mask_pii(text):
    """외부 LLM 전송 및 감사 로그 저장 전 민감 개인정보 패턴을 마스킹한다."""
    if not text:
        return ""
    out = str(text)
    out = RRN_RE.sub("******-*******", out)
    out = PHONE_RE.sub("010-****-****", out)
    out = EMAIL_RE.sub("***@***.***", out)
    out = ACCOUNT_RE.sub("***-****-****", out)
    return out


# ---------- 분류 · 계정과목 매핑 ----------
VALID_COST_CATEGORIES = {
    "payroll", "rent", "equipment", "facility", "software",
    "marketing", "outsourcing", "professional", "travel",
    "welfare", "entertainment", "utility", "etc",
}
VALID_EVIDENCES = {"tax_invoice", "card", "cash_receipt", "simple", "none"}
VALID_COST_KINDS = {"op", "once", "deposit"}
VALID_VOUCHER_KINDS = {"sales", "purchase", "general"}
VOUCHER_ACCOUNTS = {
    "sales": ["상품매출", "용역매출", "기타매출"],
    "purchase": ["상품매입", "원재료비", "외주용역비"],
    "general": ["복리후생비", "여비교통비", "소모품비", "지급수수료", "통신비", "임차료", "광고선전비", "접대비", "기타"],
}

CATEGORY_TO_VOUCHER = {
    "payroll": ("general", "기타"),
    "rent": ("general", "임차료"),
    "equipment": ("purchase", "상품매입"),
    "facility": ("purchase", "상품매입"),
    "software": ("general", "지급수수료"),
    "marketing": ("general", "광고선전비"),
    "outsourcing": ("purchase", "외주용역비"),
    "professional": ("general", "지급수수료"),
    "travel": ("general", "여비교통비"),
    "welfare": ("general", "복리후생비"),
    "entertainment": ("general", "접대비"),
    "utility": ("general", "통신비"),
    "etc": ("general", "소모품비"),
}

KEYWORD_RULES = [
    (("노트북", "모니터", "장비", "비품", "맥북", "키보드", "마우스", "다나와", "애플", "컴퓨터"), "equipment", "once", "purchase", "상품매입"),
    (("인테리어", "시공", "공사", "간판", "시설"), "facility", "once", "purchase", "상품매입"),
    (("외주", "디자인", "개발", "용역", "프리랜서", "컨설팅", "제작"), "outsourcing", "op", "purchase", "외주용역비"),
    (("점심", "식대", "식사", "커피", "카페", "스타벅스", "본죽", "배달", "간식", "식당", "도시락"), "welfare", "op", "general", "복리후생비"),
    (("택시", "카카오t", "카카오택시", "ktx", "철도", "항공", "주유", "주차", "출장", "교통"), "travel", "op", "general", "여비교통비"),
    (("임차", "월세", "관리비", "오피스", "공유오피스", "위워크", "패스트파이브", "보증금"), "rent", "op", "general", "임차료"),
    (("광고", "마케팅", "네이버", "메타", "구글애즈", "홍보", "배너"), "marketing", "op", "general", "광고선전비"),
    (("세무", "기장", "법무", "변호사", "회계법인", "세무법인", "수수료", "등기"), "professional", "op", "general", "지급수수료"),
    (("통신", "인터넷", "kt", "skt", "lgu", "전기", "수도", "가스", "공과금"), "utility", "op", "general", "통신비"),
    (("접대", "한정식", "고객사 식사", "미담", "선물"), "entertainment", "op", "general", "접대비"),
    (("aws", "클라우드", "구독", "노션", "슬랙", "피그마", "github", "openai", "소프트웨어", "라이선스", "saas"), "software", "op", "general", "지급수수료"),
    (("사무용품", "오피스디포", "문구", "소모품", "복사용지", "토너"), "etc", "op", "general", "소모품비"),
]

BIZ_DASH_RE = re.compile(r"\b(\d{3})-(\d{2})-(\d{5})\b")
BIZ_PLAIN_RE = re.compile(r"(?:사업자(?:등록)?번호|등록번호)\s*[:：]?\s*(\d{3})-?(\d{2})-?(\d{5})")
DATE_FULL_RE = re.compile(r"(20\d{2})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})")
AMOUNT_LABELED_RE = re.compile(
    r"(?:합계(?:금액)?|총\s*(?:금액|합계|결제금액)|결제\s*금액|청구\s*금액|거래\s*금액|금액)\s*[:：]?\s*(?:₩|KRW|원)?\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{4,11})\s*원?"
)
SUPPLY_RE = re.compile(r"(?:공급\s*가액|공급가)\s*[:：]?\s*(?:₩|원)?\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{3,11})")
VAT_RE = re.compile(r"(?:부가\s*가치세|부가세|세액|VAT)\s*[:：]?\s*(?:₩|원)?\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{2,10})")
PARTNER_LABELED_RE = re.compile(r"(?:상호|거래처|가맹점(?:명)?|공급자|판매처)\s*[:：]?\s*([^\n\r|,]{2,30})")
CORP_RE = re.compile(r"((?:\(주\)|㈜|주식회사\s*)[가-힣A-Za-z0-9·&\s]{1,20})")
ITEM_LABELED_RE = re.compile(r"(?:품목|내역|적요|상품명|내용)\s*[:：]?\s*([^\n\r]{2,50})")


def classify_text(text):
    lower = (text or "").lower()
    if "보증금" in lower:
        return "rent", "deposit", "general", "임차료", 0.86
    for keywords, cat, kind, vkind, account in KEYWORD_RULES:
        if any(k in lower for k in keywords):
            return cat, kind, vkind, account, 0.88
    return "etc", "op", "general", "기타", 0.68


def detect_evidence(text, filename=""):
    combined = ((text or "") + " " + (filename or "")).lower()
    if "세금계산서" in combined or "tax_invoice" in combined or "tax-invoice" in combined:
        return "tax_invoice", 0.94
    if "현금영수증" in combined or "cash_receipt" in combined:
        return "cash_receipt", 0.91
    if "간이영수증" in combined or "간이" in combined:
        return "simple", 0.85
    if "카드" in combined or "영수증" in combined or "receipt" in combined or filename.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        return "card", 0.84
    if filename.lower().endswith(".pdf"):
        return "tax_invoice", 0.78
    return "card", 0.72


def decode_best_text(content_bytes):
    if not content_bytes:
        return ""
    for enc in ("utf-8", "cp949", "euc-kr"):
        try:
            text = content_bytes.decode(enc)
            printable = sum(1 for ch in text[:500] if ch.isprintable() or ch in "\n\r\t")
            if printable >= max(1, int(len(text[:500]) * 0.7)):
                return text[:8000]
        except UnicodeDecodeError:
            continue
    # PDF 등 바이너리에서 UTF-8/ASCII 텍스트 조각만 보조 추출
    ascii_chunks = re.findall(rb"[ -~]{4,}", content_bytes[:32768])
    return " ".join(c.decode("ascii", "ignore") for c in ascii_chunks[:80])


def parse_krw(token):
    digits = re.sub(r"\D", "", str(token or ""))
    return int(digits) if digits else 0


def safe_iso_date(y, m, d):
    try:
        return date(int(y), int(m), int(d)).isoformat()
    except ValueError:
        return ""


class BaseDocumentExtractor:
    """교체 가능한 증빙 OCR/구조화 추출 인터페이스."""

    provider_name = "mock"

    def extract(self, filename, content_bytes, content_type, scope="receipt"):
        raise NotImplementedError


class MockDocumentExtractor(BaseDocumentExtractor):
    """외부 API 키가 없을 때 동작하는 결정론적 한국어 영수증·세금계산서 파서 + 시뮬레이션 추출기."""

    provider_name = "mock"

    def extract(self, filename, content_bytes, content_type, scope="receipt"):
        raw_text = decode_best_text(content_bytes)
        clean_name = os.path.splitext(os.path.basename(filename or "receipt"))[0]
        combined = (raw_text + "\n" + clean_name).strip()
        today_str = date.today().isoformat()

        # 1) 사업자등록번호 추출
        biz_no = ""
        biz_conf = 0.0
        m = BIZ_PLAIN_RE.search(combined) or BIZ_DASH_RE.search(combined)
        if m:
            biz_no = "".join(m.groups())
            biz_conf = 0.96

        # 2) 날짜 추출
        doc_date = ""
        date_conf = 0.70
        dm = DATE_FULL_RE.search(combined)
        if dm:
            doc_date = safe_iso_date(dm.group(1), dm.group(2), dm.group(3))
            if doc_date:
                date_conf = 0.94
        if not doc_date:
            doc_date = today_str

        # 3) 금액(합계/공급가/부가세) 추출
        amount = 0
        supply_amount = 0
        vat_amount = 0
        amount_conf = 0.65

        sm = SUPPLY_RE.search(combined)
        vm = VAT_RE.search(combined)
        if sm:
            supply_amount = parse_krw(sm.group(1))
        if vm:
            vat_amount = parse_krw(vm.group(1))
        am = AMOUNT_LABELED_RE.search(combined)
        if am:
            amount = parse_krw(am.group(1))
            amount_conf = 0.95
        elif supply_amount and vat_amount:
            amount = supply_amount + vat_amount
            amount_conf = 0.92
        else:
            # 콤마가 있는 금액 패턴 중 가장 합리적인 금액 선택
            nums = [parse_krw(x) for x in re.findall(r"\b[0-9]{1,3}(?:,[0-9]{3})+\b", combined)]
            nums = [n for n in nums if 1000 <= n <= 500_000_000]
            if nums:
                amount = max(nums)
                amount_conf = 0.84

        # 4) 거래처명 추출
        partner = ""
        partner_conf = 0.68
        pm = PARTNER_LABELED_RE.search(raw_text)
        if pm:
            partner = pm.group(1).strip(" :：-")
            partner_conf = 0.91
        else:
            cm = CORP_RE.search(combined)
            if cm:
                partner = cm.group(1).strip()
                partner_conf = 0.87

        # 5) 품목/적요 추출
        summary = ""
        summary_conf = 0.72
        im = ITEM_LABELED_RE.search(raw_text)
        if im:
            summary = im.group(1).strip(" :：-")[:60]
            summary_conf = 0.89

        # 6) 바이너리 이미지 등 텍스트가 거의 없을 때 결정론적 Mock 보완
        parsed_from_text = bool(am or pm or dm or biz_no)
        if not parsed_from_text:
            digest = int(hashlib.sha256((filename or "file").encode("utf-8") + (content_bytes[:512] or b"")).hexdigest()[:8], 16)
            samples = [
                ("(주)오피스디포코리아", "2118712345", "사무용품 구입", 165000, "etc", "op", "general", "소모품비", "card"),
                ("(주)한빛디자인", "1208654321", "디자인 외주 용역", 1100000, "outsourcing", "op", "purchase", "외주용역비", "tax_invoice"),
                ("스타벅스 강남역점", "2018121515", "팀 미팅 커피·식대", 44000, "welfare", "op", "general", "복리후생비", "card"),
                ("카카오모빌리티", "2118899001", "고객사 미팅 택시비", 28500, "travel", "op", "general", "여비교통비", "card"),
            ]
            # 파일명에 키워드가 있으면 분류를 우선 반영
            cat_guess, kind_guess, vkind_guess, acc_guess, _ = classify_text(clean_name)
            pick = samples[digest % len(samples)]
            if not partner:
                partner = clean_name[:24] if re.search(r"[가-힣A-Za-z]{2,}", clean_name) and not re.match(r"^(img|dsc|photo|receipt|scan|file)", clean_name.lower()) else pick[0]
            if not biz_no:
                biz_no = pick[1]
            if not amount:
                amount = pick[3]
            if not summary:
                summary = (clean_name[:35] + " 증빙") if partner != pick[0] else pick[2]
            if cat_guess != "etc":
                category, cost_kind, voucher_kind, account, cat_conf = cat_guess, kind_guess, vkind_guess, acc_guess, 0.80
            else:
                category, cost_kind, voucher_kind, account, cat_conf = pick[4], pick[5], pick[6], pick[7], 0.74
            evidence, ev_conf = detect_evidence(combined, filename)
            if evidence == "card" and pick[8] == "tax_invoice" and filename.lower().endswith(".pdf"):
                evidence = "tax_invoice"
            date_conf = 0.72
            amount_conf = 0.74
            partner_conf = 0.73
            biz_conf = 0.70
            summary_conf = 0.72
        else:
            category, cost_kind, voucher_kind, account, cat_conf = classify_text(combined)
            evidence, ev_conf = detect_evidence(combined, filename)
            if not partner:
                partner = clean_name[:30] or "미확인 거래처"
            if not summary:
                summary = (partner + " " + account)[:60]
            if not amount:
                amount = 110000
                amount_conf = 0.55

        if amount and not supply_amount and not vat_amount:
            if evidence in ("tax_invoice", "card", "cash_receipt") and category != "entertainment" and cost_kind != "deposit":
                vat_amount = round(amount / 11)
                supply_amount = amount - vat_amount
            else:
                supply_amount = amount
                vat_amount = 0

        field_conf = {
            "date": round(date_conf, 2),
            "amount": round(amount_conf, 2),
            "partner": round(partner_conf, 2),
            "bizNo": round(biz_conf, 2),
            "summary": round(summary_conf, 2),
            "category": round(cat_conf, 2),
            "evidence": round(ev_conf, 2),
        }
        overall_conf = round(sum(field_conf.values()) / len(field_conf), 2)

        warnings = [
            "외부 OCR/LLM API 키가 설정되지 않아 로컬 Mock 추출기로 초안을 생성했습니다. 저장 전 금액·거래처를 꼭 확인하세요."
        ]
        low_fields = [k for k, v in field_conf.items() if v < 0.80]
        if low_fields:
            labels = {"date": "날짜", "amount": "금액", "partner": "거래처", "bizNo": "사업자번호", "summary": "적요", "category": "분류/계정", "evidence": "증빙유형"}
            warnings.append("확인이 필요한 항목: " + ", ".join(labels.get(k, k) for k in low_fields))

        return {
            "provider": self.provider_name,
            "isMock": True,
            "scope": scope,
            "date": doc_date,
            "amount": int(amount),
            "supplyAmount": int(supply_amount),
            "vatAmount": int(vat_amount),
            "partner": partner[:40],
            "bizNo": biz_no,
            "summary": summary[:60],
            "evidence": evidence if evidence in VALID_EVIDENCES else "card",
            "category": category if category in VALID_COST_CATEGORIES else "etc",
            "kind": cost_kind if cost_kind in VALID_COST_KINDS else "op",
            "voucherKind": voucher_kind if voucher_kind in VALID_VOUCHER_KINDS else "general",
            "account": account if account in VOUCHER_ACCOUNTS.get(voucher_kind, []) else VOUCHER_ACCOUNTS["general"][-1],
            "confidence": overall_conf,
            "fieldConfidence": field_conf,
            "warnings": warnings,
            "extractedTextPreview": mask_pii(raw_text[:200]),
        }


class OpenAICompatibleExtractor(BaseDocumentExtractor):
    """GW_AI_API_KEY가 설정되고 외부 AI 동의가 켜져 있을 때 호출하는 교체 가능 어댑터."""

    provider_name = "live"

    def __init__(self, api_key, base_url="", model=""):
        self.api_key = api_key
        self.base_url = (base_url or "https://api.openai.com/v1/chat/completions").strip()
        self.model = (model or "gpt-4o-mini").strip()

    def extract(self, filename, content_bytes, content_type, scope="receipt"):
        prompt = (
            "한국어 영수증 또는 세금계산서에서 ERP 초안 JSON만 반환하세요. "
            "키: date(YYYY-MM-DD), amount(정수 원), supplyAmount(정수), vatAmount(정수), "
            "partner(거래처명), bizNo(10자리 숫자 또는 빈문자열), summary(적요 40자 이내), "
            "evidence(tax_invoice|card|cash_receipt|simple|none), "
            "category(payroll|rent|equipment|facility|software|marketing|outsourcing|professional|travel|welfare|entertainment|utility|etc), "
            "kind(op|once|deposit), voucherKind(sales|purchase|general), account(계정과목), confidence(0~1)."
        )
        user_content = [{"type": "text", "text": prompt + " 파일명: " + mask_pii(filename)}]
        if content_type and content_type.startswith("image/"):
            b64 = base64.b64encode(content_bytes).decode("ascii")
            user_content.append({"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (content_type, b64)}})
        else:
            masked_text = mask_pii(decode_best_text(content_bytes)[:4000])
            user_content.append({"type": "text", "text": "문서 텍스트:\n" + masked_text})

        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "You extract structured Korean ERP accounting drafts in strict JSON."},
                {"role": "user", "content": user_content},
            ],
        }
        req = urllib.request.Request(
            self.base_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": "Bearer " + self.api_key,
                "Content-Type": "application/json; charset=utf-8",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as res:
            body = json.loads(res.read().decode("utf-8"))
        text = body["choices"][0]["message"]["content"]
        parsed = json.loads(text)

        voucher_kind = parsed.get("voucherKind") if parsed.get("voucherKind") in VALID_VOUCHER_KINDS else "general"
        account = parsed.get("account")
        if account not in VOUCHER_ACCOUNTS[voucher_kind]:
            account = VOUCHER_ACCOUNTS[voucher_kind][0]
        conf = float(parsed.get("confidence") or 0.85)
        return {
            "provider": self.provider_name,
            "isMock": False,
            "scope": scope,
            "date": str(parsed.get("date") or date.today().isoformat())[:10],
            "amount": max(0, parse_krw(parsed.get("amount"))),
            "supplyAmount": max(0, parse_krw(parsed.get("supplyAmount"))),
            "vatAmount": max(0, parse_krw(parsed.get("vatAmount"))),
            "partner": str(parsed.get("partner") or "")[:40],
            "bizNo": re.sub(r"\D", "", str(parsed.get("bizNo") or ""))[:10],
            "summary": str(parsed.get("summary") or "")[:60],
            "evidence": parsed.get("evidence") if parsed.get("evidence") in VALID_EVIDENCES else "card",
            "category": parsed.get("category") if parsed.get("category") in VALID_COST_CATEGORIES else "etc",
            "kind": parsed.get("kind") if parsed.get("kind") in VALID_COST_KINDS else "op",
            "voucherKind": voucher_kind,
            "account": account,
            "confidence": round(min(1.0, max(0.0, conf)), 2),
            "fieldConfidence": {"date": conf, "amount": conf, "partner": conf, "bizNo": conf, "summary": conf},
            "warnings": ["외부 AI가 추출한 초안입니다. 저장 전 모든 항목을 검토해 주세요."],
            "extractedTextPreview": "",
        }


def get_document_extractor(external_consent=False):
    """환경변수 GW_AI_API_KEY 및 마스터 동의 여부에 따라 Live 또는 Mock 추출기를 반환한다."""
    api_key = os.environ.get("GW_AI_API_KEY", "").strip()
    if api_key and external_consent:
        return OpenAICompatibleExtractor(
            api_key=api_key,
            base_url=os.environ.get("GW_AI_BASE_URL", ""),
            model=os.environ.get("GW_AI_MODEL", ""),
        )
    return MockDocumentExtractor()


# ---------- P0-2: 전표·지출 이상/누락 사전 점검 엔진 ----------
def _parse_date(iso):
    try:
        parts = str(iso or "").split("-")
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except (ValueError, IndexError):
        return None


def _norm_partner(name):
    return re.sub(r"[\s()㈜주식회사\-_]+", "", str(name or "")).lower()


def _near_amount(a, b):
    if a <= 0 or b <= 0:
        return False
    return abs(a - b) / max(a, b) <= 0.05


def _days_apart(d1, d2):
    p1, p2 = _parse_date(d1), _parse_date(d2)
    if not p1 or not p2:
        return 999
    return abs((p1 - p2).days)


def run_precheck(receipts=None, cost_data=None, can_access_cost=False, scope="all", draft=None):
    """전표·지출 이상/누락 사전 점검(100% 권고 전용).

    can_access_cost=False이면 cost_data를 절대 읽거나 결과에 포함하지 않는다.
    """
    receipts = list(receipts or [])
    expenses = list((cost_data or {}).get("expenses") or []) if can_access_cost else []
    alerts = []
    by_target = {}

    def add_alert(target_type, target_id, target_label, severity, code, title, reason, evidence_links, hint):
        item = {
            "id": "%s:%s:%s" % (code, target_type, target_id),
            "targetType": target_type,
            "targetId": target_id,
            "targetLabel": target_label,
            "severity": severity,
            "code": code,
            "title": title,
            "reason": reason,
            "evidenceLinks": evidence_links,
            "humanActionHint": hint,
        }
        alerts.append(item)
        key = "%s:%s" % (target_type, target_id)
        by_target.setdefault(key, []).append(item)

    # 1) 전표 점검
    if scope in ("all", "receipt"):
        active_v = [v for v in receipts if v.get("status") != "rejected"]
        # 계정/거래처별 과거 평균 계산용
        by_partner_amounts = {}
        by_account_amounts = {}
        for v in active_v:
            amt = int(v.get("amount") or 0)
            if amt <= 0:
                continue
            pk = _norm_partner(v.get("partner"))
            if pk:
                by_partner_amounts.setdefault(pk, []).append((v.get("id"), amt))
            ak = str(v.get("account") or "")
            if ak:
                by_account_amounts.setdefault(ak, []).append((v.get("id"), amt))

        for v in active_v:
            vid = str(v.get("id") or "")
            vno = str(v.get("no") or vid)
            amt = int(v.get("amount") or 0)
            pk = _norm_partner(v.get("partner"))
            biz = re.sub(r"\D", "", str(v.get("bizNo") or ""))

            # 1-a) 중복 의심
            dups = []
            for other in active_v:
                oid = str(other.get("id") or "")
                if oid == vid:
                    continue
                same_partner = (biz and biz == re.sub(r"\D", "", str(other.get("bizNo") or ""))) or (pk and pk == _norm_partner(other.get("partner")))
                if same_partner and _near_amount(amt, int(other.get("amount") or 0)) and _days_apart(v.get("date"), other.get("date")) <= 30:
                    dups.append(other)
            if dups:
                links = [{"type": "voucher", "id": d.get("id"), "label": d.get("no") or d.get("summary"), "href": "receipt/receipt.html?q=" + str(d.get("no") or "")} for d in dups[:3]]
                add_alert(
                    "voucher", vid, vno, "danger", "duplicate",
                    "중복 전표 의심",
                    "최근 30일 내 동일 거래처(%s)와 유사 금액(%s원)의 전표 %d건이 있습니다." % (v.get("partner") or "거래처", f"{amt:,}", len(dups)),
                    links,
                    "기존 전표와 중복 등록 여부 확인 후 승인·반려를 결정하세요.",
                )

            # 1-b) 이상 금액 급증
            peer_vals = [x for oid, x in by_partner_amounts.get(pk, []) if oid != vid]
            basis_label = "동일 거래처"
            if len(peer_vals) < 2:
                peer_vals = [x for oid, x in by_account_amounts.get(str(v.get("account") or ""), []) if oid != vid]
                basis_label = "동일 계정과목(%s)" % (v.get("account") or "기타")
            if len(peer_vals) >= 2:
                avg = sum(peer_vals) / len(peer_vals)
                if avg > 0 and amt >= avg * 2.5 and amt >= 100_000:
                    add_alert(
                        "voucher", vid, vno, "warning", "amount_spike",
                        "이상 금액 급증",
                        "%s 과거 %d건 평균(%s원) 대비 %.1f배입니다." % (basis_label, len(peer_vals), f"{int(avg):,}", amt / avg),
                        [{"type": "voucher", "id": vid, "label": vno, "href": "receipt/receipt.html?q=" + vno}],
                        "금액 오타(0 추가 등) 또는 계약 변경 여부를 확인하세요.",
                    )

            # 1-c) 휴·폐업 거래처
            if v.get("bizStatus") in ("02", "03"):
                add_alert(
                    "voucher", vid, vno, "danger", "closed_partner",
                    "휴·폐업 거래처 주의",
                    "%s 거래처가 국세청 조회 기준 '%s' 상태입니다." % (v.get("partner") or "거래처", v.get("bizStatusName") or "휴·폐업"),
                    [{"type": "voucher", "id": vid, "label": vno, "href": "receipt/receipt.html?q=" + vno}],
                    "매입세액 공제 불가 및 거래 유효성을 확인하세요.",
                )

            # 1-d) 매입/일반 3만원 초과 증빙 미첨부 (미승인 전표 중심 경고)
            if v.get("status") == "pending" and v.get("kind") in ("purchase", "general") and amt > 30000 and not v.get("attachmentId") and not v.get("evidence"):
                add_alert(
                    "voucher", vid, vno, "warning", "missing_evidence",
                    "증빙 미첨부 (3만원 초과)",
                    "금액 %s원의 %s 전표에 첨부 증빙 파일이 없습니다." % (f"{amt:,}", "매입" if v.get("kind") == "purchase" else "일반"),
                    [{"type": "voucher", "id": vid, "label": vno, "href": "receipt/receipt.html?q=" + vno}],
                    "승인 전 영수증 또는 세금계산서 첨부를 요청하세요.",
                )

    # 2) 비용관리 지출 점검 (권한 보유자 전용)
    if can_access_cost and scope in ("all", "cost"):
        by_cat_amounts = {}
        for e in expenses:
            amt = int(e.get("amount") or 0)
            if amt > 0:
                by_cat_amounts.setdefault(str(e.get("category") or "etc"), []).append((e.get("id"), amt))

        for e in expenses:
            eid = str(e.get("id") or "")
            label = str(e.get("item") or eid)
            amt = int(e.get("amount") or 0)
            pk = _norm_partner(e.get("vendor"))
            biz = re.sub(r"\D", "", str(e.get("bizNo") or ""))

            # 2-a) 중복 의심
            dups = []
            for other in expenses:
                oid = str(other.get("id") or "")
                if oid == eid:
                    continue
                same_partner = (biz and biz == re.sub(r"\D", "", str(other.get("bizNo") or ""))) or (pk and pk == _norm_partner(other.get("vendor"))) or (not pk and e.get("item") == other.get("item"))
                if same_partner and _near_amount(amt, int(other.get("amount") or 0)) and _days_apart(e.get("date"), other.get("date")) <= 30:
                    dups.append(other)
            if dups:
                links = [{"type": "expense", "id": d.get("id"), "label": d.get("item"), "href": "cost/cost.html?q=" + str(d.get("item") or "")} for d in dups[:3]]
                add_alert(
                    "expense", eid, label, "danger", "duplicate",
                    "중복 지출 의심",
                    "최근 30일 내 동일 항목·거래처와 유사 금액(%s원) 지출이 %d건 있습니다." % (f"{amt:,}", len(dups)),
                    links,
                    "카드 중복 승인 또는 이중 입력 여부를 확인하세요.",
                )

            # 2-b) 분류 평균 대비 금액 급증
            peers = [x for oid, x in by_cat_amounts.get(str(e.get("category") or "etc"), []) if oid != eid]
            if len(peers) >= 2:
                avg = sum(peers) / len(peers)
                if avg > 0 and amt >= avg * 2.5 and amt >= 100_000 and e.get("kind") != "deposit":
                    add_alert(
                        "expense", eid, label, "warning", "amount_spike",
                        "지출 금액 급증",
                        "동일 분류 과거 %d건 평균(%s원) 대비 %.1f배입니다." % (len(peers), f"{int(avg):,}", amt / avg),
                        [{"type": "expense", "id": eid, "label": label, "href": "cost/cost.html?q=" + label}],
                        "일회성 투자 성격인지 또는 금액 오기인지 확인하세요.",
                    )

            # 2-c) 적격증빙 미수취 / 3만원 초과 간이영수증
            if e.get("evidence") == "none":
                add_alert(
                    "expense", eid, label, "warning", "missing_evidence",
                    "증빙 미수취",
                    "%s (%s원) 지출의 적격증빙이 미수취 상태입니다." % (label, f"{amt:,}"),
                    [{"type": "expense", "id": eid, "label": label, "href": "cost/cost.html?q=" + label}],
                    "세금계산서·카드전표·현금영수증을 수취해 첨부하세요.",
                )
            elif e.get("evidence") == "simple" and amt > 30000:
                add_alert(
                    "expense", eid, label, "warning", "weak_evidence",
                    "3만원 초과 간이영수증",
                    "%s (%s원) 건은 증빙불비 가산세(2%%) 대상일 수 있습니다." % (label, f"{amt:,}"),
                    [{"type": "expense", "id": eid, "label": label, "href": "cost/cost.html?q=" + label}],
                    "적격증빙 재발행 가능 여부를 거래처에 확인하세요.",
                )

            # 2-d) 휴·폐업 거래처
            if e.get("bizStatus") in ("02", "03"):
                add_alert(
                    "expense", eid, label, "danger", "closed_partner",
                    "휴·폐업 거래처 지출",
                    "%s 거래처가 '%s' 상태입니다." % (e.get("vendor") or label, e.get("bizStatusName") or "휴·폐업"),
                    [{"type": "expense", "id": eid, "label": label, "href": "cost/cost.html?q=" + label}],
                    "부가세 공제 제외 여부를 확인하세요.",
                )

            # 2-e) 개인결제 미정산
            if e.get("method") == "personal" and not e.get("settled"):
                add_alert(
                    "expense", eid, label, "info", "unsettled_personal",
                    "개인결제 미정산",
                    "%s (%s원) 대표 개인결제 건이 아직 정산되지 않았습니다." % (label, f"{amt:,}"),
                    [{"type": "expense", "id": eid, "label": label, "href": "cost/cost.html?q=" + label}],
                    "월말 정산 후 '정산완료'로 표시하세요.",
                )

    # 3) 저장 전 초안(draft) 단독 사전 점검
    draft_alerts = []
    if isinstance(draft, dict) and draft:
        d_amt = int(draft.get("amount") or 0)
        d_pk = _norm_partner(draft.get("partner") or draft.get("vendor"))
        d_biz = re.sub(r"\D", "", str(draft.get("bizNo") or ""))
        d_date = str(draft.get("date") or date.today().isoformat())
        d_id = str(draft.get("id") or "")
        for other in receipts:
            if other.get("status") == "rejected" or str(other.get("id") or "") == d_id:
                continue
            same_p = (d_biz and d_biz == re.sub(r"\D", "", str(other.get("bizNo") or ""))) or (d_pk and d_pk == _norm_partner(other.get("partner")))
            if same_p and _near_amount(d_amt, int(other.get("amount") or 0)) and _days_apart(d_date, other.get("date")) <= 30:
                draft_alerts.append({
                    "severity": "danger",
                    "code": "duplicate",
                    "title": "기존 전표와 중복 의심",
                    "reason": "기존 %s (%s · %s원) 전표와 거래처·금액·시기가 유사합니다." % (other.get("no"), other.get("date"), f"{int(other.get('amount') or 0):,}"),
                })
                break
        if draft.get("bizStatus") in ("02", "03"):
            draft_alerts.append({
                "severity": "danger",
                "code": "closed_partner",
                "title": "휴·폐업 사업자 주의",
                "reason": "국세청 조회 결과 '%s' 상태입니다." % (draft.get("bizStatusName") or "휴·폐업"),
            })

    # 월말 마감 요약 집계
    pending_vouchers = sum(1 for v in receipts if v.get("status") == "pending")
    summary = {
        "totalAlerts": len(alerts),
        "dangerCount": sum(1 for a in alerts if a["severity"] == "danger"),
        "warningCount": sum(1 for a in alerts if a["severity"] == "warning"),
        "duplicateCount": sum(1 for a in alerts if a["code"] == "duplicate"),
        "amountSpikeCount": sum(1 for a in alerts if a["code"] == "amount_spike"),
        "missingEvidenceCount": sum(1 for a in alerts if a["code"] in ("missing_evidence", "weak_evidence")),
        "closedPartnerCount": sum(1 for a in alerts if a["code"] == "closed_partner"),
        "pendingVouchers": pending_vouchers,
    }
    if can_access_cost:
        summary["unsettledPersonalCount"] = sum(1 for e in expenses if e.get("method") == "personal" and not e.get("settled"))
        summary["costMissingEvidenceCount"] = sum(1 for e in expenses if e.get("evidence") == "none")

    return {
        "alerts": alerts,
        "byTarget": by_target,
        "summary": summary,
        "draftAlerts": draft_alerts,
    }


# ---------- P0-3 보조: 메시지·업무요청 → 할 일 초안 추출 ----------
WEEKDAY_MAP = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}


def _is_off(d, holiday_set):
    return d.weekday() >= 5 or d.isoformat() in holiday_set


def _prev_business_day(d, holiday_set):
    cur = d
    for _ in range(21):
        cur -= timedelta(days=1)
        if not _is_off(cur, holiday_set):
            return cur
    return d


def _next_business_day(d, holiday_set):
    cur = d
    for _ in range(21):
        cur += timedelta(days=1)
        if not _is_off(cur, holiday_set):
            return cur
    return d


def _add_business_days(d, n, holiday_set):
    cur = d
    left = max(0, int(n))
    guard = 0
    while left > 0 and guard < 80:
        cur += timedelta(days=1)
        guard += 1
        if not _is_off(cur, holiday_set):
            left -= 1
    return cur


def extract_todo_draft(text, active_members=None, holiday_days=None, today_str="", requester=""):
    """팀 메시지/업무 요청 텍스트에서 할 일 초안(제목·목표일·긴급도·담당자)을 추출하고 공휴일 영업일 보정을 적용한다."""
    raw = str(text or "").strip()
    today = _parse_date(today_str) or date.today()
    holiday_map = {}
    for item in (holiday_days or []):
        if isinstance(item, dict) and item.get("date"):
            holiday_map[item["date"]] = item.get("name") or "공휴일"
        elif isinstance(item, str):
            holiday_map[item] = "공휴일"
    holiday_set = set(holiday_map.keys())

    urgent = any(k in raw.lower() for k in ("긴급", "급함", "오늘 중", "asap", "바로", "시급", "필수"))
    due = None
    holiday_note = ""

    # 1) 명시적 날짜(YYYY-MM-DD / M월 D일)
    m_full = DATE_FULL_RE.search(raw)
    m_md = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", raw)
    m_biz = re.search(r"(\d{1,2})\s*영업일", raw)
    m_wd = re.search(r"(?:이번\s*주|다음\s*주)?\s*([월화수목금토일])요일", raw)

    if m_full:
        due = _parse_date(safe_iso_date(m_full.group(1), m_full.group(2), m_full.group(3)))
    elif m_md:
        cand = safe_iso_date(today.year, m_md.group(1), m_md.group(2))
        due = _parse_date(cand)
        if due and due < today - timedelta(days=30):
            due = _parse_date(safe_iso_date(today.year + 1, m_md.group(1), m_md.group(2)))
    elif m_biz:
        due = _add_business_days(today, int(m_biz.group(1)), holiday_set)
        holiday_note = "%d영업일 후로 계산했습니다." % int(m_biz.group(1))
    elif "오늘" in raw or "금일" in raw:
        due = today
    elif "내일" in raw or "명일" in raw:
        due = today + timedelta(days=1)
    elif "모레" in raw:
        due = today + timedelta(days=2)
    elif "월말" in raw or "말일" in raw:
        next_m = date(today.year + (1 if today.month == 12 else 0), 1 if today.month == 12 else today.month + 1, 1)
        due = next_m - timedelta(days=1)
    elif m_wd:
        target_wd = WEEKDAY_MAP[m_wd.group(1)]
        delta = (target_wd - today.weekday()) % 7
        if "다음" in m_wd.group(0):
            delta += 7
        elif delta == 0:
            delta = 7
        due = today + timedelta(days=delta)
    else:
        due = _add_business_days(today, 1, holiday_set)

    # 주말/공휴일 보정
    if due and _is_off(due, holiday_set):
        off_label = holiday_map.get(due.isoformat()) or "주말"
        adjusted = _prev_business_day(due, holiday_set)
        if adjusted < today:
            adjusted = _next_business_day(due, holiday_set)
        holiday_note = "%s(%s)이라 영업일(%s)로 보정했습니다." % (due.isoformat(), off_label, adjusted.isoformat())
        due = adjusted

    # 담당자 추정
    assignee = ""
    for m in (active_members or []):
        name = str(m.get("name") or "")
        if name and len(name) >= 2 and name in raw and name != requester:
            assignee = name
            break

    # 할 일 제목 정제 (인사말/부탁 어미 축약, 최대 50자)
    title = re.sub(r"^(안녕하세요[,.!\s]*|수고하십니다[,.!\s]*|혹시\s*)", "", raw).strip()
    title = re.sub(r"\s*(부탁드립니다|부탁해요|해\s*주세요|해주세요|바랍니다|요청드립니다)[.!?\s]*$", "", title).strip()
    if not title:
        title = raw
    title = title[:50]

    return {
        "text": title,
        "dueDate": due.isoformat() if due else today.isoformat(),
        "type": "urgent" if urgent else "normal",
        "assignee": assignee,
        "holidayNote": holiday_note,
        "confidence": 0.86 if (m_full or m_md or m_biz or m_wd) else 0.78,
        "provider": "mock",
    }
