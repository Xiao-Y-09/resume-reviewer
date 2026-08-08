# ResumeInsight 构建手册 · 方案 C(SQLite 队列 + 独立 worker)

========================================================================
使用说明

本手册交给自主 coding agent(Fable 5)在独立空目录按 Phase 顺序执行,独立 git 仓库。
- 本方案为三方案之一,三方案 P1–P6 完全相同,仅 P7(runner,任务驱动策略)不同。本份 = 方案 C:submit 只写持久化队列表;独立进程 `python -m backend.worker` 消费;重启不丢任务。
- 每 phase 结束输出 halt report(完成项/测试结果/未决问题),确认后进下一 phase,每 phase 一次 git commit(`P{n}: {阶段名}`)。
- 违反铁律立即停止修复。前序已验收接口签名不得擅改,确需修改在 halt report 单列理由。
- 环境:Windows / PowerShell,Python 3.11+,Node.js 20+(npm),本地 Ollama(http://localhost:11434,qwen2.5:14b 与 bge-m3)。grep 在 PowerShell 用 git grep / Select-String 等价执行,「无输出=通过」语义不变。

========================================================================
系统定位与核心架构

一句话定位:
面向「准备投递多个岗位的求职者」的 Web 版简历-JD 适配分析工具:通过
「确定性打分(keyword + embedding)」+「LLM 生成带原文证据的逐条建议(Send
并行 + 确定性审查循环)」+「硬性要求与覆盖度确定性核对」,把「一份简历 PDF +
N 段 JD 文本 + 可选项目介绍」转化为「一个适配度排序总览页 + N 份含总体意见、
逐行意见、证据引用、硬性要求核对表的详细报告」。

明确边界:不改写简历、只出分析与建议;无用户系统、单人本地使用;无数据库
(任务状态内存;方案 C 任务队列持久化于 SQLite,产物全部落盘文件)。

顶层三目录(职责硬分家):
- frontend/(React + Vite + Tailwind):三页应用。/ 上传页(PDF + JD 文本框列表
  加号增删 + 可选项目介绍 .txt/.md);/task/:id 进度页(每 JD 一行,细粒度阶段:
  解析中→打分中→生成建议中→完成/失败,POLL_INTERVAL_S=2 秒轮询,完毕自动跳转);
  /report/:id 总览页(JD 按总分排序表:名称/总分/硬性满足 x/y)与
  /report/:id/jd/:jdId 详情页(上:总体意见卡;下:逐行意见列表;附硬性核对表)。
  零业务计算,一切数字与判定来自 API JSON。
- backend/(FastAPI):前台接待。收上传、开 task_id、派单给 pipeline、报进度、
  吐报告 JSON。零分析逻辑。runner.py 是本方案与其他两方案唯一的分叉文件。
- pipeline/(LangGraph):分析工厂。吃「简历路径 + 单段 JD + 可选项目介绍」,
  吐 Report。对外仅暴露 pipeline/api.py 一个门面。

物理部署:
- 浏览器 ⇄ FastAPI(8000):开发期 Vite(5173)代理到 8000;交付形态
  `npm run build` 产物由 FastAPI 静态托管,最终单端口。
- FastAPI 进程内 import pipeline 包调用(不走 HTTP)。方案 C 例外:worker 为独立进程,与 API 经 SQLite 队列通信。
- Ollama(11434):chat=qwen2.5:14b,embed=bge-m3,仅被 pipeline/llm_client.py 访问。
- 文件系统:backend/data/uploads/{task_id}/ 存原件与 parsed/ 解析产物;
  backend/output/reports/ 存报告;pipeline/.cache/ 存 embedding 落盘缓存。
  以上全部 .gitignore。

API(5 端点):
POST /api/tasks(multipart:resume.pdf + jd_texts[] + 可选 projects 文件)
  → 同步校验限额(超限 422)→ 落盘 → 建任务 → runner.submit(task_id) → 返回 {task_id}
GET  /api/tasks/{id} → [{jd_id, stage, error}](stage ∈ queued/parsing/scoring/advising/done/failed)
GET  /api/reports/{id} → 总览 [{jd_id, total_score, hard_met, hard_total}] 按分降序
GET  /api/reports/{id}/jd/{jd_id} → 单 JD 完整 Report JSON
GET  /health

========================================================================
全局技术决策(不可推翻的铁律)

1. 打分与判定零 LLM:scorer / coverage / check_hard / review 四文件禁止 chat。
   验证:`grep -n "chat" pipeline/nodes/scorer.py pipeline/nodes/coverage.py pipeline/nodes/check_hard.py pipeline/nodes/review.py` → 无输出
2. 证据编号回填制:advise 只输出引用编号,assemble 按编号回填原文;非法编号 → 该条 evidence_invalid=true 降级展示,不崩。
   验证:`pytest tests_pipeline/test_evidence.py` 通过(报告每条 evidence 文本可在 parsed 原文找到;伪造编号降级)
3. 判定权在分数:好/坏由 combined 与 GOOD_THRESHOLD 比较产生;advise prompt 中被告知结论,LLM 无权改判。
   验证:`pytest tests_pipeline/test_verdict_lock.py` 通过(mock LLM 输出相反结论,报告仍按分数)
4. LLM 单入口:除 pipeline/llm_client.py 外,backend/ 与 pipeline/ 不得出现 ollama 或 11434。
   验证:`grep -rn "ollama\|11434" backend/ pipeline/ --include="*.py" | grep -v "llm_client.py"` → 无输出
5. Backend 零分析:backend/ 只准 import pipeline.api,不得触及 pipeline 内部模块。
   验证:`grep -rn "from pipeline" backend/ | grep -v "pipeline.api\|pipeline import api"` → 无输出
6. 前端零业务常量(弱验证+人工意识):判定字段直接取 JSON,前端不定义阈值/权重。
   验证:`grep -rn "THRESHOLD\|0.55\|0.60" frontend/src/` → 无输出(弱 grep,code review 兜底)
7. 并行分支错误隔离:advise 单分支异常转为该要求的 evidence_invalid 记录,整图不崩。
   验证:`pytest tests_pipeline/test_fanout_isolation.py` 通过
8. 审查循环有界且精准:review 打回 ≤ MAX_REVIEW_ROUNDS(2)轮,且只重发违规分支;超限出图 review_passed=false。
   验证:`pytest tests_pipeline/test_review_loop.py` 通过(含"未违规分支 chat 计数不变"断言)
9. 缓存按内容寻址:embedding 与 parse 缓存 key=sha256(内容),禁止文件名/时间寻址。
   验证:`grep -n "sha256" pipeline/tools/cache.py` → 有输出
10. 上传即校验:超限在 POST /api/tasks 同步 422 拒绝,不得入队后才失败。
   验证:`pytest tests_backend/test_upload_limits.py` 通过(422 且 task_store 无新任务)

========================================================================
核心机制

—— 机制 A:打分(scorer,确定性)——
```
keyword_score(req) = 命中 keywords 数 / len(req.keywords)   # 大小写不敏感子串,全简历范围;keywords 空则 0
req_text           = req.skill + " " + " ".join(req.keywords)
embed_score(req)   = max over bullets( cosine(embed(req_text), embed(b.text)) ),记 best_bullet_id
combined(req)      = 0.5*keyword_score + 0.5*embed_score
total_score        = Σ(combined×weight)/Σ(weight)×100      # weight: hard=1.0, nice=0.5
好/坏              = combined ≥ GOOD_THRESHOLD(0.55) → good,否则 bad
硬性满足           = weight==hard 且 (keyword 命中≥1 或 embed_score ≥ HARD_MEET_THRESHOLD(0.60))
```
边界:bullets 空 → total_score=0、全部要求 bad、硬性全不满足;Σweight==0 防御返回 0;
embedding 经 pipeline/tools/cache.py(sha256 → 向量,进程内 dict + 落盘 .cache/embeddings.json)。

—— 机制 B:覆盖分析(coverage,纯统计,零 LLM)——
```
gap_reqs         = 无任何 bullet 使 combined ≥ GOOD_THRESHOLD 的要求列表
overloaded       = 被 ≥ OVERLOAD_N(3) 条要求选为 best_bullet 的 bullet 列表
redundant        = 未被任何要求选为 best_bullet 且与所有 req_text 的 embed < REDUNDANT_T(0.35) 的 bullet
project_mining   = 对每条 gap 要求,把项目介绍条目当 bullet 做同款 keyword+embed 匹配,
                   命中 ≥ MINE_THRESHOLD(0.50) → MiningHint{req_id, project_item_id, matched_keywords}
                   (只进建议,不进任何分数)
```

—— 机制 C:advise 并行 + review 精准循环 ——
```
dispatch:Send 每条 JD 要求一个 advise_one 分支 + 1 个 advise_overall 分支
advise_one 输入:该要求全文 + 分数与好/坏结论 + best_bullet 原文 + 相关项目条目(若 mining 命中)
advise_one 输出(JSON):{req_id, explanation, suggestion, refs: [编号]}   # 编号格式 B3/R2/P1 = bullet/要求/项目条目
advise_overall 输入:total_score + 硬性核对 + coverage 全量(gap/overloaded/redundant/mining)
advise_overall 输出:{summary, add_suggestions: [针对每条 gap 的新增建议+refs], refs}
reducer(operator.add)合并 → review(确定性):
  规则:每条 refs 编号真实存在;suggestion 非空;overall 覆盖所有 gap_reqs;JSON 结构合法
  violations 空 → assemble;否则只对违规分支重新 Send(prompt 附违规原因),round+=1,≤2 轮
assemble:按编号回填原文证据;按 best_bullet_id 反向分组生成逐行意见(per-bullet);
  组装 Report{total_score, hard_checklist, overall, per_bullet[], review_passed} 落盘
```
边界:单分支 LLM 失败/坏 JSON 重试 1 次仍失败 → 该条 evidence_invalid,不打断其他分支;
项目介绍缺省 → mining 跳过、advise 输入不含项目条目;review 永不合格 → 2 轮后 review_passed=false 出图。

========================================================================
Phase 1:三目录骨架 + 数据模型 + llm_client + cache

目标:三目录初始化;全部 Pydantic 模型可 import;chat/embed 连通;sha256 缓存层可用;前端脚手架可 dev 启动。

Context:从零建项目。Ollama 已在线,已 pull qwen2.5:14b 与 bge-m3(维度 1024)。

Prompt(可直接喂给 coding agent):
```
初始化项目 ResumeInsight,根目录三部分:

1. 目录:
   pipeline/{__init__.py, api.py, graph.py, models.py, llm_client.py, constants.py}
   pipeline/nodes/__init__.py  pipeline/tools/__init__.py  pipeline/.cache/
   backend/app/{__init__.py, main.py, task_store.py, storage.py, runner.py, constants.py}
   backend/app/routes/__init__.py  backend/data/uploads/  backend/output/reports/
   frontend/(npm create vite@latest . -- --template react;装 tailwindcss react-router-dom;配好 Tailwind)
   tests_pipeline/__init__.py  tests_backend/__init__.py
   .gitignore(backend/data/、backend/output/、pipeline/.cache/、node_modules/、dist/、__pycache__/、*.pyc、.venv/)

2. pipeline/constants.py(唯一业务常量来源):
   GOOD_THRESHOLD=0.55, HARD_MEET_THRESHOLD=0.60, OVERLOAD_N=3, REDUNDANT_T=0.35,
   MINE_THRESHOLD=0.50, MAX_REVIEW_ROUNDS=2,
   CHAT_MODEL="qwen2.5:14b", EMBED_MODEL="bge-m3", EMBED_DIM=1024,
   TIMEOUT_S=120, MAX_RETRIES=2, JSON_RETRY=1, OLLAMA_BASE_URL="http://localhost:11434"
   backend/app/constants.py(接口常量):
   PDF_MAX_MB=10, JD_MAX_CHARS=10000, JD_MAX_COUNT=10, PROJECTS_MAX_MB=1,
   POLL_INTERVAL_S=2, WORKER_POLL_S=1

3. pipeline/models.py(Pydantic v2 + TypedDict):
   JDRequirement: id(如 R1), skill, weight(validator ∈ {"hard","nice"}), keywords: list[str]
   ResumeBullet:  id(如 B1), section(validator ∈ education/experience/projects/skills), text
   ProjectItem:   id(如 P1), name, description
   ItemScore:     req_id, best_bullet_id, keyword_score, embed_score, combined, verdict(good/bad), hard_met: bool|None
   Coverage:      gap_reqs: list[str], overloaded: list[str], redundant: list[str],
                  mining: list[MiningHint];MiningHint: req_id, project_item_id, matched_keywords: list[str]
   Advice:        req_id: str|None(None=overall), explanation, suggestion, refs: list[str], evidence_invalid: bool=False
   Evidence:      ref(如 B3), text(回填原文)
   PerBulletAdvice: bullet_id, bullet_text, related: list[{req_id, verdict, suggestion, evidences: list[Evidence]}]
   HardCheckItem: req_id, skill, met: bool, evidence: str
   Report:        jd_id, total_score, hard_checklist: list[HardCheckItem],
                  overall: {summary, add_suggestions, evidences}, per_bullet: list[PerBulletAdvice],
                  item_scores: list[ItemScore], coverage: Coverage, review_passed: bool, created_at
   PipeState(TypedDict, total=False): task_id, jd_id, resume_path, jd_raw, projects_path,
                  bullets, requirements, project_items, item_scores, coverage, hard_checklist,
                  advices: Annotated[list[Advice], operator.add], violations: list[dict],
                  review_round: int, review_passed: bool, report

4. pipeline/llm_client.py:chat(prompt)->str 与 embed(text)->list[float](httpx,
   TIMEOUT_S/MAX_RETRIES,embed 返回长度必须==EMBED_DIM 否则 ValueError)。仅此文件出现 ollama/11434。

5. pipeline/tools/cache.py:
   def cached_embed(text: str) -> list[float]:key=sha256(text);先查进程内 dict,
   再查 pipeline/.cache/embeddings.json,都无则调 llm_client.embed 并双写。
   def cache_key(content: bytes|str) -> str:sha256 十六进制(parse 缓存共用)。

6. backend/app/main.py:FastAPI,仅 GET /health;CORS 允许 localhost:5173;
   挂载 frontend/dist 静态目录(存在时)。
   frontend:vite 模板可 npm run dev,首页占位"ResumeInsight"。

7. 测试:
   tests_pipeline/test_models.py:各模型序列化往返;weight="must" 必须 ValidationError;
     PipeState.advices 带 operator.add 注解断言。
   tests_pipeline/test_cache.py:mock embed 计数——同文本两次 cached_embed 只调 1 次;
     进程重启语义(清 dict、留文件)仍命中。
   tests_pipeline/test_llm_live.py(@pytest.mark.live):chat 返回非空;embed 长度 1024。
完成:pytest -m "not live" 与 -m live 全通过;npm run dev 可启动。输出 halt report。
```

预期产出:三目录就位;模型/常量/LLM 入口/双层缓存全部可用。

Phase 2:解析层 + 落盘复用

目标:三种输入各自解析为结构化数据并落盘 parsed/;同任务简历只解析一次;bullet 原文保真。

Context:P1 已验收。需自备真实样本:一份文字版简历 PDF、≥2 段真实 JD 文本、一份项目介绍 .md(样本缺失 halt 列明,不造假)。保真标准:去除全部空白后,bullet.text 是 PDF 提取全文的子串。

Prompt(可直接喂给 coding agent):
```
在 ResumeInsight(P1 已验收)实现解析层。
1. pipeline/tools/pdf_reader.py:pypdf 提取全文按行返回;空文本(扫描件)抛
   ValueError("PDF appears to be scanned or empty")。
2. pipeline/nodes/parse_resume.py(def parse_resume(state: PipeState) -> dict):
   PDF 文本行交给 chat:只做聚合成 bullet + section 归类(education/experience/
   projects/skills),禁止改写。输出纯 JSON。本地强制校验:每条 bullet 去空白后必须是
   全文去空白的子串,违者抛 ValueError。id 按 B1..Bn 编号。返回 {"bullets": [...]}。
3. pipeline/nodes/parse_jd.py(同签名):JD 文本 → JSON 数组
   {id(R1..Rn), skill, weight("hard"|"nice"), keywords(≥2 个)};prompt 中定义:
   出现"必须/要求/须具备/required/must"等强制语气 → hard,"加分/优先/nice to have/
   preferred" → nice,拿不准 → nice。JSON 失败重试 JSON_RETRY 次再失败抛 ValueError。
4. pipeline/nodes/parse_projects.py(同签名):projects_path 为 None → 返回
   {"project_items": []} 不调 LLM;否则 .txt/.md 全文 → JSON 数组
   {id(P1..Pn), name, description}。
5. 落盘与复用(pipeline/tools/parse_store.py):
   save_parsed(task_id, kind, key, data) / load_parsed(task_id, kind, key)
   路径 backend/data/uploads/{task_id}/parsed/{kind}_{key[:12]}.json,
   key = cache_key(原始内容)。parse_resume / parse_projects 入口先查缓存命中则跳过 LLM
   (简历在多 JD 任务中只解析一次的机制即在此)。
6. 测试:
   tests_pipeline/test_parse_resume.py:test_text_fidelity(@live,真实 PDF 抽 5 条
   去空白子串断言);mock 版:LLM 输出擅改文本时抛 ValueError。
   tests_pipeline/test_parse_jd.py(@live 3 连跑合法;mock:weight 越界值被拒)。
   tests_pipeline/test_parse_store.py:同内容二次调用 LLM 计数为 0(mock 计数)。
   test_parse_projects.py:path=None 零 LLM 调用返回空。
完成:pytest 双套通过。输出 halt report。
```

预期产出:三解析节点 + 保真强制 + 内容寻址落盘复用。

Phase 3:打分 + 覆盖 + 硬性核对(全确定性)

目标:scorer / coverage / check_hard 三节点可用,公式手算核对,确定性与边界全测。

Context:P1–P2 已验收。铁律 1 落地。算法全文见「机制 A/B」,本 prompt 已重述关键式。测试全用 mock embedding(monkeypatch cached_embed),不走 Ollama。

Prompt(可直接喂给 coding agent):
```
在 ResumeInsight(P1–P2 已验收)实现确定性分析层。三文件均禁止出现 "chat"。
1. pipeline/nodes/scorer.py(def score(state) -> dict):
   按机制 A 公式:keyword_score(全简历拼接文本,大小写不敏感,keywords 空则 0)、
   embed_score(cached_embed,cosine 自实现,分母 0 返回 0,记 best_bullet_id)、
   combined=0.5/0.5、verdict=combined>=GOOD_THRESHOLD、
   hard_met(仅 hard 要求:keyword 命中>=1 or embed>=HARD_MEET_THRESHOLD,nice 为 None)、
   total_score=Σ(combined*w)/Σ(w)*100(w: hard=1.0 nice=0.5;Σw==0 防御 0;bullets 空
   → 全 bad、total 0)。返回 {"item_scores": [...], "total_score": ...}(total 放
   report 组装用,可挂 state)。
2. pipeline/nodes/coverage.py(def coverage(state) -> dict):
   按机制 B:gap_reqs / overloaded(>=OVERLOAD_N)/ redundant(<REDUNDANT_T)/
   project_mining(对 gap × project_items 做同款匹配,>=MINE_THRESHOLD 出 MiningHint)。
   返回 {"coverage": Coverage}。
3. pipeline/nodes/check_hard.py(def check_hard(state) -> dict):
   对每条 hard 要求出 HardCheckItem:met=hard_met;evidence 文本 =
   命中的 keyword 列表 或 "最相近条目 B{x}(相似度 0.xx)"(确定性拼装,非 LLM)。
   返回 {"hard_checklist": [...]}。
4. 测试:
   tests_pipeline/test_scorer.py:2 组手算用例(mock 向量,期望分精确断言 ==);
   确定性(两跑 ==);bullets 空;keywords 空;单要求。
   tests_pipeline/test_coverage.py:构造"3 bullet 全被同一要求选中"→ overloaded 命中;
   构造 gap+项目介绍含对应内容 → mining 出 MiningHint 且 matched_keywords 正确;
   redundant 正反例。
   tests_pipeline/test_check_hard.py:命中 keyword 路径与 embed 达标路径各一例;
   nice 要求不出现在 checklist。
   tests_pipeline/test_static_no_chat.py:读三文件源码断言无 "chat"。
完成:pytest 全通过。输出 halt report。
```

预期产出:三个零 LLM 节点,公式与统计全部测试背书。

Phase 4:advise 并行 + review 精准循环

目标:Send 每要求一分支 + overall 分支;编号引用制;确定性审查;精准打回 ≤2 轮;单分支失败隔离。

Context:P1–P3 已验收。铁律 2/3/7/8 集中落地。机制 C 全文见上,本 prompt 已重述。分支 state 经 Send 传入,仅含该分支所需字段。

Prompt(可直接喂给 coding agent):
```
在 ResumeInsight(P1–P3 已验收)实现建议层。
1. pipeline/nodes/dispatch_advise.py:
   def dispatch_advise(state: PipeState) -> list[Send]
   目标集 = 全部 requirements(或 review 打回时仅 state["violations"] 涉及的 req_id,
   overall 违规则含 overall)。每条要求发 Send("advise_one", {req, item_score,
   best_bullet, mining_hint 或 None, violation_reason 或 None});
   外加 Send("advise_overall", {total_score, hard_checklist, coverage, requirements,
   violation_reason 或 None})(仅首轮或 overall 被打回时)。
2. pipeline/nodes/advise_one.py(分支 state 为 dict):
   prompt 必含:(a) 要求全文与 hard/nice (b) 分数与既定结论(verdict),并声明
   "结论已定,不得推翻,只解释与给建议" (c) best_bullet 原文 (d) mining_hint 对应
   项目条目原文(若有) (e) violation_reason(若打回) (f) 输出格式:纯 JSON
   {req_id, explanation, suggestion, refs},refs 只能是 B*/R*/P* 编号,禁止抄原文。
   坏 JSON 重试 1 次;仍失败或 chat 异常 → 返回 {"advices": [Advice(req_id,
   evidence_invalid=True, explanation="generation failed: ...")]},不抛(铁律 7)。
   成功 → {"advices": [Advice(...)]}。
3. pipeline/nodes/advise_overall.py:同构;输出 req_id=None 的 Advice,
   suggestion 内含对每条 gap 的新增建议(引用 P* 编号,若 mining 命中)。
4. pipeline/nodes/review.py(禁止 "chat"):
   def review(state) -> dict
   规则:每条 Advice 的 refs 编号存在于 B/R/P 实际集合;suggestion 非空;
   overall 存在且其文本覆盖所有 gap_reqs 的 req_id 提及;evidence_invalid 的条目豁免。
   violations=[{req_id 或 "overall", reason}]。返回 {"violations": ...,
   "review_passed": len==0}。
5. pipeline/graph.py(本 phase 先建 advise 子段,P5 全图):
   score 后段:dispatch_advise →(Send)advise_one/advise_overall → review → 条件边:
   passed → 继续;review_round >= MAX_REVIEW_ROUNDS → 继续(review_passed=False);
   否则 → dispatch_advise(review_round+=1,只重发违规分支——通过 violations 过滤,
   同时清掉 state.advices 中对应 req_id 的旧条目再合并新条目,清理逻辑写在
   dispatch 前的小节点 prune_advices 中,保证 reducer 语义下不重复)。
6. 测试(mock chat 可控):
   tests_pipeline/test_fanout_isolation.py:5 要求中 1 分支抛错 → 4 条正常 +
   1 条 evidence_invalid,图不崩。
   tests_pipeline/test_evidence.py:refs 含不存在编号 "B99" → review 违规;
   经打回后 mock 修正 → 通过。
   tests_pipeline/test_review_loop.py:仅 R2 违规 → 第二轮只有 R2 分支 chat 被调
   (计数断言其余不变);永不合格 → 恰 2 轮,review_passed=False。
   tests_pipeline/test_verdict_lock.py:mock LLM 在 explanation 里写"其实满足",
   Advice 不含 verdict 字段、报告 verdict 仍取自 item_scores(结构性锁定)。
完成:pytest 全通过。输出 halt report。
```

预期产出:并行建议 + 精准循环 + 编号制,四条铁律全测。

Phase 5:图组装 + assemble + pipeline 门面

目标:全图闭合;Report 组装(证据回填 + 逐行分组);pipeline/api.py 暴露唯一入口供 runner 调用。

Context:P1–P4 已验收。铁律 2 的回填、铁律 5 的门面在本 phase 落地。

Prompt(可直接喂给 coding agent):
```
在 ResumeInsight(P1–P4 已验收)闭合 pipeline。
1. pipeline/nodes/assemble.py(def assemble(state) -> dict):
   证据回填:遍历所有 Advice.refs,B*/R*/P* 编号 → 从 bullets/requirements/
   project_items 取原文生成 Evidence 列表;编号非法 → 该 Advice.evidence_invalid=True。
   逐行意见:按 item_scores.best_bullet_id 反向分组,生成 PerBulletAdvice
   (bullet 原文 + 关联要求的 verdict/suggestion/evidences)。
   组 Report(含 review_passed、coverage、hard_checklist、overall、per_bullet、
   item_scores、total_score),写 backend/output/reports/{task_id}_{jd_id}.json。
   返回 {"report": Report}。
2. pipeline/graph.py 全图:
   parse_resume → parse_jd → parse_projects → score → coverage → check_hard →
   dispatch_advise →(Send 并行)→ review →(条件边循环,P4 已建)→ assemble → END
3. pipeline/api.py(backend 唯一可 import 的门面,铁律 5):
   def run_analysis(task_id: str, jd_id: str, resume_path: str, jd_raw: str,
                    projects_path: str | None, on_stage) -> Report
   on_stage(jd_id, stage) 回调:进入解析段调 "parsing",进入 score 调 "scoring",
   进入 dispatch_advise 调 "advising",assemble 完成调 "done";实现方式:节点 wrapper
   在对应节点入口触发回调。异常向上抛(由 runner 标 failed),抛前调 on_stage(jd_id,
   "failed") 不吞栈。
4. 测试:
   tests_pipeline/test_assemble.py:回填正确(evidence 文本==原文);B99 降级;
   逐行分组正确(构造 2 要求同 bullet → 该 bullet 的 related 有 2 条)。
   tests_pipeline/test_api_e2e.py(mock LLM):run_analysis 全流程,on_stage 被按
   parsing→scoring→advising→done 顺序调用(记录断言);报告文件落盘可反序列化。
   tests_pipeline/test_e2e_live.py(@live):真实简历+真实 JD 跑通,Report 各段非空。
完成:pytest 双套通过。输出 halt report。
```

预期产出:pipeline 完整闭环,门面签名冻结(P6/P7 依赖)。

Phase 6:backend API + frontend 三页

目标:5 端点可用(runner 暂以同步直跑桩实现);React 三页 + Tailwind 完成;build 产物由 FastAPI 托管单端口交付。

Context:P5 已验收。本 phase 的 runner 是临时桩(submit 内同步逐个跑,阻塞也接受),P7 才换正式策略——桩的存在让前后端先行联调。铁律 6/10 落地。

Prompt(可直接喂给 coding agent):
```
在 ResumeInsight(P1–P5 已验收)实现 Web 层。
1. backend/app/task_store.py:内存 dict + threading.Lock:
   create(task_id, jd_ids) / set_stage(task_id, jd_id, stage, error=None) /
   get(task_id)。stage ∈ queued/parsing/scoring/advising/done/failed。
2. backend/app/storage.py:save_upload(校验后落盘 uploads/{task_id}/,
   文件名清洗:只留 [A-Za-z0-9._-],防路径穿越)/ load_report / list_reports。
3. backend/app/routes/tasks.py + reports.py:按「系统定位」中 5 端点实现;
   POST 校验:PDF<=PDF_MAX_MB 且 .pdf;JD 每条<=JD_MAX_CHARS 条数<=JD_MAX_COUNT
   且非空;projects<=PROJECTS_MAX_MB 且 .txt/.md。任一超限 422+具体原因,
   不建任务(铁律 10)。通过 → 建任务(全部 jd 置 queued)→ runner.submit(task_id)
   → 202 返回 {task_id}。
4. backend/app/runner.py(本 phase 临时桩):
   def submit(task_id) -> None:同步 for 逐 JD 调 pipeline.api.run_analysis,
   on_stage 直写 task_store;单 JD 异常 → 标 failed 继续下一个。文件头注释
   "P7 将替换本实现,submit 签名不变"。
5. frontend/src/:react-router 三路由。
   UploadPage:PDF 选择、JD 文本框列表(加号/删除,至少 1 条)、projects 可选;
   提交 FormData → POST /api/tasks → 跳 /task/{id};422 展示服务端错误原文。
   TaskPage:POLL_INTERVAL_S 秒轮询 GET /api/tasks/{id};每 JD 一行,stage 中文化
   (排队中/解析中/打分中/生成建议中/完成/失败+error);全 done/failed → 跳 /report/{id}。
   ReportPage:GET /api/reports/{id} 排序表(名称/总分/硬性 x/y/查看);
   ReportDetail(/report/{id}/jd/{jdId}):顶部总体意见卡(summary、新增建议、
   证据折叠展示、review_passed=false 时黄条提示);中部硬性核对表(met 绿/红 + 证据);
   下部逐行意见列表(bullet 原文 + 关联要求卡:verdict 徽章/建议/证据原文)。
   evidence_invalid 条目灰显 + "证据生成失败"标注。全部数据来自 JSON,不定义任何阈值。
6. 交付形态:npm run build → FastAPI 静态托管 dist(P1 已挂载),8000 单端口可完整走通。
7. 测试:
   tests_backend/test_upload_limits.py:四类超限各 422 且 task_store 无任务。
   tests_backend/test_api_flow.py(mock pipeline.api.run_analysis):POST → 轮询
   stage 变化 → 报告端点返回;单 JD 失败不影响他 JD 报告。
   前端验收:npm run build 零错误;三页可达(手动演练记入 halt report);
   grep 铁律 6 通过。
完成:pytest + build 全过;真实浏览器走一遍(桩 runner,阻塞可接受)记入 halt report。
```

预期产出:完整可用的 Web 应用(临时同步驱动),P7 只换 runner。

Phase 7:runner 正式实现(方案 C:SQLite 队列 + 独立 worker)

目标:
SQLite 任务队列 + 独立 worker 进程:submit 只写队列表;`python -m backend.worker` 独立进程消费;后端重启任务不丢,worker 崩溃可重启续跑。

Context:
P6 已验收(桩 runner 在位)。本方案哲学:生产级解耦——接单与干活分进程,队列持久化;代价是要跑两个进程、状态同步走数据库。sqlite3 为标准库,零新依赖。submit 签名不变(冻结)。注意:task_store 的进度本方案改为「SQLite 为准、内存为镜像」,GET /api/tasks 读库,保证跨进程一致。

Prompt(可直接喂给 coding agent):
```
替换 backend/app/runner.py 并新增 worker,实现方案 C(持久队列+独立进程):
1. backend/app/queue_db.py:SQLite(backend/data/queue.sqlite,WAL 模式):
   表 jobs(task_id, jd_id, status: queued/running/done/failed, stage, error,
   created_at, updated_at, PRIMARY KEY(task_id, jd_id))。
   函数:enqueue(task_id, jd_ids) / claim_next() -> (task_id, jd_id) | None
   (事务内 SELECT 最早 queued → UPDATE 为 running,原子认领防双吃)/
   set_stage(task_id, jd_id, stage) / finish(task_id, jd_id, ok, error=None) /
   list_task(task_id)。
2. backend/app/runner.py:def submit(task_id) -> None:enqueue 全部 JD,立即返回。
   不再持有任何执行逻辑。
3. backend/app/task_store.py 改造:get(task_id) 直接读 queue_db.list_task
   (跨进程一致);set_stage 代理到 queue_db(签名不变,P6 调用方零改动,
   在 halt report 单列此前序修改及理由)。
4. backend/worker.py(新,独立进程入口):
   `python -m backend.worker` 启动;循环:claim_next() → 有活:调
   pipeline.api.run_analysis(on_stage=queue_db.set_stage),成功 finish(ok=True),
   异常 finish(ok=False, error);无活:sleep WORKER_POLL_S(1 秒,进
   backend/app/constants.py)。捕获 KeyboardInterrupt 优雅退出。
   启动时恢复逻辑:把库中所有 running(上次崩溃遗留)重置为 queued(重跑整条 JD,
   幂等由 parse/embedding 缓存保证不浪费)。
5. 测试 tests_backend/test_runner_c.py(mock run_analysis;worker 以线程内调用
   其消费函数模拟,不真开子进程):
   test_submit_persists:submit 后重建 queue_db 连接仍能读到 queued 行
   ("后端重启不丢"的库层验证)。
   test_claim_atomic:两个并发消费线程 claim,同一 (task,jd) 只被认领一次。
   test_crash_recovery:手工把一行置 running → 跑 worker 启动恢复逻辑 →
   变回 queued 并最终 done。
   test_stage_via_db:GET 路径读到的 stage 与 worker 写入一致(跨"进程"一致性)。
   test_failure_isolation:1 JD 失败其余 done。
完成:pytest 全通过;真实演练:起 uvicorn + 另一终端起 worker → 上传 2 JD →
杀掉 worker → 重启 worker → 任务续跑完成,记入 halt report;
执行附录一全部检查项(含本方案追加项)。
```

预期产出:持久化队列 + 可崩溃重启的 worker;原子认领、崩溃恢复、跨进程一致全测。

========================================================================
验收总纲
代码结构没违规(10 条铁律)→ 功能跑得通(pipeline 全链 + Web 流 + 本方案 runner 行为)→ 安全没漏洞(上传校验/路径清洗/产物不入库)→ 数据准备好了(真实简历与 JD、缓存命中)。

========================================================================
附录一:完整验收检查清单

架构铁律验证(grep / 静态检查)
- [ ] `grep -n "chat" pipeline/nodes/scorer.py pipeline/nodes/coverage.py pipeline/nodes/check_hard.py pipeline/nodes/review.py` → 无输出
- [ ] `grep -rn "ollama\|11434" backend/ pipeline/ --include="*.py" | grep -v "llm_client.py"` → 无输出
- [ ] `grep -rn "from pipeline" backend/ | grep -v "pipeline.api\|pipeline import api"` → 无输出
- [ ] `grep -rn "THRESHOLD\|0.55\|0.60" frontend/src/` → 无输出
- [ ] `grep -n "sha256" pipeline/tools/cache.py` → 有输出

功能验证
- [ ] `pytest -m "not live"` 与 `pytest -m live` 全通过,总数 >= 20
- [ ] 打分确定性:同输入两次 total_score `==`
- [ ] 证据回填:报告每条 evidence 可在 parsed 原文找到;伪造编号降级 evidence_invalid
- [ ] 结论锁定:mock 反向 LLM,报告 verdict 仍按分数
- [ ] 并行隔离:单 advise 分支失败,其余正常出报告
- [ ] review 精准:仅违规分支重发(计数断言);永不合格恰 2 轮 review_passed=false
- [ ] coverage:过载/空缺/冗余样例判定正确;项目挖掘出 MiningHint 且进 overall 建议
- [ ] 缓存:同任务第 2 个 JD 不再调 parse_resume(计数 0);重复文本 embed 只算一次
- [ ] 上传四类超限 422 且不建任务;文件名清洗防穿越
- [ ] 端到端(真实):上传简历+2 JD → 进度按 解析→打分→建议 点亮 → 总览降序 → 详情两层意见+硬性核对表齐全
- [ ] `npm run build` 零错误;8000 单端口全流程可走

方案 C 追加验收
- [ ] submit 后队列行持久存在(重建连接可读)
- [ ] claim 原子性:并发消费不双吃
- [ ] worker 崩溃重启:running 复位 queued 并最终完成
- [ ] API 读到的进度与 worker 写入跨进程一致
- [ ] 真实演练:杀 worker → 重启 → 续跑成功

依赖准备(Get 阶段)
- [ ] `pip install fastapi uvicorn langgraph pydantic pypdf pytest httpx python-multipart`
- [ ] `npm install`(react-router-dom、tailwindcss 就位)
- [ ] `ollama pull qwen2.5:14b` 与 `ollama pull bge-m3`,`ollama list` 可见
- [ ] 真实简历 PDF(文字版)、>=2 段真实 JD、1 份项目介绍 .md 就位

安全检查
- [ ] backend/data/、backend/output/、pipeline/.cache/、node_modules/、dist/ 在 .gitignore 且 git status 不显示
- [ ] 上传文件名清洗生效(构造 ../ 文件名断言被拒或被清洗)
- [ ] 无凭证类文件被追踪(纯本地,兜底确认)

数据验证
- [ ] bullet 去空白保真抽查 5 条
- [ ] weight 只有 hard/nice;keywords >= 2
- [ ] parsed/ 与 reports/ 文件均可 Pydantic 反序列化
- [ ] 项目介绍缺省时 mining 跳过、报告无 P* 引用(无静默编造)

========================================================================
附录二:关键常量参考表

| 模块 | 参数 | 默认值 | 含义 |
|------|------|--------|------|
| scorer | GOOD_THRESHOLD | 0.55 | combined 达标线,定好/坏 |
| scorer | HARD_MEET_THRESHOLD | 0.60 | 硬性要求 embed 满足线 |
| coverage | OVERLOAD_N | 3 | bullet 被 >=N 条要求选中 = 过载 |
| coverage | REDUNDANT_T | 0.35 | 冗余 bullet 判定线 |
| coverage | MINE_THRESHOLD | 0.50 | 项目挖掘命中线 |
| review | MAX_REVIEW_ROUNDS | 2 | 精准打回上限 |
| backend | PDF_MAX_MB / JD_MAX_CHARS / JD_MAX_COUNT / PROJECTS_MAX_MB | 10 / 10000 / 10 / 1 | 上传限制 |
| frontend | POLL_INTERVAL_S | 2 | 进度轮询间隔(秒) |
| runner | WORKER_POLL_S | 1 | worker 空转轮询间隔(秒) |
| llm | CHAT_MODEL / EMBED_MODEL / EMBED_DIM | qwen2.5:14b / bge-m3 / 1024 | 模型配置 |
| llm | TIMEOUT_S / MAX_RETRIES / JSON_RETRY | 120 / 2 / 1 | 调用与解析容错 |
| ollama | OLLAMA_BASE_URL | http://localhost:11434 | 仅 llm_client.py 使用 |

========================================================================
附录三:可选扩展(Phase Optional)

1. SSE 实时进度:接口预留:task_store.set_stage 已是唯一状态写入点,SSE 只需订阅它;前端轮询逻辑集中一个 hook,可整体替换。降级:SSE 失败回落轮询(显式配置)。
2. GitHub link 项目介绍:接口预留:parse_projects 输入已抽象为路径,新增 fetcher 把 repo README 拉成本地文件即可,节点签名不变。降级:拉取失败按"无项目介绍"处理并在报告标注,不静默编造。
3. 改写循环(接回 ResumeLoop 能力):接口预留:Report.per_bullet 结构即改写候选清单;pipeline 加 rewrite 子图,graph 不动现有节点。降级:不启用时行为不变。
4. 多用户与鉴权:接口预留:task_id 已是隔离单元;加用户前缀与登录中间件即可。本期明确不做。
5. 多 worker 横向扩展:再开一个 `python -m backend.worker` 即可(claim 原子性已保证不双吃)。降级:单 worker(本期行为)。
