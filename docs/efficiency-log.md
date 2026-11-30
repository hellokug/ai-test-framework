# 效率优化台账

「效率复盘」中无法当场固化为规则或当场修复的低效点，低效点一律当场落地（owner
2026-11-10 确认），记一行在此；能固化的规则直接进 `AGENTS.md`，不入账。大任务开工前
看尾部 10 条，能顺手消除的做掉并把状态改为 done；每周一 09:30 定时自查
（scripts/opt_audit.py）统一关陈旧账。

| 日期 | 低效点 | 建议动作 | 状态 |
|---|---|---|---|
| 2026-11-08 | 全量回归跑了 3 次（85~143s/次），改动其实是单域 | scripts/affected_tests.py：按 git diff 映射受影响测试文件（可复用 arch_map 依赖图） | done（2026-11-16 以 scripts/preflight.py 落地：选测（ast 导入图反向闭包）与门禁/重启判定合成一键收尾，未单独立 affected_tests.py） |
| 2026-11-08 | 精度前端 E2E 靠手工 ~15 步（起服/灌数/驱动/收尾） | 固化 scripts/e2e_acc_smoke.py：起隔离后端 + httpx 灌数 + 断言一条龙；浏览器只留视觉验收 | open |
| 2026-11-08 | pytest 汇总行被窄 tail/grep 吞掉，同一套回归重跑 3 次（54s/次） | 输出确认统一 `2>&1 \| tail -1` 直接取「N passed」行；首跑遵守 AGENTS.md 门禁速查的 venv 入口 | done |
| 2026-11-09 | 会话中途 AGENTS.md 被并行会话更新，本会话看不到新规则（IAB 坑重踩约 8 次调用） | context_sync 钩子已上线（tests/unit/test_zcode_hooks.py 通过），待 owner 批准。新会话核对：弹出审批时批准 3 条 context_sync 声明 → `python scripts/hooks/hook_status.py` 显示 4 条全部已批准、当前会话已运行 → 改一行 AGENTS.md 后下一次 Bash 收到差异；都通过即改 done | done（2026-11-10 核对：4 条全部已批准、当前会话已运行，改 AGENTS.md 后下一次 Bash 收到差异） |
| 2026-11-10 | 功能任务重试/复制的 IAB 验证，起隔离实例手工 6 步（起后端/探活/起反代/写灌数脚本/灌数/找页面路径），约 3 分钟 | 固化 scripts/iab_sandbox.py：一条命令起隔离后端（临时库）+ 反代 8776 + 可选灌数，打印页面 URL，退出时停服并删临时库；与 11-08 精度 E2E 项共用底座 | done（2026-11-12 落地 up/down 子命令 + PID/临时库清理，本会话冒烟通过；AGENTS.md 隔离实例条目已改为指向它） |
| 2026-11-10 | 抽屉改动检测依赖 isTrusted，IAB 真实输入摸索约 10 次调用（locator 超时、导航后 cua 零事件、cua.type 不可信、单调用超 110s） | iab_helpers.mjs 补 `cuaClick(tab, sel)`（滚动 + 取中心 + cua.click）、`cuaEdit(tab, sel)`（点中 + Backspace 产生可信 input）、`wakeInput(tab)`（截图唤醒输入通道）；规则已写进 AGENTS.md「IAB 真实输入」 | done（2026-11-10 本会话：cuaPoint/cuaClick/cuaEdit/wakeInput 已落 iab_helpers.mjs 并实测导入） |
| 2026-11-10 | 功能任务详情（api32.js showLiveTask/caseBlock）渲染改动缺轻量验证，本次临时写 vm 沙箱脚本（按函数边界切出 showLiveTask + 打桩 FAPI/document + 5 类用例 fixture）断言 HTML，一次通过 | 固化为 web-ui/mockups/render_check.cjs：可复用的切函数 + 打桩底座，fixture 放旁边 json；改详情渲染先跑它（秒级），IAB 只留视觉验收 | done（2026-11-11 落地 render_check.cjs+fixtures，5 类断言过）|
| 2026-11-09 | 向用户托管场景写数据前未重读落点现状（脚本 001 当天被 owner 改过、TC_002 已占用），写完才撞编号冲突，删建返工一轮（约 2 分钟） | 规则：向 data/ 托管根等用户共享目录写入前，先 cat 落点文件与登记（scripts.json/updated_at），编号避开已占用空间 | done（2026-11-11 补记） |
| 2026-11-13 | iab_sandbox 反代/后端 Popen 随前台 Bash 退出被杀（Windows job object），验证中途代理死→502/拒连空转约 3 次调用；state 文件 PID 与实际监听 PID 不一致也误导定位 | scripts/iab_sandbox.py 两处 Popen 加 Windows detached 进程组（creationflags=CREATE_NEW_PROCESS_GROUP\|DETACHED_PROCESS）+ state 记录后核验实际监听 PID；单独一轮做 + 沙箱起停回归 | open |
| 2026-11-17 | 精度趋势页（wireAccTrends）聚合逻辑冒烟靠临时 vm 脚本一次性验证后即删，下次改趋势页要重写 | 扩展 web-ui/mockups/render_check.cjs：增加 trends 断言组（聚合形状/基线/判定表/劣化卡/图表选项），fixture 复用合成任务+run 摘要 | open |
| 2026-11-20 | vue-app 组件级交互 bug（ScenarioPicker emit↔reset 死循环打满主线程）只能靠 IAB 打开抽屉假死才暴露，浏览器侧排查+取证约 8 次调用；vitest 只测了纯函数没测组件挂载 | P2 起给 vue-app 加 @vue/test-utils 组件挂载测试（抽屉开合/选择器切换/双向绑定回路），浏览器只留视觉与全链路验收 | done（2026-11-30 自查核实：web-ui/vue-app/src/components/__tests__/ 已有 20+ 挂载测试，含 TaskFormDrawer/ScenarioPicker/AccFormDrawer/PerfFormDrawer——抽屉开合/选择器切换/双向绑定全覆盖，浏览器只留视觉与全链路验收） |
| 2026-11-26 | 大块 Edit 手打拼装混入乱码本轮 3 踩（new_string 混进中文词、断言混入错码值 410、old_string 发出省略占位串），每处多发一轮修正共约 3 轮；AGENTS 既有「通读 new_string」规则仍拦不住 | AGENTS「环境注意·大块 Edit」条补强：new_string 逐行自校对 + old/new_string 禁止带省略占位（…）发出——占位串会被当真实内容匹配失败或静默入库（2026-11-26 当场落地；2026-11-27 脚本库会话又 3 踩（dbsessions 垃圾片段/vocab 条件垃圾/占位行）——规则类约束对生成端仍不彻底，建议评估机械钩子：Edit/Write 前 new_string 扫「if False else/占位省略号/混入非预期标识符」类模式拦截，代价与误报另评） | open（仅剩机械拦截钩子评估：PostToolUse 扫 new_string 垃圾模式，误报代价待 owner 拍板；规则类部分——逐行自校对/禁占位/git diff 通读——均已入 AGENTS.md） |
| 2026-11-27 | 生成端垃圾片段再 2 踩（断言混入 `(j + 1)`、驱动引用混入 `pun(`，各多发一轮）；但同轮 git diff 通读另拦下一处 ruff/pytest 全拦不住的结构性事故：插入新测试时 old_string 吞掉相邻 `def` 行，孤儿函数体并入新函数当死代码——语法合法、门禁全绿，唯 diff 通读可见 | 发出前逐行自校对之外，**同文件 Edit 后必跑 `git diff <file>` 通读一遍再跑门禁**（本次实测有效）；机械拦截钩子（new_string 扫垃圾模式）仍待评估 | done（2026-11-30 自查核实：git diff 通读规则已入 AGENTS.md「提速规则」；机械钩子评估并入 11-26 条，不再单独留账） |
| 2026-11-28 | 集成测试先种 run 后 create_app：启动收敛（close_interrupted_runs）把 running 种子标成 error → /runs/{id}/stats 状态门全 404，首轮 3 测试假失败排查一轮；同轮另踩 Python 子进程 stdout 指向文件走 8KB 块缓冲，杀树前已产出行丢失（subproc 流式日志超时测试空文件） | 集成夹具种「活数据」必须在 TestClient 进入（启动收敛跑完）之后；流式日志类测试子进程一律带 `-u`，生产 pytest 子进程 argv 已加 `-u` 保场景日志逐行可见；规则待补 AGENTS（该文件本轮被并行会话占用未提交，暂记此处） | done（2026-11-30 自查落地：规则已补进 AGENTS.md「提速规则·集成夹具与子进程日志」） |
| 2026-11-28 | 搜索框统一模板会话环境折腾约 10 分钟：①IAB 旧 tab 卡在挂死后端（8300 TCP 在听不回包）→ playwright 桥全超时，reload/换 tab 都救不回；②npm 壳杀掉后 vite node 子进程残留占 5175，taskkill //F 本身超时没杀掉 | 浏览器环境问题设 2 次重试上限，交互已有 vitest 挂载测试覆盖就放弃视觉抽查如实报告；Windows 杀进程 taskkill 超时时换 `powershell Stop-Process -Id <pid> -Force`（本轮实测有效）；起 dev 前先 `curl /api` 探后端是否回包（TCP LISTEN ≠ 服务可用） | done（2026-11-30 自查落地：规则已补进 AGENTS.md「环境注意·浏览器/杀进程环境三坑」） |
