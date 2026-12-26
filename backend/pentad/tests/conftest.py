"""测试隔离：PENTAD_HOME 指向临时目录。"""

from __future__ import annotations

import os
import tempfile

os.environ["PENTAD_HOME"] = tempfile.mkdtemp(prefix="pentad-dict-test-")
os.environ["PENTAD_ENABLE_SCHEDULER"] = "0"
