# AGENTS.md — ZCode 会话补充规则

本文件由 ZCode 自动加载。全工具通用的项目总纲在 `CLAUDE.md`；本文件只放
ZCode 专属的行为规则。

## 效率复盘与自动优化闭环（2026-11-08 owner 确认，长期有效）

**触发**：本轮从用户最新提问起算使用了 ≥3 次工具调用（任务型工作）时，最终
回复末尾必须附「效率复盘」小节并以 `<!--eff-review-->` 收尾。Stop hook
（`.zcode/config.json` 注册 → `scripts/hooks/stop_efficiency_gate.py`）检测不到
标记、或复盘里没有「耗时 + 数字」与 token，会阻止结束并在提示里附上本轮实测数字。
琐碎问答（<3 次工具调用）不需要复盘，也不用加标记。

**取数**：把 `.venv/Scripts/python.exe scripts/session_stats.py` 并进最后一次核对命令
（同一个调用，不为取数多跑一轮请求）。它读 ZCode 本地计量库，给出本轮耗时拆分、
token、单工具请求占比、最慢的调用和撑大上下文的输出。

**复盘格式**（紧凑，≤12 行）：

### 效率复盘

- **结果**：一句话交付说明。
- **消耗**：照抄 `session_stats.py --brief` 那一行；会话里有多轮时用 `--all` 补一句各轮耗时。
- **耗时大头**：完整报告里最大的 1～3 处，写明是什么、花了多少时间。
- **低效点**：≤3 条，每条注明估计浪费的时间；无则写「无」。典型：上下文过大拖慢
  每次请求、可合并的调用被拆成多轮、探索方向返工、全量跑测而非按改动域选测。
- **优化动作**（owner 2026-11-10 确认：低效点一律当场落地，别只记账）：①规则类当场固化进
  本文件；②代码/脚本/helpers 类当场修复落库；③可复用流程沉淀为 workspace skill
  （`.agents/skills/`）。只有跨会话、多步骤的大项才追加一行到 `docs/efficiency-log.md`
  （日期｜低效点｜建议动作｜状态）。

**闭环**：会话开头 SessionStart 钩子会注入 `docs/efficiency-log.md` 的未结项（没看到注入
就自己读尾部 10 条）；大任务开工前过一遍，能顺手消除的做掉并把状态改 done；owner 可随时
要求清账。会话级深度复盘用 `/retro`。

**定期自查**（owner 2026-11-17 要求：落地的小优化点多了注意力会散）：每周一 09:30 定时
任务跑 `scripts/opt_audit.py` 出报告，随后关陈旧账（人工核对产物确实覆盖才改 done）+
机械合并散落小点（重复条目/同坑多处记录/已被脚本或 skill 取代的速查段），语义取舍列出
来留 owner 决策；没账可关、没点可并就不硬凑改动。

**维护**：调阈值/改标记改 `scripts/hooks/stop_efficiency_gate.py` 顶部常量；
临时停用把 `.zcode/config.json` 的 `hooks.enabled` 置为 `false`。写新钩子照
`scripts/hooks/context_sync.py` 文件头（stdin 字段、输出 schema、信任审批）。

**规则变更**：本文件只在会话启动时进系统提示；会话中途的修改由
`scripts/hooks/context_sync.py` 在下一次用户提问、Bash 或浏览器调用后以差异推送（开头是
「AGENTS.md 在本会话加载后被修改」），以推送内容为准。钩子信任逐条审批：新增或改动的声明
在新会话启动时由 ZCode 弹出审批（10 分钟内有效），owner 批准后才运行，已批准的声明不受
影响；各条状态用 `python scripts/hooks/hook_status.py` 查，回归测试在
`tests/unit/test_zcode_hooks.py`。

## 多会话并行认领（2026-11-12 owner 确认，长期有效）

多会话并行开发用 `docs/session-claims.md` 做活认领，SessionStart 注入在认领、中途
变更由 context_sync 随 AGENTS.md 差异一起推送：**动工前**看在认领，撞域就换域或
排队；**动工时**登记一行（时刻｜任务｜认领范围｜预计释放），同一域同时只允许一个
写者；**收尾**删掉自己那行——租约表不是账本，历史进 efficiency-log/HANDOVER。
共享协作文档（CLAUDE.md / AGENTS.md / roadmap / HANDOVER / efficiency-log /
共享 assets 与 `?v=` bump）任何时候全局单写者。配套提交纪律：长任务按域中途落库
（测试通过的完整单元即小步提交），不在共享工作树攒大批跨域未提交变更。

## 提交与交付门禁（2026-11-12 确认，Stop hook 强制；2026-11-16 教学改四项契约交付）

- **提交门禁**（`scripts/hooks/stop_commit_gate.py`）：mtime 老 ≠ 写它的会话已收尾，
  所以不计积压的有三类——①认领表/账本（活文档）；②**活认领范围内的文件**（门禁读
  `docs/session-claims.md`「## 在认领」段的路径前缀做豁免，支持 `a/{b,c}.py` 花括号
  展开）；③45 分钟内的新写入（顶部常量 STALE_MINUTES）。剩下「不在任何认领范围且
  超时」的文件才阻止收尾。因此**并行会话动工必须登记认领**：不登记的会话，其文件
  超时后会被当作积压催提交；认领收尾要删行，长期不删会白白豁免该域。收到提示把
  测试通过的完整单元按域提交掉（共享文档单写者）；确认现在不宜提交（如其余是并行
  会话在途文件）则在最终回复加 `<!--commit-deferred: 原因-->` 显式延后；不要代提交
  别的会话认领中的文件。配套纪律：每个独立修改一次提交，不在共享工作树攒跨域大批
  变更；`git add` 必须带显式文件清单（目录级 add 会把并行会话在途文件扫进提交；
  `reset --soft` 后 commit 前必须先核对暂存区清单 `git diff --staged --stat`——遗留
  暂存会串进下一笔提交。2026-11-21 两踩，靠未推送历史重写摘出）。
- **交付门禁**（`scripts/hooks/stop_teach_gate.py`；2026-11-16 owner 改约：教学
  四段式退役，改「四项契约交付」）：本轮 Write/Edit 过代码文件（.py/.js/.ts/
  .cjs/.mjs/.html/.css；.md 文档不算）而最终回复缺【契约摘要】【风险点位清单】
  【数据流简述】【依赖变更】任一项 → 阻止收尾。四项在前、代码在后：契约摘要 =
  对外契约面（REST/CLI/Python API/前端对接层/hook 协议/schema/配置键）逐条带
  「文件 + 分层」定位锚 + 入参/返回/异常，标「新增/修改/不变」，内部实现细节不进
  这节（归改动清单表格）；风险点位清单 = DB 写入/
  网络请求/全局状态修改/异常捕获/删除操作/复杂分支，逐条「文件:行号 + 函数 + 一句话
  风险」；数据流简述 = 入口→状态变更→出口 ≤3 行；依赖变更 = import 增删改 +
  跨层调用。代码内所有风险行加 `# RISK:`（Python）/ `// RISK:`（JS）注释，后续
  改动碰到 RISK 行随改随更。owner 评审顺序 = 先四项再跳 RISK 行，不通读全码；
  模块内部实现教学改点名制（owner 点名才按四段教）。另按 CLAUDE.md 总纲 5 附
  改动清单表格（文件:行号 + 函数 + 一句话）。琐碎修复（错字/一行日志等）在回复加
  `<!--teach-skip-->` 显式跳过。
- 新钩子在下会话启动时弹信任审批，owner 批准后生效；状态查
  `python scripts/hooks/hook_status.py`，回归测试在 `tests/unit/test_zcode_hooks.py`。

## 提速规则（2026-11-09 按计量数据定）

模型时间占每轮耗时的 90% 以上，工具不到 10%：省时间靠减少请求次数、压住上下文。

- **上下文**：同样的小步请求，上下文 6 万以下中位 4 秒，12～17 万 28 秒，17 万以上
  34 秒。读文件带 offset/limit，搜索结果截断后再看，只加载当下要用的技能。复盘时单次
  上下文已过 15 万，就在结论里提醒 owner：下一个不相关的任务开新会话。
- **合并调用**：互不依赖的查询、读取、检查放进同一次请求；下一步依赖上一步结果时才
  分开。实测每轮 70% 以上的请求只发 1 个工具调用，合计约 30 分钟。
  **常驻进程验证一律后台起**（2026-12-01）：start_serve/start_agent 这类不退出的脚本
  放前台 Bash 验证必吃超时截断（本轮白跑 30s + 收尾孤儿/清理 2 轮），先 run_in_background
  拉起、下一轮探活断言、收尾按 PID 精确清（Stop-Process，别误伤 owner 常驻实例）。
  TaskStop 树杀**会漏 exec 换身的子进程**（脚本 exec python 后 PID 易主，两轮实测）——
  收尾必按命令行核对归属（Get-CimInstance Win32_Process 查 cmdline 再 Stop-Process）；
  后台任务拉起后立即查一次进程数（本会话恢复会双开同一命令，连续两轮遭遇），别等收尾才发现。
  探活先 `netstat` 见 LISTENING 再 curl，别按固定 sleep 排——vite/npm 冷启动窗口实测
  44s+（低内存机 esbuild 预打包），curl 打未监听端口会吃满超时拖垮整轮（2026-12-01 实测
  一轮探活拖满 2 分钟工具超时）。**探启动脚本一律带 `PYTHON=/nonexistent` 类假解释器
  兜底**（2026-12-02）：探默认值/参数拼接时若落到真实解释器会起真进程挂真库（本轮
  误起后端连真 aite.db，多花 2 轮清杀），探 [run] 行内容足够时让命令快速失败退出。
- **探索交给子代理**：要 5 次以上只读调用才答得出的问题（逆向第三方代码、全库搜寻），
  派 Explore 子代理去做，主会话只收结论：子代理在小上下文里跑得快，过程输出也不进主会话。
- **找文件**：按名字找用 `rg --files -g '<模式>'` 或 `git ls-files`，二者跳过 `.venv`；
  `find` 扫全仓一次要 60 秒。
- **rg 参数**（2026-11-10）：别带 grep 习惯写 `rg -rn`——rg 的 `-r` 是「替换」，会把命中
  改写成字母 n（`/runs/` 显示成 `n`，误读输出又多跑一轮）；行号只用 `-n`。模式里有 `(` 等
  正则元字符的字面量搜索用 `-F`（`rg -F "TargetResponse("`），否则直接报 regex parse error。
  搜 `.venv*`/`site-packages`/`node_modules` 等被 .gitignore 的目录内容必须加 `--no-ignore`
  （rg 默认整目录跳过、显式点名文件才命中——2026-11-14 在 .venv-evalscope 空结果空转一轮）。
- **统计管道**（2026-11-12）：rg 输出要 `cut -d:` 取文件名时用相对路径搜（`rg ... aite/`），
  绝对路径 `D:/...` 的盘符冒号会被当分隔符切出「D」，分布统计作废重跑。
- **定位**（2026-11-11）：改前先跑符号索引拿函数清单 + 行号，Python 用
  `rg -n "^(class |def |    def )" <文件>`（mockup JS 用 `scripts/mockup_symbols.py`），
  拿到 offset 直接精读目标区段；不要 rg 定位后再整段读，更不要盲猜 offset（读错区段纯浪费一轮）。
  改名（computed/函数/变量）先 rg 旧名全部引用（含同文件模板与后续脚本引用）确认清零再删旧名，
  别靠脑内 usage 清单——2026-11-25 PerfFormDrawer 删 isEdit 名漏了 3 处引用，门禁红一轮返工约 3 分钟。
  往接近 80 行上限的函数（build_config 等）加代码前先跑
  `scripts/audit_func_len.py` 看余量（或直接抽模块级助手），超限返工要拆函数
  + 重跑单测（2026-11-29 build_config 加 timeout 推导推过线为此返工一轮）。**Edit 连续 2 次匹配失败即转脚本**
（2026-11-29 实测：Edit 对含多重括号的行连配 4 次失配（原因未明），转 python 按行号+字符 assert
修即成——别在 Edit 上三连试错空转）。
  **新解析函数先黑盒单跑再进集成**（2026-11-29）：写完先用 `python -c` 单喂
  2～3 个样例验输出形状再写夹具/集成测试——err_types log 解析的哨兵 flush
  bug 黑盒定位 1 轮即中，盲跑集成多滚 2 轮。
- **集成夹具与子进程日志**（2026-11-28 踩，2026-11-30 自查补录）：集成测试种「活数据」
  （running 种子等）必须在 TestClient 进入（启动收敛 close_interrupted_runs 跑完）之后——
  先种后 create_app 会把种子标成 error、状态门全 404 假失败一轮；流式日志类测试的子进程
  一律带 `-u`（stdout 指向文件走 8KB 块缓冲，杀树前已产出行丢失、断言空文件）——生产
  pytest 子进程 argv 已加 `-u` 保场景日志逐行可见。
- **后端 REST 前缀**（2026-11-21）：aite serve 全部路由挂在 `/api/v1` 下（app.py 唯一
  include_router 前缀），httpx/curl 冒烟直接写 `/api/v1/...`，别用 `/api/...` 猜——404 空转一轮。
- **并行编辑**（2026-11-11）：互不依赖的**不同文件** Edit/Write 同一轮并行发出（2026-11-11
  实测可省 2～3 轮）；同一文件多处编辑保持串行（old_string 互扰）。「改完→跑门禁→看结果」
  链路天然串行，别强行合并。批次里每个文件必须**本会话 Read 过**（只 grep 过的不算；
  被并行会话改过的报 modified since read，2026-11-11 为此空转一轮）。
- **日志追加**（2026-11-11）：roadmap/HANDOVER 追加条目用「当前末尾真实文本」当锚点
  （old_string = 最后一段原文，new_string = 原文 + 新条目），别拿上一条目整段替换——
  会把历史记录覆盖掉。
- **线上卡死诊断**（2026-11-29）：先 `curl --max-time 10` 打 `/api/v1/health` 定性——
  全接口挂 = 进程/环境级问题，别对每条候选接口各烧 30s（本轮 3 条 × 30s 白等 90s）。
  **本机关端口 connect 挂起特性**（2026-11-30）：对未监听端口 connect 不秒拒而是挂到
  超时（约 1s+，疑似安全软件对回环 SYN 的处理），探活失败时「拒绝」与「慢」不可凭
  connect 报错类型定性；服务没起时的探活失败先与「单独起同一服务」对照（standalone
  一轮 + 最小复现装置一轮即可定性），探活等待上限留足余量（start_all.py 已 60s），
  并行会话高压期首启失败优先怀疑瞬时饥饿，别急着改代码。
  低内存（换页抖动）机器上重型 perf 计数器命令（Get-CimInstance PerfOS/PerfProc）会被
  换页拖到超时转后台，进程画像优先用 `Get-Process` 轻采样（CPU/PM 差分 + IO 计数器差分），
  内存定性看 `Win32_OperatingSystem` 的 FreePhysicalMemory + vmmemWSL/引擎进程 PM 排行。

## 验证门禁命令速查（2026-11-08 固化，别再试错找入口）

**一键收尾（2026-11-16 起）**：`.venv/Scripts/python.exe scripts/preflight.py` —— 门禁 +
按 diff 选测建议 + 重启判定一条命令全出（`--run-tests` 连选出的 pytest 一起跑；
`--skip-tests` 只跑门禁；`--base <ref>` 指定基线，缺省脏树比 HEAD、干净树比 HEAD~1）。
选测是 ast 导入图反向闭包，偏保守宁多选不漏测；映射为空时用下面的人工对照兜底。
共享工作树下选测覆盖整树全部未提交改动（含并行会话在途文件），跑之前先扫一眼改动列表。
下列明细命令仍可单独调用：

```
.venv/Scripts/python.exe -m ruff check aite tests scripts   # lint（ruff format 不是门禁，勿跑 --check）
.venv/Scripts/lint-imports.exe                              # 分层合同（不是 python -m lint_imports）
.venv/Scripts/python.exe scripts/audit_func_len.py          # 函数 ≤80 行审计
.venv/Scripts/python.exe scripts/arch_map.py                # 架构图再生 + 漂移校验（无参数）
.venv/Scripts/python.exe scripts/mockup_symbols.py --check  # 静态稿改动：跨脚本覆盖/重复定义/资产版本
```

多道门禁一起跑用 `;` 串联（各门禁独立看退出码再汇总），别用 `&&`——前面有
存量失败（如 audit_func_len 超限）会把后面门禁挡住，白跑一轮（2026-11-16 踩）。
**门禁退出码别被管道吞**：`npm run build | tail` 的 `$?` 是 tail 的（2026-11-29
首跑误报 BUILD OK 又重跑一轮）——要 `cmd > log 2>&1; echo $?` 显式接住，日志再 tail 看。

pytest：`pyproject.toml` 的 addopts 已带 `-q -n 4`，命令行不要再加 `-q`（叠成 -qq 会吞掉
「N passed」汇总行）；关并行用 `-n0`（`-p no:xdist` 会让 `-n 4` 变成无效参数）。

vitest 内存挤压（多会话并行期 INTERNALERROR / fork 失败）降并发跑法：`npm test --
--pool=forks --poolOptions.forks.minForks=1 --poolOptions.forks.maxForks=1`——min/max
必须成对，单给 maxForks 报 RangeError「minThreads and maxThreads must not conflict」，
62ms 假失败「no tests」看着像测试挂了（2026-11-27 归档会话为此空转两轮）。

新写 Python 代码默认 `zip(..., strict=True)`、简单赋值分支直接写三元式——仓库 ruff
活跃规则 B905/SIM108 会拦（2026-11-15 写判官校准脚本为此返工两轮）。

选测对照（一键选测跑上面的 preflight，此处人工备查。全量只在跨域改动与发布前，CLAUDE.md 原则 4）：精度资产层改动 →
`pytest tests/unit/test_accuracy_assets.py tests/unit/test_cli_accuracy_assets.py
tests/integration/test_accuracy_assets_api.py -q`；功能资产层 →
`tests/unit/test_cli_functional_assets.py tests/integration/test_functional_assets_api.py`。
造测试夹具（spec/数据行）前先读对应校验器（`core/loader.py` SuiteConfig._sanity /
`functional/harness.py` Case），不要靠猜跑红再改。

## 改动域触点速查（2026-11-11 起：改完一个跨文件改动域顺手补一行，只写验证过的函数级触点）

- **功能详情/请求留痕链路**：引擎 `aite/functional/harness.py`（`_post` 请求构造 +
  `_request` 留痕 {url, method, headers, body}，敏感头经 `_mask_headers` 打码；
  `Case.check` 断言；`record_result` 落库条目）→ 落库映射 `aite/storage/repositories.py`
  `save_tool_case_record`（case.input 只存 messages，params/expect 进 result.raw）→
  前端 `web-ui/mockups/v1/api32.js` `showLiveTask`/`caseBlock`（渲染门禁
  `node web-ui/mockups/render_check.cjs`，fixtures 同目录 json；改完 bump api32 `?v=`）→
  测试夹具 `tests/unit/test_functional_cases.py`（fake server env、`_headers` 控制样例）。
- **功能/精度资产层 CRUD**：`aite/service/functional_assets.py` / `accuracy_assets.py`
  + 对应 router `web/routers/functional.py` / `accuracy.py`；测试文件见上方「选测对照」。
- **Vue 前端任务列表链路（P1~P5 全量实装，2026-11-20 起 vue-app 为主线、v1 冻结）**：接缝
  `web-ui/vue-app/src/api/client.ts`（`req` 错误形状 `${status} ${detail}`、`ensureLive`
  boot 探活门——页面/抽屉取数前必须 await，否则误走 mock 分支）+ 四域任务端点工厂
  `api/domain.ts`（tasks CRUD/run/stop/retry/duplicate 同形，accuracy/perf 域直接复用）
  + 各域 api 模块（functional/accuracy/datasets/common/perf）→ 页面 `src/pages/`（Fn*/Acc*/
  Datasets/Models/Rubrics/Versions/Secrets/Perf*/Rel* 全量；纯 mock 页=Rel 四页/AccManual/
  Agents/BgTasks/PerfScripts，owner 11-20 决策照 v1 效果）→ 抽屉 `components/`（TaskFormDrawer
  new/edit/copy 三态 + `prefill` 定向执行预填；ScriptFormDrawer 行卡全量；AccFormDrawer
  六卡；PerfFormDrawer 引擎×模式×负载）+ `ScenarioPicker.vue`（单向 `select` 事件；别加
  modelValue 反向 watch——emit→reset→emit 死循环打满主线程；`initialSel` 做定向圈选）→
  **搜索框统一模板（owner 2026-11-28 确认，防再犯）**：全应用所有搜索框一律用
  `components/FilterSearchBox.vue`（点击搜索框→弹筛选项菜单→token 输值；kw 通用
  关键词全字段兜底，vals 条件值表空串=未启用，fields=[] 纯壳无菜单）+ `utils/search.ts`
  的 `hit()` 做页面 filtered；**新建搜索框禁止手写裸 input**（2026-11-28 前有 9 处
  裸 input 漏改返工全军重做）。组件多根不透传 attrs，宽度用 `:deep(.fsrch)` 控制；
  服务端单 q 查询把激活 token 值空白拼接进 q（后端 `read_request_trace` 空白拆词
  全 AND）。**样式模板三件套（owner 2026-11-28 确认提取，同 FilterSearchBox 批次）**：
  页头一律 `PageHead.vue`（title/crumb props，富内容走 #title/#crumb，右侧 #right，
  h1 加类用 h1-class）；抽屉壳一律 `DrawerShell.vue`（scrim+aside+d-head，size 缺省/
  "lg"/"xl"，d-body/d-foot 两个内容 div 留在调用点默认插槽；挂载即渲染不带内部 v-if，
  父级沿用原 v-if 控制挂载）；表单分区一律 `FormSection.vue`（num/title/sub 可选，
  全缺省=无头容器；style/class 单根自动落到 section 根）。**新建页头/抽屉/分区禁止
  手写 scrim、phead、form-sec 样板**（2026-11-29 已全量迁移 53 文件：壳 18、分区 34、
  页头 36），改观感只改模板组件，观感 CSS 仍单源 base.css；挂载测试
  `components/__tests__/StyleTemplates.mount.test.ts`；模板观感验收看画廊页
  `#/style/templates`（StyleGalleryPage，不进导航）。**样式模板轮二（owner 2026-11-29
  确认，能提尽提）**：表单行一律 `FormField.vue`（p-row+p-label；label/req/q props、
  #label 富标签、控件走默认插槽；attrs 单根透传）；卡片一律 `CardPanel.vue`
  （section.card+card-head；title + #extra，无 title/extra=无头卡）；空态一律
  `EmptyState.vue`（colspan=表格空行 tr>td.empty，缺省 div.empty）；列表表壳一律
  `DataTable.vue`（tbl-wrap/fixcols/thead 列模型/空行/可点行/acts .acts-txt 包裹；
  单元格 #[key] 动态插槽 + tdClass 加 td 类 + @open；泛型 T 继承 {id}；分页留页面层）。
  2026-11-29 已全量迁移（FormField 137、CardPanel 67、EmptyState 37、DataTable 3 表）
  并补挂载测试与画廊；**新建这些结构禁止手写裸样板**。筛选栏 `components/TasksFilterBar.vue`（常用下拉左置 + FilterSearchBox
  搜索框：owner/ver defineModel 经 vals computed 包装，空串=未启用，页面 filtered
  里做 contains 匹配；右上 slot 放
  `ColSettings.vue` ⚙ 列设置——弹层必须 Teleport to body + fixed：.card 入场动画
  fill-mode:both 永久持有 transform、是 fixed 的包含块，弹层留在卡片内会被按卡片坐标
  偏移，2026-11-21 踩）→
  门禁 `npm run build`（vue-tsc）+ `npm test`（vitest）；改按钮文案/操作列结构前先
  `rg -n "<文案>" web-ui/vue-app/src --glob "**/__tests__/**"` 搜组件测试的文本/结构断言
  一起改，否则门禁必挂一轮（2026-11-21 重跑按钮下线踩：TaskTable.mount.test 断言旧按钮）；IAB 入口 serve.py `/vue/` 或
  aite serve `/ui/`（dist 存在才挂，改前端要重跑 build）。**后端形状差异**（前端已适配，
  改后端形状时同步）：①压测时序 combined 点键 `ttft_avg/latency_avg/tpot_avg/itl_avg`
  （两处 AVG_KEY 映射：PerfBoardPage/PerfTaskDetailPage）；②quality/board 三参必填全传；
  ③hash query 变化（如大屏 ?run=）组件复用不重跑 onMounted，必须 watch 参数。echarts
  已入依赖（EChart.vue 包装 + utils/chart.ts 主题桥，图表 option 的 computed 里引用
  getChartTheme() 才能随主题切换重绘）。
- **任务详情页三域统一标签页（2026-11-25）**：`DetailTabs.vue`（v-model + hint）+
  `RunLogsPanel.vue`（work_dir 全产物按 group 分节；`keylines` 开关键行抽取，抽法在
  `utils/logLines.ts`）+ 后端 `/runs/{id}/logs?scope=all`（缺省 logs 口径不变，perf 页
  曾依赖勿动）。三页（Fn/Acc/Perf TaskDetailPage）tab 数据懒拉 = `watch(activeTab)` +
  按 run_id 的 Map 缓存，5s 轮询 force=true 只打当前 tab——别把日志拉取挪回无条件
  路径（会背全量产物）；执行历史前置 phead-r（Fn/Acc），Perf 走「执行记录」tab 点行
  切轮（selRunId 覆盖）；Acc 判官校准分支专有布局不套 tab。
- **数据集管理（目录/文件/设置/在线源）**：设置 `aite/datasets/settings.py`（四键
  datasets_dir/cache_dir/hf_endpoint/remote_url，env > 设置文件 `./data/dataset_settings.json`
  > config 默认；userstore.data_root / functional 摄取 / perf 产物目录都随 datasets_dir 走）→
  文件服务 `aite/service/dataset_files.py`（upload_dataset / resolve_download / hf_import /
  remote_import / probe_online；网络阻塞调用走 run_in_threadpool）→ 路由
  `web/routers/datasets.py`（⚠️ `/datasets/settings`、`/datasets/online/status` 等静态段必须
  声明在 `/datasets/{ref}` 之前）→ 前端 `web-ui/mockups/v1/common2.html` 数据集页 +
  `api32.js`（wireCommonDatasetsPage / wireDatasetSettings / wireDatasetOnlineImport /
  dsBindImportDrawer）→ 测试 `tests/unit/test_dataset_settings.py`、
  `tests/unit/test_cli_datasets.py`、`tests/integration/test_datasets_api.py`。
  IAB 已知坑补充：设置/导入卡的按钮 Playwright locator click 会卡 actionability（坐标
  cua.click 可用），chips 同理；IAB 文件选择器不支持，精度上传的文件路径只能接口级验证。
- **压测任务表单（v2 五分区，2026-11-25 起）**：抽屉
  `web-ui/vue-app/src/components/PerfFormDrawer.vue`（基础含版本→`spec.version` +
  「＋ 新版本」就地创建；数据集=个人数据集/固定输出两类 chips；扩展参数行式+custom_json
  兜底；压力行式枚举走筛选框；阈值判定低代码规则行 [!]/指标 datalist/op/值/行间连接符，
  连接符 select 在下行行首绑上一行 join；爬坡 SLA 判据行同格式但无 not/join、多行隐含
  AND → `ramp.sla`/`rate.sla` 列表形状，后端 perf_common.resolve_sla 兼容旧
  {指标: 阈值} dict 回填，PerfTaskDetailPage 渲染双形状兼容；**引擎×能力门禁（2026-11-29）**：
  probe 模式与爬坡 SLA 判据仅 evalscope-perf——抽屉 modesFor 按引擎过滤 + onEngine 切换
  回落 + ramp/probe 分支提交守卫（文案与后端同源）；后端 `aite/service/perf_tasks.py`
  PerfDomainTaskKit create/update 前置 `_validate_engine_capabilities`（perf_common 同源
  两函数 → TaskValidationError→422；测试 tests/unit/test_perf_task_kit.py）——保存即报，
  别存进 spec 等 run 才炸）+ 指标清单与规则行模型
  `src/utils/perfMetrics.ts`（LOWER_IS_BETTER 前端副本——与后端 perf_common 漂移会
  把旧 dict 回填方向搞反，改任一侧搜另一侧同步）→ spec 形状 types.ts
  `PerfThresholdRule` → 后端解析 `aite/tools/__init__.py` parse_tool_suite（
  metric_thresholds 列表形状仅压测引擎，非压测显式拒绝）→ 共享判定
  `aite/tools/perf_common.py`（validate/eval_metric_rules 左结合、overall_metrics_map、
  attach_threshold_verdict 落 result.perf.threshold_verdict、expand_extra_flags 把
  custom_json 展开为 CLI 旗标键白名单防注入；locust 侧 custom_json 合并进
  extra_body）→ 结论卡 `PerfTaskDetailPage.vue` thresholdVerdict（详情页整组
  and/or/! 判定）→ 测试 `tests/unit/test_perf_common.py`、
  `src/components/__tests__/PerfFormDrawer.mount.test.ts`。
- **压测执行链与超时预算（2026-11-29 长稳三连白跑后固化）**：perf_task.spec 直接是
  `parse_tool_suite`（`aite/tools/__init__.py:101`，spec→ToolRunRequest 唯一边界，
  work_dir=reports/tool/<engine>/<run>/<stamp>）→ `PerfAdapter.build_config`
  （`aite/tools/perf_adapter.py`，纯函数可单测）→ 整场看门狗 `_resolve_total_timeout`：
  probe=duration 直传（plan.watchdog）；非 probe 时长驱动（duration /
  level_duration×档数）推导预算+裕量、不低于 DEFAULT_TIMEOUT=3600，显式
  extra.timeout 永远优先——soak duration 只落 per_level 不传导看门狗曾致 8h 长稳
  1h 整被杀（2026-11-29 修）。run 记录在 **test_run 表（按 started_at 排序，id 是
  uuid 乱序）**，details.work_dir 是 collect 抢救重放的唯一入参——终态 run 缺
  timeseries.json 可脱机 `PerfAdapter().collect(req)`（req=parse_tool_suite(spec)
  后 work_dir 指向旧目录）兜底合成，epoch 基准取「现在」需事后平移回真实起点
  （DB started_at 是 UTC naive）。超时白跑三死法：看门狗误杀（本次）、serve 重启
  打断（014238c 优雅停机已修）、上游 sqlite commit 挂（exit=1，截断收集兜底）。
  测试 `tests/unit/test_perf_adapter.py` TestBuildConfig（timeout 推导回归在此）。
- **压测失败详情表（2026-11-29，err_groups 口径）**：perf 侧
  `aite/tools/perf_adapter.py` `_err_groups_from_log`（logs/perf.log 按时间戳头
  聚组 ERROR 记录取异常末行，aite 标记行按记录边界，预检行排除）+
  `_attach_err_groups`（collect/rebuild/partial 三路径根级 err_groups；「0」桶
  未覆盖余数补「上游未记录错误内容」占位行、resp_codes 非 0/200 桶补响应体
  占位行）→ locust 侧模板 try/except 采集失败行（error=「HTTP <码>: 响应体
  片段」或异常文本）+ `LocustAdapter._err_groups` 逐请求分组 → 共享归一
  `perf_common.normalize_error_text/group_errors`（request_id/uuid/长 hex/URL
  剥离，同类报错一行，ERR_TEXT_CAP=120）→ timeseries 根级
  `err_groups: [{code,text,count}]`（version 5，web_service `!=5` 触发旧产物
  自愈；ts_cache v3）→ 前端 PerfTaskDetailPage 详情 tab 独立「错误码统计」卡
  （错误码|条数|错误内容，failRows 直连 ts.err_groups，无失败不渲染卡）+ types.ts
  PerfTimeseries.err_groups → 测试 test_perf_common
  TestNormalizeErrorText/TestGroupErrors、test_perf_adapter
  TestZeroCodeErrTypes、test_locust_adapter test_err_groups_with_body。
- **perf 详情统计矩阵（2026-11-26）**：PerfTaskDetailPage「统计结果」卡 = 原整体统计条
  + overall 精简表合并，一列一指标、行固定 值/阈值/结果；列模型 STAT_COLS 经
  useColModel 注册 tableId `perf-detail-stats`（⚙ 显隐/拖宽/恢复默认全复用
  ColSettings + tableCols 同一 localStorage 键，默认全显），max_concurrency 列取
  runLoad 不走 summaries；表 minWidth=角列+可见列宽和（table-layout:fixed +
  .tbl-wrap 横滚 + 行标签 sticky 左固定）；加指标 = STAT_COLS 加一行 + mock/后端
  summaries 对应 metric。
- **压测每请求留痕（2026-11-27）**：perf 侧 `aite/tools/perf_adapter.py`
  `export_request_trace`（collect 经 `_export_trace_quiet` 挂接，逐档 db →
  `<work_dir>/request_trace.jsonl`；`request`/`response_messages` 列解 pickle +
  打码）+ `read_request_trace`（过滤分页）；locust 侧采集端在 locustfile 模板内
  `_trace`/`_mask_obj`（键名集合与 `perf_common._MASK_KEYS` 手工同步——改任一侧
  搜另一侧）逐档 `locust_raw/locust_u*_trace.jsonl`；打码/折叠纯函数
  `perf_common.mask_payload` / `collapse_stream_chunks`；路由
  `web/routers/runs.py` `/runs/{id}/requests`（`web_service.load_run_requests`
  按布局分派，perf 旧产物读路径自愈回写）→ 前端 `RequestTracePanel.vue`
  （自包含取数不进 5s 轮询）+ PerfTaskDetailPage trace tab → 测试
  test_perf_common（打码/折叠）、test_perf_adapter / test_locust_adapter
  TestRequestTrace、RequestTracePanel.mount.test。
- **压测运行中实时分位（2026-11-27）**：`/runs/{id}/timeseries` 运行中 partial
  通道现算 summaries——perf 侧 `_db_level_stats`（`aite/tools/perf_adapter.py`，
  单次读 benchmark_data.db 同出 summary+分位 `_pct_rows_from_vals`，强停截断档
  终态同受益）+ overall 行 `overall_metrics_map` count 加权（perf
  `_partial_summaries` / locust `partial_timeseries` 两处，threshold/passed 恒
  None）→ 前端 `PerfTaskDetailPage.vue` summaries computed（`run.summaries?.length
  ? run : ts.summaries`——运行中 /runs/{id} summaries 恒 []，空数组 truthy 别短路）
  → 测试 test_perf_adapter / test_locust_adapter 的 TestPartialTimeseries。
  **2026-11-28 增量缓存**：partial 轮询三级成本控制（此前每轮询每档 5 次整库
  快照拷贝）——①签名命中（perf `_ts_sig` / locust `_metrics_sig`，mtime_ns+size）
  缓存响应重锚 ts 直接返回零拷贝；②签名变更每档共享一次快照（leaf 读库助手
  带 `opened` 参数，关闭/清理归调用方）；③perf 点序列 rowid 水位增量折叠
  （`_ts_fold`/`_ts_state_points`，已冻结桶不重算；乱序/缓存损坏回退全量管线）。
  缓存侧车 `timeseries_partial_cache.json`（perf_common `ts_cache_*` 原子写），
  改 partial 管线两侧同步考虑缓存失效；另修 `_ms` p95 未排序取错分位。

## 改动收尾必答：要不要重启（2026-11-11 owner 要求，长期有效）

每轮改动收尾必须在结论里说明「是否需要重启服务 + 自己启动用哪条命令」，不许留白
（preflight 会按 diff 自动判定并输出提示，直接抄进结论即可）：

- **静态稿改动（web-ui/mockups/）**：不需要重启任何服务。serve.py 预览是 no-store
  直读磁盘、对接层 JS 靠 `?v=` bump 防缓存，刷新页面即生效；后端（aite serve）没改代码也别动。
- **后端 / CLI / 引擎代码改动（aite/ 下）**：需要重启 `aite serve` 才生效（uvicorn 无
  --reload）；Celery/钩子类同理，注明改了什么、为什么必须重启。
- **不确定就现场验证**：起隔离实例验证过的，直接把结论（重启/不重启 + 端口）写给 owner。
- owner 自己启动时的命令（写在结论里，别让 owner 翻会话）：
  预览 `.venv/Scripts/python.exe web-ui/mockups/serve.py 8766`（默认反代 8300，AITE_API 覆盖）；
  后端 `.venv/Scripts/python.exe -m aite.cli.main serve --port 8300`（owner 平日用 miniconda
  evalscope env 起的，按原命令行重启即可）。日志都在各自前台终端 stdout（uvicorn INFO 行）；
  owner 明确「自己启动、自己看日志」时不要代起后台实例，临时验证实例用完必须停干净。

## 环境注意（Windows + Git Bash）

- 给 Windows 原生可执行文件（如 `.venv/Scripts/python.exe`）传文件路径必须用
  Windows 风格（`D:/...`）；`/tmp` 等 MSYS 虚拟路径只有 shell 内工具认，原生 exe
  会解析成 `C:\tmp\...` 导致打不开（2026-11-08 效率复盘教训）。
- 后台任务（run_in_background）的工作目录不继承当前 shell（固定在启动目录），相对路径
  `.venv/Scripts/python.exe` 报 No such file（exit 127，2026-11-11 为此空转一轮）：
  后台命令一律写绝对路径（`D:/Project/ai-test-framework/.venv/Scripts/python.exe`）。
- Bash 的 `cd` 跨调用持久（2026-11-21 踩）：上一轮复合命令里 `cd` 过，下一轮命令的相对
  路径仍停在 cd 后目录——本轮 mkdir/cp 为此建错位置返工一轮。要么每条命令用绝对路径，
  要么 cd 完显式 cd 回去。
- `aite serve --db` 收的是 **SQLAlchemy URL** 不是文件路径（2026-11-11 为此起服失败一轮）：
  临时库写 `--db "sqlite+aiosqlite:///D:/Project/ai-test-framework/.tmp/x.db"`。
- **复制生产 aite.db 做隔离验证必须用 sqlite3 backup API**，`cp aite.db` 会丢 WAL 里未
  checkpoint 的近期数据（库开着时新行只在 `aite.db-wal`，副本查得到旧 run 查不到新 run，
  2026-11-21 为此 404 空转一轮）：`sqlite3.connect('file:aite.db?mode=ro', uri=True).backup(dst)`。
- ZCode 拉起的子进程（Bash 工具、钩子）都被注入 `PYTHONUTF8=1`、
  `PYTHONIOENCODING=utf-8`；系统级没有这两个变量，原生终端里 Python 管道按 GBK 解码。
  排查编码问题先对齐这一点（2026-11-09 为此绕了约 8 次调用）。
- `curl -d` 带**中文** JSON 在 Git Bash 下编码损坏（后端 400 parsing error）：
  HTTP 灌数/冒烟一律 `.venv/Scripts/python.exe` + httpx 内联脚本。
- Bash 里跑带交互确认的 CLI（typer.confirm 等）必须带 `--force`/`-y`，否则
  Aborted 空转一轮（2026-11-15 `aite dataset rm` 踩）。
- 截长行别用 `cut -c`：它按字节切，切碎多字节中文后整段输出被按 GBK 解码成乱码；
  用 `rg --max-columns 200 --max-columns-preview`（2026-11-10）。
- 补丁内容含反引号 / `${}` / 多行中文时不要走 bash heredoc（会截断），先
Write 成临时脚本文件再执行，用完即删；批量改文件用「精确匹配替换 + assert」，
禁止按 index 切片拼接（会切碎相邻代码块，2026-11-08 曾切碎 accuracy2.html）。
**正则迁移脚本纪律（2026-11-29 轮二迁移连踩后固化）**：①原标签属性全量搬运——
class 之外的 v-if / v-else-if / v-else / style 逐一点名识别再搬，漏一条=语义事故
（本轮 v-else-if 丢 5 处、style 丢 3 处、h3 属性丢空格 3 处）；②import 插入先查重
（同一脚本多轮跑会重复插入）；③替换 span 只吃配对标签自身，不吃邻接字符（吞邻接
`<` 出过 `</template>table>`）；④锚点正则要覆盖属性串末尾与单行形态（`(?=[ >]|$)`、
换行可选），漏配会静默半迁移（本轮 44 处 card-head 因此躺了三轮）；⑤迁移后 diff 按
缺陷类专项扫描——吞字符 `[^<A-Za-z]`、v-else 配对链、重复 import、TS6133 未使用
变量（=模板缺损的强信号），别抽样看。
- Edit 的 old_string/new_string 涉及既有缩进块（try/with 内层语句）时，必须从
  本轮 Read 输出原样复制缩进，不要凭记忆重打——缩进差异会被归一化匹配到错误
  位置，替换文本带着错误缩进入文件即语法损坏（2026-11-13 为此返工 2 轮）。
  同理：往带装饰器（@staticmethod 等）的方法前插新方法时，old_string 要把
  装饰器行一并含入并原样保留，否则装饰器易主到新方法、原方法裸奔（2026-11-26
  _log_marker 丢 @staticmethod 红了 11 个测试一轮）。
- **大块 Edit 替换发出前通读一遍 new_string**（2026-11-21；2026-11-26 补强）：整块模板/代码替换
  的 new_string 是手打拼装时，混进块外字串会静默入库（本轮 style 属性写成
  `margin-left: 名称6px`，多发一轮修正）；vue-tsc/ruff 都拦不住属性值里的语义
  错字，别靠门禁兜底。**逐行自校对 + 任何 old/new_string 禁止带省略占位（…）
  发出**——2026-11-26 一轮三踩（new_string 混进中文词、断言写错码值 410、
  old_string 发出占位串），每处多发一轮修正。
  **2026-11-27 再补**：生成端「短语重复插入」乱码（同句片段拼进中间）自查也
  拦不住，中文注释与代码混排的大块 new_string 连踩 3 次（连小 Write 也 1 次）——
  改法：拆成 ≤10 行小块编辑（代码为主、注释短），落盘后立即 `py_compile` +
  ruff 机械校验，别指望一次成型。**sh/模板类大文件禁一次成型 Write**（2026-12-01
  第 4 踩：start_serve.sh 整文件 Write 混入 8 处垃圾串/重复短语直接落盘）——
  一律先写头部再 ≤10 行小块序列追加，每块落盘即 bash -n/py_compile 校验，末尾全文通读。
- **浏览器/杀进程环境三坑**（2026-11-28 踩，2026-11-30 自查补录）：①起 dev/IAB 前先
  `curl --max-time 5 http://127.0.0.1:<端口>/api` 探后端是否真回包——TCP LISTEN ≠ 服务
  可用，挂死后端拖垮 playwright 桥全超时、reload 换 tab 都救不回；②`taskkill //F` 超时
  杀不掉残留 node 进程时换 `powershell Stop-Process -Id <pid> -Force`（2026-11-28 实测
  有效）；③浏览器环境问题设 2 次重试上限——交互已有 vitest 挂载测试覆盖就放弃视觉
  抽查、如实报告，别在环境上空转 10 分钟。

## 静态稿（web-ui/mockups/v1）

- **查定义**：页面内联脚本之后还加载对接层（functional2/common2 → `api32.js`，accuracy2 →
  `api-acc3.js`），同名全局函数以最后执行的为准。某函数在哪定义、哪处生效，用
  `.venv/Scripts/python.exe scripts/mockup_symbols.py <页面> <函数名…>` 查（2026-11-09：只搜
  页面本身误判「函数缺失」，写出了被覆盖的重复实现）。
- **改完**：跑 `scripts/mockup_symbols.py --check`。共享文件（`assets/v1.css`、
  `assets/v1.js`、`api32.js`）改动后，引用它的页面统一 bump 到同一个 `?v=`；改动记入
  `web-ui/HANDOVER.md` 末尾的日期条目。
- **vm 冒烟打桩对接层**（2026-11-17）：api32/api-acc3 顶层 `const` 对象（AAPI/FAPI）与
  `let/const` 状态都不落 window——冒烟脚本从 fetch 层打桩喂形状数据（AAPI.req 原路径
  跑通，别想给 AAPI.get 重新赋值），断言 `let/const` 顶层状态用
  `vm.runInContext(expr, sandbox)` 取同环境句柄（函数声明才上全局）。
- **IAB 验证**：用 `web-ui/mockups/iab_helpers.mjs`（用法见文件头）：`domClick`/`domFill`
  走 DOM，`waitUntil` 在 Node 侧轮询，`waitForApi` 等对接层绑完监听，`guardWrites` 默认拦截
  写请求（静态稿连着真实后端），`stubDialogs` 打桩原生弹窗。点了没反应：先确认
  `waitForApi`，再用 `elementFromPoint` 查遮挡。截图单独放一个 js 调用（偶发 30s 超时会
  拖垮同一调用里的整串操作）。完整 runbook 固化为 workspace skill `mockup-verify`
  （.agents/skills/）：门禁 → 起实例 → waitForApi → 输入方式选择 → 断言 → 收尾。
- **IAB 灌 mock 数据冒烟**（2026-11-18）：往页面灌假数据（RUNS.splice 等）与后续交互
  断言必须放进**同一个 evaluate**——跨调用间隙 live 模式 5s 轮询会用后端真数据覆盖
  （先 `clearInterval(startLivePolling?.timer)`，accuracy2 的轮询函数名不同、try/catch
  兜住）；截图前先 `scrollIntoView` 目标区——15 行表格已撑出视口，首截图目标在视口外
  会被误判「组件缺失」（截图+视觉判读白费一轮）。
- **IAB 已知坑**（2026-11-10）：`locator(sel, { hasText })` 不按文本过滤（两行都命中），
  表格行内按钮改用属性选择器（如 `button[onclick^="fapiTaskAction('copy', 1,"]`）+
  `domClick`；Node 侧 js 没有全局 `fetch`，查后端放进 `tab.playwright.evaluate` 里走页面
  同源 `/api`。要写数据的验证起隔离实例一条命令：`python scripts/iab_sandbox.py up --seed <灌数脚本>`
  （起 8310 临时库后端 + 8776 反代 + 探活后跑灌数，打印页面 URL；结束 `iab_sandbox.py down`
  停子进程删临时库；页面在 `/web-ui/mockups/v1/<页面>.html`，此时不装 `guardWrites`）。
  起代理/隔离实例前先 `netstat -ano | rg ':<端口>.*LISTEN'` 查残留：Windows 下
  `allow_reuse_address` 允许两个进程同时监听同一端口，旧会话没清干净的代理会抢走请求
  （2026-11-12：8776 残留旧双代理 + 8310 旧隔离后端，页面拿到空数据空转约 5 次调用才定位；
  SO_REUSEADDR 场景 curl 直连后端正常 ≠ 代理转发正常，对比时先查端口归属）。
- **evaluate 回调零外层引用**（2026-11-12）：传给 `tab.playwright.evaluate`/`waitUntil` 的函数
  会被序列化成字符串进页面执行、丢失 Node 侧闭包——回调体内只允许字面量、DOM 全局与 `arg`
  参数，外部变量一律经 `[sel, val]` 元组 arg 传入（能走 domClick/domFill 封装就别裸写
  evaluate）。发送前扫一遍回调里的标识符：出现回调外定义的名字必是运行时 ReferenceError，
  纯费一轮（2026-11-12 重踩 iab_helpers 文件头已有的规则，为此空转一轮）。
- **IAB 真实输入**（2026-11-10）：验证依赖 `isTrusted` 的逻辑（如抽屉改动检测）只能用
  `tab.cua.*`——`domClick`/`domFill`/`cua.type` 发的事件都是 isTrusted=false；真实改值用
  `cua.keypress` 编辑键（Backspace 等，keypress 不插入字符）。页面加载/导航后 cua 输入常整段
  不送达（页内零事件），先截一张图即恢复。`cua.click`、`cua.move` 各约 5 秒，一个 js 调用里
  别超过约 12 次（110 秒上限）；Playwright locator 的 click/fill 常卡 actionability 超时，直接用坐标。
- **精度页数据集 chips 依赖 evalscope 引擎目录**（2026-11-16）：accuracy2 新建抽屉的
  DS_ITEMS 来自 `/tools/benchmarks?engine=evalscope`（引擎内置目录，不是 /datasets 登记
  数据集），.venv 无 evalscope 时该卡显示「基准目录加载失败」、chips 为空且 domClick
  `#dsList .ds-row` 落空——隔离实例验证精度表单前先确认这一点；不涉 chips 渲染的改动
  直接 evaluate 灌一条 DS_ITEMS + `renderDs()` 绕过（勾选/提交链路照常走真实 UI）。
- **live/mock 同名分区并存**（2026-11-12）：页面里静态 mock 区与 live 渲染区有同名
  `[data-page=…]` 各一份（详情页实测 2 个），裸 `querySelector('[data-page="detail"]')` 命中
  静态区拿空——详情类断言一律 `main.page-host [data-page="detail"]` 作用域（2026-11-12 为此
  空转约 3 轮）。抽屉底栏按钮 locator click 卡 actionability 时直接
  `evaluate(() => el.click())`（绑定的监听器照常触发，2026-11-12 实测 #teRunBtn）。
- **iab_sandbox 是单槽共享资源**（2026-11-15）：`.tmp/iab-sandbox.json` 只有一个槽位，两个并行
  会话同时 up/down 会互杀对方实例（本会话验证中被别的会话 down 掉再 up，端口归属反复易主空转约
  4 分钟）。多会话并行验证期改私有端口手工起：后端 `python -m aite.cli.main serve --port 8311
  --db "sqlite+aiosqlite:///<临时库>"`（env 带 AITE_DATASETS_DIR/HF_HOME 隔离）+ 反代
  `AITE_API=http://127.0.0.1:8311 python web-ui/mockups/serve.py 8777`，收尾按 PID 停干净删临时
  库；起后台任务一律绝对路径。另注意后台 Bash 收尾会带走 Popen 子进程树，iab_sandbox up 别放
  run_in_background（前台跑，子进程存活）。up 后核对反代真起来（STATE 记的 pid 是 Popen 根
  进程、uvicorn 日志 pid 是孙进程，互相对不上；8776 无监听时手动 `AITE_API=… serve.py 8776`
  后台兜底，Git Bash kill 杀不动原生 exe 要 taskkill //PID <pid> //F，2026-11-16 实测）。
- **sqlite 直写灌数**（2026-11-16）：ORM 建表的 NOT NULL 列 default（retry_count/cost_usd
  等）是 Python 层填的，sqlite3 直写 INSERT 必须显式给全，否则 IntegrityError 逐个试错
  空转数轮——先 `PRAGMA table_info(<表>)` 看全列再写 INSERT。
- **vite preview 不认 `--root`**（2026-11-19）：报 `Unknown option --root` 起不来（2026-11-19
  为此废一轮）；预览构建产物直接 `python -m http.server <端口> --directory <dist 目录>`，
  别跟 vite CLI 较劲。
- **vue-app（web-ui/vue-app）dev 交互验证坑**（2026-11-19）：路由是 hash 路由，IAB 直导航
  `http://localhost:5173/perf/datasets`（不带 `#`）会命中 catch-all 重定向回默认页——页面 URL
  一律写 `http://localhost:5173/#/perf/datasets`（2026-11-25 为此空转两轮）。带 `#` 也会因猜错
  路径静默落回默认页：perf 详情页是 `/perf/tasks/:id`（不是 `/perf/:id`），写前先查
  `src/router.ts` 路由表，别靠记忆猜段名（2026-11-26 为此空转一轮）。**巡检截图别按固定
  时长等**：卡片入场动画（.card rise 0.55s+0.22s delay）在数据到达才开始播，等 5 秒仍会截到
  空白/半透明中间帧——先 `evaluate` 断言数据行/表格渲染完成再 `screenshot`（2026-11-25 全域巡检
  为此空转约 8 轮）。**改全局表格样式前先量再改**：`evaluate` 一次抓齐 td 的 whiteSpace、
  overflow-wrap、table/wrap/card 各级宽度与父链 overflow（td 全局 nowrap 时 anywhere 无效；
  `.tbl-wrap` 本就有 overflow-x:auto 兜底——2026-11-25 排查表格裁列绕弯约 4 轮）。旧 vite 实例占着 5173 时新起
  `npm run dev` 静默换到 5174+，用户按文档访问 5173 看到的可能是旧实例——排查先
  `netstat -ano | rg ':517\d.*LISTEN'` 对 PID 与启动时刻。行内操作按钮 hover 才显示
  （`.acts` opacity:0，locator click 卡 actionability，用 `evaluate(() => el.click())`）；
  抽屉只由行内「详情」按钮触发（点行不开）；drawer 内嵌表格与主表都有 tbody，
  统计行数要按容器作用域数，否则总数对不上白查一轮。顶栏等 aria-label 按钮的
  playwright click 也会卡 actionability（2026-11-21 实测），一律 `evaluate(() => el.click())`；
  IAB **带 clip 的截图在页面滚动后会出左右拼贴/镜像伪影**（2026-11-21 实测误判一轮），
  视觉判读一律整屏 `screenshot()` 再自行裁看，别用 clip。
  原生 `select`/datalist **展开弹层是 OS 级合成，截图抓不到**（2026-11-25 为确认「下拉
  风格不符」绕约 3 轮）：弹层观感只能靠 color-scheme + `select option` 规则推断，验证
  控件样式看收起态即可，别试图点开截图。**tab 已在目标 URL 时 `goto` 是 no-op，不会
  重载**——验证新构建产物必须 `tab.reload()` 或 URL 加 cache-buster 参数后再量断言
  （2026-11-28 为此拿旧 JS 验证了一轮假结果；dist 是 hash 文件名，浏览器对 index.html
  无 no-store 时不强刷就跑旧产物）。
