"""The RLS session listener is registered as soon as the database module is
imported, not only after the first authenticated request.

Before, app.core.authz.tenant_context (which installs the Session
"after_begin" hook that sets app.rls_mode) was imported lazily from policy
functions, so a public request served first after a restart - registration -
ran with no RLS mode and was denied under strict RLS. Checked in a fresh
interpreter: in this test process other modules have long since imported it.
"""

import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]

CHECK = """
import sys
import app.database  # noqa: F401
from sqlalchemy import event
from sqlalchemy.orm import Session
tc = sys.modules.get("app.core.authz.tenant_context")
assert tc is not None, "tenant_context not imported by app.database"
assert event.contains(Session, "after_begin", tc._after_begin), "after_begin listener not registered"
print("ok")
"""


def test_importing_the_database_registers_the_rls_listener():
    result = subprocess.run([sys.executable, "-c", CHECK], cwd=BACKEND, capture_output=True, text=True,
                            env={**__import__("os").environ, "DEBUG": "true", "PAYROLL_DATABASE_URL": "sqlite://"})
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip().endswith("ok")
