"""Chinese command descriptions and common CLI diagnostics. Never translate user output."""

import os
import sys
import typer

zh = False
COMMANDS = {
    "account": "管理相互隔离的 Google 账号、会话与历史记录",
    "list": "列出当前记录",
    "use": "选择或新建账号配置，首次使用请运行 login",
    "antigravity": "导出 Antigravity 插件，可选用 agy 安装",
    "doctor": "离线检查安装、凭据管理器和本地文件读写",
    "download": "下载文件或目录，用 --resume 分块续传",
    "drivemount": "将 Google Drive 挂载到云端运行时",
    "edit": "用本机编辑器修改并上传远程文件",
    "exec": "从管道、Python 文件或 Notebook 执行代码",
    "help": "查看命令帮助",
    "install": "在云端安装 Python 依赖",
    "jobs": "管理后台任务，查看日志或请求取消",
    "start": "启动后台任务，例如 jobs start run train.py",
    "logs": "查看任务输出，用 -f 持续跟踪",
    "cancel": "请求取消任务，在下一次等待时处理",
    "log": "查看执行历史或导出为 Notebook、Markdown、文本和 JSONL",
    "login": "登录 Google，不创建云端运行时",
    "logout": "清除当前账号本地登录和会话令牌",
    "ls": "列出远程目录",
    "monitor": "监控处理器、内存、GPU 和显存，按 Ctrl+C 退出",
    "new": "新建会话，默认使用 CPU",
    "pay": "打开 Colab 订阅页面",
    "proxy": "管理当前账号的网络代理",
    "set": "保存代理，例如 http://127.0.0.1:7890",
    "show": "查看已保存的代理",
    "clear": "清除已保存的代理，保留系统环境变量",
    "readme": "显示中文使用手册",
    "repl": "启动交互式 Python 终端，输入 /quit 退出",
    "restart-kernel": "重启内核",
    "rm": "删除远程文件",
    "run": "新建临时会话运行脚本，在释放前下载 --fetch 指定的文件或目录",
    "sessions": "列出活动会话",
    "skill": "查看 Colab 操作技能说明",
    "ssh": "通过 OpenSSH 连接会话或执行远程命令",
    "status": "显示硬件和会话状态",
    "stop": "停止会话并释放云端资源",
    "sync": "增量同步目录，默认上传，--pull 下载，不删除目标多余文件",
    "terminal": "安装或移除 Windows Terminal 配置",
    "update": "检查版本或从指定渠道升级 Windows 版",
    "upload": "上传文件或目录，用 --resume 分块续传",
    "url": "获取浏览器连接地址",
    "usage": "查询计算单元消耗和余额",
    "version": "显示版本",
    "vscode": "配置 VS Code Remote SSH",
    "auth": "在远程会话中授权 Google Cloud 服务",
    "whoami": "显示授权账号和权限",
}
OPTIONS = {
    "auto": "开启或关闭每日自动升级",
    "install_extension": "安装 VS Code Remote - SSH 扩展",
    "account": "本次使用的账号配置名",
    "alias": "SSH 主机别名",
    "allSessions": "停止所有会话",
    "as_json": "以 JSON 行格式输出",
    "auth": "认证方式",
    "client_oauth_config": "OAuth 客户端配置文件",
    "cmd": "远程命令及参数",
    "command": "命令名",
    "config": "会话文件路径",
    "destination": "插件输出目录",
    "dry_run": "仅预览变化",
    "env": "环境变量 KEY=VALUE，可重复",
    "fetch": "回收远程文件或目录，可重复指定",
    "file": "本地脚本或 Notebook 路径",
    "follow": "持续跟踪日志",
    "force": "连接前清理占用的 SSH 服务",
    "gpu": "GPU 型号 T4、L4、G4、H100 或 A100",
    "high_mem": "申请高内存机型",
    "host": "主机",
    "identity": "SSH 密钥路径",
    "install": "安装",
    "install_completion": "安装终端自动补全",
    "interval": "采样间隔（秒）",
    "job": "任务 ID",
    "keep": "结束后保留会话",
    "lang": "帮助语言 zh 或 en",
    "launch": "用 VS Code 打开 /content",
    "lines": "仅显示最近几条记录",
    "local": "本地路径",
    "local_path": "本地路径",
    "logtostderr": "将日志发送至标准错误",
    "name": "名称",
    "notify_user": "完成后发送 Windows 桌面通知",
    "once": "只采样一次",
    "open_browser": "在浏览器中打开",
    "output": "输出文件",
    "output_dir": "回收文件的本地目录",
    "output_image": "保存输出图片的路径",
    "packages": "包名",
    "path": "远程路径",
    "proxy": "本次命令使用的代理地址",
    "proxy_mode": "作为 OpenSSH ProxyCommand 运行",
    "public_api": "使用 Colab 公共 API",
    "pull": "由远端同步至本地",
    "recursive": "递归复制目录",
    "remember": "保存更新源",
    "remote_path": "远程路径",
    "remove": "移除配置",
    "requirement": "依赖清单文件",
    "resume": "分块传输和断点续传",
    "retries": "安全重试次数",
    "rm": "断开后停止会话",
    "script": "本地 Python 脚本",
    "script_args": "传给脚本的参数",
    "session": "会话名",
    "show_completion": "显示终端补全脚本",
    "source": "可信的 HTTPS 或本地更新清单",
    "timeout": "无输出超时秒数，0 表示不限",
    "tpu": "TPU 型号 v5e1 或 v6e1",
    "type": "事件类型",
    "url": "代理地址",
}
MESSAGES = {
    "Run 'colab login --open' and paste the new code into the same terminal.": "请重新运行 colab login --open，并将新授权码粘贴回同一个终端。",
    "To authorize colab-cli, visit this URL in any browser:": "请在浏览器中打开以下地址，授权 Colab CLI。",
    "After approving, Google will display an authorization code.": "授权后，Google 会显示一次性授权码。",
    "No active sessions found. Create one with 'colab new'.": "没有可用会话，请运行 colab new。",
    "No active sessions.": "没有活动会话。",
    "No active sessions found on server.": "云端没有活动会话。",
    "No input provided. Pipe code or provide a file.": "请用管道输入代码或通过 -f 指定文件。",
    "Multiple active sessions found. Specify one with -s": "发现多个会话，请用 -s 指定",
    "Cannot use --all with -s/--session.": "不能同时使用 --all 和 -s/--session。",
    "Run 'colab login' in an interactive terminal first.": "请先在交互终端运行 colab login。",
    "Enter the authorization code: ": "请输入授权码（不会回显） ",
    "Credentials ready": "凭据已就绪",
    "Session READY": "会话已就绪",
    "Script not found": "找不到脚本",
    "Upload failed": "上传失败",
    "Download failed": "下载失败",
    "Local check failed": "本地检查失败",
    "Windows update failed": "Windows 更新失败",
    "Cannot read": "无法读取",
    "not found": "未找到",
    "Connection was lost.": "连接已断开。请检查会话状态，避免重复执行代码。",
    "Timeout waiting for": "等待超时",
    "No such option": "未知选项",
    "No such command": "未知命令",
    "Missing argument": "缺少参数",
    "Invalid value": "无效的值",
    "Error:": "错误：",
    "Expected a job ID from jobs list.": "请提供 jobs list 中的任务 ID。",
    "Job already finished.": "任务已结束。",
    "Warning:": "警告：",
    "SHA-256 mismatch": "文件校验失败",
    "Local checks passed. Google connectivity was not tested.": "本机检查通过，未测试 Google 连接。",
}


def translate(text):
    if zh:
        for source, dest in MESSAGES.items():
            text = text.replace(source, dest)
    return text


def echo(text="", **kw):
    if isinstance(text, str) and (text.startswith("[colab]") or kw.get("err")):
        text = translate(text)
    typer.echo(text, **kw)


def localize(cmd, name=""):
    cmd.help = COMMANDS.get(name, cmd.help) if name else "Colab CLI 非官方 Windows 版"
    for p in cmd.params:
        if p.name in OPTIONS:
            p.help = OPTIONS[p.name]
    for key, child in getattr(cmd, "commands", {}).items():
        localize(child, key)


def run(app):
    global zh
    args = iter(sys.argv[1:])
    lang = os.getenv("COLAB_WIN_LANG", "en")
    for arg in args:
        if arg == "--lang":
            lang = next(args, "")
        elif arg.startswith("--lang="):
            lang = arg.partition("=")[2]
        elif arg in (
            "--config",
            "--account",
            "--auth",
            "--retries",
            "--proxy",
            "-c",
            "--client-oauth-config",
        ):
            next(args, None)
        elif not arg.startswith("-"):
            break
    zh = lang.lower() == "zh"
    if not zh:
        return app()
    from typer.main import get_command, _click

    command = get_command(app)
    localize(command)
    try:
        code = command.main(standalone_mode=False)
    except _click.ClickException as exc:
        typer.echo("参数错误：" + translate(exc.format_message()), err=True)
        raise SystemExit(exc.exit_code)
    except _click.exceptions.Abort:
        raise SystemExit(130)
    if isinstance(code, int):
        raise SystemExit(code)
