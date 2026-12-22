# Minimal stubs for sqlcipher3, which ships none.
#
# Written by hand rather than aliased to the stdlib `sqlite3` stubs on purpose:
# sqlcipher3 is a *fork*, and its exception classes are a separate hierarchy.
# Aliasing would let `except sqlite3.IntegrityError` type-check and then miss
# the exception at run time. Only what Scout uses is declared.

from sqlcipher3 import dbapi2 as dbapi2
from sqlcipher3.dbapi2 import Connection as Connection
from sqlcipher3.dbapi2 import Cursor as Cursor
from sqlcipher3.dbapi2 import DatabaseError as DatabaseError
from sqlcipher3.dbapi2 import Error as Error
from sqlcipher3.dbapi2 import IntegrityError as IntegrityError
from sqlcipher3.dbapi2 import OperationalError as OperationalError
from sqlcipher3.dbapi2 import Row as Row
from sqlcipher3.dbapi2 import connect as connect

sqlite_version: str
version: str
