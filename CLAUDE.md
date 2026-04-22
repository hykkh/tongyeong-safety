# 통영예선 안전점검 관리 시스템

중대재해처벌법 대응 · 예인선 안전관리 프로그램. 경영책임자 안전보건 확보의무 증빙용.

## 구성
- `server.py` — Flask 백엔드 (~1184줄, SQLite + reportlab PDF)
- `static/crew.html` — 선원용 모바일 앱 (체크리스트 + 전자서명)
- `static/admin.html` — 관리자 앱 (선박/선원/체크리스트 관리)
- `data/tongyeong.db` — SQLite DB (영구 저장)
- `README.md` — 사용 설명 (항목/법적 근거)

## 실행
```
run.bat
```
→ http://localhost:5000 (선원) / http://localhost:5000/admin (관리자)

## 의존성
flask, reportlab (requirements.txt)

## 법적 성격 (중요)
본 시스템 기록은 **중대재해처벌법 제4·5조** 안전보건 관리체계 구축·이행 증빙자료로 활용됨.
→ 데이터 무결성·삭제 금지 원칙 최우선

## 백업 정책
- `data/tongyeong.db` 는 gitignore 에 있음
- **별도 정기 백업 필수** (증빙자료이므로 유실 시 법적 리스크)
- 권장: 매주 OneDrive 또는 외부 저장소로 DB 복사

## 수정 시 주의
- 체크리스트 항목 변경은 과거 기록과의 호환 고려 (항목 ID 유지, 추가만)
- PDF 한글 출력은 reportlab 폰트 설정 검토 필요 (`server.py` 내)
- 서명 이미지는 base64 로 DB 에 저장

## 배포
- 현재: localhost 단독 운영
- 운영 권장: Gunicorn + Nginx (README.md 참조)
