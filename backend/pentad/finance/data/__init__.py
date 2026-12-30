"""finance 统一建表区：每域一个 `<domain>_schema.py`。

统一模板（所有 *_schema.py 必须同构，按此顺序）：
1. 模块 docstring：域名 + 一句话用途；
2. `# ---- 表名字典 ----`：本域全部表名常量 `T_*`（表名唯一出处）；
3. `# ---- 建表 DDL ----`：SCHEMA f-string，只引用本模块 `T_*`；
4. `# ---- 旧库列迁移 ----`（如有历史列演化）：迁移映射与 _ensure_columns；
5. `ensure_schema(conn)`：幂等建表入口（composition 唯一调用面）；
6. `__all__`。
业务代码（store/repository）拼 SQL 必须 import 这里的 `T_*` 常量，不写裸表名；
存量由 tests/test_module_boundaries.py::test_sql_raw_table_names_ratchet 棘轮锁定。
"""
