# MailCleaner

## 한국어

MailCleaner는 FastAPI와 React로 만든 로컬 우선(local-first) 메일 정리 플랫폼입니다.

처음에는 여러 메일 계정을 한곳에서 정리하는 도구로 시작했고, 현재는 로컬 에이전트가 메일을 조회하고 분류하고 정리할 수 있도록 agent tool 레이어도 함께 제공합니다.

### 주요 기능

- 여러 메일 계정 연동
- Gmail용 Google OAuth 지원
- Naver, Daum, Custom IMAP 계정에 대해 앱 비밀번호 기반 로그인 지원
- 하나 이상의 폴더에서 메일을 로컬 저장소로 동기화
- 메일을 `spam`, `promotion`, `finance`, `social`, `notification` 등으로 그룹화
- 즉시 삭제 대신 기본 30일 보관 후 삭제 예약
- 삭제 전 미리보기 지원
- 삭제된 메일 복원 지원
- `/agent/tools`를 통해 로컬 에이전트가 사용할 수 있는 tool 인터페이스 제공

### 구조

- `backend/core`
  저장소, 계정, 동기화, 그룹화, 정리, 복원 등 공통 비즈니스 로직
- `backend/main.py`
  웹 UI와 agent endpoint를 위한 FastAPI 라우트
- `frontend`
  사람이 직접 사용하는 React 기반 운영 UI
- `openclaw-plugin`
  OpenClaw 연동을 위한 플러그인 스캐폴드

### Docker로 빠르게 실행하기

먼저 `.env.example`을 참고해서 로컬 `.env`를 준비한 뒤, 프로젝트 루트에서 실행합니다.

```powershell
docker compose up --build
```

실행 후 접속 주소:

- 프론트엔드: `http://localhost:5173`
- 백엔드 상태 확인: `http://localhost:8000/health`
- 에이전트 도구 목록: `http://localhost:8000/agent/tools`

중지:

```powershell
docker compose down
```

### 환경 변수

환경 변수 예시는 [.env.example](c:/Users/wondt/mailcleaner/.env.example)에 정리되어 있습니다.

중요한 값:

- `GOOGLE_OAUTH_CLIENT_ID`
- `GOOGLE_OAUTH_CLIENT_SECRET`
- `GOOGLE_OAUTH_REDIRECT_URI`
- `GOOGLE_OAUTH_FRONTEND_REDIRECT`
- `MAILCLEANER_CRED_KEY`

### Agent Tool 테스트

도구 목록 확인:

```powershell
curl http://localhost:8000/agent/tools
```

도구 실행 예시:

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri "http://localhost:8000/agent/tools/list_messages" `
  -ContentType "application/json" `
  -Body '{"arguments":{"limit":10}}'
```

추가 예시는 [backend/agent/README.md](c:/Users/wondt/mailcleaner/backend/agent/README.md)에 정리되어 있습니다.

### GitHub 업로드 전 주의사항

공개 저장소에 올리기 전에 아래 항목이 포함되지 않도록 주의해야 합니다.

- `.env`
- OAuth secret JSON 파일
- 로컬 DB 파일
- `.mailcleaner.key`

이 프로젝트는 이미 [.gitignore](c:/Users/wondt/mailcleaner/.gitignore)를 통해 주요 비밀정보와 로컬 데이터 파일을 제외하도록 설정되어 있습니다.

### 현재 제품 방향

현재 기능 구성이 가장 잘 맞는 방향은 아래 두 가지입니다.

- 안전한 다중 계정 메일 정리 시스템
- 로컬 에이전트가 사용할 수 있는 메일 작업 백엔드

즉, 범용 AI 메일 비서라기보다 "안전하게 정리할 수 있는 메일 운영 도구"와 "에이전트용 메일 액션 인프라" 쪽에 더 가깝습니다.

### 현재 한계

- Gmail이 가장 매끄러운 OAuth 흐름을 지원합니다.
- Naver와 Daum은 여전히 앱 비밀번호 방식에 의존합니다.
- 그룹화는 아직 ML 기반이 아니라 규칙/키워드 기반입니다.
- 그룹화 정확도는 고정 규칙과 키워드 휴리스틱에 의존하기 때문에 한계가 있습니다.
- OpenClaw 플러그인은 아직 스캐폴드 단계이며, 완성된 배포용 플러그인이라기보다 연동 출발점에 가깝습니다.
- 실제 public 서비스로 운영하기에는 승인 제어, 감사 로그, 에러 복구 레이어가 더 필요합니다.

### 다음 단계로 좋은 것들

- 그룹 분류 정확도 향상
- 삭제 실행 전 검토 큐 강화
- agent가 실행한 작업에 대한 승인 및 감사 레이어 추가
- OpenClaw 플러그인 실제 런타임 연동 마무리

---

## English

MailCleaner is a local-first mail cleanup platform built with FastAPI and React.

It started as a multi-account mailbox organizer and now also exposes an agent-facing tool layer so local agents can inspect, group, and clean mail safely.

### What It Does

- Link multiple mail accounts
- Support Google OAuth for Gmail
- Support app-password-based IMAP login for Naver, Daum, and custom providers
- Sync messages from one or more folders into local storage
- Group messages into categories such as `spam`, `promotion`, `finance`, `social`, and `notification`
- Schedule cleanup with a default 30-day retention window instead of immediate deletion
- Preview deletions before execution
- Restore deleted messages
- Expose an agent tool interface on `/agent/tools`

### Architecture

- `backend/core`
  Shared business logic for storage, accounts, sync, grouping, cleanup, and restore flows
- `backend/main.py`
  FastAPI routes for the web UI and local agent endpoints
- `frontend`
  Human-facing React UI for managing accounts and running cleanup actions
- `openclaw-plugin`
  Plugin scaffold for OpenClaw integration

### Quick Start With Docker

Create a local `.env` from `.env.example`, then run from the project root:

```powershell
docker compose up --build
```

Open:

- Frontend: `http://localhost:5173`
- Backend health: `http://localhost:8000/health`
- Agent tools: `http://localhost:8000/agent/tools`

Stop:

```powershell
docker compose down
```

### Environment Variables

See [.env.example](c:/Users/wondt/mailcleaner/.env.example).

Important values:

- `GOOGLE_OAUTH_CLIENT_ID`
- `GOOGLE_OAUTH_CLIENT_SECRET`
- `GOOGLE_OAUTH_REDIRECT_URI`
- `GOOGLE_OAUTH_FRONTEND_REDIRECT`
- `MAILCLEANER_CRED_KEY`

### Agent Tool Testing

List tools:

```powershell
curl http://localhost:8000/agent/tools
```

Invoke a tool:

```powershell
Invoke-RestMethod `
  -Method Post `
  -Uri "http://localhost:8000/agent/tools/list_messages" `
  -ContentType "application/json" `
  -Body '{"arguments":{"limit":10}}'
```

More examples are available in [backend/agent/README.md](c:/Users/wondt/mailcleaner/backend/agent/README.md).

### Before Pushing to GitHub

Make sure the following are not committed:

- `.env`
- OAuth secret JSON files
- local database files
- `.mailcleaner.key`

This repository already ignores the main secret and local data files through [.gitignore](c:/Users/wondt/mailcleaner/.gitignore).

### Current Product Direction

The current feature set makes the most sense when positioned as:

- a safe multi-account mail cleanup system
- a local mail operations backend for agent tools

This is a stronger direction than trying to compete as a generic AI mail assistant.

### Current Limitations

- Gmail currently has the smoothest OAuth flow
- Naver and Daum still rely on app passwords
- Grouping is still rule-based rather than ML-based
- Grouping accuracy is limited because it relies on fixed rules and keyword heuristics
- The OpenClaw plugin is still at the scaffold stage and should be treated as an integration starter rather than a finished plugin
- This is not yet ready to operate as a public production service because approval controls, audit logging, and stronger error recovery still need to be added

### Good Next Steps

- Improve grouping accuracy
- Add richer review queues before cleanup execution
- Add approval and audit layers for agent-initiated actions
- Finalize OpenClaw runtime integration
