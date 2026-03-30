import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import "./App.css";

const API = import.meta.env.VITE_API_BASE || "http://localhost:8000";

const tabs = [
  { key: "dashboard", label: "대시보드" },
  { key: "mailbox", label: "메일함" },
  { key: "trash", label: "휴지통" },
  { key: "sort", label: "정렬" },
  { key: "profile", label: "프로필" },
];

const initialAccount = {
  provider: "gmail",
  email: "",
  imap_host: "imap.gmail.com",
  imap_port: 993,
  use_ssl: true,
  auth_type: "oauth2",
  credential: "",
};

const PROVIDER_PRESETS = {
  gmail: { imap_host: "imap.gmail.com", imap_port: 993, use_ssl: true, auth_type: "oauth2" },
  naver: { imap_host: "imap.naver.com", imap_port: 993, use_ssl: true, auth_type: "password" },
  daum: { imap_host: "imap.daum.net", imap_port: 993, use_ssl: true, auth_type: "password" },
  custom: { imap_host: "", imap_port: 993, use_ssl: true, auth_type: "password" },
};

const APP_PASSWORD_GUIDES = {
  naver: "https://help.naver.com/notice/noticeView.help?lang=ko&noticeNo=27581&serviceNo=30029",
  daum: "https://cs.daum.net/m/faq/site/43/cat/9234/faq/33671",
  custom: "https://support.google.com/accounts/answer/185833",
};

const initialSync = {
  days: 7,
  limit_per_folder: 200,
  all_folders: false,
};

function statusClass(text) {
  if (!text) return "";
  const t = text.toLowerCase();
  if (t.includes("failed") || t.includes("error") || t.includes("실패")) return "error";
  if (t.includes("success") || t.includes("완료") || t.includes("saved")) return "success";
  return "info";
}

function getErrorDetail(error) {
  return String(error?.response?.data?.detail ?? error?.message ?? "unknown_error");
}

function mapProviderError(provider, rawDetail, actionLabel) {
  const providerKey = (provider || "custom").toLowerCase();
  const raw = String(rawDetail || "");
  const lower = raw.toLowerCase();

  if (
    lower.includes("timed out") ||
    lower.includes("timeout") ||
    lower.includes("getaddrinfo") ||
    lower.includes("name or service not known") ||
    lower.includes("network is unreachable")
  ) {
    return `${actionLabel} 실패: 네트워크 또는 IMAP 주소 문제입니다. IMAP Host/Port와 인터넷 연결을 확인하세요. (${raw})`;
  }

  if (lower.includes("ssl") || lower.includes("tls")) {
    return `${actionLabel} 실패: SSL/TLS 설정이 맞지 않습니다. SSL 사용 여부와 포트(일반적으로 993)를 확인하세요. (${raw})`;
  }

  if (lower.includes("redirect_uri_mismatch")) {
    return `${actionLabel} 실패: Google OAuth Redirect URI 설정이 일치하지 않습니다. Google Cloud Console의 Redirect URI와 .env 값을 동일하게 맞추세요. (${raw})`;
  }

  if (lower.includes("invalid_grant")) {
    return `${actionLabel} 실패: OAuth 인증 정보가 만료되었거나 잘못되었습니다. 다시 Google 연동을 진행하세요. (${raw})`;
  }

  if (
    lower.includes("authentication") ||
    lower.includes("invalid credentials") ||
    lower.includes("login failed") ||
    lower.includes("username and password not accepted") ||
    lower.includes("web login required") ||
    lower.includes("application-specific password required")
  ) {
    if (providerKey === "naver") {
      return `${actionLabel} 실패: 네이버 앱 비밀번호 또는 2단계 인증 설정을 확인하세요. 일반 로그인 비밀번호는 사용할 수 없습니다. (${raw})`;
    }
    if (providerKey === "daum") {
      return `${actionLabel} 실패: Daum 앱 비밀번호 또는 2단계 인증 설정을 확인하세요. 일반 로그인 비밀번호는 사용할 수 없습니다. (${raw})`;
    }
    if (providerKey === "gmail") {
      return `${actionLabel} 실패: Gmail 인증 오류입니다. Google OAuth로 다시 연동하거나(권장), 앱 비밀번호 사용 시 2단계 인증/앱 비밀번호를 확인하세요. (${raw})`;
    }
    return `${actionLabel} 실패: 인증 정보가 올바르지 않습니다. 앱 비밀번호(또는 OAuth 재연동)를 확인하세요. (${raw})`;
  }

  return `${actionLabel} 실패: ${raw}`;
}

export default function App() {
  const [activeTab, setActiveTab] = useState("dashboard");
  const [status, setStatus] = useState("준비됨");
  const [accountForm, setAccountForm] = useState(initialAccount);
  const [syncOptions, setSyncOptions] = useState(initialSync);
  const [accounts, setAccounts] = useState([]);
  const [messages, setMessages] = useState([]);
  const [groups, setGroups] = useState([]);
  const [notifications, setNotifications] = useState([]);
  const [deletedMessages, setDeletedMessages] = useState([]);
  const [cleanupQueue, setCleanupQueue] = useState([]);
  const [query, setQuery] = useState("");
  const [groupFilter, setGroupFilter] = useState("");
  const [selectedIds, setSelectedIds] = useState([]);
  const [selectedDeletedIds, setSelectedDeletedIds] = useState([]);
  const [detailMessage, setDetailMessage] = useState(null);
  const [connectionTested, setConnectionTested] = useState(false);
  const [connectionTesting, setConnectionTesting] = useState(false);

  const headers = useMemo(() => ({ "Content-Type": "application/json" }), []);
  const statusTone = statusClass(status);
  const providerKey = (accountForm.provider || "custom").toLowerCase();
  const isGoogleProvider = providerKey === "gmail";
  const appGuideUrl = APP_PASSWORD_GUIDES[providerKey] || APP_PASSWORD_GUIDES.custom;

  const loadAccounts = async () => {
    const res = await axios.get(`${API}/accounts`);
    setAccounts(res.data.accounts || []);
  };

  const loadMessages = async (opts = {}) => {
    const params = new URLSearchParams();
    params.set("limit", "300");
    const q = opts.q ?? query;
    const groupName = opts.group_name ?? groupFilter;
    if (q) params.set("q", q);
    if (groupName) params.set("group_name", groupName);
    const res = await axios.get(`${API}/messages?${params.toString()}`);
    const rows = res.data.messages || [];
    setMessages(rows);
    setSelectedIds([]);
    if (detailMessage) {
      setDetailMessage(rows.find((m) => m.id === detailMessage.id) || null);
    }
  };

  const loadGroups = async () => {
    const res = await axios.get(`${API}/groups`);
    setGroups(res.data.groups || []);
  };

  const loadNotifications = async () => {
    const res = await axios.get(`${API}/notifications/deletion?days_ahead=7&mark_notified=true`);
    setNotifications(res.data.items || []);
  };

  const loadDeletedMessages = async () => {
    const res = await axios.get(`${API}/messages?include_deleted=true&limit=300`);
    const all = res.data.messages || [];
    setDeletedMessages(all.filter((m) => Number(m.deleted) === 1));
    setSelectedDeletedIds([]);
  };

  const loadCleanupQueue = async () => {
    const res = await axios.get(`${API}/cleanup/queue?status=pending&limit=200`);
    setCleanupQueue(res.data.items || []);
  };

  const refreshAll = async () => {
    await Promise.all([
      loadAccounts(),
      loadMessages(),
      loadGroups(),
      loadNotifications(),
      loadDeletedMessages(),
      loadCleanupQueue(),
    ]);
  };

  useEffect(() => {
    refreshAll().catch((e) => setStatus(`초기 로딩 실패: ${getErrorDetail(e)}`));
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const oauth = params.get("oauth");
    if (!oauth) return;

    if (oauth === "success") {
      const email = params.get("email") || "";
      setStatus(`Google OAuth 연동 완료${email ? `: ${email}` : ""}`);
      refreshAll().catch((e) => setStatus(`OAuth 이후 데이터 갱신 실패: ${getErrorDetail(e)}`));
    } else {
      setStatus(`Google OAuth 오류: ${params.get("message") || "unknown_error"}`);
    }

    const cleanUrl = `${window.location.origin}${window.location.pathname}${window.location.hash}`;
    window.history.replaceState({}, document.title, cleanUrl);
  }, []);

  const onAccountChange = (key, value) => {
    setAccountForm((prev) => ({ ...prev, [key]: value }));
    if (key !== "provider") setConnectionTested(false);
  };

  const onProviderChange = (provider) => {
    const selected = (provider || "custom").toLowerCase();
    const preset = PROVIDER_PRESETS[selected] || PROVIDER_PRESETS.custom;
    setAccountForm((prev) => ({
      ...prev,
      provider: selected,
      imap_host: preset.imap_host,
      imap_port: preset.imap_port,
      use_ssl: preset.use_ssl,
      auth_type: preset.auth_type,
      credential: "",
    }));
    setConnectionTested(false);
  };

  const onSyncChange = (key, value) => {
    setSyncOptions((prev) => ({ ...prev, [key]: value }));
  };

  const startGoogleOAuth = async () => {
    const email = accountForm.email.trim();
    if (!email) {
      setStatus("Google 계정 이메일을 입력해 주세요.");
      return;
    }
    setStatus("Google OAuth 인증 페이지로 이동합니다...");
    try {
      const res = await axios.post(
        `${API}/oauth/google/start`,
        {
          email,
          provider: "gmail",
          imap_host: accountForm.imap_host || "imap.gmail.com",
          imap_port: Number(accountForm.imap_port) || 993,
          use_ssl: Boolean(accountForm.use_ssl),
          frontend_redirect: window.location.origin,
        },
        { headers }
      );
      const authUrl = res?.data?.auth_url;
      if (!authUrl) throw new Error("auth_url missing");
      window.location.href = authUrl;
    } catch (e) {
      setStatus(mapProviderError("gmail", getErrorDetail(e), "Google OAuth 시작"));
    }
  };

  const testAccount = async () => {
    const email = accountForm.email.trim();
    const credential = (accountForm.credential || "").trim();
    if (!email || !credential) {
      setStatus("이메일과 앱 비밀번호를 입력해 주세요.");
      return;
    }

    setConnectionTesting(true);
    setStatus("연결 테스트 중...");
    try {
      const res = await axios.post(
        `${API}/accounts/test`,
        {
          provider: providerKey,
          email,
          imap_host: accountForm.imap_host,
          imap_port: Number(accountForm.imap_port),
          use_ssl: Boolean(accountForm.use_ssl),
          auth_type: "password",
          credential,
        },
        { headers }
      );
      setConnectionTested(true);
      setStatus(`연결 성공: ${(res.data.capabilities_sample || []).slice(0, 4).join(", ")}`);
    } catch (e) {
      setConnectionTested(false);
      setStatus(mapProviderError(providerKey, getErrorDetail(e), "연결 테스트"));
    } finally {
      setConnectionTesting(false);
    }
  };

  const saveAccount = async () => {
    if (!connectionTested) {
      setStatus("먼저 연결 테스트를 통과해 주세요.");
      return;
    }

    setStatus("계정 저장 중...");
    try {
      await axios.post(
        `${API}/accounts`,
        {
          provider: providerKey,
          email: accountForm.email.trim(),
          imap_host: accountForm.imap_host,
          imap_port: Number(accountForm.imap_port),
          use_ssl: Boolean(accountForm.use_ssl),
          auth_type: "password",
          credential: (accountForm.credential || "").trim(),
        },
        { headers }
      );
      setAccountForm((prev) => ({ ...prev, credential: "" }));
      setConnectionTested(false);
      await loadAccounts();
      setStatus("계정 저장 완료");
    } catch (e) {
      setStatus(mapProviderError(providerKey, getErrorDetail(e), "계정 저장"));
    }
  };

  const syncSingleAccount = async (accountId) => {
    setStatus(`계정 #${accountId} 동기화 중...`);
    try {
      await axios.post(`${API}/accounts/${accountId}/sync`, syncOptions, { headers });
      await refreshAll();
      setStatus(`계정 #${accountId} 동기화 완료`);
    } catch (e) {
      const provider = accounts.find((acc) => acc.id === accountId)?.provider || "custom";
      setStatus(mapProviderError(provider, getErrorDetail(e), "계정 동기화"));
    }
  };

  const syncAllAccounts = async () => {
    setStatus("전체 계정 동기화 중...");
    try {
      await axios.post(`${API}/sync/all`, syncOptions, { headers });
      await refreshAll();
      setStatus("전체 동기화 완료");
    } catch (e) {
      setStatus(`전체 동기화 실패: ${getErrorDetail(e)}`);
    }
  };

  const rebuildGroups = async () => {
    setStatus("그룹 분류 중...");
    try {
      await axios.post(`${API}/groups/rebuild`, {}, { headers });
      await Promise.all([loadMessages(), loadGroups(), loadNotifications(), loadCleanupQueue()]);
      setStatus("그룹 분류 완료");
    } catch (e) {
      setStatus(`그룹 분류 실패: ${e?.response?.data?.detail ?? e.message}`);
    }
  };

  const runAutoRule = async () => {
    setStatus("자동 정리 규칙 실행 중...");
    try {
      const res = await axios.post(`${API}/rules/run`, { retention_days: 30 }, { headers });
      await Promise.all([loadNotifications(), loadCleanupQueue(), loadMessages()]);
      setStatus(`자동 정리 예약 완료: ${res.data.queued}건`);
    } catch (e) {
      setStatus(`자동 정리 실패: ${e?.response?.data?.detail ?? e.message}`);
    }
  };

  const runScheduledCleanup = async (dryRun) => {
    setStatus(dryRun ? "삭제 예정 미리보기..." : "기한 도래 삭제 실행 중...");
    try {
      const res = await axios.post(`${API}/cleanup/run`, { dry_run: dryRun, limit: 300 }, { headers });
      if (dryRun) {
        setStatus(`삭제 예정 ${res.data.count}건`);
      } else {
        await refreshAll();
        setStatus(`기한 도래 삭제 완료: ${res.data.deleted_count}건`);
      }
    } catch (e) {
      setStatus(`예약 삭제 실패: ${e?.response?.data?.detail ?? e.message}`);
    }
  };

  const searchMessages = async () => {
    setStatus("메일 조회 중...");
    try {
      await loadMessages();
      setStatus("메일 조회 완료");
    } catch (e) {
      setStatus(`조회 실패: ${e?.response?.data?.detail ?? e.message}`);
    }
  };

  const toggleMessage = (id) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((v) => v !== id) : [...prev, id]));
  };

  const trashSelected = async (dryRun) => {
    if (selectedIds.length === 0) {
      setStatus("먼저 메일을 선택해 주세요.");
      return;
    }

    setStatus(dryRun ? "삭제 미리보기 실행..." : "선택 메일 삭제 실행...");
    try {
      const res = await axios.post(
        `${API}/messages/bulk-trash`,
        { message_ids: selectedIds, dry_run: dryRun },
        { headers }
      );
      if (dryRun) {
        setStatus(`삭제 대상 ${res.data.count}건`);
        return;
      }
      await refreshAll();
      setStatus(`삭제 완료 ${res.data.deleted_count}건`);
    } catch (e) {
      setStatus(`삭제 실패: ${e?.response?.data?.detail ?? e.message}`);
    }
  };

  const restoreMessage = async (messageId) => {
    setStatus("메일 복원 중...");
    try {
      const res = await axios.post(`${API}/messages/restore`, { message_ids: [messageId] }, { headers });
      await refreshAll();
      setStatus(`복원 완료 ${res.data.restored_count}건`);
    } catch (e) {
      setStatus(`복원 실패: ${e?.response?.data?.detail ?? e.message}`);
    }
  };

  const toggleDeletedMessage = (messageId) => {
    setSelectedDeletedIds((prev) =>
      prev.includes(messageId) ? prev.filter((id) => id !== messageId) : [...prev, messageId]
    );
  };

  const restoreSelectedDeletedMessages = async () => {
    if (selectedDeletedIds.length === 0) {
      setStatus("복원할 메일을 선택해 주세요.");
      return;
    }
    setStatus("선택 메일 복원 중...");
    try {
      const res = await axios.post(`${API}/messages/restore`, { message_ids: selectedDeletedIds }, { headers });
      await refreshAll();
      setStatus(`일괄 복원 완료 ${res.data.restored_count}건`);
    } catch (e) {
      setStatus(`일괄 복원 실패: ${e?.response?.data?.detail ?? e.message}`);
    }
  };

  const renderDashboard = () => (
    <section className="panel-grid two-col">
      <article className="card">
        <h3>운영 지표</h3>
        <div className="stats-grid">
          <div><p>연동 계정</p><strong>{accounts.length}</strong></div>
          <div><p>메일 건수</p><strong>{messages.length}</strong></div>
          <div><p>삭제 예정</p><strong>{notifications.length}</strong></div>
          <div><p>삭제 완료</p><strong>{deletedMessages.length}</strong></div>
        </div>
      </article>
      <article className="card">
        <h3>빠른 실행</h3>
        <div className="action-row">
          <button className="btn primary" onClick={syncAllAccounts}>전체 동기화</button>
          <button className="btn" onClick={runAutoRule}>자동 정리</button>
          <button className="btn" onClick={() => runScheduledCleanup(true)}>삭제 미리보기</button>
        </div>
      </article>
    </section>
  );

  const renderMailbox = () => (
    <section className="panel-stack">
      <article className="card">
        <div className="toolbar">
          <input className="input" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="보낸사람/제목 검색" />
          <button className="btn primary" onClick={searchMessages}>검색</button>
          <button className="btn" onClick={() => trashSelected(true)}>삭제 미리보기</button>
          <button className="btn danger" onClick={() => trashSelected(false)}>선택 삭제 ({selectedIds.length})</button>
        </div>

        <div className="chip-row">
          <button className={`chip-button ${groupFilter === "" ? "active" : ""}`} onClick={() => { setGroupFilter(""); loadMessages({ group_name: "" }); }}>전체</button>
          {groups.map((g) => (
            <button
              key={g.group_name || "unknown"}
              className={`chip-button ${groupFilter === (g.group_name || "") ? "active" : ""}`}
              onClick={() => {
                setGroupFilter(g.group_name || "");
                loadMessages({ group_name: g.group_name || "" });
              }}
            >
              {(g.group_name || "미분류") + ` (${g.count})`}
            </button>
          ))}
        </div>

        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>선택</th><th>계정</th><th>보낸사람</th><th>제목</th><th>그룹</th><th>삭제예정</th>
              </tr>
            </thead>
            <tbody>
              {messages.map((m) => (
                <tr key={m.id} className={detailMessage?.id === m.id ? "row-active" : ""} onClick={() => setDetailMessage(m)}>
                  <td>
                    <input
                      type="checkbox"
                      checked={selectedIds.includes(m.id)}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => toggleMessage(m.id)}
                    />
                  </td>
                  <td>{m.account_email}</td>
                  <td>{m.from_addr}</td>
                  <td>{m.subject}</td>
                  <td>{m.group_name}</td>
                  <td>{m.scheduled_delete_at || m.delete_scheduled_at || "-"}</td>
                </tr>
              ))}
              {messages.length === 0 && (
                <tr><td colSpan={6} className="empty">메일이 없습니다.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </article>
    </section>
  );

  const renderTrash = () => (
    <section className="panel-grid two-col">
      <article className="card">
        <h3>삭제 예정</h3>
        <ul className="simple-list">
          {cleanupQueue.slice(0, 12).map((q) => (
            <li key={q.queue_id}><strong>{q.account_email}</strong> - {q.subject || "(제목 없음)"} <em>{q.scheduled_delete_at?.slice(0, 10)}</em></li>
          ))}
          {cleanupQueue.length === 0 && <li>삭제 예정 메일이 없습니다.</li>}
        </ul>
        <div className="action-row">
          <button className="btn" onClick={() => runScheduledCleanup(true)}>예정 미리보기</button>
          <button className="btn danger" onClick={() => runScheduledCleanup(false)}>기한 도래 삭제 실행</button>
        </div>
      </article>

      <article className="card">
        <h3>삭제 완료</h3>
        <div className="action-row">
          <button className="btn mini" onClick={restoreSelectedDeletedMessages}>선택 복원 ({selectedDeletedIds.length})</button>
        </div>
        <ul className="simple-list">
          {deletedMessages.slice(0, 12).map((m) => (
            <li key={m.id}>
              <input type="checkbox" checked={selectedDeletedIds.includes(m.id)} onChange={() => toggleDeletedMessage(m.id)} />
              <div>
                <strong>{m.account_email}</strong> - {m.subject || "(제목 없음)"} <em>{(m.updated_at || "").slice(0, 10)}</em>
              </div>
              <button className="btn mini" onClick={() => restoreMessage(m.id)}>복원</button>
            </li>
          ))}
          {deletedMessages.length === 0 && <li>삭제 완료 내역이 없습니다.</li>}
        </ul>
      </article>
    </section>
  );

  const renderSort = () => (
    <section className="panel-stack">
      <article className="card">
        <h3>그룹 기반 자동 정리</h3>
        <p className="muted">스팸/광고 메일은 기본적으로 30일 후 삭제 예약됩니다.</p>
        <div className="action-row">
          <button className="btn" onClick={rebuildGroups}>그룹 분류</button>
          <button className="btn primary" onClick={runAutoRule}>자동 정리 예약 실행</button>
        </div>
      </article>
    </section>
  );

  const renderProfile = () => (
    <section className="panel-stack">
      <article className="card">
        <h3>연동 계정 관리</h3>
        <div className="form-grid">
          <label>
            Provider
            <select className="input" value={providerKey} onChange={(e) => onProviderChange(e.target.value)}>
              <option value="gmail">gmail</option>
              <option value="naver">naver</option>
              <option value="daum">daum</option>
              <option value="custom">custom</option>
            </select>
          </label>
          <label>
            Email
            <input className="input" value={accountForm.email} onChange={(e) => onAccountChange("email", e.target.value)} />
          </label>
          <label>
            IMAP Host
            <input className="input" value={accountForm.imap_host} onChange={(e) => onAccountChange("imap_host", e.target.value)} />
          </label>
          <label>
            IMAP Port
            <input className="input" type="number" value={accountForm.imap_port} onChange={(e) => onAccountChange("imap_port", Number(e.target.value))} />
          </label>
          <label className="checkbox">
            <input type="checkbox" checked={accountForm.use_ssl} onChange={(e) => onAccountChange("use_ssl", e.target.checked)} />
            SSL 사용
          </label>
          {!isGoogleProvider && (
            <label>
              App Password
              <input
                className="input"
                type="password"
                value={accountForm.credential}
                onChange={(e) => onAccountChange("credential", e.target.value)}
                placeholder="일반 로그인 비밀번호가 아니라 앱 비밀번호를 입력하세요."
              />
            </label>
          )}
        </div>

        {!isGoogleProvider && (
          <p className="muted">앱 비밀번호 발급 후 연결 테스트를 통과해야 저장할 수 있습니다.</p>
        )}

        <div className="action-row">
          {isGoogleProvider ? (
            <button className="btn primary" onClick={startGoogleOAuth}>Google로 계정 연동</button>
          ) : (
            <>
              <a className="btn" href={appGuideUrl} target="_blank" rel="noreferrer">앱 비밀번호 발급 가이드</a>
              <button className="btn" onClick={testAccount} disabled={connectionTesting}>
                {connectionTesting ? "연결 테스트 중..." : "연결 테스트"}
              </button>
              <button className="btn primary" onClick={saveAccount} disabled={!connectionTested}>계정 저장</button>
            </>
          )}
          <button className="btn" onClick={refreshAll}>새로고침</button>
        </div>
      </article>

      <article className="card">
        <h3>동기화 설정</h3>
        <div className="form-grid">
          <label>
            조회 기간(일)
            <input className="input" type="number" value={syncOptions.days} onChange={(e) => onSyncChange("days", Number(e.target.value))} />
          </label>
          <label>
            폴더당 최대 개수
            <input className="input" type="number" value={syncOptions.limit_per_folder} onChange={(e) => onSyncChange("limit_per_folder", Number(e.target.value))} />
          </label>
          <label className="checkbox">
            <input type="checkbox" checked={syncOptions.all_folders} onChange={(e) => onSyncChange("all_folders", e.target.checked)} />
            전체 폴더 동기화
          </label>
        </div>
        <div className="action-row">
          <button className="btn primary" onClick={syncAllAccounts}>전체 동기화</button>
        </div>
      </article>

      <article className="card">
        <h3>등록된 계정</h3>
        <ul className="simple-list">
          {accounts.map((acc) => (
            <li key={acc.id}>
              <div>
                <strong>{acc.email}</strong> ({acc.provider}) - {acc.imap_host}:{acc.imap_port}
                <p className="muted">마지막 동기화: {acc.last_sync_at || "없음"}</p>
              </div>
              <button className="btn mini" onClick={() => syncSingleAccount(acc.id)}>동기화</button>
            </li>
          ))}
          {accounts.length === 0 && <li>등록된 계정이 없습니다.</li>}
        </ul>
      </article>
    </section>
  );

  return (
    <div className="app-shell">
      <header className="top-header">
        <div>
          <p className="eyebrow">MailCleaner</p>
          <h1>통합 메일 관리</h1>
        </div>
        <div className={`status-badge ${statusTone}`}>{status}</div>
      </header>

      <main className="content-area">
        {activeTab === "dashboard" && renderDashboard()}
        {activeTab === "mailbox" && renderMailbox()}
        {activeTab === "trash" && renderTrash()}
        {activeTab === "sort" && renderSort()}
        {activeTab === "profile" && renderProfile()}
      </main>

      <nav className="bottom-nav">
        {tabs.map((tab) => (
          <button
            key={tab.key}
            className={`nav-item ${activeTab === tab.key ? "active" : ""}`}
            onClick={() => setActiveTab(tab.key)}
          >
            {tab.label}
          </button>
        ))}
      </nav>
    </div>
  );
}
