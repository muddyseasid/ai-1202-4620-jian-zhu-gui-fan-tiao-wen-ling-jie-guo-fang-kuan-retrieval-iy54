"""通过 `python3 -m archrelax` 触发建筑规范条文零结果放宽检索命令行入口。"""

from __future__ import annotations

import sys
from typing import Optional, Sequence

from archrelax.cli import run_arc_cli


def invoke_arc_entrypoint(argv: Optional[Sequence[str]] = None) -> int:
    """包装 CLI 执行入口并规范化退出码。"""
    args = list(argv) if argv is not None else sys.argv[1:]
    try:
        code = run_arc_cli(args)
    except KeyboardInterrupt:
        return 130
    return int(code)


def main() -> None:
    """标准模块脚本主函数。"""
    status_code = invoke_arc_entrypoint()
    if status_code != 0:
        raise SystemExit(status_code)


if __name__ == "__main__":
    main()
