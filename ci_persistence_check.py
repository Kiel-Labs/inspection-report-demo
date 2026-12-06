"""CI 전용: 앱을 껐다 켠 뒤에도 입력한 내용이 남는지 확인한다.

사용법:
    python ci_persistence_check.py <db경로> insert   # 검증용 거래 1건 삽입
    python ci_persistence_check.py <db경로> count    # 남아있는 건수 출력
"""
import sqlite3
import sys

MARKER = '영속성검증'

db_path, mode = sys.argv[1], sys.argv[2]
conn = sqlite3.connect(db_path)

if mode == 'insert':
    conn.execute(
        "INSERT INTO transactions"
        " (date, month, supplier, supply_amount, vat, total_amount, created_at)"
        " VALUES ('2026-01-15', '2026-01', ?, 1000, 100, 1100, 'ci')",
        (MARKER,))
    conn.commit()
    print('inserted')
else:
    print(conn.execute(
        "SELECT COUNT(*) FROM transactions WHERE supplier = ?", (MARKER,)
    ).fetchone()[0])

conn.close()
