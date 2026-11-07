"""破线买入策略(年线/半年线跌破 + 止盈)独立模块。

与现有策略完全隔离: 自有 mabuy_* 表(store.init_tables 自建)、自有数据层(fetch)、
自有回测引擎(engine)、自有路由(api)。对现有文件只做追加式改动(main.py 注册路由、
前端 Value 页新增 tab)。

实验依据见 backend/_tmp_ma250_*.py 与 /tmp/ma250/report*.txt(六轮对抗性验证)。
"""
