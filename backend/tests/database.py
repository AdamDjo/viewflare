"""The PostgreSQL database of this test run.

The server is the development one (`npm run db`) unless VIEWFLARE_TEST_SERVER names another.
The database is this process's own, so parallel workers and runs never meet. Its name always
starts with `viewflare_test_`: tests never touch the development data.
"""

import os

SERVER = os.environ.get("VIEWFLARE_TEST_SERVER", "").rstrip("/") or (
    "postgresql://viewflare:viewflare@127.0.0.1:54329"
)
PREFIX = "viewflare_test_"
NAME = f"{PREFIX}{os.getpid()}"
URL = f"{SERVER}/{NAME}"
# Only used to create and drop the databases of the run.
ADMIN_URL = f"{SERVER}/postgres"
