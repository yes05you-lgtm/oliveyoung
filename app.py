import logging
import os
from urllib.parse import unquote

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

import calculator

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, "points_data.json")
PROFILES_DIR = os.path.join(BASE_DIR, "profiles")


def _get_data_file():
    """요청 헤더(X-Nickname) 또는 쿼리의 닉네임에 해당하는 데이터 파일 경로를 반환한다."""
    raw_nick = request.headers.get("X-Nickname") or request.args.get("nickname") or ""
    nickname = unquote(raw_nick).strip()
    if nickname:
        return calculator.get_profile_path(PROFILES_DIR, nickname)
    return DATA_FILE


@app.get("/health")
def health():
    """서버 상태 및 데이터 파일 상태를 반환한다."""
    logger.info("[REQUEST] GET /health")
    data_exists = os.path.exists(DATA_FILE)
    payload = {
        "status": "ok",
        "data_file_exists": data_exists,
        "default_point": int(os.getenv("DEFAULT_POINT", "4000")),
        "expire_days": int(os.getenv("EXPIRE_DAYS", "31")),
    }
    logger.info("[RESPONSE] GET /health status=ok data_file_exists=%s", data_exists)
    return jsonify(payload), 200


@app.get("/")
def index():
    """메인 웹 화면(index.html)을 반환한다."""
    logger.info("[REQUEST] GET /")
    return render_template("index.html")


@app.route("/api/points", methods=["GET", "POST"])
def get_points():
    """저장된 포인트 내역과 요약 정보를 반환한다."""
    logger.info("[REQUEST] %s /api/points", request.method)
    body = request.get_json(silent=True) or {}
    try:
        if request.method == "POST" and "ledger" in body:
            result = calculator.process_get_ledger(body.get("ledger"))
        else:
            result = calculator.get_ledger_response(_get_data_file())
        logger.info(
            "[RESPONSE] /api/points work=%d use=%d errors=%d",
            len(result["work_logs"]),
            len(result["use_logs"]),
            len(result["errors"]),
        )
        return jsonify(result), 200
    except Exception as exc:
        logger.exception("[ERROR] /api/points 실패")
        return jsonify({"error": str(exc)}), 500


@app.post("/api/initial")
def add_initial():
    """현재 날짜, 보유 포인트, 소멸 날짜/소멸 포인트, 주 소정 근무일을 저장하고 재계산된 전체 JSON을 반환한다."""
    body = request.get_json(silent=True) or {}
    reference_date = body.get("reference_date")
    total_points = body.get("total_points")
    expire_date = body.get("expire_date")
    expiring_points = body.get("expiring_points")
    weekly_work_days = body.get("weekly_work_days", [])
    expire_days = int(os.getenv("EXPIRE_DAYS", "31"))

    logger.info(
        "[REQUEST] POST /api/initial ref=%s total=%s expire=%s exp_pts=%s days=%s",
        reference_date,
        total_points,
        expire_date,
        expiring_points,
        weekly_work_days,
    )
    try:
        if "ledger" in body:
            result = calculator.process_initial_setup(
                body.get("ledger"),
                reference_date_str=reference_date,
                total_points=total_points,
                expire_date_str=expire_date,
                expiring_points=expiring_points,
                weekly_work_days=weekly_work_days,
                expire_days=expire_days,
            )
        else:
            data_file = _get_data_file()
            if reference_date is not None or total_points is not None:
                result = calculator.save_initial_setup(
                    data_file,
                    reference_date_str=reference_date,
                    total_points=total_points,
                    expire_date_str=expire_date,
                    expiring_points=expiring_points,
                    weekly_work_days=weekly_work_days,
                    expire_days=expire_days,
                )
            else:
                result = calculator.add_initial_point(
                    data_file,
                    expire_date_str=expire_date,
                    points=body.get("points"),
                )
        logger.info(
            "[RESPONSE] POST /api/initial initial=%d errors=%d",
            len(result["initial_points"]),
            len(result["errors"]),
        )
        return jsonify(result), 201
    except ValueError as exc:
        logger.warning("[ERROR] POST /api/initial 입력 오류: %s", exc)
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        logger.exception("[ERROR] POST /api/initial 서버 오류")
        return jsonify({"error": str(exc)}), 500


@app.post("/api/work")
def add_work():
    """근무 기록(단일 또는 다중 날짜)을 추가하고 재계산된 전체 JSON을 반환한다."""
    body = request.get_json(silent=True) or {}
    work_dates = body.get("work_dates")
    if not work_dates and body.get("work_date"):
        work_dates = [body.get("work_date")]
    hours = body.get("hours")
    default_point = int(os.getenv("DEFAULT_POINT", "4000"))
    expire_days = int(os.getenv("EXPIRE_DAYS", "31"))

    logger.info("[REQUEST] POST /api/work dates=%s hours=%s points=%s", work_dates, hours, default_point)
    try:
        if "ledger" in body:
            result = calculator.process_add_work(
                body.get("ledger"),
                work_dates=work_dates,
                hours=hours,
                points=default_point,
                expire_days=expire_days,
            )
        else:
            result = calculator.add_work_logs_batch(
                _get_data_file(),
                work_dates=work_dates,
                hours=hours,
                points=default_point,
                expire_days=expire_days,
            )
        logger.info(
            "[RESPONSE] POST /api/work work=%d errors=%d",
            len(result["work_logs"]),
            len(result["errors"]),
        )
        return jsonify(result), 201
    except ValueError as exc:
        logger.warning("[ERROR] POST /api/work 입력 오류: %s", exc)
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        logger.exception("[ERROR] POST /api/work 서버 오류")
        return jsonify({"error": str(exc)}), 500


@app.post("/api/use")
def add_use():
    """포인트 사용 기록을 추가하고 재계산된 전체 JSON을 반환한다."""
    body = request.get_json(silent=True) or {}
    use_date = body.get("use_date")
    amount = body.get("amount")
    memo = body.get("memo", "")

    logger.info("[REQUEST] POST /api/use date=%s amount=%s", use_date, amount)
    try:
        if "ledger" in body:
            result = calculator.process_add_use(
                body.get("ledger"),
                use_date_str=use_date,
                amount=amount,
                memo=memo,
            )
        else:
            result = calculator.add_use_log(
                _get_data_file(),
                use_date_str=use_date,
                amount=amount,
                memo=memo,
            )
        logger.info(
            "[RESPONSE] POST /api/use use=%d errors=%d",
            len(result["use_logs"]),
            len(result["errors"]),
        )
        return jsonify(result), 201
    except ValueError as exc:
        logger.warning("[ERROR] POST /api/use 입력 오류: %s", exc)
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        logger.exception("[ERROR] POST /api/use 서버 오류")
        return jsonify({"error": str(exc)}), 500


@app.delete("/api/item/<kind>/<item_id>")
def delete_item(kind, item_id):
    """적립/사용 내역에서 특정 항목을 삭제하고 재계산된 전체 JSON을 반환한다."""
    logger.info("[REQUEST] DELETE /api/item/%s/%s", kind, item_id)
    body = request.get_json(silent=True) or {}
    try:
        if "ledger" in body:
            result = calculator.process_delete_item(body.get("ledger"), kind=kind, item_id=item_id)
        else:
            result = calculator.delete_ledger_item(_get_data_file(), kind=kind, item_id=item_id)
        logger.info("[RESPONSE] DELETE /api/item/%s/%s 완료", kind, item_id)
        return jsonify(result), 200
    except ValueError as exc:
        logger.warning("[ERROR] DELETE /api/item 오류: %s", exc)
        return jsonify({"error": str(exc)}), 404
    except Exception as exc:
        logger.exception("[ERROR] DELETE /api/item 서버 오류")
        return jsonify({"error": str(exc)}), 500


@app.delete("/api/reset")
def reset_points():
    """저장된 모든 포인트 데이터를 초기화한다."""
    logger.info("[REQUEST] DELETE /api/reset")
    body = request.get_json(silent=True) or {}
    try:
        if "ledger" in body:
            result = calculator.process_reset()
        else:
            result = calculator.reset_data(_get_data_file())
        logger.info("[RESPONSE] DELETE /api/reset 초기화 완료")
        return jsonify(result), 200
    except Exception as exc:
        logger.exception("[ERROR] DELETE /api/reset 실패")
        return jsonify({"error": str(exc)}), 500


if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="127.0.0.1", port=5000, debug=debug_mode)
