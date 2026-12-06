"""把自测账号加入管理员白名单（F3 API 层联调自测用）。

用法：python scripts/add_test_admin.py [账号]
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.exc import OperationalError  # noqa: E402

from app.db.session import SessionLocal  # noqa: E402
from app.models.option import Option  # noqa: E402

# 多个自测脚本可能并行调用本脚本，SQLite 写锁会偶发冲突，
# 重试几次即可 —— 失败是瞬时的，重试比让调用方处理异常更省事。
_MAX_RETRIES = 5
_RETRY_DELAY_SECONDS = 0.3


def main() -> None:
    account = sys.argv[1] if len(sys.argv) > 1 else "apitest"
    for attempt in range(_MAX_RETRIES):
        try:
            _grant(account)
            return
        except OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == _MAX_RETRIES - 1:
                raise
            time.sleep(_RETRY_DELAY_SECONDS)
    raise RuntimeError("写入管理员白名单失败")


def _grant(account: str) -> None:
    """把账号写入 ``admin_accounts`` 白名单（已存在则保持原样）。"""
    with SessionLocal() as db:
        option = db.query(Option).filter(Option.option_key == "admin_accounts").first()
        if option is None:
            option = Option(option_key="admin_accounts", option_value="")
            db.add(option)
        accounts = [item for item in (option.option_value or "").split(",") if item]
        if account not in accounts:
            accounts.append(account)
            option.option_value = ",".join(accounts)
        db.commit()
        print(f"admin_accounts = {option.option_value}")


if __name__ == "__main__":
    main()
