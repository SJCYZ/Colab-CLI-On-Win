# Colab CLI for Windows

基于 [Google Colab CLI 0.8.1](https://pypi.org/project/google-colab-cli/0.8.1/) 的非官方 Windows 移植版。命令行客户端在 Windows 上原生运行，Python 代码仍在 Google Colab 云端执行。项目与 Google 无隶属关系，沿用 Apache-2.0 许可。

## 快速开始

[下载最新版本](https://github.com/SJCYZ/Colab-CLI-On-Win/releases/latest) · [Windows 验证记录](docs/windows-verification.md) · [构建与测试](https://github.com/SJCYZ/Colab-CLI-On-Win/actions/workflows/windows.yml)

| Windows 架构 | 安装版 | 免安装版 |
| --- | --- | --- |
| x64（Intel / AMD） | [下载 MSI](https://github.com/SJCYZ/Colab-CLI-On-Win/releases/latest/download/colab-win-amd64.msi) | [下载 ZIP](https://github.com/SJCYZ/Colab-CLI-On-Win/releases/latest/download/colab-win-amd64.zip) |
| ARM64 | [下载 MSI](https://github.com/SJCYZ/Colab-CLI-On-Win/releases/latest/download/colab-win-arm64.msi) | [下载 ZIP](https://github.com/SJCYZ/Colab-CLI-On-Win/releases/latest/download/colab-win-arm64.zip) |

每个版本附带 `SHA256SUMS.txt`，可用 PowerShell 的 `Get-FileHash .\colab-win-amd64.msi -Algorithm SHA256` 核对下载文件。

Windows x64 选 `colab-win-amd64.msi`，Windows ARM64 选 `colab-win-arm64.msi`。双击 MSI 安装至当前用户的 `%LOCALAPPDATA%\Programs\ColabCLI`，重新打开终端即可使用 `colab`。通过 Windows 设置的“已安装的应用”卸载。卸载不会删除账号、历史记录和云端会话，请先按需执行 `stop` 和 `logout`。

免安装版请选择对应架构的 ZIP，解压后进入 `colab` 文件夹，在地址栏输入 `powershell` 并按回车。请保留整个目录，程序依赖旁边的 `_internal` 文件夹。无需额外安装 Python、WSL 或 Docker。

在本项目目录中使用已构建的 x64 版本时，先运行 `Set-Location .\dist\colab`，ARM64 使用 `Set-Location .\dist\colab-arm64`。安装版可以将下列命令中的 `.\colab.exe` 改为 `colab`。

```powershell
.\colab.exe doctor
.\colab.exe login
.\colab.exe new -s demo
'print(6 * 7)' | .\colab.exe exec -s demo
.\colab.exe stop -s demo
```

1. `doctor` 离线检查凭据管理器、OAuth 配置、证书、Notebook 依赖和本地读写。它不会访问 Google。
2. `login` 在终端显示 Google 授权链接，`login --open` 会自动打开浏览器。请核对域名和权限，在浏览器完成授权，把新授权码粘贴回同一个终端，按回车。输入时不回显。请勿将授权码发送给他人。也可使用全局参数 `--auth adc` 选择已配置的 Google Application Default Credentials。
3. `new` 默认创建 CPU 会话。成功后，示例应输出 `42`。会话可能消耗配额或计算单元。结束工作后请用 `stop` 释放资源。关闭终端或运行 `logout` 不会释放云端会话。

希望在任意目录使用 `colab` 时，将解压后的 `colab` 文件夹加入用户 PATH。可先在当前 PowerShell 窗口临时启用。

```powershell
$env:Path = "$PWD;$env:Path"
colab --version
colab --help
```

## 常用操作

以下示例假定已加入 PATH。GPU、TPU、Drive 和 SSH 能否使用取决于账号权限、配额和当前运行时。

```powershell
colab new -s work --gpu T4
colab sessions
colab upload -s work ".\数据 集.csv" /content/input.csv
colab exec -s work -f ".\训练 脚本.py"
colab exec -s work -f ".\实验.ipynb"
colab download -s work /content/result.csv ".\结果.csv"
colab log -s work -o ".\执行记录.ipynb"
colab stop -s work
```

- `colab run .\train.py` 启动临时会话，执行后自动尝试释放。加 `--keep` 保留会话。
- `colab repl -s work` 交互执行代码。输入 `/quit` 退出。运行 Notebook 时，结果会写入同目录的 `*_output.ipynb`。
- `colab edit -s work /content/train.py` 默认使用记事本。可通过 `$env:EDITOR = 'code --wait'` 指定编辑器。上传失败时终端会显示本地恢复文件路径。
- 使用 `colab ssh` 需安装 Windows OpenSSH 客户端并准备受支持的密钥。可用 `colab help ssh` 查看参数。
- 本地路径支持中文、空格和盘符。远程路径建议使用 `/content/...`。脚本和 Notebook 支持 UTF-8、带 BOM 的 UTF-8 以及带 BOM 的 UTF-16。
- 管道默认使用 UTF-8。Windows PowerShell 5.1 给外部程序传输中文前，可在当前窗口执行 `$OutputEncoding = [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)`。也可以用 `-f` 直接读取文件。遇到首次登录提示时请先单独运行 `colab login`。

## 账号、代理和中文帮助

```powershell
colab --lang zh --help
$env:COLAB_WIN_LANG = "zh"
colab account use work
colab login
colab account list
colab --account default sessions
colab proxy set http://127.0.0.1:7890 --retries 2
colab proxy show
colab proxy clear
colab --proxy http://127.0.0.1:7890 --retries 3 sessions
```

账号名使用小写英文、数字、短横线和下划线。首次切换后请登录目标 Google 账号。账号配置分别保存 OAuth 凭据、会话、历史、任务和代理。全局 `--account` 可临时指定账号，`--auth adc` 使用本机 Google ADC。自定义 `--config` 会覆盖当前账号的会话路径，请避免让多个账号共用一个文件。

代理地址不接受内嵌账号密码。清除本工具的设置后，系统环境变量仍生效。连接中断后，客户端尝试重新连接原有内核，继续等待同一请求的消息。断线期间的输出可能无法恢复，用户代码不会自动重跑。设置 `--retries 0` 关闭重试。中文模式覆盖命令说明、选项和常见错误，第三方库及远端脚本的原始输出会保留。

## 文件夹、断点续传和资源监控

```powershell
colab upload -s work -r .\data /content/data
colab download -s work -r /content/results .\results
colab sync -s work .\data /content/data --dry-run
colab sync -s work .\data /content/data
colab sync -s work .\results /content/results --pull
colab upload -s work --resume .\model.bin /content/model.bin
colab download -s work --resume /content/model.bin .\copy.bin
colab monitor -s work --interval 5
colab monitor -s work --once --json
```

同步始终先写本地路径，再写远端路径。默认上传，加 `--pull` 下载。按 SHA-256 跳过相同文件，更新同名文件并保留目标端多余文件。同步前请确认目录中不含不应上传的隐藏文件。符号链接、Windows 保留名和大小写冲突会触发错误。

递归复制、同步和 `--resume` 使用内核按 256 KiB 分块传输。中断后重复原命令即可续传，客户端会核对已有前缀和最终哈希。校验成功才替换目标文件。请为临时文件保留 `.colab-part` 后缀，不要同时向同一路径写入。远端临时文件依赖原会话存活。普通单文件传输仍使用 Contents API。

监控会尝试使用单独的内核读取 psutil 和 nvidia-smi，退出时尝试关闭监控内核。按 Ctrl+C 退出。无可用 NVIDIA 指标时显示 GPU n/a，多内核能力取决于远程运行时。

## 后台任务和下载结果

```powershell
colab run --fetch /content/report.csv --fetch /content/charts --output-dir .\outputs train.py
$id = colab jobs start run --fetch /content/model.bin train.py
colab jobs list
colab jobs logs $id --follow
colab jobs cancel $id
```

把 `--fetch` 放在脚本名之前，可指定多个文件或目录，末级名称不能重复。先下载，再释放会话。下载失败会保留会话，便于重新下载，请及时手动停止。

后台支持 `run`、`exec -f`、`sync`、`upload` 和 `download`。默认发出本地桌面通知，关闭通知可用 `colab jobs start --no-notify run train.py`。取消请求在下一次内核等待或操作边界处理，单次 HTTP 请求可能需要等待。后台任务依赖本机进程存活。关机、注销或任务异常后，请用 `colab sessions` 确认是否需要释放云端资源。

## 桌面工具集成

```powershell
colab terminal
colab vscode -s work --alias colab-work --install-extension --open
colab antigravity .\colab-win-plugin --install
```

- 重启 Windows Terminal 后选择 Colab CLI 配置，默认启用 UTF-8 和中文帮助。移除使用 `colab terminal --remove`。
- VS Code 需要 `code` 命令、OpenSSH、可用的 SSH 密钥和已有会话。配置保存在 `~/.ssh/config` 的托管区块，修改前会备份已有文件。可用 `-i` 指定密钥，省略 `--install-extension --open` 仅写配置。移除使用 `colab vscode -s work --alias colab-work --remove`。上游 SSH 代理可能在会话消失后自动创建新会话。
- Antigravity 插件包含操作技能和上游 Colab MCP 配置。省略 `--install` 可仅导出至空目录。自动安装依赖 `agy`、`uvx` 和支持本地插件路径的客户端。首次启动 MCP 需要联网从上游 Git 仓库获取依赖。

## 本机数据

Windows 凭据管理器中的 OAuth 条目名为 `colab-cli-win`。运行 `colab logout` 清除本版缓存的 OAuth 凭据和本地会话令牌。已有官方版的登录状态、配置和会话记录不会自动迁移。

默认数据目录为 `%USERPROFILE%\.config\colab-cli-win\`。会话文件包含临时访问令牌，历史记录可能包含代码、环境变量和输出。请保存在个人目录，不要提交至版本库。Windows 文件访问权限继承父目录。全局选项 `--config` 可以指定其他会话文件。

命名账号位于 `accounts\user-账号名` 下。后台任务的合并输出保存在对应账号的 `jobs\任务ID\output.log`。请勿在同一个 Python 环境中同时安装本项目和 `google-colab-cli`，两者共用模块名和 `colab` 命令。

## 升级

本项目 GitHub Release 提供的 MSI 和 ZIP 内置对应架构的更新清单地址。运行 `colab update` 检查版本，运行 `colab update --install` 安装可用更新。自动更新需手动开启。

本地源码构建默认没有公共更新源。无 Windows 更新源时，`colab update` 只检查 Google 上游版本。要使用 Windows 更新功能，请选择可信的 HTTPS 或本地 JSON 清单，其同目录需要有对应架构的 MSI。可通过 `COLAB_WIN_UPDATE_URL` 指定清单。示例在项目根目录执行。

```powershell
colab update --source .\dist\colab-win-amd64.json --remember
colab update --install
colab update --auto
colab update --no-auto
```

自动升级默认关闭。开启后，正常交互使用时每天最多检查一次已保存的渠道。发现更高版本后验证架构、文件名和 SHA-256，再由 Windows Installer 在客户端退出后更新当前用户安装版。便携目录保持原样。结果码记录在用户数据目录 `updates` 下的 `.exitcode` 文件。清单与 MSI 一起分发，校验值不能替代对来源的信任。

## 从源码构建

在 Windows 上安装 [uv](https://docs.astral.sh/uv/) 和 .NET 8 运行时，在项目根目录运行以下命令。开发和打包使用 CPython 3.13，项目最低支持 Python 3.12。

```powershell
uv sync --locked --python 3.13
uv run --locked colab doctor
uv run --locked pytest -q
uv run --locked python tools/build.py --arch all
uv run --locked python integration/loopback.py dist/colab/colab.exe
```

构建器校验嵌入式 Python、WiX 和锁定依赖，生成每种架构的 ZIP、MSI 和 JSON 清单。加 `--no-msi` 可跳过 .NET 和 MSI。GitHub Actions 构建会使用当前仓库的最新 Release 下载地址，发布时需一起上传 MSI 和清单。回环测试仅使用本机模拟服务，不执行收到的代码。已登录后可显式运行 `uv run python integration/live.py dist/colab/colab.exe --create-cpu`，创建一个临时 CPU 会话，检查脚本、分块传输、监控和释放。此测试会消耗云端配额。

源码还支持在独立虚拟环境中执行 `python -m pip install .`，安装后可用 `colab`、`colab-win` 或 `python -m colab_cli`。更多上游命令见 [原版文档](docs/upstream.md)。Windows 的安装和存储路径以本页为准。上游来源和修改说明见 [NOTICE](NOTICE)。
