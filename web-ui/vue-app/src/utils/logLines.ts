/** 执行日志关键行抽取与 ANSI 剥离（RunLogsPanel 供 perf/acc 详情页日志 tab 用）。
 *  正则/函数体自 PerfTaskDetailPage.vue 原文机械抽取（防手写漂移），改动两处同步。 */

/** 关键行判定：perf/locust.log = 引擎子进程输出 + [aite-perf] 过程标记，噪音大
 * （进度条/逐项明细表），按关键词抽档位/SLA/错误/停止/汇总行——宁缺毋滥。
 * 英文 stop 要求词尾接空白/标点（args dump 里 `"stop": null` 不算运行事件） */
const KEY_LOG_RE =
  /\[aite-perf\]|档位|档级|SLA|熔断|违反|合规|爬坡|错误|失败|异常|Traceback|ERROR|Error|WARN|警告|停止|终止|强停|[Ss]top(?:ping|ped)?[ .,;:!?]|STOP[ .,;:!?]|汇总|Summary|summary|结论|总时长|总耗时|QPS|qps/;

/** 剥 ANSI 转义序列（evalscope 日志颜色 \x1b[..m 与 tqdm 光标 \x1b[A）——
 * pre 里渲染为乱码方块 */
export function stripAnsi(content: string): string {
  return content.replace(/\x1b\[[0-9;]*[A-Za-z]/g, "");
}


/** 抽取单个日志文件的关键行：原序保留、尾部 300 行封顶（诊断看尾部足够） */
export function extractKeyLines(content: string): string {
  const hits: string[] = [];
  for (const ln of stripAnsi(content).split(/\r\n|\r|\n/)) {
    if (ln && KEY_LOG_RE.test(ln)) hits.push(ln);
  }
  return hits.length > 300
    ? `（关键行共 ${hits.length} 条，仅保留尾部 300 行）\n${hits.slice(-300).join("\n")}`
    : hits.join("\n");
}
