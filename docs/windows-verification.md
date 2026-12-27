# Windows 验证记录

2026-12-27，Windows 11 x64，Colab CLI 0.8.1+win.2。下列结果分别标明真实服务和本地测试的边界。

| 验证项 | 本次结果 |
| --- | --- |
| 自动化测试 | 761 项通过。10 项依赖 POSIX 文件权限的测试在 Windows 跳过。Git for Windows 2.56.1 的 8 项 Bash 兼容测试均通过。 |
| x64 安装与卸载 | 先装使用较低版本号的测试包，执行 `update --install` 升级到本次 MSI，验证注册、版本、PATH 和 `doctor`。卸载后程序、注册信息均清除，用户 PATH 与原值完全一致。测试包基于同一份源码构造，未验证历史版本的配置迁移。 |
| HTTPS 更新 | 本地 HTTPS 服务提供真实清单及 MSI。校验下载内容、每日限频以及拒绝改动一个字节的 MSI。此项用替身记录安装调用，真实安装在上一项通过本地清单执行。未发布公共更新源。 |
| Windows Terminal | 创建配置片段，在独立 PowerShell 执行该片段的启动命令并核对帮助输出，移除片段。未检查图形界面的菜单呈现。 |
| SSH | 系统 OpenSSH 通过移植版生成的 VS Code 配置和 WebSocket 代理连接临时本机 SSH 服务，使用临时 Ed25519 密钥认证。256 KiB 二进制数据往返一致。服务只回送测试数据。 |
| VS Code | 便携版 1.151.1 和 Remote SSH 0.128.0 通过真实 Colab 端到端测试。`colab vscode --open` 使用 Windows OpenSSH 和临时 Ed25519 密钥连接 CPU 运行时，成功安装并启动 VS Code Server，打开 `/content`，读写文件。 |
| Antigravity | agy 1.6.4 在临时用户目录安装、严格校验、禁用、启用和卸载插件。识别到一个技能和一个 MCP 服务。使用插件配置单独启动上游 Colab MCP 1.0.1，完成初始化并列出 `open_colab_browser_connection`。未打开浏览器授权。 |
| ARM64 | 对照清单核对 MSI、架构和 PATH 项，检查 ZIP 内 40 个 PE 文件均为 ARM64。与 x64 包比较，外部 DLL 依赖列表一致。后续已在 Windows 11 ARM64 运行器上验证原生运行。 |
| 真实 Colab | 第一个临时 CPU 会话验证 Python 计算、分块文件往返和监控。另一个单独授权的 CPU 会话验证 VS Code 远程编辑。两个会话均已释放，分别确认对应端点从 Google 活动分配列表消失。 |

### VS Code 远程文件验证

Colab 内核在 `/content` 下创建一个含 40 字节随机文本的临时文件。测试扩展确认当前窗口使用 SSH 远程工作区，路径为 `/content`，随后通过 VS Code 的 `workspace.fs` 读取并核对原文，改写为 52 字节并回读。最后，Colab 内核独立核对文件的全部字节，删除测试文件并确认删除成功。关闭测试窗口后执行 `colab stop`，再次查询 Google 确认释放。

本地回环测试中，集成终端模式曾出现连接超时。真实 Colab 联调使用下方设置，远程平台选 Linux。验证时仅修改独立便携版的测试配置。

```json
{
  "remote.SSH.useLocalServer": true,
  "remote.SSH.useExecServer": false,
  "remote.SSH.connectTimeout": 45
}
```

## 复跑

在项目根目录运行。需预先构建目标架构的发行文件。以下示例适用于 x64，SSH 测试需要 Windows OpenSSH 客户端和 ssh-keygen。独立 SSH 脚本和 HTTPS 测试首次运行时需要 uv 下载测试依赖。

```powershell
uv sync --locked --python 3.13
uv run --locked pytest -q -rs
uv run --locked python integration/loopback.py dist/colab/colab.exe
uv run --python 3.13 integration/ssh_local.py dist/colab/colab.exe
uv run --locked --with trustme integration/update_feed.py
.\tools\verify-msi.ps1 amd64
.\tools\verify-msi.ps1 arm64
```

以下两种安装测试任选一种。仅在未安装本产品的测试机执行，会临时注册产品并修改当前用户 PATH。第二种还需要一份可信的、同架构、版本更低且具备 Windows 更新功能的本项目 MSI。

```powershell
.\tools\ci-install.ps1 amd64 -LocalTest
.\tools\ci-install.ps1 amd64 -LocalTest -UpgradeFrom .\older\colab-win-amd64.msi
```

## GitHub Actions 补充验证

2026-12-28，[构建及两个原生测试作业](https://github.com/SJCYZ/Colab-CLI-On-Win/actions/runs/52156770357) 全部通过。该次运行使用与发布版相同的客户端源码重新构建。相对发布标签，变动仅涉及 CI 工作流和安装测试脚本。

- [Windows x64](https://github.com/SJCYZ/Colab-CLI-On-Win/actions/runs/52156770357/job/161281103432) 和 [Windows 11 ARM64](https://github.com/SJCYZ/Colab-CLI-On-Win/actions/runs/52156770357/job/161281103384) 均通过原生启动、回环测试、SSH 公钥认证及 256 KiB 数据往返、HTTPS 更新校验和 MSI 安装卸载。
- 两台 GitHub 运行器的用户 PATH 在卸载后从 124 个字符变为 123 个字符。差异仅为末尾分号，所有路径条目及顺序保持不变。未残留客户端可执行文件、产品注册或用户注册表项。
- CI 不使用个人登录信息。真实 Colab 和 VS Code 远程编辑测试在本地 x64 主机完成。
