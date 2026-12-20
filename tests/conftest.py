"""pytest: tests never read the real GitHub warehouse (see warehouse_store.token)."""
import os

os.environ["WAREHOUSE_OFF"] = "1"
