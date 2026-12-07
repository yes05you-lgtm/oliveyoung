import json
import logging
import os
import re
import uuid
from datetime import date, datetime, timedelta

logger = logging.getLogger(__name__)

MIN_ELIGIBLE_HOURS = 4.0
DEFAULT_EARN_POINTS = 4000
DEFAULT_EXPIRE_DAYS = 31


def get_profile_path(profiles_dir, nickname):
    """닉네임을 안전한 파일명으로 변환해 프로필 JSON 경로를 반환한다."""
    if not isinstance(nickname, str) or not nickname.strip():
        raise ValueError("닉네임을 입력해 주세요.")
    clean_nick = nickname.strip()
    safe_name = re.sub(r"[^0-9a-zA-Z가-힣_-]", "_", clean_nick)
    if not safe_name:
        raise ValueError("사용할 수 없는 닉네임입니다.")
    os.makedirs(profiles_dir, exist_ok=True)
    return os.path.join(profiles_dir, f"{safe_name}.json")


def parse_date(date_str):
    """YYYY-MM-DD 형식의 날짜 문자열을 date 객체로 변환한다."""
    if not isinstance(date_str, str) or not date_str.strip():
        raise ValueError("날짜를 입력해 주세요. (예: 2026-12-06)")
    try:
        return datetime.strptime(date_str.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("날짜 형식이 올바르지 않습니다. YYYY-MM-DD 형식으로 입력해 주세요.")


def calculate_work_entry(work_date_str, hours, points=DEFAULT_EARN_POINTS, expire_days=DEFAULT_EXPIRE_DAYS):
    """근무 기록 1건에 대해 4시간 이상 적립 여부와 적립일(+1일), 만료일(+31일)을 계산한다."""
    work_dt = parse_date(work_date_str)

    try:
        hours_val = float(hours)
    except (TypeError, ValueError):
        raise ValueError("근무 시간은 숫자로 입력해 주세요.")

    if hours_val <= 0:
        raise ValueError("근무 시간은 0보다 커야 합니다.")

    try:
        points_val = int(points)
    except (TypeError, ValueError):
        raise ValueError("적립 포인트는 숫자로 입력해 주세요.")

    if points_val <= 0:
        raise ValueError("적립 포인트는 0보다 커야 합니다.")

    eligible = hours_val >= MIN_ELIGIBLE_HOURS
    earned_points = points_val if eligible else 0

    earned_dt = work_dt + timedelta(days=1)
    expire_dt = earned_dt + timedelta(days=expire_days)

    logger.info(
        "[CALC] 적립/만료일 계산 완료 (work_date=%s, earned_date=%s, expire_date=%s, eligible=%s)",
        work_dt.isoformat(),
        earned_dt.isoformat(),
        expire_dt.isoformat(),
        eligible,
    )

    return {
        "work_date": work_dt.isoformat(),
        "hours": round(hours_val, 2),
        "eligible": eligible,
        "earned_points": earned_points,
        "earned_date": earned_dt.isoformat(),
        "expire_date": expire_dt.isoformat(),
    }


def evaluate_entry_status(entry, today=None, expiring_soon_days=7):
    """오늘 날짜 기준으로 근무 기록의 상태(적립 예정/사용 가능/소멸 임박/기간 만료 등)와 D-Day를 판별한다."""
    if today is None:
        today = date.today()

    earned_dt = parse_date(entry["earned_date"])
    expire_dt = parse_date(entry["expire_date"])
    days_left = (expire_dt - today).days

    if not entry.get("eligible", False):
        status = "ineligible"
        days_left = None
    elif today < earned_dt:
        status = "pending"
    elif today > expire_dt:
        status = "expired"
    else:
        remaining = entry.get("remaining_points", entry.get("earned_points", 0))
        if remaining <= 0:
            status = "used"
        elif days_left <= expiring_soon_days:
            status = "expiring_soon"
        else:
            status = "available"

    return {
        **entry,
        "days_left": days_left,
        "status": status,
    }


def validate_use_entry(use_date_str, amount, memo=""):
    """포인트 사용 기록 입력값을 검증하고 정제된 딕셔너리를 반환한다."""
    use_dt = parse_date(use_date_str)

    try:
        amount_val = int(amount)
    except (TypeError, ValueError):
        raise ValueError("사용 포인트는 숫자로 입력해 주세요.")

    if amount_val <= 0:
        raise ValueError("사용 포인트는 0보다 커야 합니다.")

    memo_text = str(memo).strip() if memo is not None else ""
    return {
        "use_date": use_dt.isoformat(),
        "amount": amount_val,
        "memo": memo_text,
    }


def calculate_initial_entry(expire_date_str, points, detail="기존 보유 포인트"):
    """기존 보유 포인트(소멸 날짜 + 보유 포인트) 1건을 검증하고 생성한다."""
    expire_dt = parse_date(expire_date_str)

    try:
        points_val = int(points)
    except (TypeError, ValueError):
        raise ValueError("포인트는 숫자로 입력해 주세요.")

    if points_val <= 0:
        raise ValueError("포인트는 0보다 커야 합니다.")

    return {
        "id": f"i_{expire_dt.isoformat().replace('-', '')}_{uuid.uuid4().hex[:6]}",
        "entry_type": "initial",
        "detail": detail,
        "work_date": "1900-01-01",
        "hours": None,
        "eligible": True,
        "earned_points": points_val,
        "earned_date": "1900-01-01",
        "expire_date": expire_dt.isoformat(),
    }


def recalculate_ledger(work_logs, use_logs, initial_points=None, today=None):
    """선입선출(FIFO) 방식으로 포인트 사용 내역을 차감하고 전체 요약(summary)과 통합 내역(timeline)을 계산한다."""
    if today is None:
        today = date.today()
    if initial_points is None:
        initial_points = []

    errors = []
    # 기존 보유 포인트와 근무 적립 포인트를 모두 차감 대상 풀(pool)로 구성
    working_entries = []
    for item in initial_points:
        copy_item = dict(item)
        copy_item.setdefault("entry_type", "initial")
        copy_item.setdefault("earned_date", "1900-01-01")
        copy_item.setdefault("work_date", "1900-01-01")
        copy_item["eligible"] = True
        copy_item["remaining_points"] = copy_item.get("earned_points", 0)
        working_entries.append(copy_item)

    for item in work_logs:
        copy_item = dict(item)
        copy_item.setdefault("entry_type", "work")
        copy_item["remaining_points"] = copy_item.get("earned_points", 0) if copy_item.get("eligible") else 0
        working_entries.append(copy_item)

    sorted_uses = sorted(use_logs, key=lambda u: u["use_date"])

    total_used_applied = 0
    for use in sorted_uses:
        use_dt = parse_date(use["use_date"])
        to_deduct = use["amount"]

        # 사용 시점에 유효하고 잔여 포인트가 있는 적립 건을 만료일 빠른 순(FIFO)으로 정렬
        candidates = [
            w for w in working_entries
            if w.get("eligible")
            and w["remaining_points"] > 0
            and parse_date(w["earned_date"]) <= use_dt <= parse_date(w["expire_date"])
        ]
        candidates.sort(key=lambda w: (w["expire_date"], w["work_date"]))

        for cand in candidates:
            if to_deduct <= 0:
                break
            deduct = min(cand["remaining_points"], to_deduct)
            cand["remaining_points"] -= deduct
            to_deduct -= deduct
            total_used_applied += deduct

        if to_deduct > 0:
            errors.append(
                f"{use['use_date']} 사용 내역({use['amount']:,}P) 중 {to_deduct:,}P는 해당 날짜에 사용 가능한 포인트가 부족하여 반영되지 않았습니다."
            )

    evaluated_all = [evaluate_entry_status(w, today=today) for w in working_entries]
    evaluated_initial = [w for w in evaluated_all if w.get("entry_type") == "initial"]
    evaluated_works = [w for w in evaluated_all if w.get("entry_type") != "initial"]
    evaluated_works.sort(key=lambda w: w["work_date"], reverse=True)
    evaluated_initial.sort(key=lambda w: w["expire_date"])

    available_points = sum(
        w["remaining_points"] for w in evaluated_all if w["status"] in ("available", "expiring_soon")
    )
    pending_points = sum(
        w["remaining_points"] for w in evaluated_all if w["status"] == "pending"
    )
    expiring_soon_points = sum(
        w["remaining_points"] for w in evaluated_all if w["status"] == "expiring_soon"
    )
    expired_points = sum(
        w["remaining_points"] for w in evaluated_all if w["status"] == "expired"
    )

    summary = {
        "available_points": available_points,
        "pending_points": pending_points,
        "expiring_soon_points": expiring_soon_points,
        "expired_points": expired_points,
        "used_points": total_used_applied,
    }

    # 적립 및 사용 통합 타임라인 생성
    timeline = []
    for item in evaluated_initial:
        timeline.append({
            "id": item.get("id"),
            "kind": "initial",
            "sort_date": item["expire_date"],
            "detail": item.get("detail", "기존 보유 포인트"),
            "points_change": item["earned_points"],
            "remaining_points": item["remaining_points"],
            "earned_date": "기존 보유",
            "expire_date": item["expire_date"],
            "status": item["status"],
            "days_left": item["days_left"],
        })

    for item in evaluated_works:
        timeline.append({
            "id": item.get("id"),
            "kind": "work",
            "sort_date": item["expire_date"] if item["eligible"] else item["work_date"],
            "detail": f"{item['work_date']} 근무 ({item['hours']}시간)",
            "points_change": item["earned_points"],
            "remaining_points": item["remaining_points"],
            "earned_date": item["earned_date"] if item["eligible"] else "-",
            "expire_date": item["expire_date"] if item["eligible"] else "-",
            "status": item["status"],
            "days_left": item["days_left"],
        })

    for use in use_logs:
        memo_text = use.get("memo") or "포인트 사용"
        timeline.append({
            "id": use.get("id"),
            "kind": "use",
            "sort_date": use["use_date"],
            "detail": f"{use['use_date']} · {memo_text}",
            "points_change": -use["amount"],
            "remaining_points": None,
            "earned_date": "-",
            "expire_date": "-",
            "status": "used_log",
            "days_left": None,
        })

    timeline.sort(key=lambda t: (t["sort_date"], t["kind"] == "use"), reverse=True)

    logger.info(
        "[FIFO] 선입선출 차감 계산 완료 (사용 가능=%d, 소멸 예정=%d)",
        available_points,
        expiring_soon_points,
    )

    return {
        "summary": summary,
        "initial_points": evaluated_initial,
        "work_logs": evaluated_works,
        "use_logs": sorted(use_logs, key=lambda u: u["use_date"], reverse=True),
        "timeline": timeline,
        "errors": errors,
    }


def load_data(file_path):
    """JSON 파일에서 설정, 기존 보유 포인트, 근무 및 사용 내역을 불러온다."""
    default_settings = {"reference_date": None, "weekly_work_days": []}
    if not os.path.exists(file_path):
        return {"settings": default_settings, "initial_points": [], "work_logs": [], "use_logs": []}

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("JSON 루트 형식이 올바르지 않습니다.")
        settings = data.get("settings") or default_settings
        initial_points = data.get("initial_points", [])
        work_logs = data.get("work_logs", [])
        use_logs = data.get("use_logs", [])
        logger.info(
            "[STORAGE] %s 로드 완료 (기존=%d, 근무=%d, 사용=%d)",
            os.path.basename(file_path),
            len(initial_points),
            len(work_logs),
            len(use_logs),
        )
        return {
            "settings": settings,
            "initial_points": initial_points,
            "work_logs": work_logs,
            "use_logs": use_logs,
        }
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        logger.exception("[ERROR] 데이터 파일 읽기 실패")
        raise RuntimeError("저장된 포인트 데이터 파일을 읽는 중 오류가 발생했습니다.") from exc


def save_data(file_path, data):
    """설정, 기존 보유 포인트, 근무 및 사용 내역을 JSON 파일에 저장한다."""
    try:
        payload = {
            "settings": data.get("settings", {"reference_date": None, "weekly_work_days": []}),
            "initial_points": data.get("initial_points", []),
            "work_logs": data.get("work_logs", []),
            "use_logs": data.get("use_logs", []),
        }
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        logger.info("[STORAGE] %s 저장 완료", os.path.basename(file_path))
    except OSError as exc:
        logger.exception("[ERROR] 데이터 파일 저장 실패")
        raise RuntimeError("포인트 데이터를 파일에 저장하는 데 실패했습니다.") from exc


def _resolve_today(data, today=None):
    if today is not None:
        return today
    real_today = date.today()
    ref_str = (data.get("settings") or {}).get("reference_date")
    if ref_str:
        ref_dt = parse_date(ref_str)
        # 시간이 흘러 실제 오늘 날짜가 기준일보다 지나면 자동으로 오늘 날짜로 반영
        return max(real_today, ref_dt)
    return real_today


def get_ledger_response(file_path, today=None):
    """저장된 데이터를 불러와 최신 상태로 재계산한 결과를 반환한다."""
    data = load_data(file_path)
    eff_today = _resolve_today(data, today=today)
    res = recalculate_ledger(
        data["work_logs"],
        data["use_logs"],
        initial_points=data["initial_points"],
        today=eff_today,
    )
    res["settings"] = data["settings"]
    return res


def add_initial_point(file_path, expire_date_str, points, today=None):
    """기존 보유 포인트(소멸 날짜 + 포인트)를 저장한 뒤 재계산 결과를 반환한다."""
    entry = calculate_initial_entry(expire_date_str, points)
    data = load_data(file_path)
    data["initial_points"].append(entry)
    save_data(file_path, data)
    eff_today = _resolve_today(data, today=today)
    res = recalculate_ledger(
        data["work_logs"],
        data["use_logs"],
        initial_points=data["initial_points"],
        today=eff_today,
    )
    res["settings"] = data["settings"]
    return res


def save_initial_setup(
    file_path,
    reference_date_str,
    total_points,
    expire_date_str,
    expiring_points,
    weekly_work_days=None,
    expire_days=DEFAULT_EXPIRE_DAYS,
    today=None,
):
    """현재 날짜, 보유 포인트, 소멸 날짜/소멸 포인트, 주 소정 근무일을 저장하고 재계산 결과를 반환한다."""
    ref_dt = parse_date(reference_date_str)

    try:
        total_val = int(total_points) if total_points not in (None, "") else 0
    except (TypeError, ValueError):
        raise ValueError("보유 포인트는 숫자로 입력해 주세요.")
    if total_val < 0:
        raise ValueError("보유 포인트는 0 이상이어야 합니다.")

    try:
        expiring_val = int(expiring_points) if expiring_points not in (None, "") else 0
    except (TypeError, ValueError):
        raise ValueError("소멸 포인트는 숫자로 입력해 주세요.")
    if expiring_val < 0:
        raise ValueError("소멸 포인트는 0 이상이어야 합니다.")

    if expiring_val > total_val:
        raise ValueError("소멸 포인트는 현재 보유 포인트보다 클 수 없습니다.")

    new_initial = []
    if expiring_val > 0:
        new_initial.append(calculate_initial_entry(expire_date_str, expiring_val, detail="소멸 예정 보유 포인트"))

    remaining_carry = total_val - expiring_val
    if remaining_carry > 0:
        default_carry_expire = (ref_dt + timedelta(days=expire_days)).isoformat()
        new_initial.append(
            calculate_initial_entry(default_carry_expire, remaining_carry, detail="기존 보유 포인트 (잔여)")
        )

    valid_days = []
    if isinstance(weekly_work_days, list):
        valid_days = [d for d in weekly_work_days if d in ("월", "화", "수", "목", "금", "토", "일")]

    data = load_data(file_path)
    data["settings"] = {
        "reference_date": ref_dt.isoformat(),
        "weekly_work_days": valid_days,
    }
    existing_initial_keys = {
        (item.get("expire_date"), item.get("earned_points"), item.get("detail"))
        for item in data["initial_points"]
    }
    for item in new_initial:
        key = (item.get("expire_date"), item.get("earned_points"), item.get("detail"))
        if key not in existing_initial_keys:
            data["initial_points"].append(item)
            existing_initial_keys.add(key)

    # 현재 날짜 기준 향후 31일간 주 소정 근무일을 자동으로 적립 예정(7.5시간, 4,000P)에 추가
    if valid_days:
        kor_weekdays = ["월", "화", "수", "목", "금", "토", "일"]
        existing_work_dates = {w["work_date"] for w in data["work_logs"]}
        for offset in range(0, expire_days):
            target_dt = ref_dt + timedelta(days=offset)
            if kor_weekdays[target_dt.weekday()] in valid_days:
                target_iso = target_dt.isoformat()
                if target_iso not in existing_work_dates:
                    entry = calculate_work_entry(
                        target_iso,
                        7.5,
                        points=DEFAULT_EARN_POINTS,
                        expire_days=expire_days,
                    )
                    entry["entry_type"] = "work"
                    entry["id"] = f"w_{target_iso.replace('-', '')}_{uuid.uuid4().hex[:6]}"
                    data["work_logs"].append(entry)
                    existing_work_dates.add(target_iso)

    save_data(file_path, data)

    eff_today = _resolve_today(data, today=today)
    res = recalculate_ledger(
        data["work_logs"],
        data["use_logs"],
        initial_points=data["initial_points"],
        today=eff_today,
    )
    res["settings"] = data["settings"]
    return res


def add_work_log(file_path, work_date_str, hours, points=DEFAULT_EARN_POINTS, expire_days=DEFAULT_EXPIRE_DAYS, today=None):
    """새 근무 기록(단일 날짜)을 추가하고 저장한 뒤 재계산 결과를 반환한다."""
    return add_work_logs_batch(
        file_path,
        work_dates=[work_date_str],
        hours=hours,
        points=points,
        expire_days=expire_days,
        today=today,
    )


def add_work_logs_batch(file_path, work_dates, hours, points=DEFAULT_EARN_POINTS, expire_days=DEFAULT_EXPIRE_DAYS, today=None):
    """여러 날짜의 근무 기록을 한 번에 추가하고 저장한 뒤 재계산 결과를 반환한다."""
    if not isinstance(work_dates, list) or len(work_dates) == 0:
        raise ValueError("캘린더에서 근무 날짜를 최소 1일 이상 선택해 주세요.")

    new_entries = []
    for date_str in sorted(set(work_dates)):
        entry = calculate_work_entry(date_str, hours, points=points, expire_days=expire_days)
        entry["entry_type"] = "work"
        entry["id"] = f"w_{entry['work_date'].replace('-', '')}_{uuid.uuid4().hex[:6]}"
        new_entries.append(entry)

    data = load_data(file_path)
    existing_work_dates = {w.get("work_date") for w in data["work_logs"]}
    for entry in new_entries:
        if entry["work_date"] in existing_work_dates:
            raise ValueError(f"{entry['work_date']} 근무 기록은 이미 등록되어 있습니다.")

    data["work_logs"].extend(new_entries)
    save_data(file_path, data)
    eff_today = _resolve_today(data, today=today)
    res = recalculate_ledger(
        data["work_logs"],
        data["use_logs"],
        initial_points=data["initial_points"],
        today=eff_today,
    )
    res["settings"] = data["settings"]
    return res


def add_use_log(file_path, use_date_str, amount, memo="", today=None):
    """새 포인트 사용 기록을 검증·저장한 뒤 재계산 결과를 반환한다."""
    use_entry = validate_use_entry(use_date_str, amount, memo=memo)
    use_entry["id"] = f"u_{use_entry['use_date'].replace('-', '')}_{uuid.uuid4().hex[:6]}"

    data = load_data(file_path)
    use_dt = parse_date(use_entry["use_date"])
    current_ledger = recalculate_ledger(
        data["work_logs"],
        data["use_logs"],
        initial_points=data["initial_points"],
        today=use_dt,
    )
    all_entries = current_ledger["initial_points"] + current_ledger["work_logs"]
    available_on_date = sum(
        w["remaining_points"]
        for w in all_entries
        if w.get("eligible")
        and w["remaining_points"] > 0
        and parse_date(w["earned_date"]) <= use_dt <= parse_date(w["expire_date"])
    )

    if use_entry["amount"] > available_on_date:
        raise ValueError(
            f"{use_entry['use_date']} 기준 사용 가능한 포인트({available_on_date:,}P)보다 많은 금액({use_entry['amount']:,}P)은 사용할 수 없습니다."
        )

    data["use_logs"].append(use_entry)
    save_data(file_path, data)
    eff_today = _resolve_today(data, today=today)
    res = recalculate_ledger(
        data["work_logs"],
        data["use_logs"],
        initial_points=data["initial_points"],
        today=eff_today,
    )
    res["settings"] = data["settings"]
    return res


def reset_data(file_path, today=None):
    """저장된 모든 보유/근무/사용 내역을 초기화한다."""
    empty = {
        "settings": {"reference_date": None, "weekly_work_days": []},
        "initial_points": [],
        "work_logs": [],
        "use_logs": [],
    }
    save_data(file_path, empty)
    res = recalculate_ledger([], [], initial_points=[], today=today)
    res["settings"] = empty["settings"]
    return res


def delete_ledger_item(file_path, kind, item_id, today=None):
    """구분(initial/work/use)과 ID로 특정 내역을 삭제하고 재계산 결과를 반환한다."""
    key_map = {
        "initial": "initial_points",
        "work": "work_logs",
        "use": "use_logs",
    }
    target_key = key_map.get(kind)
    if not target_key:
        raise ValueError("삭제할 항목 구분이 올바르지 않습니다.")

    data = load_data(file_path)
    original_list = data.get(target_key, [])
    filtered = [item for item in original_list if item.get("id") != item_id]
    if len(filtered) == len(original_list):
        raise ValueError("삭제할 내역을 찾을 수 없습니다.")

    data[target_key] = filtered
    save_data(file_path, data)
    eff_today = _resolve_today(data, today=today)
    res = recalculate_ledger(
        data["work_logs"],
        data["use_logs"],
        initial_points=data["initial_points"],
        today=eff_today,
    )
    res["settings"] = data["settings"]
    return res


def normalize_data(raw_data):
    """클라이언트에서 전달된 ledger 딕셔너리를 표준 구조로 정규화한다."""
    if not isinstance(raw_data, dict):
        raw_data = {}
    settings = raw_data.get("settings")
    if not isinstance(settings, dict):
        settings = {"reference_date": None, "weekly_work_days": []}
    return {
        "settings": {
            "reference_date": settings.get("reference_date"),
            "weekly_work_days": list(settings.get("weekly_work_days") or []),
        },
        "initial_points": list(raw_data.get("initial_points") or []),
        "work_logs": list(raw_data.get("work_logs") or []),
        "use_logs": list(raw_data.get("use_logs") or []),
    }


def _build_stateless_response(data, today=None):
    eff_today = _resolve_today(data, today=today)
    res = recalculate_ledger(
        data["work_logs"],
        data["use_logs"],
        initial_points=data["initial_points"],
        today=eff_today,
    )
    res["settings"] = data["settings"]
    res["ledger"] = data
    return res


def process_get_ledger(raw_data, today=None):
    """메모리 상의 ledger 데이터를 최신 날짜 기준으로 재계산한다."""
    return _build_stateless_response(normalize_data(raw_data), today=today)


def process_initial_setup(
    raw_data,
    reference_date_str,
    total_points,
    expire_date_str,
    expiring_points,
    weekly_work_days=None,
    expire_days=DEFAULT_EXPIRE_DAYS,
    today=None,
):
    """메모리 상의 ledger에 기준 날짜, 보유 포인트, 소멸 포인트, 주 소정 근무일을 반영한다."""
    ref_dt = parse_date(reference_date_str)
    try:
        total_val = int(total_points) if total_points not in (None, "") else 0
    except (TypeError, ValueError):
        raise ValueError("보유 포인트는 숫자로 입력해 주세요.")
    if total_val < 0:
        raise ValueError("보유 포인트는 0 이상이어야 합니다.")

    try:
        expiring_val = int(expiring_points) if expiring_points not in (None, "") else 0
    except (TypeError, ValueError):
        raise ValueError("소멸 포인트는 숫자로 입력해 주세요.")
    if expiring_val < 0:
        raise ValueError("소멸 포인트는 0 이상이어야 합니다.")
    if expiring_val > total_val:
        raise ValueError("소멸 포인트는 현재 보유 포인트보다 클 수 없습니다.")

    new_initial = []
    if expiring_val > 0:
        new_initial.append(calculate_initial_entry(expire_date_str, expiring_val, detail="소멸 예정 보유 포인트"))
    remaining_carry = total_val - expiring_val
    if remaining_carry > 0:
        default_carry_expire = (ref_dt + timedelta(days=expire_days)).isoformat()
        new_initial.append(
            calculate_initial_entry(default_carry_expire, remaining_carry, detail="기존 보유 포인트 (잔여)")
        )

    valid_days = []
    if isinstance(weekly_work_days, list):
        valid_days = [d for d in weekly_work_days if d in ("월", "화", "수", "목", "금", "토", "일")]

    data = normalize_data(raw_data)
    data["settings"] = {
        "reference_date": ref_dt.isoformat(),
        "weekly_work_days": valid_days,
    }
    existing_initial_keys = {
        (item.get("expire_date"), item.get("earned_points"), item.get("detail"))
        for item in data["initial_points"]
    }
    for item in new_initial:
        key = (item.get("expire_date"), item.get("earned_points"), item.get("detail"))
        if key not in existing_initial_keys:
            data["initial_points"].append(item)
            existing_initial_keys.add(key)

    if valid_days:
        kor_weekdays = ["월", "화", "수", "목", "금", "토", "일"]
        existing_work_dates = {w["work_date"] for w in data["work_logs"]}
        for offset in range(0, expire_days):
            target_dt = ref_dt + timedelta(days=offset)
            if kor_weekdays[target_dt.weekday()] in valid_days:
                target_iso = target_dt.isoformat()
                if target_iso not in existing_work_dates:
                    entry = calculate_work_entry(target_iso, 7.5, points=DEFAULT_EARN_POINTS, expire_days=expire_days)
                    entry["entry_type"] = "work"
                    entry["id"] = f"w_{target_iso.replace('-', '')}_{uuid.uuid4().hex[:6]}"
                    data["work_logs"].append(entry)
                    existing_work_dates.add(target_iso)

    return _build_stateless_response(data, today=today)


def process_add_work(raw_data, work_dates, hours, points=DEFAULT_EARN_POINTS, expire_days=DEFAULT_EXPIRE_DAYS, today=None):
    """메모리 상의 ledger에 근무 기록을 추가한다."""
    if not isinstance(work_dates, list) or len(work_dates) == 0:
        raise ValueError("근무 날짜를 입력해 주세요.")

    new_entries = []
    for date_str in sorted(set(work_dates)):
        entry = calculate_work_entry(date_str, hours, points=points, expire_days=expire_days)
        entry["entry_type"] = "work"
        entry["id"] = f"w_{entry['work_date'].replace('-', '')}_{uuid.uuid4().hex[:6]}"
        new_entries.append(entry)

    data = normalize_data(raw_data)
    existing_work_dates = {w.get("work_date") for w in data["work_logs"]}
    for entry in new_entries:
        if entry["work_date"] in existing_work_dates:
            raise ValueError(f"{entry['work_date']} 근무 기록은 이미 등록되어 있습니다.")

    data["work_logs"].extend(new_entries)
    return _build_stateless_response(data, today=today)


def process_add_use(raw_data, use_date_str, amount, memo="", today=None):
    """메모리 상의 ledger에 포인트 사용 기록을 추가한다."""
    use_entry = validate_use_entry(use_date_str, amount, memo=memo)
    use_entry["id"] = f"u_{use_entry['use_date'].replace('-', '')}_{uuid.uuid4().hex[:6]}"

    data = normalize_data(raw_data)
    use_dt = parse_date(use_entry["use_date"])
    current_ledger = recalculate_ledger(
        data["work_logs"],
        data["use_logs"],
        initial_points=data["initial_points"],
        today=use_dt,
    )
    all_entries = current_ledger["initial_points"] + current_ledger["work_logs"]
    available_on_date = sum(
        w["remaining_points"]
        for w in all_entries
        if w.get("eligible")
        and w["remaining_points"] > 0
        and parse_date(w["earned_date"]) <= use_dt <= parse_date(w["expire_date"])
    )
    if use_entry["amount"] > available_on_date:
        raise ValueError(
            f"{use_entry['use_date']} 기준 사용 가능한 포인트({available_on_date:,}P)보다 많은 금액({use_entry['amount']:,}P)은 사용할 수 없습니다."
        )

    data["use_logs"].append(use_entry)
    return _build_stateless_response(data, today=today)


def process_delete_item(raw_data, kind, item_id, today=None):
    """메모리 상의 ledger에서 특정 항목을 삭제한다."""
    key_map = {"initial": "initial_points", "work": "work_logs", "use": "use_logs"}
    target_key = key_map.get(kind)
    if not target_key:
        raise ValueError("삭제할 항목 구분이 올바르지 않습니다.")

    data = normalize_data(raw_data)
    original_list = data.get(target_key, [])
    filtered = [item for item in original_list if item.get("id") != item_id]
    if len(filtered) == len(original_list):
        raise ValueError("삭제할 내역을 찾을 수 없습니다.")

    data[target_key] = filtered
    return _build_stateless_response(data, today=today)


def process_reset(today=None):
    """빈 ledger를 반환한다."""
    return _build_stateless_response(normalize_data({}), today=today)
