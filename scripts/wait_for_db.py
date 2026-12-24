import sys, time
from sqlalchemy import create_engine, text
from db.session import database_url

url, last = database_url(), None
for i in range(60):
    try:
        with create_engine(url).connect() as c:
            c.execute(text("select 1"))
        print("db: ready"); sys.exit(0)
    except Exception as e:
        last = e; time.sleep(1)
print(f"db: not reachable after 60 s: {last}", file=sys.stderr); sys.exit(1)
