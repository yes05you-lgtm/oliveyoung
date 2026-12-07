const STATUS_LABELS = {
  available: "사용 가능",
  pending: "적립 예정",
  expiring_soon: "소멸 임박",
  expired: "기간 만료",
  used: "사용 완료",
  ineligible: "4시간 미만(제외)",
  used_log: "차감 반영",
};

const KIND_LABELS = {
  initial: "기존 보유",
  work: "근무 적립",
  use: "포인트 사용",
};

const NICKNAME_KEY = "oy_nickname";
let currentNickname = "";

function applyNicknameTitle(nick) {
  const titleEl = document.getElementById("app-title");
  if (nick) {
    const fullTitle = `${nick}님의 올리브영 근무 포인트 계산기`;
    titleEl.textContent = fullTitle;
    document.title = fullTitle;
  } else {
    titleEl.textContent = "올리브영 근무 포인트 계산기";
    document.title = "올리브영 근무 포인트 계산기";
  }
}

function openNicknameModal(prefill = "") {
  const modal = document.getElementById("nickname-modal");
  const input = document.getElementById("nickname-input");
  input.value = prefill;
  modal.classList.remove("hidden");
  setTimeout(() => input.focus(), 50);
}

function closeNicknameModal() {
  document.getElementById("nickname-modal").classList.add("hidden");
}

function getLedgerKey() {
  return `oy_ledger_${currentNickname || "default"}`;
}

function getLocalLedger() {
  try {
    const raw = localStorage.getItem(getLedgerKey());
    if (!raw) {
      return { settings: { reference_date: null, weekly_work_days: [] }, initial_points: [], work_logs: [], use_logs: [] };
    }
    return JSON.parse(raw);
  } catch {
    return { settings: { reference_date: null, weekly_work_days: [] }, initial_points: [], work_logs: [], use_logs: [] };
  }
}

function saveLocalLedger(ledger) {
  if (!ledger) return;
  localStorage.setItem(getLedgerKey(), JSON.stringify(ledger));
}

function apiFetch(url, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (currentNickname) {
    headers["X-Nickname"] = encodeURIComponent(currentNickname);
  }
  return fetch(url, { ...options, headers });
}

const weeklyDays = new Set();

function formatPoints(value) {
  return `${Number(value || 0).toLocaleString("ko-KR")} P`;
}

function getTodayISO() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function showAlert(message, isSuccess = false) {
  const box = document.getElementById("alert-box");
  if (!message) {
    box.classList.add("hidden");
    box.textContent = "";
    return;
  }
  box.textContent = message;
  box.className = isSuccess ? "alert success" : "alert";
}

function syncWeeklyChips() {
  document.querySelectorAll("#weekly-days-group .weekday-chip").forEach((btn) => {
    const day = btn.dataset.day;
    btn.classList.toggle("active", weeklyDays.has(day));
  });
}

function formatStatusBadge(item) {
  const label = STATUS_LABELS[item.status] || item.status;
  let dDayText = "";

  if (item.status === "available" || item.status === "expiring_soon") {
    dDayText = item.days_left === 0 ? " (D-Day)" : ` (D-${item.days_left})`;
  } else if (item.status === "pending") {
    dDayText = ` (${item.earned_date})`;
  } else if (item.status === "expired") {
    dDayText = ` (${Math.abs(item.days_left)}일 지남)`;
  }

  const span = document.createElement("span");
  span.className = `badge badge-${item.status}`;
  span.textContent = `${label}${dDayText}`;
  return span;
}

function renderLedger(data) {
  const summary = data.summary || {};
  document.getElementById("sum-available").textContent = formatPoints(summary.available_points);
  document.getElementById("sum-pending").textContent = formatPoints(summary.pending_points);
  document.getElementById("sum-expiring").textContent = formatPoints(summary.expiring_soon_points);
  document.getElementById("sum-expired").textContent = formatPoints(summary.expired_points);

  const timelineBody = document.getElementById("timeline-table-body");
  timelineBody.innerHTML = "";
  const timeline = data.timeline || [];

  if (timeline.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 8;
    td.className = "empty";
    td.textContent = "등록된 적립 및 사용 내역이 없습니다.";
    tr.appendChild(td);
    timelineBody.appendChild(tr);
  } else {
    timeline.forEach((item) => {
      const tr = document.createElement("tr");

      // 구분 배지
      const kindTd = document.createElement("td");
      const kindBadge = document.createElement("span");
      kindBadge.className = `badge badge-kind-${item.kind}`;
      kindBadge.textContent = KIND_LABELS[item.kind] || item.kind;
      kindTd.appendChild(kindBadge);
      tr.appendChild(kindTd);

      // 내용
      const detailTd = document.createElement("td");
      detailTd.textContent = item.detail;
      tr.appendChild(detailTd);

      // 포인트 변동
      const changeTd = document.createElement("td");
      if (item.points_change > 0) {
        changeTd.className = "plus-point";
        changeTd.textContent = `+${formatPoints(item.points_change)}`;
      } else if (item.points_change < 0) {
        changeTd.className = "minus-point";
        changeTd.textContent = `-${formatPoints(Math.abs(item.points_change))}`;
      } else {
        changeTd.textContent = "0 P";
      }
      tr.appendChild(changeTd);

      // 잔여 포인트
      const remTd = document.createElement("td");
      remTd.textContent = item.remaining_points !== null && item.remaining_points !== undefined
        ? formatPoints(item.remaining_points)
        : "-";
      tr.appendChild(remTd);

      // 적립일
      const earnedTd = document.createElement("td");
      earnedTd.textContent = item.earned_date || "-";
      tr.appendChild(earnedTd);

      // 만료일
      const expireTd = document.createElement("td");
      expireTd.textContent = item.expire_date || "-";
      tr.appendChild(expireTd);

      // 상태 / D-Day
      const statusTd = document.createElement("td");
      if (item.kind === "use") {
        const useBadge = document.createElement("span");
        useBadge.className = "badge badge-used";
        useBadge.textContent = "사용 완료";
        statusTd.appendChild(useBadge);
      } else {
        statusTd.appendChild(formatStatusBadge(item));
      }
      tr.appendChild(statusTd);

      // 삭제 버튼
      const deleteTd = document.createElement("td");
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn-delete";
      delBtn.textContent = "삭제";
      delBtn.addEventListener("click", () => handleDeleteItem(item.kind, item.id));
      deleteTd.appendChild(delBtn);
      tr.appendChild(deleteTd);

      timelineBody.appendChild(tr);
    });
  }

  if (data.settings) {
    if (data.settings.reference_date) {
      const todayISO = getTodayISO();
      document.getElementById("ref-date").value =
        data.settings.reference_date > todayISO ? data.settings.reference_date : todayISO;
    }
    if (Array.isArray(data.settings.weekly_work_days)) {
      weeklyDays.clear();
      data.settings.weekly_work_days.forEach((d) => weeklyDays.add(d));
      syncWeeklyChips();
    }
  }

  if (data.ledger) {
    saveLocalLedger(data.ledger);
  }

  if (Array.isArray(data.errors) && data.errors.length > 0) {
    showAlert(data.errors.join(" / "), false);
  }

  console.log("[RENDER]  요약 카드 및 통합 내역 테이블 렌더링 완료");
}

async function fetchPoints() {
  console.log("[FETCH]   포인트 현황 조회 요청");
  try {
    const res = await apiFetch("/api/points", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ledger: getLocalLedger() }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "포인트 현황을 불러오지 못했습니다.");
    }
    renderLedger(data);
  } catch (err) {
    console.error("[ERROR]   요청 중 오류 발생:", err.message);
    showAlert(err.message, false);
  }
}

async function handleInitialSubmit(event) {
  event.preventDefault();
  const reference_date = document.getElementById("ref-date").value;
  const total_points = document.getElementById("total-points").value;
  const expire_date = document.getElementById("initial-expire-date").value;
  const expiring_points = document.getElementById("expiring-points").value;
  const weekly_work_days = Array.from(weeklyDays);

  console.log(`[ADD]     기준 설정 요청 (현재일: ${reference_date}, 보유: ${total_points}P, 소멸일: ${expire_date}, 소멸: ${expiring_points}P, 소정근무일: ${weekly_work_days.join(",")})`);
  try {
    const res = await apiFetch("/api/initial", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ledger: getLocalLedger(),
        reference_date,
        total_points,
        expire_date,
        expiring_points,
        weekly_work_days,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "기준 정보 등록에 실패했습니다.");
    }
    document.getElementById("total-points").value = "";
    document.getElementById("expiring-points").value = "";
    showAlert("현재 보유 포인트 및 주 소정 근무일(적립 예정)이 반영되었습니다.", true);
    renderLedger(data);
  } catch (err) {
    console.error("[ERROR]   요청 중 오류 발생:", err.message);
    showAlert(err.message, false);
  }
}

async function handleWorkSubmit(event) {
  event.preventDefault();
  const work_date = document.getElementById("work-date").value;
  const hours = document.getElementById("work-hours").value;

  console.log(`[ADD]     근무 기록 등록 요청 (${work_date}, ${hours}시간, 4000P)`);
  try {
    const res = await apiFetch("/api/work", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ledger: getLocalLedger(), work_date, hours }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "근무 기록 등록에 실패했습니다.");
    }
    showAlert("근무 기록이 적립 및 사용 내역에 추가되었습니다.", true);
    renderLedger(data);
  } catch (err) {
    console.error("[ERROR]   요청 중 오류 발생:", err.message);
    showAlert(err.message, false);
  }
}

async function handleUseSubmit(event) {
  event.preventDefault();
  const use_date = document.getElementById("use-date").value;
  const amount = document.getElementById("use-amount").value;
  const memo = document.getElementById("use-memo").value;

  console.log(`[USE]     포인트 사용 등록 요청 (${use_date}, ${amount}P)`);
  try {
    const res = await apiFetch("/api/use", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ledger: getLocalLedger(), use_date, amount, memo }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "포인트 사용 등록에 실패했습니다.");
    }
    document.getElementById("use-amount").value = "";
    document.getElementById("use-memo").value = "";
    showAlert("포인트 사용 내역이 반영되었습니다.", true);
    renderLedger(data);
  } catch (err) {
    console.error("[ERROR]   요청 중 오류 발생:", err.message);
    showAlert(err.message, false);
  }
}

async function handleDeleteItem(kind, id) {
  if (!id) return;
  try {
    const res = await apiFetch(`/api/item/${kind}/${id}`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ledger: getLocalLedger() }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "내역 삭제에 실패했습니다.");
    }
    showAlert("선택한 내역이 삭제되었습니다.", true);
    renderLedger(data);
  } catch (err) {
    console.error("[ERROR]   요청 중 오류 발생:", err.message);
    showAlert(err.message, false);
  }
}

async function handleReset() {
  if (!confirm("저장된 모든 보유·근무·포인트 사용 내역과 닉네임 설정을 초기화할까요?")) {
    return;
  }
  try {
    const res = await apiFetch("/api/reset", {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ledger: getLocalLedger() }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "초기화에 실패했습니다.");
    }
    localStorage.removeItem(getLedgerKey());
    localStorage.removeItem(NICKNAME_KEY);
    currentNickname = "";
    applyNicknameTitle("");
    weeklyDays.clear();
    syncWeeklyChips();
    showAlert("모든 내역이 초기화되었습니다.", true);
    renderLedger(data);
    openNicknameModal("");
  } catch (err) {
    console.error("[ERROR]   요청 중 오류 발생:", err.message);
    showAlert(err.message, false);
  }
}

function handleNicknameSubmit(event) {
  event.preventDefault();
  const nick = document.getElementById("nickname-input").value.trim();
  if (!nick) {
    return;
  }
  currentNickname = nick;
  localStorage.setItem(NICKNAME_KEY, nick);
  applyNicknameTitle(nick);
  closeNicknameModal();
  showAlert(`${nick}님의 포인트 데이터를 불러왔습니다.`, true);
  fetchPoints();
}

document.addEventListener("DOMContentLoaded", () => {
  const today = getTodayISO();
  document.getElementById("ref-date").value = today;
  document.getElementById("work-date").value = today;
  document.getElementById("use-date").value = today;

  document.querySelectorAll("#weekly-days-group .weekday-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const day = btn.dataset.day;
      if (weeklyDays.has(day)) {
        weeklyDays.delete(day);
      } else {
        weeklyDays.add(day);
      }
      syncWeeklyChips();
    });
  });

  document.getElementById("nickname-form").addEventListener("submit", handleNicknameSubmit);
  document.getElementById("change-nick-btn").addEventListener("click", () => {
    openNicknameModal(currentNickname);
  });
  document.getElementById("initial-form").addEventListener("submit", handleInitialSubmit);
  document.getElementById("work-form").addEventListener("submit", handleWorkSubmit);
  document.getElementById("use-form").addEventListener("submit", handleUseSubmit);
  document.getElementById("reset-btn").addEventListener("click", handleReset);

  console.log("[PAGE]    페이지 로드 완료");
  const savedNick = (localStorage.getItem(NICKNAME_KEY) || "").trim();
  if (savedNick) {
    currentNickname = savedNick;
    applyNicknameTitle(savedNick);
    fetchPoints();
  } else {
    openNicknameModal("");
  }
});
