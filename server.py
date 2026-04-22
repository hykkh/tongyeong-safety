#!/usr/bin/env python3
"""통영예선 안전점검 관리 시스템 - Flask Backend"""

import os
import json
import sqlite3
import base64
import io
import uuid
from datetime import datetime, date
from functools import wraps

from flask import Flask, request, jsonify, send_file, send_from_directory
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.utils import ImageReader

app = Flask(__name__, static_folder='static', template_folder='templates')
DB_PATH = os.path.join(os.path.dirname(__file__), 'data', 'tongyeong.db')

# ─── 한글 폰트 설정 ───
FONT_PATHS = [
    '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',          # WenQuanYi (CJK 전체 지원)
    '/usr/share/fonts/truetype/nanum/NanumGothic.ttf',         # 나눔고딕
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',  # Noto CJK
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',         # 한글 미지원 fallback
]

FONT_NAME = 'Helvetica'  # safe fallback
FONT_BOLD = 'Helvetica-Bold'

for fp in FONT_PATHS:
    if os.path.exists(fp):
        try:
            if fp.endswith('.ttc'):
                pdfmetrics.registerFont(TTFont('KoreanFont', fp, subfontIndex=0))
            else:
                pdfmetrics.registerFont(TTFont('KoreanFont', fp))
            FONT_NAME = 'KoreanFont'
            # Bold 폰트도 등록 시도
            bold_map = {
                'wqy-zenhei.ttc': '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
                'NanumGothic.ttf': '/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf',
                'NotoSansCJK-Regular.ttc': '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
            }
            fname = os.path.basename(fp)
            bold_path = bold_map.get(fname)
            if bold_path and os.path.exists(bold_path):
                if bold_path.endswith('.ttc'):
                    pdfmetrics.registerFont(TTFont('KoreanFontBold', bold_path, subfontIndex=0))
                else:
                    pdfmetrics.registerFont(TTFont('KoreanFontBold', bold_path))
                FONT_BOLD = 'KoreanFontBold'
            else:
                FONT_BOLD = FONT_NAME
            print(f"[Font] Registered: {fp} (Korean support)")
            break
        except Exception as e:
            print(f"[Font] Failed {fp}: {e}")
            continue


# ─── DB 초기화 ───
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS vessels (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            vessel_type TEXT DEFAULT '예인선',
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );

        CREATE TABLE IF NOT EXISTS crew_members (
            id TEXT PRIMARY KEY,
            vessel_id TEXT NOT NULL,
            name TEXT NOT NULL,
            position TEXT NOT NULL,
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            FOREIGN KEY (vessel_id) REFERENCES vessels(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS checklist_categories (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            icon TEXT DEFAULT '📋',
            frequency TEXT NOT NULL DEFAULT 'daily',
            sort_order INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS checklist_items (
            id TEXT PRIMARY KEY,
            category_id TEXT NOT NULL,
            text TEXT NOT NULL,
            sort_order INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1,
            FOREIGN KEY (category_id) REFERENCES checklist_categories(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS inspections (
            id TEXT PRIMARY KEY,
            vessel_id TEXT NOT NULL,
            crew_id TEXT NOT NULL,
            crew_name TEXT NOT NULL,
            crew_position TEXT NOT NULL,
            frequency TEXT NOT NULL DEFAULT 'daily',
            inspection_date TEXT NOT NULL,
            remarks TEXT DEFAULT '',
            signature_data TEXT,
            checked_count INTEGER DEFAULT 0,
            total_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT (datetime('now','localtime')),
            FOREIGN KEY (vessel_id) REFERENCES vessels(id),
            FOREIGN KEY (crew_id) REFERENCES crew_members(id)
        );

        CREATE TABLE IF NOT EXISTS inspection_items (
            id TEXT PRIMARY KEY,
            inspection_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            item_text TEXT NOT NULL,
            category_title TEXT NOT NULL,
            is_checked INTEGER DEFAULT 0,
            FOREIGN KEY (inspection_id) REFERENCES inspections(id) ON DELETE CASCADE
        );

        -- 시행령 제4조 1호: 안전보건 목표·경영방침
        CREATE TABLE IF NOT EXISTS safety_policies (
            id TEXT PRIMARY KEY,
            vessel_id TEXT,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            year INTEGER NOT NULL,
            ceo_signature TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );

        -- 시행령 제4조 3호: 유해위험요인 확인·개선 기록
        CREATE TABLE IF NOT EXISTS hazard_records (
            id TEXT PRIMARY KEY,
            vessel_id TEXT NOT NULL,
            hazard_type TEXT NOT NULL,
            description TEXT NOT NULL,
            risk_level TEXT DEFAULT 'medium',
            action_taken TEXT DEFAULT '',
            action_date TEXT,
            status TEXT DEFAULT 'open',
            reported_by TEXT,
            reviewed_by TEXT,
            review_signature TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );

        -- 시행령 제4조 4호: 안전보건 예산 편성·집행
        CREATE TABLE IF NOT EXISTS safety_budgets (
            id TEXT PRIMARY KEY,
            year INTEGER NOT NULL,
            category TEXT NOT NULL,
            planned_amount INTEGER DEFAULT 0,
            spent_amount INTEGER DEFAULT 0,
            description TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );

        -- 시행령 제4조 7호: 안전보건교육 기록
        CREATE TABLE IF NOT EXISTS safety_trainings (
            id TEXT PRIMARY KEY,
            vessel_id TEXT NOT NULL,
            training_date TEXT NOT NULL,
            training_type TEXT NOT NULL,
            title TEXT NOT NULL,
            content TEXT DEFAULT '',
            duration_hours REAL DEFAULT 1,
            trainer TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );

        CREATE TABLE IF NOT EXISTS training_attendees (
            id TEXT PRIMARY KEY,
            training_id TEXT NOT NULL,
            crew_id TEXT NOT NULL,
            crew_name TEXT NOT NULL,
            signature_data TEXT,
            FOREIGN KEY (training_id) REFERENCES safety_trainings(id) ON DELETE CASCADE
        );

        -- 시행령 제4조 8호: 비상대응 매뉴얼 점검 기록
        CREATE TABLE IF NOT EXISTS emergency_drills (
            id TEXT PRIMARY KEY,
            vessel_id TEXT NOT NULL,
            drill_date TEXT NOT NULL,
            drill_type TEXT NOT NULL,
            description TEXT DEFAULT '',
            participants TEXT DEFAULT '',
            findings TEXT DEFAULT '',
            corrective_action TEXT DEFAULT '',
            conducted_by TEXT,
            signature_data TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );

        -- 시행령 제4조 9호: 종사자 의견 청취
        CREATE TABLE IF NOT EXISTS worker_opinions (
            id TEXT PRIMARY KEY,
            vessel_id TEXT NOT NULL,
            crew_id TEXT,
            crew_name TEXT NOT NULL,
            opinion_date TEXT NOT NULL,
            category TEXT DEFAULT 'safety',
            content TEXT NOT NULL,
            response TEXT DEFAULT '',
            response_date TEXT,
            response_by TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );

        -- 시행령 제5조: 안전보건 관계 법령 의무이행 반기 점검
        CREATE TABLE IF NOT EXISTS legal_compliance_checks (
            id TEXT PRIMARY KEY,
            check_date TEXT NOT NULL,
            half_year TEXT NOT NULL,
            checker_name TEXT NOT NULL,
            items_json TEXT NOT NULL,
            overall_result TEXT DEFAULT 'pass',
            corrective_actions TEXT DEFAULT '',
            ceo_signature TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );

        -- 경영책임자 반기 점검 확인 (총괄)
        CREATE TABLE IF NOT EXISTS ceo_reviews (
            id TEXT PRIMARY KEY,
            review_date TEXT NOT NULL,
            half_year TEXT NOT NULL,
            review_type TEXT NOT NULL,
            summary TEXT NOT NULL,
            findings TEXT DEFAULT '',
            actions TEXT DEFAULT '',
            ceo_name TEXT NOT NULL,
            ceo_signature TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime'))
        );
    """)

    # 기본 데이터 삽입 (비어있을 때만)
    existing = conn.execute("SELECT COUNT(*) FROM checklist_categories").fetchone()[0]
    if existing == 0:
        _insert_default_data(conn)

    conn.commit()
    conn.close()


def _insert_default_data(conn):
    """기본 체크리스트 + 선박 데이터
    
    ※ 중대재해처벌법 시행령 제4조(안전보건관리체계 구축·이행) 9개 호 대응
       + 시행령 제5조(관계법령 의무이행 관리조치) 대응
       + 선박안전법, 해사안전법, 선원법 관련 의무 포함
    """
    # 기본 선박
    conn.execute("INSERT INTO vessels (id, name, vessel_type) VALUES (?, ?, ?)",
                 (str(uuid.uuid4()), '통영예선 1호', '예인선'))

    # ═══════════════════════════════════════════════════════
    # 매일 운항 전 점검 — 시행령§4③(유해위험요인 확인) + 선박안전법 + 해사안전법
    # ═══════════════════════════════════════════════════════
    daily_cats = [
        ("daily_nav", "항해·통신 장비 점검 [해사안전법§35·선박안전법]", "🧭", "daily", 1, [
            "[해사안전법§35] GPS 수신 상태 및 위치 정확도 확인",
            "[해사안전법§35] 레이더 송수신 및 화면 표시 정상 확인",
            "[선박안전법§8] VHF 무선통신 장비 송수신 시험 (Ch.16 포함)",
            "[해사안전법§35] AIS(선박자동식별장치) 정상 송출 확인",
            "[선박안전법§8] 조타기 좌·우 한타 작동 시험",
            "[선박안전법§8] 항해등(마스트등·현등·선미등) 점등 확인",
            "[해사안전법§84] 음향신호장치(기적·경보기) 작동 확인",
            "[해사안전법§35] 해도(전자해도) 항로 업데이트 확인",
            "[선박안전법§8] 나침의(컴퍼스) 오차 확인",
        ]),
        ("daily_eng", "기관·동력 장치 점검 [선박안전법§8·해양환경관리법]", "⚙️", "daily", 2, [
            "[선박안전법§8] 주기관 시동 및 공회전 상태 확인",
            "[선박안전법§8] 주기관 윤활유 유량·압력·색상 확인",
            "[선박안전법§8] 주기관 냉각수 온도·수량·누수 확인",
            "[선박안전법§8] 연료유 잔량 확인 및 누유 여부 점검",
            "[선박안전법§8] 연료유 여과기(필터) 차압 확인",
            "[선박안전법§8] 발전기 시동·전압·주파수 정상 확인",
            "[시행령§4③] 배기 색상 및 이상 소음·진동 확인 (이상징후 조기발견)",
            "[선박안전법§8] 빌지(선저수) 수위 확인 및 펌프 작동 시험",
            "[시행령§4③] 기관실 환기 상태 확인 (밀폐공간 위험예방)",
            "[해양환경관리법§22] 유수분리기 작동 상태 확인",
        ]),
        ("daily_tow", "예인 작업 장비 점검 [해사안전법·시행령§4③]", "🔗", "daily", 3, [
            "[시행령§4③] 예인삭(와이어/로프) 마모·절단·킹크 점검",
            "[시행령§4③] 예인 윈치 브레이크 및 클러치 작동 확인",
            "[시행령§4③] 예인 훅(hook) 비상해제(quick release) 작동 시험",
            "[시행령§4③] 페어리더·롤러 마모 상태 확인",
            "[시행령§4③] 갑판 볼라드·비트 균열·고정 상태 확인",
            "[시행령§4③] 예인삭 연결부(샤클·심블) 점검",
            "[시행령§4③] 예인 작업 반경 내 장애물 확인 (작업 전 위험확인)",
        ]),
        ("daily_safety", "안전·구명 장비 점검 [선박안전법§8·시행령§4③]", "🛟", "daily", 4, [
            "[선박안전법§8] 구명조끼 비치 수량 확인 (승선인원 이상)",
            "[선박안전법§8] 구명조끼 끈·버클·반사판 상태 확인",
            "[선박안전법§8] 구명환(구명부환) 비치 위치 및 상태 확인",
            "[선박안전법§8] 소화기 비치 위치 확인 및 압력 게이지 확인",
            "[시행령§4⑧] 비상탈출 경로 확보 및 표지판 확인",
            "[시행령§4③] 갑판 미끄럼 방지 상태 확인",
            "[시행령§4③] 난간·핸드레일·안전망 고정 상태 확인",
            "[시행령§4③] 갑판 조명 정상 작동 확인",
        ]),
        ("daily_crew", "선원 안전관리·TBM [시행령§4③⑦·선원법§80]", "👷", "daily", 5, [
            "[선원법§80] 전 선원 건강 상태 확인 (음주·약물·피로 여부)",
            "[산안법§32] 개인보호장구(PPE) 착용 상태 확인 (안전모·안전화·구명조끼)",
            "[해사안전법§35] 당일 기상·해상 상태 확인 및 전 선원 공유",
            "[시행령§4③] 당일 운항 계획·예인 작업 내용 브리핑 완료",
            "[시행령§4⑧] 비상배치표 숙지 여부 구두 확인",
            "[시행령§4③] 작업 전 위험요인(TBM) 논의 실시 (위험예지훈련)",
            "[시행령§4⑦] 신규 승선자 안전교육 실시 여부 확인",
        ]),
        ("daily_env", "해양환경 보호 점검 [해양환경관리법]", "🌊", "daily", 6, [
            "[해양환경관리법§22] 유류 해상유출 방지 설비 상태 확인",
            "[해양환경관리법§22] 폐유·폐수 저장 탱크 용량 확인",
            "[해양환경관리법§24] 쓰레기 분리수거 및 적정 보관 확인",
            "[해양환경관리법§30] 기름기록부 기재 상태 확인",
        ]),
    ]

    # ═══════════════════════════════════════════════════════
    # 매주 점검 — 시행령§4③(유해위험요인 정밀확인) + 제5조(관계법령 의무이행)
    # ═══════════════════════════════════════════════════════
    weekly_cats = [
        ("weekly_safety_equip", "안전장비 정밀 점검 [선박안전법§8·시행령§4③]", "🔧", "weekly", 10, [
            "[선박안전법§8] 소화기 전수 유효기간 및 압력 게이지 확인",
            "[선박안전법§8] 소화펌프 및 소화전 호스 방수 시험",
            "[선원법§82] 구급함 내용물 점검 및 부족품 보충",
            "[선박안전법§8] EPIRB(비상위치지시용무선표지설비) 작동·유효기간 확인",
            "[선박안전법§8] SART(레이더트랜스폰더) 배터리·작동 확인",
            "[선박안전법§8] 신호홍염·낙하산신호 유효기간 확인",
            "[선박안전법§8] 구명뗏목 고정장치·수압이탈장치·유효기간 확인",
            "[선박안전법§8] 비상조타장치 전환 및 작동 시험",
            "[선박안전법§8] 양수기(비상배수 펌프) 작동 시험",
        ]),
        ("weekly_hull", "선체·기관 정밀 점검 [선박안전법§8·시행령§4③]", "⚓", "weekly", 11, [
            "[선박안전법§8] 수밀문(watertight door) 전수 개폐 시험",
            "[선박안전법§8] 앵커(닻) 양묘기 작동 및 체인 상태 점검",
            "[시행령§4③] 계선줄(mooring line) 전수 마모·열화 점검",
            "[선박안전법§8] 선저 밸브·통해수(sea chest) 밸브 누수 확인",
            "[시행령§4③] 프로펠러 축(shaft) 베어링 온도 확인",
            "[시행령§4③] 주기관·보기 필터류 청소·교체 이력 확인",
            "[시행령§4③] 보조기기(에어컴프레서·유압펌프) 작동 점검",
            "[시행령§4③] 선체 외판 부식·손상 육안 점검",
            "[시행령§4③] 방현재(fender) 상태 및 고정 확인",
        ]),
        ("weekly_electric", "전기·통신 장비 정밀 점검 [선박안전법§8·시행령§4③]", "📡", "weekly", 12, [
            "[선박안전법§8] 비상발전기 시동 시험 및 자동절환 확인",
            "[선박안전법§8] 축전지(배터리) 전압·비중·충전 상태 확인",
            "[선박안전법§8] 비상등·비상조명 작동 시험",
            "[시행령§4③] 화재경보장치·연기탐지기 작동 시험",
            "[선박안전법§8] 통신장비 전체(VHF·MF/HF·위성) 송수신 시험",
            "[시행령§4③] 항해장비 예비부품 재고 확인",
            "[시행령§4③] 전기 배선·배전반 과열·손상 점검",
        ]),
        ("weekly_doc", "서류·교육·법적 사항 점검 [시행령§4⑦·§5·선원법]", "📄", "weekly", 13, [
            "[시행령§4⑧] 비상배치표 최신 상태 확인 및 게시",
            "[선원법§17] 항해일지 기재 사항 정확성 검토",
            "[시행령§4⑦·§5②③] 안전보건교육 실시 기록 확인 (월 1회 이상)",
            "[선박안전법§12] 선박증서류 유효기간 확인 (선박검사증서 등)",
            "[선원법§49] 선원수첩·자격증 유효기간 확인",
            "[해양환경관리법§45] 유류오염비상계획서(SOPEP) 비치 확인",
            "[시행령§4⑧] 해양사고 대응 매뉴얼 최신본 비치 확인",
            "[시행령§5②①] 안전보건 관계 법령 변경사항 확인",
        ]),
        ("weekly_hazard", "유해위험요인 확인·개선 [시행령§4③]", "⚠️", "weekly", 14, [
            "[시행령§4③] 금주 발견된 유해·위험요인 목록 검토",
            "[시행령§4③] 이전 주 시정조치 사항 이행 여부 확인",
            "[시행령§4⑦] 근로자(선원) 안전 건의사항 접수 및 처리 확인",
            "[시행령§4③] 아차사고(Near Miss) 보고 및 원인 분석",
            "[시행령§4③] 추락·협착·전도 위험 개소 점검",
            "[시행령§4③] 밀폐공간 진입 절차 준수 여부 확인",
        ]),
    ]

    # ═══════════════════════════════════════════════════════
    # 반기 점검 — 시행령§4③⑤⑦⑧⑨ + 시행령§5 (경영책임자 직접 의무)
    # ═══════════════════════════════════════════════════════
    semiannual_cats = [
        ("semi_system", "안전보건관리체계 이행 점검 [시행령§4①②]", "📊", "semiannual", 20, [
            "[시행령§4①] 안전보건 목표 및 경영방침 설정·공표 여부 확인",
            "[시행령§4①] 안전보건 목표 달성도(성과지표) 평가",
            "[시행령§4②] 안전보건 전담 조직 또는 담당자 지정 여부 확인",
            "[시행령§4②] 전담인력의 업무 수행 역량 적정성 검토",
        ]),
        ("semi_hazard", "유해위험요인 확인·개선 반기 종합점검 [시행령§4③]", "⚠️", "semiannual", 21, [
            "[시행령§4③] 반기 중 실시한 유해위험요인 확인 절차 운영 현황 검토",
            "[시행령§4③] 위험성평가(산안법§36) 실시 여부 및 결과 확인",
            "[시행령§4③] 반기 중 발견된 위험요인 목록 및 개선 완료 여부 확인",
            "[시행령§4③] 미완료 시정조치 사항에 대한 추가 조치 지시",
            "[시행령§4③] 유해위험요인 확인·개선 절차의 적정성 검토·개선",
        ]),
        ("semi_budget", "안전보건 예산 편성·집행 점검 [시행령§4④]", "💰", "semiannual", 22, [
            "[시행령§4④] 안전보건 인력·시설·장비 구비 예산 편성 여부 확인",
            "[시행령§4④] 유해위험요인 개선에 필요한 예산 편성 여부 확인",
            "[시행령§4④] 편성된 안전보건 예산의 목적 외 사용 여부 확인",
            "[시행령§4④] 반기 중 안전보건 예산 집행률 확인",
            "[시행령§4④] 추가 예산 편성 필요 사항 검토",
        ]),
        ("semi_personnel", "안전보건관리책임자 업무수행 평가 [시행령§4⑤⑥]", "👔", "semiannual", 23, [
            "[시행령§4⑤가] 안전보건관리책임자에게 업무수행 권한·예산 부여 여부 확인",
            "[시행령§4⑤나] 안전보건관리책임자 업무수행 평가기준 마련 여부 확인",
            "[시행령§4⑤나] 평가기준에 따른 반기 평가 실시 및 기록",
            "[시행령§4⑥] 안전관리자·보건관리자 법정 수 이상 배치 여부 확인",
            "[시행령§4⑥] 안전보건 인력의 전문성·자격 적정성 검토",
        ]),
        ("semi_opinion", "종사자 의견 청취·개선 점검 [시행령§4⑦]", "🗣️", "semiannual", 24, [
            "[시행령§4⑦] 종사자 의견 청취 절차(건의함·회의·면담 등) 마련 여부 확인",
            "[시행령§4⑦] 반기 중 접수된 종사자 의견 목록 검토",
            "[시행령§4⑦] 접수된 의견에 대한 개선방안 마련 여부 확인",
            "[시행령§4⑦] 개선방안의 이행 여부 점검",
            "[시행령§4⑦] 의견 청취 결과의 종사자 피드백(회신) 여부 확인",
        ]),
        ("semi_emergency", "비상대응 매뉴얼 점검 [시행령§4⑧]", "🚨", "semiannual", 25, [
            "[시행령§4⑧가] 작업중지·근로자 대피 매뉴얼 마련 여부 확인",
            "[시행령§4⑧나] 위험요인 제거 등 대응조치 매뉴얼 마련 여부 확인",
            "[시행령§4⑧다] 중대산업재해 발생 시 보고체계 매뉴얼 마련 여부 확인",
            "[시행령§4⑧] 비상대응 매뉴얼에 따른 훈련 실시 여부 확인",
            "[시행령§4⑧] 매뉴얼 내용의 최신성·현실성 검토 및 보완",
        ]),
        ("semi_subcon", "도급·용역 안전관리 점검 [시행령§4⑨]", "🤝", "semiannual", 26, [
            "[시행령§4⑨가] 도급업체 산재예방 조치 능력·기술 평가기준 마련 여부",
            "[시행령§4⑨가] 평가기준에 따른 도급업체 선정 절차 점검",
            "[시행령§4⑨나] 안전보건 관리비용 기준 마련 및 적정성 확인",
            "[시행령§4⑨] 도급업체 안전관리 실태 점검 여부 확인",
        ]),
        ("semi_legal", "안전보건 관계법령 의무이행 점검 [시행령§5]", "⚖️", "semiannual", 27, [
            "[시행령§5②①] 관계법령 의무 이행 여부 반기 점검 실시",
            "[시행령§5②②] 미이행 의무사항에 대한 인력·예산 조치 여부",
            "[시행령§5②③] 법정 안전보건교육 실시 여부 반기 점검",
            "[시행령§5②④] 미실시 교육에 대한 이행 지시 및 예산 확보",
            "[선박안전법§12] 선박 정기검사·중간검사 일정 관리",
            "[해사안전법§54] 선원 법정교육(해기사 보수교육 등) 이수 확인",
            "[선원법§80] 건강진단 실시 및 건강증서 유효기간 확인",
        ]),
        ("semi_reoccur", "재해 발생 시 재발방지 대책 [법§4①②]", "🔄", "semiannual", 28, [
            "[법§4①②] 반기 중 발생한 산업재해(경미 포함) 목록 검토",
            "[법§4①②] 재해 원인 분석 및 재발방지 대책 수립 여부 확인",
            "[법§4①②] 재발방지 대책의 이행 여부 확인",
            "[법§4①③] 행정기관 개선·시정 명령 사항 이행 여부 확인",
        ]),
    ]

    for cat_id, title, icon, freq, order, items in daily_cats + weekly_cats + semiannual_cats:
        conn.execute(
            "INSERT INTO checklist_categories (id, title, icon, frequency, sort_order) VALUES (?,?,?,?,?)",
            (cat_id, title, icon, freq, order)
        )
        for i, text in enumerate(items):
            conn.execute(
                "INSERT INTO checklist_items (id, category_id, text, sort_order) VALUES (?,?,?,?)",
                (f"{cat_id}_item_{i}", cat_id, text, i)
            )


# ─── API: 선박 ───
@app.route('/api/vessels', methods=['GET'])
def get_vessels():
    conn = get_db()
    rows = conn.execute("SELECT * FROM vessels ORDER BY name").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route('/api/vessels', methods=['POST'])
def create_vessel():
    data = request.json
    vid = str(uuid.uuid4())
    conn = get_db()
    conn.execute("INSERT INTO vessels (id, name, vessel_type) VALUES (?,?,?)",
                 (vid, data['name'], data.get('vessel_type', '예인선')))
    conn.commit()
    conn.close()
    return jsonify({"id": vid, "name": data['name']}), 201


@app.route('/api/vessels/<vid>', methods=['PUT'])
def update_vessel(vid):
    data = request.json
    conn = get_db()
    conn.execute("UPDATE vessels SET name=?, vessel_type=? WHERE id=?",
                 (data['name'], data.get('vessel_type', '예인선'), vid))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route('/api/vessels/<vid>', methods=['DELETE'])
def delete_vessel(vid):
    conn = get_db()
    conn.execute("DELETE FROM vessels WHERE id=?", (vid,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


# ─── API: 선원 ───
@app.route('/api/vessels/<vid>/crew', methods=['GET'])
def get_crew(vid):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM crew_members WHERE vessel_id=? AND is_active=1 ORDER BY position, name",
        (vid,)
    ).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route('/api/crew', methods=['POST'])
def create_crew():
    data = request.json
    cid = str(uuid.uuid4())
    conn = get_db()
    conn.execute("INSERT INTO crew_members (id, vessel_id, name, position) VALUES (?,?,?,?)",
                 (cid, data['vessel_id'], data['name'], data['position']))
    conn.commit()
    conn.close()
    return jsonify({"id": cid}), 201


@app.route('/api/crew/<cid>', methods=['PUT'])
def update_crew(cid):
    data = request.json
    conn = get_db()
    conn.execute("UPDATE crew_members SET name=?, position=? WHERE id=?",
                 (data['name'], data['position'], cid))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route('/api/crew/<cid>', methods=['DELETE'])
def delete_crew(cid):
    conn = get_db()
    conn.execute("UPDATE crew_members SET is_active=0 WHERE id=?", (cid,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


# ─── API: 체크리스트 ───
@app.route('/api/checklist', methods=['GET'])
def get_checklist():
    freq = request.args.get('frequency', None)
    conn = get_db()
    if freq:
        cats = conn.execute(
            "SELECT * FROM checklist_categories WHERE is_active=1 AND frequency=? ORDER BY sort_order",
            (freq,)
        ).fetchall()
    else:
        cats = conn.execute(
            "SELECT * FROM checklist_categories WHERE is_active=1 ORDER BY sort_order"
        ).fetchall()

    result = []
    for cat in cats:
        items = conn.execute(
            "SELECT * FROM checklist_items WHERE category_id=? AND is_active=1 ORDER BY sort_order",
            (cat['id'],)
        ).fetchall()
        result.append({
            **dict(cat),
            'items': [dict(i) for i in items]
        })
    conn.close()
    return jsonify(result)


@app.route('/api/checklist/category', methods=['POST'])
def create_category():
    data = request.json
    cid = data.get('id', str(uuid.uuid4()))
    conn = get_db()
    max_order = conn.execute(
        "SELECT COALESCE(MAX(sort_order),0) FROM checklist_categories WHERE frequency=?",
        (data['frequency'],)
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO checklist_categories (id, title, icon, frequency, sort_order) VALUES (?,?,?,?,?)",
        (cid, data['title'], data.get('icon', '📋'), data['frequency'], max_order + 1)
    )
    conn.commit()
    conn.close()
    return jsonify({"id": cid}), 201


@app.route('/api/checklist/category/<cid>', methods=['PUT'])
def update_category(cid):
    data = request.json
    conn = get_db()
    conn.execute("UPDATE checklist_categories SET title=?, icon=?, frequency=? WHERE id=?",
                 (data['title'], data.get('icon', '📋'), data['frequency'], cid))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route('/api/checklist/category/<cid>', methods=['DELETE'])
def delete_category(cid):
    conn = get_db()
    conn.execute("UPDATE checklist_categories SET is_active=0 WHERE id=?", (cid,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route('/api/checklist/item', methods=['POST'])
def create_item():
    data = request.json
    iid = str(uuid.uuid4())
    conn = get_db()
    max_order = conn.execute(
        "SELECT COALESCE(MAX(sort_order),0) FROM checklist_items WHERE category_id=?",
        (data['category_id'],)
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO checklist_items (id, category_id, text, sort_order) VALUES (?,?,?,?)",
        (iid, data['category_id'], data['text'], max_order + 1)
    )
    conn.commit()
    conn.close()
    return jsonify({"id": iid}), 201


@app.route('/api/checklist/item/<iid>', methods=['PUT'])
def update_item(iid):
    data = request.json
    conn = get_db()
    conn.execute("UPDATE checklist_items SET text=? WHERE id=?", (data['text'], iid))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route('/api/checklist/item/<iid>', methods=['DELETE'])
def delete_item(iid):
    conn = get_db()
    conn.execute("UPDATE checklist_items SET is_active=0 WHERE id=?", (iid,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


# ─── API: 점검 기록 ───
@app.route('/api/inspections', methods=['GET'])
def get_inspections():
    vessel_id = request.args.get('vessel_id')
    freq = request.args.get('frequency')
    limit = int(request.args.get('limit', 50))
    offset = int(request.args.get('offset', 0))

    conn = get_db()
    query = "SELECT * FROM inspections WHERE 1=1"
    params = []
    if vessel_id:
        query += " AND vessel_id=?"
        params.append(vessel_id)
    if freq:
        query += " AND frequency=?"
        params.append(freq)
    query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    rows = conn.execute(query, params).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d.pop('signature_data', None)  # 목록에선 서명 이미지 제외
        result.append(d)
    conn.close()
    return jsonify(result)


@app.route('/api/inspections/<iid>', methods=['GET'])
def get_inspection_detail(iid):
    conn = get_db()
    ins = conn.execute("SELECT * FROM inspections WHERE id=?", (iid,)).fetchone()
    if not ins:
        conn.close()
        return jsonify({"error": "not found"}), 404

    items = conn.execute(
        "SELECT * FROM inspection_items WHERE inspection_id=? ORDER BY category_title, id",
        (iid,)
    ).fetchall()
    conn.close()

    result = dict(ins)
    result['items'] = [dict(i) for i in items]
    return jsonify(result)


@app.route('/api/inspections', methods=['POST'])
def create_inspection():
    data = request.json
    iid = str(uuid.uuid4())
    conn = get_db()

    checked_count = sum(1 for it in data['items'] if it.get('is_checked'))
    total_count = len(data['items'])

    conn.execute("""
        INSERT INTO inspections (id, vessel_id, crew_id, crew_name, crew_position,
                                 frequency, inspection_date, remarks, signature_data,
                                 checked_count, total_count)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
    """, (
        iid, data['vessel_id'], data['crew_id'], data['crew_name'], data['crew_position'],
        data['frequency'], data['inspection_date'], data.get('remarks', ''),
        data.get('signature_data', ''), checked_count, total_count
    ))

    for it in data['items']:
        conn.execute("""
            INSERT INTO inspection_items (id, inspection_id, item_id, item_text,
                                          category_title, is_checked)
            VALUES (?,?,?,?,?,?)
        """, (
            str(uuid.uuid4()), iid, it['item_id'], it['item_text'],
            it['category_title'], 1 if it.get('is_checked') else 0
        ))

    conn.commit()
    conn.close()
    return jsonify({"id": iid}), 201


# ─── API: 안전보건 목표/경영방침 (시행령 제4조 1호) ───
@app.route('/api/safety-policies', methods=['GET'])
def get_safety_policies():
    conn = get_db()
    rows = conn.execute("SELECT * FROM safety_policies ORDER BY year DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route('/api/safety-policies', methods=['POST'])
def create_safety_policy():
    data = request.json
    pid = str(uuid.uuid4())
    conn = get_db()
    conn.execute("INSERT INTO safety_policies (id,vessel_id,title,content,year,ceo_signature) VALUES (?,?,?,?,?,?)",
                 (pid, data.get('vessel_id'), data['title'], data['content'], data['year'], data.get('ceo_signature','')))
    conn.commit(); conn.close()
    return jsonify({"id": pid}), 201


# ─── API: 유해위험요인 기록 (시행령 제4조 3호) ───
@app.route('/api/hazards', methods=['GET'])
def get_hazards():
    vid = request.args.get('vessel_id')
    conn = get_db()
    q = "SELECT * FROM hazard_records"
    params = []
    if vid:
        q += " WHERE vessel_id=?"
        params.append(vid)
    q += " ORDER BY created_at DESC"
    rows = conn.execute(q, params).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route('/api/hazards', methods=['POST'])
def create_hazard():
    data = request.json
    hid = str(uuid.uuid4())
    conn = get_db()
    conn.execute("""INSERT INTO hazard_records (id,vessel_id,hazard_type,description,risk_level,action_taken,action_date,status,reported_by)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 (hid, data['vessel_id'], data['hazard_type'], data['description'],
                  data.get('risk_level','medium'), data.get('action_taken',''),
                  data.get('action_date'), data.get('status','open'), data.get('reported_by','')))
    conn.commit(); conn.close()
    return jsonify({"id": hid}), 201

@app.route('/api/hazards/<hid>', methods=['PUT'])
def update_hazard(hid):
    data = request.json
    conn = get_db()
    conn.execute("""UPDATE hazard_records SET action_taken=?, action_date=?, status=?,
                    reviewed_by=?, review_signature=? WHERE id=?""",
                 (data.get('action_taken',''), data.get('action_date'), data.get('status','open'),
                  data.get('reviewed_by',''), data.get('review_signature',''), hid))
    conn.commit(); conn.close()
    return jsonify({"ok": True})


# ─── API: 안전보건교육 기록 (시행령 제4조 7호) ───
@app.route('/api/trainings', methods=['GET'])
def get_trainings():
    vid = request.args.get('vessel_id')
    conn = get_db()
    q = "SELECT * FROM safety_trainings"
    params = []
    if vid:
        q += " WHERE vessel_id=?"
        params.append(vid)
    q += " ORDER BY training_date DESC"
    rows = conn.execute(q, params).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        attendees = conn.execute("SELECT * FROM training_attendees WHERE training_id=?", (r['id'],)).fetchall()
        d['attendees'] = [dict(a) for a in attendees]
        result.append(d)
    conn.close()
    return jsonify(result)

@app.route('/api/trainings', methods=['POST'])
def create_training():
    data = request.json
    tid = str(uuid.uuid4())
    conn = get_db()
    conn.execute("""INSERT INTO safety_trainings (id,vessel_id,training_date,training_type,title,content,duration_hours,trainer)
                    VALUES (?,?,?,?,?,?,?,?)""",
                 (tid, data['vessel_id'], data['training_date'], data['training_type'],
                  data['title'], data.get('content',''), data.get('duration_hours',1), data.get('trainer','')))
    for att in data.get('attendees', []):
        conn.execute("INSERT INTO training_attendees (id,training_id,crew_id,crew_name,signature_data) VALUES (?,?,?,?,?)",
                     (str(uuid.uuid4()), tid, att.get('crew_id',''), att['crew_name'], att.get('signature_data','')))
    conn.commit(); conn.close()
    return jsonify({"id": tid}), 201


# ─── API: 비상대응훈련 기록 (시행령 제4조 8호) ───
@app.route('/api/drills', methods=['GET'])
def get_drills():
    conn = get_db()
    rows = conn.execute("SELECT * FROM emergency_drills ORDER BY drill_date DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route('/api/drills', methods=['POST'])
def create_drill():
    data = request.json
    did = str(uuid.uuid4())
    conn = get_db()
    conn.execute("""INSERT INTO emergency_drills (id,vessel_id,drill_date,drill_type,description,participants,findings,corrective_action,conducted_by,signature_data)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""",
                 (did, data['vessel_id'], data['drill_date'], data['drill_type'],
                  data.get('description',''), data.get('participants',''),
                  data.get('findings',''), data.get('corrective_action',''),
                  data.get('conducted_by',''), data.get('signature_data','')))
    conn.commit(); conn.close()
    return jsonify({"id": did}), 201


# ─── API: 종사자 의견 청취 (시행령 제4조 9호) ───
@app.route('/api/opinions', methods=['GET'])
def get_opinions():
    conn = get_db()
    rows = conn.execute("SELECT * FROM worker_opinions ORDER BY opinion_date DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route('/api/opinions', methods=['POST'])
def create_opinion():
    data = request.json
    oid = str(uuid.uuid4())
    conn = get_db()
    conn.execute("""INSERT INTO worker_opinions (id,vessel_id,crew_id,crew_name,opinion_date,category,content)
                    VALUES (?,?,?,?,?,?,?)""",
                 (oid, data['vessel_id'], data.get('crew_id',''), data['crew_name'],
                  data['opinion_date'], data.get('category','safety'), data['content']))
    conn.commit(); conn.close()
    return jsonify({"id": oid}), 201

@app.route('/api/opinions/<oid>', methods=['PUT'])
def update_opinion(oid):
    data = request.json
    conn = get_db()
    conn.execute("UPDATE worker_opinions SET response=?, response_date=?, response_by=?, status=? WHERE id=?",
                 (data.get('response',''), data.get('response_date'), data.get('response_by',''), data.get('status','resolved'), oid))
    conn.commit(); conn.close()
    return jsonify({"ok": True})


# ─── API: 법령 의무이행 반기 점검 (시행령 제5조) ───
@app.route('/api/legal-checks', methods=['GET'])
def get_legal_checks():
    conn = get_db()
    rows = conn.execute("SELECT * FROM legal_compliance_checks ORDER BY check_date DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route('/api/legal-checks', methods=['POST'])
def create_legal_check():
    data = request.json
    lid = str(uuid.uuid4())
    conn = get_db()
    conn.execute("""INSERT INTO legal_compliance_checks (id,check_date,half_year,checker_name,items_json,overall_result,corrective_actions,ceo_signature)
                    VALUES (?,?,?,?,?,?,?,?)""",
                 (lid, data['check_date'], data['half_year'], data['checker_name'],
                  json.dumps(data['items'], ensure_ascii=False), data.get('overall_result','pass'),
                  data.get('corrective_actions',''), data.get('ceo_signature','')))
    conn.commit(); conn.close()
    return jsonify({"id": lid}), 201


# ─── API: 경영책임자 반기 점검 확인 ───
@app.route('/api/ceo-reviews', methods=['GET'])
def get_ceo_reviews():
    conn = get_db()
    rows = conn.execute("SELECT * FROM ceo_reviews ORDER BY review_date DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route('/api/ceo-reviews', methods=['POST'])
def create_ceo_review():
    data = request.json
    rid = str(uuid.uuid4())
    conn = get_db()
    conn.execute("""INSERT INTO ceo_reviews (id,review_date,half_year,review_type,summary,findings,actions,ceo_name,ceo_signature)
                    VALUES (?,?,?,?,?,?,?,?,?)""",
                 (rid, data['review_date'], data['half_year'], data['review_type'],
                  data['summary'], data.get('findings',''), data.get('actions',''),
                  data['ceo_name'], data.get('ceo_signature','')))
    conn.commit(); conn.close()
    return jsonify({"id": rid}), 201


# ─── API: 대시보드 통계 ───
@app.route('/api/dashboard', methods=['GET'])
def get_dashboard():
    conn = get_db()
    now = datetime.now()
    year = now.year
    month = now.month

    # 이번 달 점검 횟수
    inspections_month = conn.execute(
        "SELECT COUNT(*) FROM inspections WHERE strftime('%Y-%m', inspection_date)=?",
        (f"{year}-{month:02d}",)
    ).fetchone()[0]

    # 전체 점검 횟수
    inspections_total = conn.execute("SELECT COUNT(*) FROM inspections").fetchone()[0]

    # 미해결 위험요인
    open_hazards = conn.execute("SELECT COUNT(*) FROM hazard_records WHERE status='open'").fetchone()[0]

    # 이번 달 교육 횟수
    trainings_month = conn.execute(
        "SELECT COUNT(*) FROM safety_trainings WHERE strftime('%Y-%m', training_date)=?",
        (f"{year}-{month:02d}",)
    ).fetchone()[0]

    # 미답변 의견
    pending_opinions = conn.execute("SELECT COUNT(*) FROM worker_opinions WHERE status='pending'").fetchone()[0]

    # 최근 반기 점검
    latest_ceo_review = conn.execute("SELECT * FROM ceo_reviews ORDER BY review_date DESC LIMIT 1").fetchone()

    conn.close()
    return jsonify({
        "inspections_month": inspections_month,
        "inspections_total": inspections_total,
        "open_hazards": open_hazards,
        "trainings_month": trainings_month,
        "pending_opinions": pending_opinions,
        "latest_ceo_review": dict(latest_ceo_review) if latest_ceo_review else None,
    })


# ─── API: PDF 생성 ───
@app.route('/api/inspections/<iid>/pdf', methods=['GET'])
def generate_pdf(iid):
    conn = get_db()
    ins = conn.execute("SELECT * FROM inspections WHERE id=?", (iid,)).fetchone()
    if not ins:
        conn.close()
        return jsonify({"error": "not found"}), 404

    items = conn.execute(
        "SELECT * FROM inspection_items WHERE inspection_id=? ORDER BY category_title, id",
        (iid,)
    ).fetchall()
    conn.close()

    ins = dict(ins)
    items = [dict(i) for i in items]

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    font = FONT_NAME
    fontB = FONT_BOLD

    def draw_footer(c):
        c.setFillColor(HexColor('#999999'))
        c.setFont(font, 7)
        c.drawCentredString(w / 2, 30,
            '본 점검 기록은 「중대재해 처벌 등에 관한 법률」에 따른 경영책임자의 안전보건 확보의무 이행 증빙자료입니다.')
        c.drawCentredString(w / 2, 20,
            '통영예선 | 생성일시: ' + datetime.now().strftime("%Y-%m-%d %H:%M"))

    def new_page(c):
        draw_footer(c)
        c.showPage()
        c.setFont(font, 8)
        c.setFillColor(HexColor('#999999'))
        c.drawRightString(w - 30, h - 25, '통영예선 안전점검 보고서 (계속)')
        return h - 50

    # ─── 헤더 ───
    c.setFillColor(HexColor('#1a2744'))
    c.rect(0, h - 85, w, 85, fill=1, stroke=0)
    c.setFillColor(HexColor('#ffffff'))
    c.setFont(fontB, 20)
    c.drawCentredString(w / 2, h - 38, '통영예선 안전점검 보고서')
    c.setFont(font, 11)
    freq_label = '매일 운항 전 점검' if ins['frequency'] == 'daily' else '매주 정기 점검' if ins['frequency'] == 'weekly' else '반기 경영책임자 점검 (시행령§4·§5)'
    c.drawCentredString(w / 2, h - 58, freq_label)
    c.setFont(font, 8)
    c.drawCentredString(w / 2, h - 74, '중대재해처벌법 제4조·제5조 이행 증빙')

    y = h - 110

    # ─── 점검 정보 박스 ───
    box_h = 85
    c.setFillColor(HexColor('#f8f9fc'))
    c.roundRect(30, y - box_h, w - 60, box_h, 6, fill=1, stroke=0)
    c.setStrokeColor(HexColor('#d0d7e3'))
    c.setLineWidth(0.5)
    c.roundRect(30, y - box_h, w - 60, box_h, 6, fill=0, stroke=1)

    info_items = [
        ('점검일시', ins['inspection_date'][:19].replace('T', ' ')),
        ('점검자', ins['crew_name'] + ' (' + ins['crew_position'] + ')'),
        ('점검유형', freq_label),
        ('점검결과', str(ins['checked_count']) + '/' + str(ins['total_count']) + ' 항목 확인'),
    ]
    iy = y - 18
    for label, value in info_items:
        c.setFont(font, 9)
        c.setFillColor(HexColor('#888888'))
        c.drawString(48, iy, label)
        c.setFillColor(HexColor('#222222'))
        c.setFont(fontB, 10)
        c.drawString(130, iy, value)
        iy -= 17

    y -= (box_h + 20)

    # ─── 체크리스트 ───
    current_cat = None
    for item in items:
        if y < 65:
            y = new_page(c)

        if item['category_title'] != current_cat:
            current_cat = item['category_title']
            if y < 90:
                y = new_page(c)
            c.setFillColor(HexColor('#e8edf5'))
            c.roundRect(30, y - 4, w - 60, 22, 3, fill=1, stroke=0)
            c.setFillColor(HexColor('#1a2744'))
            c.setFont(fontB, 10)
            c.drawString(42, y + 2, current_cat)
            y -= 28

        # 체크박스
        if item['is_checked']:
            c.setFillColor(HexColor('#2870ea'))
            c.roundRect(44, y, 12, 12, 2, fill=1, stroke=0)
            c.setFillColor(HexColor('#ffffff'))
            c.setFont(font, 8)
            c.drawCentredString(50, y + 2, 'V')
        else:
            c.setStrokeColor(HexColor('#cccccc'))
            c.setLineWidth(0.8)
            c.roundRect(44, y, 12, 12, 2, fill=0, stroke=1)
            c.setFillColor(HexColor('#ef4444'))
            c.setFont(font, 8)
            c.drawCentredString(50, y + 2, 'X')

        c.setFillColor(HexColor('#333333'))
        c.setFont(font, 9)
        c.drawString(64, y + 2, item['item_text'])
        y -= 19

    # ─── 특이사항 ───
    if ins.get('remarks') and ins['remarks'].strip():
        if y < 100:
            y = new_page(c)
        y -= 8
        c.setFillColor(HexColor('#fff8e1'))
        remark_h = 50
        c.roundRect(30, y - remark_h + 15, w - 60, remark_h, 4, fill=1, stroke=0)
        c.setStrokeColor(HexColor('#f0d080'))
        c.setLineWidth(0.5)
        c.roundRect(30, y - remark_h + 15, w - 60, remark_h, 4, fill=0, stroke=1)
        c.setFillColor(HexColor('#b8860b'))
        c.setFont(fontB, 9)
        c.drawString(42, y + 5, '특이사항')
        c.setFillColor(HexColor('#333333'))
        c.setFont(font, 9)
        text = ins['remarks']
        text_y = y - 10
        max_chars = 65
        while text and text_y > (y - remark_h + 20):
            line = text[:max_chars]
            text = text[max_chars:]
            c.drawString(42, text_y, line)
            text_y -= 14
        y -= (remark_h + 10)

    # ─── 서명 ───
    if ins.get('signature_data') and ins['signature_data'].startswith('data:image'):
        if y < 110:
            y = new_page(c)
        y -= 10
        c.setFillColor(HexColor('#333333'))
        c.setFont(fontB, 9)
        c.drawString(42, y, '전자서명:')
        c.setFont(font, 8)
        c.setFillColor(HexColor('#888888'))
        c.drawString(100, y, ins['crew_name'] + ' (' + ins['crew_position'] + ')')
        try:
            sig_b64 = ins['signature_data'].split(',')[1]
            sig_bytes = base64.b64decode(sig_b64)
            sig_img = ImageReader(io.BytesIO(sig_bytes))
            c.drawImage(sig_img, 42, y - 60, width=150, height=50,
                        preserveAspectRatio=True, mask='auto')
        except:
            pass
        y -= 70

    # ─── 푸터 ───
    draw_footer(c)
    c.save()
    buf.seek(0)

    filename = f"안전점검보고서_{ins['inspection_date'][:10]}_{ins['crew_name']}.pdf"
    return send_file(buf, mimetype='application/pdf', as_attachment=True, download_name=filename)


# ─── 정적 파일 서빙 ───
@app.route('/')
def index():
    return send_from_directory('static', 'crew.html')


@app.route('/admin')
def admin():
    return send_from_directory('static', 'admin.html')


@app.route('/<path:path>')
def serve_static(path):
    return send_from_directory('static', path)


if __name__ == '__main__':
    init_db()
    print("=" * 50)
    print("  통영예선 안전점검 관리 시스템")
    print("  선원용: http://localhost:5000")
    print("  관리자: http://localhost:5000/admin")
    print("=" * 50)
    app.run(host='0.0.0.0', port=5000, debug=True)
