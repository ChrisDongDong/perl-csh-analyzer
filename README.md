# perl-csh-analyzer

Perl 与 csh 行为分析是一个 Codex Skill。它从入口文件追踪 Perl 模块、csh 的 `source` 及两个方向的脚本调用，结合源码行号解释参数、环境变量、目录、文件操作与退出状态。

## 安装

扫描器使用 Python 3.10 或更高版本的标准库。静态扫描只读取源码。运行脚本样例时需要相应的 Perl 或 csh/tcsh 解释器。

在默认 Codex 用户目录安装，或将目标目录调整为自定义的 `CODEX_HOME` 下的 `skills/perl-csh-analyzer`。下面命令适用于 PowerShell、Bash 和 zsh。

```sh
git clone https://github.com/ChrisDongDong/perl-csh-analyzer.git "$HOME/.codex/skills/perl-csh-analyzer"
```

在目标项目中打开 Codex，输入以下请求，将示例路径替换为实际入口。

```text
$perl-csh-analyzer 从 bin/main.pl 开始追踪对 csh 的调用，说明参数、工作目录和退出码如何传递，附源码位置。
```

## 独立使用扫描器

在待分析项目根目录执行。根据环境将 `python` 替换为 `python3` 或 `py -3`。

```sh
python "$HOME/.codex/skills/perl-csh-analyzer/scripts/scan.py" --root . -I lib bin/main.pl
python "$HOME/.codex/skills/perl-csh-analyzer/scripts/scan.py" --root . --cwd jobs jobs/run.csh --format json
python "$HOME/.codex/skills/perl-csh-analyzer/scripts/scan.py" --root . --all --focus WORK_DIR
```

入口、初始目录 `--cwd` 和模块目录 `-I` 均相对项目根解析。无扩展名脚本可用 shebang 识别，或指定 `--language perl`、`--language csh`。旧编码文件可指定 `--encoding`。

默认输出 Markdown。JSON 包含文件、候选依赖、源码事件和提示。动态路径、条件分支、复杂引号以及项目外的模块需要结合运行环境核实。扫描结果可能包含源码片段，分享前请检查其中的敏感值。

详见 [Skill 分析流程](SKILL.md)。
