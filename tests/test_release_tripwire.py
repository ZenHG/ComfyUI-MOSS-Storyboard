# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
"""`tools/check_release_ready.py` 的 S20：Registry 扫描面的三条自检。

背景：`moss-storyboard` 全部历史版本是 `NodeVersionStatusFlagged`（自动扫描有发现、
等待安全复核），而具体命中项只在 Registry 团队的私有频道 —— 公开 API `status_reason`
是空的。所以门能做的不是"证明安全"，而是**把扫描面钉成可复跑的报表** + **阻止新增**。

钉住四件事：
  ① 注释与字符串里的 `os.environ` **不算命中**（本仓注释到处在讲这些开关，
     不剥就会假红，然后所有人都学会忽略这条门）；
  ② 当前仓库的扫描面与例外表**完全一致**；
  ③ 例外表理由为空 → 红（否则这张表就是后门）；
  ④ 例外表过期或数量漂移 → 红（写成等号而非上限，表才不会退化成"历史文档"）。
"""

import contextlib
import importlib.util
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location(
    "release_ready_tool", ROOT / "tools" / "check_release_ready.py")
rr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rr)

PASS, FAIL = [], []

NEW = "发布包内没有未复核的环境 / 进程构造"
BLANK = "例外表每条都写了理由（空理由 = 后门）"
DRIFT = "例外表与当前扫描面一一对应（无过期条目、无数量漂移）"


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  [OK]   " if cond else "  [FAIL] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))


def run_gate(allow):
    """用给定例外表跑一次 S20，返回 FAIL 名单。**恢复全局状态**，不污染主流程。"""
    saved_fail, saved_pass, saved_allow = rr.FAIL[:], rr.PASS[:], rr.TRIPWIRE_ALLOW
    rr.FAIL.clear()
    rr.PASS.clear()
    rr.TRIPWIRE_ALLOW = allow
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            rr.s20_registry_scan(rr.tracked())
        return rr.FAIL[:]
    finally:
        rr.FAIL[:] = saved_fail
        rr.PASS[:] = saved_pass
        rr.TRIPWIRE_ALLOW = saved_allow


def cats(text):
    body = rr.strip_py(text)
    return [name for name, rx in rr.TRIPWIRE_CATEGORIES if rx.search(body)]


# ① 剥注释 / 字符串
check("docstring 里提到 os.environ 不算命中", cats('"""别用 os.environ 读配置。"""\nx = 1\n') == [])
check("注释里提到 subprocess 不算命中", cats("# subprocess.run(...) 在这里没有\nx = 1\n") == [])
check("真实代码里的 os.environ 命中", cats('import os\nv = os.environ.get("K")\n') == ["env"])
check("真实代码里的 subprocess 命中",
      cats('import subprocess\nsubprocess.run(["x"])\n') == ["subprocess"])
check("eval / shell=True 也能被抓到",
      cats('eval("1")\nsubprocess.run(["x"], shell=True)\n')
      == ["subprocess", "eval/exec", "shell=True"])
check("语法坏掉时不静默返回空", rr.strip_py("def (") != "")

# ② 当前仓库与例外表一致
check("当前仓库扫描面全在例外表内", run_gate(rr.TRIPWIRE_ALLOW) == [])

# ③ 空理由判红
fails = run_gate({"moss_llm/server.py:env": (4, "  ")})
check("理由为空判红", BLANK in fails, fails)
check("未登记的新构造同时判红", NEW in fails, fails)

# ④ 数量漂移判红（写成上限而不是等号就会漏掉"少了一处"）
drifted = dict(rr.TRIPWIRE_ALLOW)
key = "moss_llm/server.py:env"
drifted[key] = (drifted[key][0] + 1, drifted[key][1])
check("登记数与实际不符判红", DRIFT in run_gate(drifted))

# ⑤ 过期条目判红
stale = dict(rr.TRIPWIRE_ALLOW)
stale["core/does-not-exist.py:env"] = (1, "已经删掉的文件")
check("过期条目判红", DRIFT in run_gate(stale))

# ⑥ 真删掉一条例外 → 未登记构造判红（证明这张表不是摆设）
dropped = dict(rr.TRIPWIRE_ALLOW)
dropped.pop("moss_llm/runtime_install.py:subprocess")
check("去掉一条例外后新构造判红", NEW in run_gate(dropped))

print("\n结果：通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
for f in FAIL:
    print("  - " + f)
sys.exit(1 if FAIL else 0)
