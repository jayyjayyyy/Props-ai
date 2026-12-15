import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import logutil

class E(Exception):
    def __init__(self, status, code=None, msg=None):
        super().__init__(msg or "err"); self.status_code=status; self.db_code=code; self.db_message=msg

# 403 RLS on one table != wrong key
m=logutil.classify_db_error(E(403,"42501","permission denied for table props_watchlist"),table="props_watchlist")
assert "service_role" in m and "403" in m and "rejected the key" not in m, m
# 401 = key
assert "rejected the key" in logutil.classify_db_error(E(401,None,"Invalid API key"))
# 404 missing table
assert "isn't in Supabase yet" in logutil.classify_db_error(E(404,"42P01","relation does not exist"))
# 400 missing column
assert "missing a column" in logutil.classify_db_error(E(400,"42703","column ev does not exist"))
# dedupe failures
logutil.FAILURES.clear()
for _ in range(40): logutil.log_fail("read props_outcomes", Exception("HTTP 403"))
assert len(logutil.recent(3600))==1 and logutil.FAILURES[0]["count"]==40
print("screenshot fixes ok")

# optional tickets failure: recorded with detail, excluded from banner recent()
logutil.FAILURES.clear()
e=E(403,"42501","permission denied for table props_tickets"); e.db_table="props_tickets"
logutil.log_fail("core.my_tickets", e, optional=True)
assert logutil.recent(3600)==[]
assert logutil.recent(3600, include_optional=True)[0]["detail"]=="HTTP 403 42501 · props_tickets"
# non-optional carries detail for banner
logutil.log_fail("read props_picks", e)
assert logutil.recent(3600)[-1]["detail"].startswith("HTTP 403")
print("tickets optional ok")
