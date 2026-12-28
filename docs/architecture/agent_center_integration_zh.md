# Agent Center 集成设计

## 定位

TaxaMask 内嵌 Agent Center，用于帮助研究者理解当前工作台状态、排查错误、审查配置，并在用户确认后修改本地代码。它不是云端数据上传通道，也不应默认读取完整私有项目数据。

Agent Center 的价值在于：TaxaMask 功能复杂，研究者遇到 PDF、2D/STL、TIF、训练预测或配置问题时，可以让本地 Agent 基于当前源码和压缩上下文辅助判断。

## 电脑操控与人工接管

内嵌运行时为 `2.3.0-taxamask.1`。更新依赖可在 TaxaMask 环境运行 `python scripts/ensure_agent_node.py --npm-ci`，随后重启 TaxaMask。原项目、标注和模型无需迁移。

- 在智能体中心直接描述任务，例如“切换到当前项目的 2D 标注台，查看选中部位及其候选标注”。原生启动时，智能体可识别当前 TaxaMask 进程的窗口，先观察控件再操作。遇到同名窗口时核对项目与工作台。
- 内嵌聊天页顶部的“电脑操控”可查看状态、暂停、人工接管、继续或停止。独立浏览器页面保留侧栏入口。TaxaMask 有焦点时，在其他工作台也可按 **Ctrl+Shift+F12** 接管。需要本人登录时，在完成后选择“交还控制权”或“继续操作”。恢复后智能体需要重新观察。已结束的任务可在原会话中说明从哪里继续。
- 同一系统账户下，独立 Ant Code 和内嵌版共用 `~/.ant-code/control/queue.json` 记录控制权和排队状态。暂停与停止影响受管队列，不会撤销已经提交的操作，也不会停止独立运行的训练进程。
- “设置 → 网络”提供浏览器自动化、后台运行、桌面观察与窗口操作、键鼠和控件输入、截图、向模型发送画面六项开关。默认沿用上游开启状态，实际操作仍按会话权限执行。允许截图与允许发送画面分别控制。发送画面会把窗口内容交给当前视觉模型，处理未发表材料时可单独关闭。只观察控件无需发送截图。下载和显式保存的截图写入任务指定位置，涉及程序源码或模型适配器时沿用对应写入审批。
- 桌面驱动支持 Windows 和 macOS。macOS 需系统辅助功能与相应的录屏授权。Linux 和 WSL 可操作隔离浏览器，WSL 运行时不能直接控制宿主 Windows 窗口。浏览器使用本机 Edge、Chrome 或 Chromium，也可用 `ANT_CODE_BROWSER_EXECUTABLE` 指定路径。

## 在线文献与工具连接

查询中写明“论文”“文献”或 DOI 可触发 Crossref 检索。结果按相关性排序、合并去重，题录仍需回到原文核对。可用 `web_fetch` 的 `find` 定位 Diagnosis 等小节，用 `offset` 续读网页，用内置读取的 `pageStart` 从指定页提取在线 PDF 文本层。扫描件仍需结合原始页面判断。已有本地附件和标注台附图提问方式不变。

网页读取默认保留 MCP 优先策略。显式配置 `web.fetchProvider` 为 `auto` 后，脚本空页可在现有权限内使用隔离浏览器渲染。MCP 可复用同一会话的连接，并支持显式配置的 Streamable HTTP。网络权限和允许的主机继续由当前项目配置决定。

## 上下文原则

Ask Agent 传递的是紧凑上下文，而不是完整项目数据。

上下文应包含：

- 当前工作台来源。
- 当前项目类型。
- 当前选择摘要。
- 当前运行状态。
- 相关源码或契约位置。
- 安全边界提示。
- 最近少量日志。

上下文不应默认包含：

- API key。
- 私有网关地址。
- 完整数据库内容。
- 大型 TIF sidecar。
- 全量 PDF 文本。
- 完整运行日志。

## 路由

Agent context route 根据 `source_workbench` 或 settings scope 判断当前问题属于：

- general settings。
- 2D/STL model settings。
- TIF backend settings。
- 2D/STL labeling workbench。
- Blink refinement。
- TIF volume workbench。
- PDF evidence。

每条 route 应提供：

- diagnostic route。
- diagnostic focus。
- source code references。
- artifact hints。
- safety notes。
- suggested next action。

## TIF 上下文

TIF 工作台上下文尤其需要包含：

- specimen / part / reslice。
- label role 和 label schema。
- train-ready 样本数量。
- backend run 状态。
- selected model manifest。
- predict group 和 targets。
- preview / GPU / resource 状态。
- Local Axis 状态。
- task/state summary。

这样 Agent 才能判断问题是在保存、训练、预测、预览、资源不足、Local Axis 还是数据安全边界。

## 安全边界

Agent 可以建议、解释和修改代码，但高风险动作必须经过用户确认：

- 删除项目文件。
- 覆盖 `manual_truth`。
- 清理运行目录。
- 启动 GPU/训练重任务。
- 修改长期配置。
- 发布或推送代码。

如果源程序无法启动，Agent Center 的恢复入口仍可作为本地修复面板使用。

## 文档边界

公开文档只描述 Agent Center 的架构和安全原则，不公开本地工作区路径、个人配置、私有模型网关或一次性调试记录。
