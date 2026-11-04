"""Each import below violates one probe contract."""

import socket  # network module in the core
import sqlite3  # SQLite outside the storage layer

import PySide6  # Qt in the domain layer

from probepkg import ui  # lower layer importing a higher one
