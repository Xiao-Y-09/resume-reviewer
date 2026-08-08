# ResumeInsight — Halt Reports (方案 A)

每个 phase 完成后的完成项 / 测试结果 / 未决问题 / 决策说明。

---

## P1:三目录骨架 + 数据模型 + llm_client + cache

**commit:** `P1: 三目录骨架 + 数据模型 + llm_client + cache`

### 完成项

- 三目录就位:`pipeline/`(api/graph/models/llm_client/constants + nodes/ + tools/ + .cache/)、
  `backend/app/`(main/constants/routes/ + data/uploads/ + output/reports/)、`frontend/`。
- `.gitignore`:`backend/data/`、`backend/output/`、`pipeline/.cache/`、`node_modules/`、
  `dist/`、`__pycache__/`、`*.pyc`、`.venv/`、`.pytest_tmp/` 全部覆盖,`git status` 干净。
- `pipeline/constants.py`:GOOD_THRESHOLD/HARD_MEET_THRESHOLD/OVERLOAD_N/REDUNDANT_T/
  MINE_THRESHOLD/MAX_REVIEW_ROUNDS/CHAT_MODEL/EMBED_MODEL/EMBED_DIM/TIMEOUT_S/
  MAX_RETRIES/JSON_RETRY(+ WEIGHT_HARD/WEIGHT_NICE)。
- `backend/app/constants.py`:PDF_MAX_MB=10 / JD_MAX_CHARS=10000 / JD_MAX_COUNT=10 /
  PROJECTS_MAX_MB=1 / POLL_INTERVAL_S=2(+ 派生字节上限与 STAGES 元组)。
- `pipeline/models.py`:JDRequirement / ResumeBullet / ProjectItem / ItemScore /
  MiningHint / Coverage / HardCheckItem / Evidence / AddSuggestion / Advice /
  RelatedAdvice / PerBulletAdvice / OverallSection / Report + `PipeState`(TypedDict,
  total=False,`advices: Annotated[list[Advice], operator.add]`)。
- `pipeline/llm_client.py`:`chat(prompt)->str`、`embed(text)->list[float]`,httpx,
  TIMEOUT_S=120 / MAX_RETRIES=2,embed 长度 != EMBED_DIM 抛 ValueError。
- `pipeline/tools/cache.py`:`cache_key(bytes|str)->sha256 hex`、`cached_embed` 内存 dict →
  磁盘 `.cache/embeddings.json` → 模型三级;含 `reset_memory_cache()` 模拟进程重启。
- `backend/app/main.py`:`GET /health`、CORS 放行 5173、`frontend/dist` 存在时静态托管 +
  SPA 深链回退 index.html。
- 前端:Vite 8 + React 19 + Tailwind v4(`@tailwindcss/vite`)+ react-router-dom 7;
  `npm run dev` 与 `npm run build` 均通过;dev 代理 `/api`、`/health` → 8000。

### 测试结果

| 命令 | 结果 |
|---|---|
| `pytest -m "not live"` | **20 passed** |
| `pytest -m live` | **3 passed**(chat 非空;embed 长度 1024;同输入稳定) |
| `npm run build` | **零错误**(CSS 6.93 kB / JS 190.53 kB) |
| `npm run dev` | **可启动**,1 秒内响应 5173 |
| `GET /health` | `{"status":"ok"}` |

铁律 grep(本 phase 可验证项):

| 铁律 | 命令 | 结果 |
|---|---|---|
| 4 | `grep -rn "ollama\|11434" backend/ pipeline/ --include="*.py" \| grep -v llm_client.py` | 无输出 ✅ |
| 5 | `grep -rn "from pipeline" backend/ \| grep -v "pipeline.api\|pipeline import api"` | 无输出 ✅ |
| 6 | `grep -rn "THRESHOLD\|0.55\|0.60" frontend/src/` | 无输出 ✅ |
| 9 | `grep -n "sha256" pipeline/tools/cache.py` | 3 行输出 ✅ |

### 决策说明(手册歧义 / 环境冲突)

1. **`OLLAMA_BASE_URL` 位置:手册自相矛盾,按铁律 4 解。**
   P1 prompt 第 2 条要求把 `OLLAMA_BASE_URL="http://localhost:11434"` 写进
   `pipeline/constants.py`,但铁律 4 的验证 grep 要求 `ollama|11434` 只能出现在
   `llm_client.py`。二者不能同时成立。**铁律优先**,且附录二该行备注本就是
   「仅 llm_client.py 使用」,故常量移入 `pipeline/llm_client.py`(并支持同名环境变量覆盖),
   `constants.py` 留注释说明去向。

2. **pytest 临时目录改到仓库内。** 本机 `%TEMP%\pytest-of-PC`(2025-07-01 由他人创建)
   ACL 拒绝访问,`tmp_path` fixture 全部 PermissionError。未删除该系统目录(非本项目产物),
   改为 `addopts = --basetemp=.pytest_tmp` 落到仓库内并加进 `.gitignore`。

3. **删除 Vite 模板 `src/assets/`。** `vite.svg` 的 path 数字触发铁律 6 的弱 grep
   (`0.60` 命中)。这些图标零引用,删除比给 grep 加白名单更干净。

4. **`Advice` 增补两个带默认值的可选字段**(`add_suggestions`、`evidences`)。
   手册指定的字段一个未改、语义未动;新增字段让 overall 分支的 gap 覆盖检查
   (P4 review)可做结构化判定,并让 P5 assemble 的证据回填有落点。

5. **Python 依赖装在仓库内 `.venv/`**(已 gitignore),不污染全局解释器。

### 未决问题

- **真实样本尚未就位**(P2 起需要):文字版简历 PDF、≥2 段真实 JD 文本、1 份项目介绍 `.md`。
  P2 将建立 `samples/` 约定目录;缺样本的 `@live` 用例按 **skip 并打印缺失原因** 处理,
  **不造假数据**。相关验收项标记为**待补**。

---

## P2:解析层 + 落盘复用

**commit:** `P2: 解析层 + 落盘复用`

### 完成项

- `pipeline/tools/pdf_reader.py`:pypdf 提取全文按行返回;无文本(扫描件)抛
  `ValueError("PDF appears to be scanned or empty")`;单页提取异常不丢其余页。
- `pipeline/nodes/parse_resume.py`:LLM 只做「聚合成 bullet + section 归类」,
  prompt 明写禁止改写/翻译/纠错/加标点。**本地强制校验**:每条 bullet 去除全部空白后
  必须是 PDF 全文去空白的子串,违者抛 `ValueError`(不信任模型,只验证)。id = B1..Bn。
- `pipeline/nodes/parse_jd.py`:JD → `{id, skill, weight, keywords}`;
  强制语气(必须/要求/须具备/required/must/at least N years)→ hard,
  偏好语气(加分/优先/nice to have/preferred/bonus)→ nice,**拿不准一律 nice**;
  keywords 小写去重且 **≥2**,不足则报错重试再抛。
- `pipeline/nodes/parse_projects.py`:`projects_path` 为 None / 缺键 / 空文件 →
  返回 `{"project_items": []}` 且 **零 LLM 调用**(用 `no_chat` fixture 硬断言)。
- `pipeline/tools/parse_store.py`:`save_parsed/load_parsed`,路径
  `backend/data/uploads/{task_id}/parsed/{kind}_{key[:12]}.json`,
  `key = cache_key(原始字节)`;损坏文件按 miss 处理不崩。
- `pipeline/tools/json_io.py`(新增):`extract_json`(带字符串转义感知的括号配平扫描,
  容忍 ```json 围栏与前后废话)+ `chat_json(prompt, validate=, retries=JSON_RETRY)`。
  校验失败把原因回灌给模型重试,耗尽预算抛 `JSONParseError(ValueError)`——**只重试,不自动补数据**。
- `samples/` 约定目录 + README;`.gitignore` 放行 README、屏蔽其余(简历属个人数据)。
- `tests_pipeline/conftest.py`:`ChatSpy`/`EmbedSpy`/`no_chat` 计数替身 +
  自动隔离 fixture(把 embed 缓存与 parsed 落盘目录重定向到 `tmp_path`,
  否则「调了几次 LLM」的断言会被上一次运行的磁盘残留污染)。

### 测试结果

| 命令 | 结果 |
|---|---|
| `pytest -m "not live"` | **48 passed** |
| `pytest -m live` | **6 passed, 3 skipped**(skip 均为缺真实样本,原因已打印) |

关键用例:

- 保真:改写("Built a high-throughput data pipeline")→ ValueError;
  **单字改动**(2M→3M)→ ValueError;跨行拼接(空格连接)→ 通过。
- section 越界(hobbies)→ ValueError;坏 JSON → 重试 1 次后成功(chat 计数 == 2)。
- weight="must" → 拒;keywords 只有 1 个 → 拒;`["python","Python","PYTHON"]`
  去重后仍 <2 → 拒;`{"requirements":[...]}` 包裹形态可解包。
- 复用:同 task 第 2 个 JD 复用简历解析(**chat 计数保持 1**);
  **改文件名同内容仍命中**(内容寻址);内容不同则重解析;跨 task 不共享。

**@live 机制验证(新增,合成输入)**:`test_parse_live_mechanism.py` 3 项全过 ——
真实 qwen2.5:14b 下简历 prompt 产出 **逐条保真** 的 bullet、JD prompt 产出
**schema 合法且 hard/nice 分类正确** 的要求、项目 prompt 正确切分具名条目。

### 决策说明

1. **新增 `@live` 机制测试(合成输入),与保真验收严格区分。**
   真实简历缺失会让 P2 的三个 prompt 在真实模型下**完全未经验证**,这个风险会一路带到
   P5 的 e2e。故新增 `test_parse_live_mechanism.py`,输入是**公开标注为虚构**的人物
   ("JORDAN SYNTHETIC"),文件头注释写明**这是机制验证、不是保真验收**。
   附录一的「bullet 去空白保真抽查 5 条」仍由 `test_text_fidelity` 承担,**保持待补**。
   这不违反「不要造假数据」——没有把虚构数据冒充真实样本去宣称验收通过。

2. **新增 `pipeline/tools/json_io.py`。** 手册在 parse_jd 处要求「JSON 失败重试
   JSON_RETRY 次」、在 P4 advise 处要求「坏 JSON 重试 1 次」,是同一需求出现两次;
   抽成一个带 `validate` 钩子的公用函数,避免 P4 重复实现导致行为漂移。

3. **`parse_jd` 不做落盘缓存。** 手册第 5 条只点名 `parse_resume`/`parse_projects`
   入口查缓存,照此执行(每个 JD 分支本就各不相同,缓存无收益)。

4. **`samples/` 整体 gitignore(仅放行 README)。** 真实简历含个人身份信息,
   不应进入版本库;附录一「无凭证类文件被追踪」的同类考量。

### 未决问题

- **真实样本仍未就位**,以下验收项**待补**:
  - `test_parse_resume.py::test_text_fidelity`(真实 PDF 抽 5 条保真)
  - `test_parse_jd.py::test_three_consecutive_runs_are_all_legal`(真实 JD 3 连跑)
  - `test_parse_projects.py::test_real_project_doc_parses`
  - 补齐方式:把 `resume.pdf` / `jd_1.txt` / `jd_2.txt` / `projects.md` 放进 `samples/`
    后重跑 `pytest -m live`,无需改任何代码。

---

## P3:打分 + 覆盖 + 硬性核对(全确定性)

**commit:** `P3: 打分 + 覆盖 + 硬性核对(全确定性)`

### 完成项

- `pipeline/tools/similarity.py`(新增):`requirement_text` / `keyword_hits` /
  `keyword_score` / `cosine`(自实现,分母 0 返回 0)/ `combine`(0.5+0.5)。
  scorer 与 coverage 共用同一套函数,机制 B 所谓「同款匹配」是**字面意义上的同一份代码**。
- `pipeline/nodes/scorer.py`:机制 A 全量落地 —— keyword_score(全简历拼接、大小写不敏感)、
  embed_score(对 bullets 取 max,记 best_bullet_id)、combined、verdict、
  hard_met(hard 且「keyword 命中≥1 或 embed≥0.60」;nice 为 None)、
  total_score(hard=1.0/nice=0.5 加权,Σw==0 防御 0)。
- `pipeline/nodes/coverage.py`:gap_reqs / overloaded(≥3 条要求选中)/
  redundant(无人选中且对所有要求 cosine<0.35)/ project_mining(仅对 gap,
  命中 ≥0.50 出 MiningHint)。挖掘结果**只进建议不进分数**。
- `pipeline/nodes/check_hard.py`:每条 hard 要求一行;`met` **直接抄自 item_score.hard_met**;
  evidence 为确定性拼装 ——「关键词命中:x、y」或「最相近条目 B1(相似度 0.83)」,
  无可比对内容时给占位文案。

### 测试结果

| 命令 | 结果 |
|---|---|
| `pytest -m "not live"` | **84 passed, 1 skipped** |
| 铁律 1 grep(scorer/coverage/check_hard) | 无输出 ✅ |

关键用例:

- **两组手算精确断言(`==` 而非近似)**:
  - 用例一:R1 关键词 2/2 + cosine 1.0 → combined 1.0/good/hard_met=True;
    R2 关键词 0 + 最佳 cosine 0.8 → combined 0.4/bad/hard_met=None;
    **total = (1.0×1.0 + 0.4×0.5)/1.5×100 = 80.0**。
  - 用例二:R3 关键词 0 + cosine 0.8 → combined 0.4 **verdict=bad 但 hard_met=True**
    (两条阈值各管各,0.55 与 0.60 不是同一条线);total = 40.0。
- 确定性:同 state 两跑 `total_score` 与全部 `item_scores` 逐字段相等。
- 边界:bullets 空 → total 0 / 全 bad / best_bullet_id=None / hard 全不满足;
  keywords 空 → keyword_score 0;无要求 → Σw==0 防御返回 0;单要求 → total == combined×100。
- 关键词跨条目:最佳相似条目是 B2、关键词出现在 B1,仍记满分(全简历范围匹配)。
- coverage:3 要求同选 B1 → overloaded 命中,2 要求 → 不命中(OVERLOAD_N=3 边界);
  未被选中且 cosine 0 → redundant,cosine 0.8 → 不 redundant,被选中的永不 redundant;
  gap × 项目命中 → MiningHint 且 `matched_keywords == ["kubernetes","k8s"]`;
  低于 0.50 不出 hint;**已覆盖的要求永不挖掘**;**无项目介绍 → mining 恒空**;
  多个项目命中时取最高分那个。
- check_hard:关键词路径列出命中词;embed 路径给出「最相近条目 B1(相似度 0.83)」;
  nice 要求不进表;**给一个自相矛盾的 item_score(keyword 满分但 hard_met=False),
  输出仍为 False** —— 结构性证明本文件不自行判定。
- `test_static_no_chat.py`:逐行扫描源码(含注释)断言无 `chat` 字样,并额外断言
  不 import `llm_client`;`review.py` 尚不存在故 skip,P4 落地后自动纳入。

### 决策说明

1. **分数统一四舍五入到 6 位小数,且「先取整再比阈值」。**
   手册要求「期望分精确断言 ==」与「两跑 ==」。浮点误差(如 1.2/1.5×100 = 79.999...)
   会让二者同时不可靠。故 `similarity.PRECISION=6`,所有 keyword/embed/combined/total
   取整后再与阈值比较——既让手算值可以 `==` 断言,也保证同一输入永远落在阈值同一侧。
   这是数值卫生,不改任何业务口径。

2. **`project_mining` 每条 gap 最多出 1 个 MiningHint(取最高分项目)。**
   手册原文「把项目介绍条目当 bullet 做同款 keyword+embed 匹配」——机制 A 的「同款」
   本就是 **max over candidates**;且 P4 的 dispatch 传的是单数
   「`mining_hint` 或 None」。两处都指向「每条 gap 取最佳项目」,故如此实现。

3. **不对 cosine 做 [0,1] 截断。** 手册公式未提截断,照公式执行;
   bge-m3 实际向量点积为正,负值仅在人造向量下出现。

4. **`redundant` / `overloaded` 按 bullets 原始顺序输出**(而非 dict 遍历序),
   保证确定性可断言。

### 未决问题

- 无新增未决项。P2 的真实样本待补项依旧。

---

## P4:advise 并行 + review 精准循环

**commit:** `P4: advise 并行 + review 精准循环`

### 完成项

- `pipeline/tools/refs.py`(新增):`build_ref_index`(编号 → 原文的**唯一映射**)、
  `is_ref_shaped`、`unknown_refs`。review 判「存在性」与 P5 assemble 做「回填」读同一份索引,
  两者不可能各说各话。
- `pipeline/tools/advice_set.py`(新增):`latest_advices` —— 每个 target 只保留**最后一条**。
- `pipeline/nodes/dispatch_advise.py`:`prune_advices`(轮次记账)+ `dispatch_advise`
  (返回 `list[Send]`)。首轮全量派发 + overall;**打回轮只重发 violations 涉及的分支**,
  且 overall 仅在首轮或 overall 被打回时派发,每个分支带上被打回的具体原因。
- `pipeline/nodes/advise_one.py`:prompt 含 (a) 要求全文与 hard/nice (b) 三项分数与**既定
  verdict + 「已确定,不得推翻」** (c) best_bullet 原文 (d) mining 命中的项目原文
  (e) violation_reason (f) 纯 JSON 输出格式。refs **本地先做形状校验**(只能 B*/R*/P*,
  贴原文直接拒)。**任何异常都不抛**,降级为 `evidence_invalid` Advice(铁律 7)。
- `pipeline/nodes/advise_overall.py`:同构,输出 `req_id=None` 的 Advice;
  `add_suggestions` 结构化承载每条 gap 的新增建议(含 P* 引用),同时展平进 `suggestion` 文本。
- `pipeline/nodes/review.py`(**禁 chat,grep 通过**):四条规则 —— refs 编号真实存在、
  suggestion 非空、overall 存在且覆盖全部 gap_reqs、`evidence_invalid` 豁免;
  **每个 target 只产出一条 violation(多条原因合并)**,让 dispatch 的过滤是干净的。
- `pipeline/graph.py`:advise 子段
  `prune_advices → dispatch_advise →(Send)advise_one/advise_overall → review → 条件边`。

### 测试结果

| 命令 | 结果 |
|---|---|
| `pytest -m "not live"` | **110 passed** |
| 铁律 1 grep(四文件) | 无输出 ✅ |

关键用例:

- **并行隔离**(`test_fanout_isolation.py`,5 项):5 要求中 R3 抛错 → 其余 4 条正常 +
  R3 `evidence_invalid` 且 explanation 带原始异常文本,图不崩;
  已失败分支被 review 豁免故**不触发无谓重跑**;坏 JSON 连续两次同样降级;
  **全部分支都失败仍出结果**;**分支失败不会冒充 overall**。
- **review 精准**(`test_review_loop.py`,6 项):仅 R2 违规 → 第二轮
  **R2 计数 2、R1/R3/overall 计数各 1**;重发 prompt 内含 `REJECTED` 与 `B99`;
  两个分支违规则恰好重发这两个;overall 漏 gap → **只重发 overall**;
  首轮干净 → 零打回、chat 计数恰为 要求数+1。
- **有界**:R2 永远违规 → `review_round == 2`、`review_passed == False`、
  R2 计数 == 3(1 首轮 + 2 打回),violations **如实保留不隐藏**。
- **证据编号**(`test_evidence.py`,8 项):编号索引 B/R/P 三类映射正确;
  `B99` → review 违规且原因含 B99;打回后修正 → 通过且**旧条目被新条目取代**;
  refs 里贴原文 → 在 advise_one 本地就被拒(降级),根本到不了 review。
- **结论锁定**(`test_verdict_lock.py`,5 项):`Advice.model_fields` **不含 verdict**;
  模型返回 `"verdict":"good"` 被丢弃、explanation 里写「其实满足」照样保留但无处生效;
  全 bad 的 item_scores 经图流转后**逐字段不变**;prompt 确实写明
  `ALREADY DECIDED` / `Do NOT argue with it` 与 GOOD/BAD 字样。

### 决策说明

1. **`prune_advices` 无法真删,改为「下游最后一条胜出」——已在代码注释写明。**
   `PipeState.advices` 的 reducer 是 `operator.add`(P1 已冻结且有测试断言),
   **拼接型 reducer 在语义上无法做减法**,任何节点返回值都只会追加。
   故 `prune_advices` 保留为轮次记账节点,「清掉旧条目」由
   `advice_set.latest_advices()` 在 review 与 assemble 读取时统一实现
   (追加顺序即时间顺序,取最后一条 == 旧条目被新条目替换)。
   可观测结果与手册要求一致:**每个要求恰好一条建议,且是最新的一条**;
   `test_review_loop` 已断言「修正后的答案取代了被拒的答案」。

2. **overall 分支的「suggestion 非空」改判为「summary 非空」。**
   直接套用会产生**不可满足的循环**:没有 gap 的简历,overall 本就无「新增建议」可写,
   `suggestion` 恒空 → 每轮都被打回 → 耗尽 2 轮后 `review_passed=false`,
   而这份报告其实完全正常。故 overall 的实质内容判定落在 `summary`(explanation)上;
   有 gap 时「覆盖所有 gap_reqs」这条规则本就会强制产出 add_suggestions。
   逐条要求的 advice 仍严格要求 `suggestion` 非空,未放宽。

3. **`MAX_REVIEW_ROUNDS=2` 解释为「打回次数上限」。**
   手册「review 打回 ≤ MAX_REVIEW_ROUNDS(2)轮」与「永不合格 → 恰 2 轮」一致指向:
   首轮 + 最多 2 次打回 = 最多 3 次 advise。测试按此断言(R2 计数 == 3)。

4. **图里 `prune_advices` 与 `dispatch_advise` 是两个节点。**
   手册既要求 prune 是「dispatch 前的小节点」,又要求 P5 的 `on_stage` 在
   「进入 dispatch_advise」时报 advising。拆成两个节点让两个要求都能字面满足,
   代价是一次空转 superstep(`_dispatch_marker` 返回 `{}`)。

5. **refs 做两层校验。** 形状(是不是 B/R/P 编号)在 advise_one 本地判,
   存在性(编号是否真实)在 review 判。理由:贴原文属于**格式违规**,重试即可修正,
   不该消耗宝贵的 review 打回预算;编号不存在才是需要带原因打回的实质违规。

6. **advise_one 失败时 `req_id` 用 `"UNKNOWN"` 而非 `None`。**
   `req_id=None` 是 overall 的身份标记,失败分支若取 None 会**冒充总体意见**。
   已加 `test_a_branch_failure_does_not_lose_the_overall_entry` 覆盖。

### 未决问题

- `test_evidence.py` / `test_verdict_lock.py` 的**报告层断言**(证据回填原文、
  Report.verdict 取自 item_scores)待 P5 assemble 落地后补齐——已在文件头注明。
- 真实样本待补项依旧。

---

## P5:图组装 + assemble + pipeline 门面

**commit:** `P5: 图组装 + assemble + pipeline 门面`

### 完成项

- `pipeline/tools/report_store.py`(新增):`REPORTS_DIR` / `report_path` / `save_report`
  (临时文件 + `replace` 原子落盘,读者不会看到写了一半的报告)。
- `pipeline/nodes/assemble.py`:
  - **证据回填**:遍历 `Advice.refs` 与 `add_suggestions[].refs`,按编号从
    bullets/requirements/project_items 取**原文**生成 Evidence;
    解析不到的编号 → 该条 `evidence_invalid=True` 且**不编造占位文本**(真实的那部分照常保留)。
  - **逐行意见**:按 `item_scores.best_bullet_id` 反向分组,生成 PerBulletAdvice;
    `RelatedAdvice.verdict` **取自 item_score**,不取自建议文本(铁律 3 的报告层落点)。
  - 组 Report 并落盘 `backend/output/reports/{task_id}_{jd_id}.json`。
- `pipeline/graph.py` 全图:
  `parse_resume → parse_jd → parse_projects → score → coverage → check_hard →
  prune_advices → dispatch_advise →(Send)→ review →(条件边循环)→ assemble → END`。
- `pipeline/api.py`(**backend 唯一入口**):
  `run_analysis(task_id, jd_id, resume_path, jd_raw, projects_path, on_stage) -> Report`
  —— 签名**冻结**;`on_stage` 在 parse_resume/score/dispatch_advise 节点入口触发
  parsing/scoring/advising,assemble **成功后**触发 done;异常时先
  `on_stage(jd_id,"failed")` 再 `raise`(**不吞栈**)。同时转出 `REPORTS_DIR`/`report_path`
  供 P6 backend 读取,避免路径常量两处定义漂移。

### 测试结果

| 命令 | 结果 |
|---|---|
| `pytest -m "not live"` | **135 passed** |
| `pytest -m live` | **8 passed, 5 skipped**(skip 均为缺真实样本) |

关键用例:

- `test_assemble.py`(13 项):evidence 文本 **== 原文**;P* 引用回填出项目原文;
  `B99` → 该条降级且 `evidences == []`(**不编造**);真假编号混合 → 保留真的、仍标降级;
  已失败条目保持失败;**2 要求同 bullet → 该 bullet 的 related 有 2 条**;
  给出「其实满足」的建议文本,report 里 verdict 仍是 `bad`;报告落盘可 `Report` 反序列化;
  空 state 也能组装不崩。
- `test_api_e2e.py`(8 项):全流程出 Report;**on_stage 顺序恰为
  parsing → scoring → advising → done**;报告落盘可反序列化;
  证据可追溯到 parsed 原文;**同 task 第 2 个 JD 简历解析计数仍为 1**;
  失败时最后一个 stage 是 `failed` 且 `done` 从未出现、异常照常上抛;
  review 永不合格仍返回报告且 `review_passed=False`。
- `test_e2e_live.py` @live:**合成输入全链跑通**(真实 qwen2.5:14b + bge-m3,32 秒),
  报告各段非空、证据可追溯、stage 序列正确、落盘可反序列化;
  **无项目介绍时报告零 P* 引用**。真实样本的两项为 skip(待补)。

### 决策说明

1. **【重要】发现并修复「未展示却被引用」的证据编造风险。**
   人工检视真实模型产出时发现:项目挖掘为空(Ferris=Rust、Gopher=Go,与 Kubernetes/Kafka
   无关,判定正确),但 `advise_overall` 仍在 `refs` 里写了 `P1`/`P2`。
   由于 P1/P2 **确实存在**(项目文档解析出 2 条),review 的「编号真实存在」检查放行,
   assemble 也照常回填出真实文本 —— 结果是**一条看起来有出处、实则模型从未看过的证据**。
   根因:`advise_overall` 的 prompt 只在 mining 非空时才展示项目,mining 为空时模型
   等于在**猜编号**;而 prompt 里的 JSON 示例又硬编码了 `"refs": ["P1"]`,等于直接喂了提示。
   修复三处:
   - 新增 `refs.render_inventory()`,在 advise_overall 的 prompt 里列出
     **全部可引用条目及其原文**(CITABLE ITEMS),并要求「只能引用此列表内的编号」;
   - `advise_one` 的 prompt 显式列出该分支**被展示过的**编号
     (best_bullet / 该要求 / mining 项目),其余一律不得引用;
   - prompt 里的示例编号改为**从实际索引动态取值**,无可引用项时留空,
     不再出现硬编码的 `P1`/`B1` 诱导。
   `dispatch_advise` 相应把 `bullets` 也传给 overall 分支,让 B* 引用同样有据。
   修复后复跑真实模型:overall 改为引用 **B1/B2(真实展示过的条目)**,P* 归零。
   新增 4 条测试锁定该行为(prompt 必须列出且只列出可引用编号)。

2. **`REPORTS_DIR` 由 `pipeline.api` 转出给 backend。**
   报告路径若在 pipeline 与 backend 各写一份,极易漂移。铁律 5 只允许 backend
   import `pipeline.api`,因此把常量经门面转出是**唯一既不重复又不违规**的做法。

3. **`per_bullet` 只收录「被至少一条要求选为 best_bullet」的条目。**
   手册原文即「按 best_bullet_id **反向分组**」;没被任何要求选中的条目本就无「关联要求卡」
   可展示,其价值由 `coverage.redundant` 单独承载,不重复渲染。

4. **`assemble` 用 `model_copy(update=...)` 生成回填后的副本**,不原地改 state 里的
   Advice 对象 —— 避免 reducer 累积的历史条目被就地篡改。

5. **`on_stage("advising")` 在打回轮会重复触发**(每轮进 dispatch 一次)。
   stage 是幂等状态而非事件流,重复写同一值无害;`test_stages_are_reported_in_order`
   先折叠连续重复再比对顺序。

### 未决问题

- 真实样本待补(`test_real_e2e_single_jd` / `test_real_e2e_two_jds_reuse_one_resume_parse`
  以及 P2 三项)。
- 观察记录(非缺陷):合成样例里 Kubernetes/Kafka **既 `hard_met=True` 又进 `gap_reqs`**。
  这是手册的既定口径 —— `hard_met` 看「关键词命中≥1 或 embed≥0.60」,
  `gap` 看「combined≥0.55」,两条线服务不同目的,不是矛盾。前端会分别呈现。

---

## P6:backend API + frontend 三页

**commit:** `P6: backend API + frontend 三页`

### 完成项

- `backend/app/task_store.py`:内存 dict + `threading.RLock`;
  `create/set_stage/get` + `set_inputs/get_inputs`(runner 需要的输入)+
  `is_finished/jd_ids/reset`。`set_stage` 是**状态唯一写入点**(附录三 SSE 扩展的预留点)。
- `backend/app/storage.py`:`sanitize_filename`(只留 `[A-Za-z0-9._-]`、去掉目录成分、
  去前导点)、`save_upload/save_text`(写入前再校验解析后的路径确实落在 task 目录内,纵深防御)、
  `load_report/list_reports`。
- `backend/app/routes/tasks.py`:`POST /api/tasks`(202)+ `GET /api/tasks/{id}`。
  **先校验、后建任务**:PDF 后缀与 ≤10MB、JD 非空且条数 ≤10、单条 ≤10000 字、
  projects 后缀与 ≤1MB;任一不合格 → 422 + 具体原因,**不建任务、不落盘、不入队**。
  超限文件用 `read(max+1)` 探测,不把超大文件读进内存。
- `backend/app/routes/reports.py`:`GET /api/reports/{id}`(按总分降序,含
  `hard_met/hard_total` 计数与 `label`)+ `GET /api/reports/{id}/jd/{jd_id}`。
- `backend/app/runner.py`:P6 临时桩(同步逐个跑),文件头注明
  「P7 将替换本实现,submit 签名不变」;单 JD 异常 → 标 failed 继续下一个。
- 前端四路由:`UploadPage`(PDF + JD 增删列表 + 可选项目介绍,422 原文回显)、
  `TaskPage`(2 秒轮询 + 阶段进度条中文化 + 全部终态自动跳转)、
  `ReportPage`(降序表:岗位/总分/硬性 x/y/查看)、
  `ReportDetail`(总体意见卡 + 建议新增 + 证据折叠;硬性核对表绿/红;
  逐条意见含 verdict 徽章与证据原文;`evidence_invalid` 灰显 +「证据生成失败」;
  `review_passed=false` 顶部黄条)。
- `tests_pipeline/pdf_fixture.py`(新增):零依赖手写**合法文字版 PDF** 生成器。

### 测试结果

| 命令 | 结果 |
|---|---|
| `pytest -m "not live"` | **170 passed** |
| `npm run build` | **零错误**(CSS 18.45 kB / JS 244.45 kB) |
| 铁律 1/4/5/6/9 grep | 全部通过 ✅ |

真实 HTTP 走查(**真实 Ollama + 真实 pipeline + 桩 runner,单端口 8000**):

- `POST /api/tasks`(简历 PDF + 2 段 JD + 项目介绍)→ **202**,约 19 秒返回。
- `GET /api/tasks/{id}` → 两条均 `done`、`error` 为 null。
- `GET /api/reports/{id}` → 降序正确:
  `Senior Backend Engineer 66.45(硬性 3/3)` > `Machine Learning Engineer 33.40(硬性 1/4)`。
- `GET /api/reports/{id}/jd/{jd_id}` → 硬性核对表、coverage、总体意见、逐条意见齐全;
  **项目挖掘在真实数据上生效**:`R6(Rust,nice)↔ P1(Ferris,一个 Rust 服务)`,
  `matched_keywords=['rust']`。
- SPA 单端口:`/`、`/task/{id}`、`/report/{id}`、`/report/{id}/jd/jd1`、
  `/assets/*.css`、`/assets/*.js` **全部 HTTP 200**(深链回退 index.html 生效)。

### 决策说明

1. **【重要】修复关键词子串匹配造成的「硬性要求假阳性」。**
   走查真实数据时发现:ML 岗位报告把 **deep learning 与 recommendation systems 标为「满足」**,
   证据写着「关键词命中:dl」「关键词命中:rs」——而这份简历两项都没有。
   根因:`parse_jd` 把缩写 `dl`/`rs` 当关键词产出,机制 A 规定的**大小写不敏感子串**匹配
   于是在 `han**dl**ing`、`quarte**rs**` 里命中了词中片段。
   修复:`keyword_hits` 改为**锚定词首的子串匹配**(负向后顾 `(?<![0-9A-Za-z])`)。
   仍是子串(`postgres` 照常命中 `PostgreSQL`、`k8s` 命中 `k8s.`),只是**不允许从词中间开始**。
   复跑同一份 JD:硬性满足从**假的 2/4 变为真的 0/4**,总分 39.37 → 26.87。
   新增 `test_keyword_matching.py` 13 条锁定:词中片段(dl/handling、rs/quarters、
   ion/migration、ent/events)一律不算;前缀匹配、大小写不敏感、标点/连字符断词、
   `ec2`/`p99` 等字母数字词首、多词关键词等既有能力全部保持。
   这是对机制 A 的**最小收敛**而非改口径:不做这一步,报告会告诉求职者他「满足」一项
   他根本不具备的硬性要求,属于比公式偏差严重得多的错误。

2. **移除 `main.py` 里的 `try/except ImportError: pass`。**
   该写法是 P1 为「路由尚不存在」留的,到 P6 已变成陷阱:一旦路由模块导入失败,
   服务会**静默只剩 /health**,而所有 `/api/*` 被 SPA 兜底路由吞成 **405**——
   极难定位。现在改为无条件 `register_routes()`,导入失败即启动失败。
   (走查时确实先撞上 405,排查后确认真凶是**端口 8000 被上一个陈旧进程占用**,
   新进程 bind 失败静默退出;`pkill` 在本机杀不掉 Windows 进程,已改用
   PowerShell 按端口定位 PID 强杀。此条与铁律无关,属环境操作教训。)

3. **`REPORTS_DIR` 改为 `pipeline.api.reports_dir()` 函数而非常量。**
   backend 在 import 期把常量拷走,后续重定向(测试隔离)将完全失效。
   改成调用时求值,一处定义、两处生效,且铁律 5 依旧成立。

4. **总览额外返回 `label` 与 `review_passed`。**
   手册规定字段为 `{jd_id, total_score, hard_met, hard_total}`;
   但页面要显示「名称」,只有 `jd1/jd2` 可读性极差。`label` 取 JD 首个非空行(≤60 字),
   在**后端**生成,前端仍是零业务计算(铁律 6 不受影响)。
   `hard_met/hard_total` 由后端**计数**得出(数数不是判定,判定早在 check_hard 完成)。

5. **`task_id` 用 `uuid4().hex`(无下划线)。** 报告文件名是 `{task_id}_{jd_id}.json`,
   task_id 若含下划线会让 `list_reports` 的 glob 与解析产生歧义。

6. **新增 `pdf_fixture.py` 手写 PDF 生成器,并补 `test_pdf_reader.py`。**
   此前所有测试都 monkeypatch 掉 `read_lines`,导致**真正的 pypdf 提取路径零覆盖**
   ——而这恰恰是扫描件会炸掉的那一层。生成器零新增依赖(不引入 reportlab),
   产出的是结构合法、pypdf 可提取的真 PDF,同时供本次浏览器/HTTP 走查使用。

### 未决问题

- **可视化浏览器走查待补**:全局约定用 `wmux browser` 让用户实时观看,但本次为
  **非交互会话且未接入 wmux session**(`wmux` 在 PATH 上是 Electron GUI 主程序,
  无 `WMUX_*` 环境变量,`wmux browser open` 报 MODULE_NOT_FOUND)。
  已改用**真实 HTTP 全流程走查**替代(见上,含 SPA 各路由 200 验证),
  **像素级视觉确认待用户在浏览器中自行过目**。
- 真实样本待补项依旧(P2/P5 各项)。
- P6 桩 runner 阻塞 POST 约 19 秒(2 JD),P7 将改为立即返回。

---

## P7:runner 正式实现(方案 A:后台线程排队)

**commit:** `P7: runner 正式实现(方案 A:后台线程排队)`

### 完成项

- `backend/app/runner.py` 整体替换,**`submit(task_id)` 签名不变**(冻结边界):
  - 模块级 `queue.Queue` + **单个守护工作线程**(首次 `submit` 懒启动;线程若意外死亡,
    下次 submit 会重建)。
  - `submit`:`_enter()` 记账后入队,**立即返回**,不等待任何分析。
  - worker 循环:取 task_id → 读该任务全部 JD → 逐个调 `pipeline.api.run_analysis`
    (`on_stage` 绑定 task_id 后写 `task_store.set_stage`);单 JD 异常 →
    `set_stage(failed, error=str(e))` 后**继续下一个**;单个 task 崩溃也不会杀死 worker。
  - `wait_idle(timeout)`(新增):等到「队列空且 worker 无在跑任务」。
  - `pending()` / `reset()` 辅助。
- 行为约束全部落地:任意时刻**最多 1 个 JD 在跑**;多 task **先来先服务**;
  daemon 线程 → 进程退出不等队列(重启丢进度,报告不丢——报告在每个 JD 结束即落盘)。

### 测试结果

| 命令 | 结果 |
|---|---|
| `pytest -m "not live"` | **194 passed**(连跑 5 次全绿,无抖动) |

`tests_backend/test_runner_a.py`(11 项):

- `test_immediate_return`:submit 耗时 **< 100ms**。
- `test_sequential`:3 个 JD 开始时间严格递增,且 `start[i+1] >= end[i]` **区间不重叠**。
- `test_stage_progression`:单 JD 阶段依 `parsing→scoring→advising→done` 变化。
- `test_failure_isolation`:JD2 抛错 → JD2=`failed` 且 error 含原文,JD1/JD3=`done` 且 error 为 None。
- `test_two_tasks_fifo`:第二个 task 的首 JD **晚于**第一个 task 的末 JD 结束。
- **`test_never_more_than_one_jd_in_flight`(新增)**:用并发计数器直接断言 `peak == 1`。
- 另有:worker 是 daemon;未知 task 被跳过不杀 worker;task 级异常不杀 worker;
  重复 submit 只存在 1 个 worker 线程;`wait_idle` 只在错误写入后才返回。

真实 HTTP 走查(**真实 Ollama,单端口 8000**):

- `POST /api/tasks`(2 JD)→ **202,0.22 秒返回**(P6 桩为 ~19 秒)。
- 按 2 秒轮询观察到**逐个点亮**:
  `jd1=parsing | jd2=queued` → `jd1=advising | jd2=queued` →
  `jd1=done | jd2=parsing` → `jd1=done | jd2=advising` → `jd1=done | jd2=done`。
  jd2 **全程 queued 等待 jd1 结束**,串行行为在真实链路上可见。
- 连续提交两个 task:两次 POST 均 ~0.22 秒返回;A 跑完 B 才开始(FIFO)。
- 最终总览:`Senior Backend Engineer 66.45(硬性 3/3)` > `Machine Learning Engineer 26.87(硬性 0/4)`。

### 决策说明

1. **新增 `wait_idle()`,并据此改造 P6 的 flow 测试。**
   P6 的 `test_api_flow` 建立在「桩 runner 同步跑完」的前提上,换成后台线程后必然竞态。
   `test_one_failing_jd_does_not_stop_the_others` 立刻暴露:断言读到
   `stage=failed` 但 `error=None`。根因不是 bug 而是**时序窗口**——
   `pipeline.api` 在抛出前先调 `on_stage(jd_id,"failed")`(error 为空),
   runner 随后才补写 `error=str(exc)`。
   仅靠「所有 stage 都是终态」判完成会落进这个窗口,故引入 `wait_idle`:
   以「submit 即记账、worker 写完才销账」为准,等的是**worker 真的没事干了**。
   这不是纯测试脚手架——它也是将来加优雅关闭钩子的接口。

2. **直接断言并发度,而非只比时间区间。**
   HTTP 走查里出现过 `A=advising B=parsing` 这样一行,看似重叠;
   实为我的轮询脚本**分两次 HTTP 读 A 和 B**(相隔约 100ms),期间 A 结束、B 启动,
   属于测量假象而非并发。为免以推断代替证据,新增
   `test_never_more_than_one_jd_in_flight`:在 fake 分析函数**内部**用锁计数,
   断言峰值并发 `== 1`。这是方案 A 最核心的保证,值得被直接测量。

3. **worker 捕获 task 级异常后继续存活。**
   手册只要求「单 JD 异常继续下一个」。但若异常发生在 JD 循环之外
   (如 `get_inputs` 之后的意外),worker 线程会直接死掉,**后续所有 task 永久卡在 queued**
   且毫无提示。故 worker 循环外层再包一层兜底并记日志。

4. **`_enter()` 在 `put()` 之前调用。** 否则存在「已入队但尚未记账」的瞬间,
   `wait_idle` 会误判为空闲并提前返回。

### 未决问题

- 真实样本待补项依旧(P2/P5 各项),详见最终验收清单。
- 可视化浏览器走查待用户过目(本会话无 wmux session,已用真实 HTTP 全流程替代)。

---
---

# 最终 halt report:附录一完整验收检查清单

7 个 phase 全部完成,7 个 commit(`P1`…`P7`)。以下逐项对照附录一执行。

图例:**✅ 通过** / **⚠️ 待补**(缺真实样本或需人工过目)/ ❌ 失败(无)

## 架构铁律验证(grep / 静态检查)

| # | 检查 | 结果 |
|---|---|---|
| 1 | `grep -n "chat" pipeline/nodes/{scorer,coverage,check_hard,review}.py` | ✅ 无输出 |
| 2 | `grep -rn "ollama\|11434" backend/ pipeline/ --include="*.py" \| grep -v llm_client.py` | ✅ 无输出 |
| 3 | `grep -rn "from pipeline" backend/ \| grep -v "pipeline.api\|pipeline import api"` | ✅ 无输出 |
| 4 | `grep -rn "THRESHOLD\|0.55\|0.60" frontend/src/` | ✅ 无输出 |
| 5 | `grep -n "sha256" pipeline/tools/cache.py` | ✅ 3 行输出 |

## 功能验证

| 检查 | 结果 |
|---|---|
| `pytest -m "not live"` 与 `-m live` 全通过,总数 ≥ 20 | ✅ **194 passed** + **8 live passed / 5 skipped**,共 **202 项**,远超 20 |
| 打分确定性:同输入两次 `total_score ==` | ✅ 见下方「确定性口径」说明 |
| 证据回填:每条 evidence 可在 parsed 原文找到;伪造编号降级 | ✅ 单测 + **实测 64 条真实 evidence 全部逐字匹配 parsed 原文,0 失配** |
| 结论锁定:mock 反向 LLM,报告 verdict 仍按分数 | ✅ `test_verdict_lock.py` 5 项;**实测 52 条 related 与 item_scores 零分歧** |
| 并行隔离:单 advise 分支失败,其余正常出报告 | ✅ `test_fanout_isolation.py` 5 项 |
| review 精准:仅违规分支重发;永不合格恰 2 轮 `review_passed=false` | ✅ `test_review_loop.py` 6 项(含逐分支 chat 计数断言) |
| coverage:过载/空缺/冗余判定正确;项目挖掘出 MiningHint 且进 overall 建议 | ✅ `test_coverage.py` 13 项;**真实数据实测** `R6(Rust)↔P1(Ferris)`,`matched_keywords=['rust']` |
| 缓存:同任务第 2 个 JD 不再调 parse_resume;重复文本 embed 只算一次 | ✅ 单测 + **实测 4 个多 JD task 各只有 1 份 resume 解析产物**;embedding 缓存 28 条、key 全为 sha256、维度全 1024 |
| 上传四类超限 422 且不建任务;文件名清洗防穿越 | ✅ `test_upload_limits.py` 15 项(四类超限 + 类型 + 空值 + 4 种穿越文件名) |
| 端到端(真实):上传 → 进度点亮 → 总览降序 → 详情两层意见 + 硬性核对表 | ✅ 真实 Ollama 全流程走通(详见下)|
| `npm run build` 零错误;8000 单端口全流程可走 | ✅ 全新构建零错误;`/`、`/task/:id`、`/report/:id`、`/report/:id/jd/:jdId`、`/assets/*` 全 200 |

## 方案 A 追加验收

| 检查 | 结果 |
|---|---|
| submit 立即返回(<100ms) | ✅ 单测 `< 0.1s`;真实 HTTP POST 往返 **0.22 秒**(P6 桩为 ~19 秒) |
| 3 JD 严格串行(时间戳不重叠) | ✅ `test_sequential` 断言 `start[i+1] >= end[i]`;并新增 **`test_never_more_than_one_jd_in_flight` 直接断言峰值并发 == 1** |
| 两 task FIFO | ✅ `test_two_tasks_fifo`;真实 HTTP 双 task 实测 A 跑完 B 才起 |
| 单 JD 失败不影响同 task 其余 JD | ✅ `test_failure_isolation`(JD2 failed 含 error,JD1/JD3 done) |

## 依赖准备(Get 阶段)

| 检查 | 结果 |
|---|---|
| `pip install fastapi uvicorn langgraph pydantic pypdf pytest httpx python-multipart` | ✅ 全部就位(装在仓库内 `.venv/`) |
| `npm install`(react-router-dom、tailwindcss 就位) | ✅ Tailwind v4 + react-router-dom 7 + Vite 8 + React 19 |
| `ollama pull qwen2.5:14b` / `bge-m3`,`ollama list` 可见 | ✅ 两者均可见 |
| 真实简历 PDF、≥2 段真实 JD、1 份项目介绍就位 | ⚠️ **待补**(见「未决问题」) |

## 安全检查

| 检查 | 结果 |
|---|---|
| 产物目录在 `.gitignore` 且 `git status` 不显示 | ✅ `backend/data`、`backend/output`、`pipeline/.cache`、`node_modules`、`dist`、`.venv` 全部命中;`git status` 干净;`git ls-files` 中**零运行时产物** |
| 上传文件名清洗生效(`../` 被拒或被清洗) | ✅ 4 种穿越形态(`../../../etc/passwd.pdf`、`..\..\windows\...`、绝对路径、`....//`)全部无 `/`、`\`、无前导点;并额外断言落盘路径确实在 task 目录内 |
| 无凭证类文件被追踪 | ✅ 无匹配;`samples/` 仅追踪 `README.md`(真实简历属个人数据,整体 gitignore) |

## 数据验证

| 检查 | 结果 |
|---|---|
| bullet 去空白保真抽查 5 条 | ✅ **机制已验证**(真实 pypdf + 真实 qwen2.5:14b,抽查 5 条全部逐字保真);⚠️ **真实简历样本待补** |
| weight 只有 hard/nice;keywords ≥ 2 | ✅ 真实 LLM 跑 2 段 JD,共 9 条要求:weight 全在 `{hard,nice}`,keywords 全 ≥2 |
| `parsed/` 与 `reports/` 均可 Pydantic 反序列化 | ✅ **19 份 parsed + 12 份 report 全部反序列化成功,0 失败** |
| 项目介绍缺省时 mining 跳过、报告无 P* 引用 | ✅ `test_synthetic_e2e_without_projects_produces_no_project_references`(@live)通过 |

---

## 确定性口径说明(重要,请过目)

实测发现:**同一段 JD 文本在不同 task 下,端到端 `total_score` 会变**
(如 Senior Backend Engineer 六次跑出 66.453967 ×5 与 58.0464 ×1)。这**不是** scorer 的缺陷,
定位如下:

- **确定性层(机制 A/B — scorer / coverage / check_hard)**:给定相同 bullets 与 requirements,
  连跑 3 次 `total_score` 与 `item_scores`/`coverage`/`hard_checklist` **逐字段完全相同**
  (实测 58.0464 ×3),单测 `test_two_runs_are_identical` 亦断言此点。**✅ 达标**
- **变异来自其上游的两个 LLM 步骤**:`parse_resume` 与 `parse_jd`。同一份 PDF 在不同 task 下
  可能被切成略有差异的 bullet 集合(解析缓存是 **per-task** 的),同一段 JD 也可能被抽出
  不同的要求集合。分数随输入变化,是**输入变了**,不是同输入给了两个答案。

手册的「打分确定性」属于机制 A 的性质,按上述口径**达标**。若希望端到端也完全可复现,
可把 `parse_jd` 也纳入内容寻址缓存(现有 `parse_store` 直接支持,改 3 行);
本次**未擅自加入**,因为手册第 5 条明确只点名 `parse_resume` / `parse_projects` 走缓存。

---

## 本次执行中发现并修复的 3 个实质缺陷

均为**跑真实数据/真实链路时暴露**,不是测试写出来的:

1. **未展示却被引用的证据(P5)** —— 项目挖掘为空时 `advise_overall` 从未见过任何项目,
   却在 refs 里写 `P1`/`P2`;因编号确实存在而通过 review、并被回填成**真实文本**,
   产出「看起来有出处、实则模型没看过」的证据。已改为:两个 advise prompt 都**列出且只列出
   该分支被展示过的可引用编号**,示例编号也改为动态取值。修复后复跑,引用回到真实展示过的 B1/B2。
2. **硬性要求假阳性(P6)** —— JD 抽出缩写关键词 `dl`/`rs`,子串匹配命中
   `han**dl**ing`、`quarte**rs**`,报告把 deep learning 与 recommendation systems 判为「满足」。
   已改为**锚定词首的子串匹配**(仍保留 `postgres`→`PostgreSQL` 的前缀能力)。
   同一份 JD 的硬性满足从**假的 2/4 变为真的 0/4**。
3. **失败态竞态(P7)** —— `pipeline.api` 先报 `failed`(无 error)、runner 再补 error,
   中间窗口会被读到「失败但没有原因」。已加 `wait_idle()` 以 worker 真实空闲为准。

另修掉一个隐患:`main.py` 里 `try/except ImportError: pass` 会让路由导入失败时
**静默只剩 `/health`**、所有 `/api/*` 被 SPA 兜底吞成 405,已改为导入失败即启动失败。

---

## 未决问题(交付时需要你补齐或过目)

1. **真实样本待补** —— 把以下文件放进 `samples/` 后重跑 `pytest -m live`,**无需改任何代码**:
   `resume.pdf`(文字版)、`jd_1.txt`、`jd_2.txt`、`projects.md`。
   目前 5 条 `@live` 用例以「skip + 打印缺失原因」处理,**未造任何假数据**:
   - `test_parse_resume.py::test_text_fidelity`(真实简历抽 5 条保真)
   - `test_parse_jd.py::test_three_consecutive_runs_are_all_legal`
   - `test_parse_projects.py::test_real_project_doc_parses`
   - `test_e2e_live.py::test_real_e2e_single_jd`
   - `test_e2e_live.py::test_real_e2e_two_jds_reuse_one_resume_parse`

   这些机制均已用**公开标注为虚构**的合成输入在真实 Ollama 上验证通过,
   待补的是「用你的真实简历再确认一遍」。

2. **可视化浏览器走查待你过目** —— 全局约定用 `wmux browser` 让你实时观看,
   但本次是非交互会话且未接入 wmux session(PATH 上的 `wmux` 是 Electron 主程序,
   无 `WMUX_*` 环境变量),故改用**真实 HTTP 全流程走查**替代,并逐条验证了 SPA 各路由 200。
   像素级外观仍建议你启动后自行过目一遍。

## 如何启动

```powershell
# 后端(单端口 8000,已托管前端构建产物)
.venv\Scripts\python.exe -m uvicorn backend.app.main:app --port 8000
# 浏览器打开 http://localhost:8000

# 前端开发模式(可选,5173 代理到 8000)
cd frontend; npm run dev
```

---
---

# P7(重做):runner 正式实现(方案 B:线程池并行 fan-out)

**commit:** `P7: scheme B parallel runner`
**取代:** 上文「P7:runner 正式实现(方案 A:后台线程排队)」一节。方案 A 的实现与测试已被替换,该节保留作为历史记录。

## 改动文件

**A. P7 本体(你最初授权的范围内)**

| 文件 | 动作 | 说明 |
|---|---|---|
| `backend/app/runner.py` | **整体替换** | 方案 B 实现 |
| `backend/app/constants.py` | **加 4 行** | 手册指定的 `PARALLEL_N = 2`(+3 行注释) |
| `tests_backend/test_runner_b.py` | **新增** | 12 项 |
| `tests_backend/test_runner_a.py` | **删除** | ⚠️ 见「决策说明 1:单列」 |

**B. 并发缺陷修复(你二次授权后追加,详见下文「阻断级发现」)**

| 文件 | 动作 | 说明 |
|---|---|---|
| `pipeline/tools/parse_store.py` | **加锁改造** | 按你选定的「加锁(彻底)」方案 |
| `pipeline/nodes/parse_resume.py` | 改走 `get_or_create` | 解析逻辑挪进闭包,prompt/校验零改动 |
| `pipeline/nodes/parse_projects.py` | 同上 | |
| `tests_pipeline/test_parse_store_concurrency.py` | **新增** | 5 项 |

`backend/app/task_store.py` **一行未改**(方案 C 才允许改造它;方案 B 的前提是复用 P6 已有的
Lock,本次确认够用)。`frontend/` 全部文件、`pipeline/` 其余文件:**零改动**。

## 完成项

- `backend/app/runner.py` 整体替换,**`submit(task_id)` 签名不变**(冻结边界):
  - 模块级 `ThreadPoolExecutor(max_workers=PARALLEL_N, thread_name_prefix=...)`,
    `PARALLEL_N` 从 `backend/app/constants.py` 读取(未硬编码,有测试钉住)。
  - `submit`:读该任务全部 JD → **先按批记账**(`_enter(len(jobs))`)→ 逐个
    `executor.submit(_run_jd, ...)` → **立即返回**,不等待任何分析。
  - `_run_jd`:每 JD 一个独立调用,所有输入**经参数传入**(无闭包捕获的共享变量);
    调 `pipeline.api.run_analysis`,`on_stage` = 绑定 task_id 后写 `task_store.set_stage`;
    异常 → `set_stage(failed, error=str(e))`,**不外抛**(不污染池、不影响兄弟 JD)。
  - 记账用 `add_done_callback(_settle)` 而非在任务体内 `finally`,这样**被取消的 JD 也会销账**。
  - `wait_idle(timeout)` / `inflight()` / `reset()`:P6 已验收的 `tests_backend/conftest.py`
    与 `test_api_flow.py` 依赖 `wait_idle` 与 `reset`,故签名保留(见「决策说明 2」)。
- 行为约束全部落地:同时在跑 JD ≤ `PARALLEL_N`;**跨 task 共享同一池**(有测试);
  进度写入**全部经 `task_store`**(唯一写入点未变)。

## 测试结果

| 命令 | 结果 |
|---|---|
| `pytest tests_backend/test_runner_b.py` | **12 passed**(连跑 5 次全绿,零抖动) |
| `pytest tests_pipeline/test_parse_store_concurrency.py` | **5 passed** |
| `pytest -m "not live"`(**最终交付态**) | **200 passed, 13 deselected**(连跑 6 次全绿,零抖动) |
| `pytest -m live` | **未跑**(无真实样本 + 未验证 Ollama 在线),见「未决问题 2」 |

数目对账:方案 A 基线 194 → 仅 P7 本体时 **195**(194 − 11 个 `test_runner_a.py`
+ 12 个 `test_runner_b.py`)→ 加并发修复后 **200**(+5 个 `test_parse_store_concurrency.py`)。
两个阶段各自都跑过 6 次全绿。

`tests_backend/test_runner_b.py` 全 12 项:

| 用例 | 断言 |
|---|---|
| `test_immediate_return` | submit < 100ms,且确实收下了 3 个 JD(不是靠丢活儿变快) |
| `test_parallel_cap` | 4 JD → 峰值并发 `== PARALLEL_N == 2` 且 `> 1` |
| `test_no_race_on_store` | 4 JD × 10 次 stage 写入 = 40 次全部到账、每 JD 内部顺序不乱、终态全 done |
| `test_failure_isolation` | 4 JD 中 jd2 抛错 → jd2=failed 含原文,其余 3 个 done 且 error 为 None |
| `test_completion_unordered` | 完成顺序 ≠ 提交顺序,4 份报告齐全,总览按分数排序 |
| `test_the_pool_is_shared_across_tasks` | 两个 task 并发 → 峰值仍 == 2(上限是全局的,不是每 task 的) |
| `test_workers_run_off_the_calling_thread` | 分析不在调用线程执行,线程名带 `WORKER_PREFIX` |
| `test_unknown_task_is_skipped_without_queueing_anything` | 无 inputs 的 task 被跳过且不留记账 |
| `test_wait_idle_returns_only_after_the_error_is_recorded` | 失败态竞态窗口(P7 方案 A 已修的坑)在方案 B 下同样不复现 |
| `test_inflight_is_claimed_before_submit_returns` | 3 JD 全部在 submit 返回前记账;`wait_idle(0.05)` 不误报空闲 |
| `test_reset_drops_the_backlog_and_keeps_the_pool_usable` | reset 取消未启动的积压且销账干净,池仍可服务 |
| `test_parallel_n_is_the_documented_value` | `PARALLEL_N == 2 == runner.MAX_PARALLEL == 池的 _max_workers` |

**变异测试(证明用例有牙,不是摆设)** —— 两次故意改坏再复原:

| 变异 | 结果 |
|---|---|
| `PARALLEL_N = 1`(退化成串行) | **4 failed**:`test_parallel_cap`、`test_no_race_on_store`、`test_completion_unordered`、`test_parallel_n_is_the_documented_value` |
| 池宽度改成 `PARALLEL_N * 2`(上限失效) | **3 failed**:`test_parallel_cap`、`test_the_pool_is_shared_across_tasks`、`test_parallel_n_is_the_documented_value` |

两次变异均已复原并复验(`PARALLEL_N = 2`、`max_workers=MAX_PARALLEL`),复原后 195 passed。

## 附录一「方案 B 追加验收」逐项

实测数据(独立测量脚本,mock pipeline,非复述测试断言):

| 检查项 | 结果 |
|---|---|
| submit 立即返回(<100ms) | ✅ 10 JD × 10 次:**max 1.07ms**,median 0.06ms(限 100ms) |
| 并发峰值 == PARALLEL_N | ✅ 8 JD 提交 → **峰值 2**,`PARALLEL_N=2`(barrier 强制到顶,非靠 sleep 碰运气) |
| task_store 并发写无丢失 | ✅ 6 JD × 16 次写 = **96/96 到账**,每 JD 内部顺序完整,终态全 done |
| 完成顺序乱序时报告与排序仍正确 | ✅ 提交 `[jd1,jd2,jd3,jd4]` → 完成 `[jd2,jd3,jd4,jd1]`;4 份报告齐全;总览按分数 `[jd1,jd4,jd3,jd2]` |

## 铁律复验(P7 可能碰到的)

| 铁律 | 命令 | 结果 |
|---|---|---|
| 1 确定性节点零 chat | `grep -n "chat" scorer/coverage/check_hard/review` | ✅ 无输出 |
| 4 LLM 单入口 | `grep -rn "ollama\|11434" backend/ pipeline/ --include="*.py" \| grep -v llm_client.py` | ✅ 无输出 |
| 5 backend 零分析 | `grep -rn "from pipeline" backend/ \| grep -v "pipeline.api\|pipeline import api"` | ✅ 无输出(runner 用 `from pipeline import api as pipeline_api`) |
| 6 前端零业务常量 | `grep -rn "THRESHOLD\|0.55\|0.60" frontend/src/` | ✅ 无输出 |
| 9 缓存内容寻址 | `grep -n "sha256" pipeline/tools/cache.py` | ✅ 有输出 |

## ⛔ 阻断级发现:方案 B 会让多 JD 任务真实丢 JD(根因在 P2 文件,未修)

**这是本 phase 最重要的产出。手册 P7 的 5 项测试全部 mock 掉 `run_analysis`,
因此永远发现不了它;附录一「方案 B 追加验收」4 项也发现不了。**

用**真实 pipeline**(只 fake `llm_client.chat/embed`)跑一个 2-JD 任务过真实 runner,6 次实测:

| 观测 | 6 次结果 |
|---|---|
| 简历解析 LLM 调用次数 | **2 次 / 6 次全部如此**(应为 1 次) |
| 有 JD 硬失败 | **3 次 / 6 次(50%)**,`PermissionError [WinError 32]` 或 `[Errno 13]` |

失败原文(节选):

```
File "pipeline\tools\parse_store.py", line 36, in save_parsed
    tmp.replace(path)
PermissionError: [WinError 32] The process cannot access the file because it is
being used by another process: '...\parsed\resume_d11fbeecb909.json.tmp'
During task with name 'parse_resume'
  jd1: stage=failed  jd2: stage=done
```

**根因**(`pipeline/tools/parse_store.py:30-37`,P2 文件):

1. `parse_resume` 是「先 `load_parsed` 查、miss 则调 LLM、再 `save_parsed` 写」的
   **无锁 check-then-act**。方案 A 串行,第 2 个 JD 必然读到第 1 个写好的缓存;
   方案 B 两个 JD **同时启动、同时 miss**,于是各解析一遍。
2. 更糟:`save_parsed` 的临时文件名是 `{kind}_{key[:12]}.json.tmp`,**不含线程/进程标识**。
   同一任务同一简历 → 两个线程写**同一个 `.tmp` 路径**,随后各自 `os.replace`。
   Windows 上对方句柄未关时 `os.replace` 直接抛 `PermissionError` → 该 JD 整体失败。

**连带后果:一条已验收的附录一验收项在方案 B 下运行时不再成立** ——
「缓存:同任务第 2 个 JD 不再调 parse_resume(计数 0)」。
`tests_pipeline/test_parse_store.py` 仍然通过,因为它**串行**调用;
方案 B 的并发使该性质在真实运行时 100% 失效(6/6)。这是方案本身的代价,不是实现瑕疵。

### ✅ 已修复(你选了「加锁(彻底)」,并因此授权改动 P2 文件)

发现时你的原始约束禁止改 P2,故我先只报告并给了三个修法;你选定第 2 个方案(加锁),
授权后实施如下 —— **这三个文件的改动是你二次授权的结果,不在最初的「两文件」范围内**:

| 文件 | 改动 |
|---|---|
| `pipeline/tools/parse_store.py` | 新增 `{task_id}/{kind}/{key}` 粒度的 `RLock` + `get_or_create()`;`save_parsed` 也纳入同一把锁并改用唯一 tmp 名 |
| `pipeline/nodes/parse_resume.py` | check-then-act 改走 `get_or_create(...)`(解析逻辑挪进闭包,未改任何 prompt/校验) |
| `pipeline/nodes/parse_projects.py` | 同上 |
| `tests_pipeline/test_parse_store_concurrency.py` | **新增** 5 项并发回归测试 |

**实施中的意外发现(值得记一笔):当初推荐的「1 行修法」其实不够。**
把 tmp 名改唯一后,`test_concurrent_writers_do_not_collide_on_a_temp_file` 仍然红:
Windows 上**两个 `os.replace` 指向同一个目标文件**时,即使源文件各不相同也会
`PermissionError`。所以锁必须**同时**覆盖 `save_parsed` 本身,不能只覆盖 check-then-act。
`get_or_create` 会在持锁状态下调 `save_parsed`,故锁用 `RLock` 而非 `Lock`。
—— 这正是「先写测试再宣布修好」的价值:1 行修法当时看着够,实测不够。

**修复后实测(同一探针,8 次):**

| 观测 | 修复前(6 次) | 修复后(8 次) |
|---|---|---|
| 简历解析 LLM 调用次数 | 2 次(6/6 全错) | **1 次(8/8 全对)** |
| 有 JD 硬失败 | 3/6(50%) | **0/8** |

**变异测试(证明新测试有牙):** 把两处 `with _entry_lock(...)` 都摘掉 →
`test_compute_runs_once_when_every_caller_misses_together` 与
`test_concurrent_writers_do_not_collide_on_a_temp_file` **双双失败**(后者原样复现
`PermissionError`);锁装回 → 5 项全绿。

新增 `tests_pipeline/test_parse_store_concurrency.py` 5 项:

| 用例 | 断言 |
|---|---|
| `test_compute_runs_once_when_every_caller_misses_together` | 4 线程同时 miss → `compute` **只跑 1 次**,4 个返回值一致 |
| `test_concurrent_writers_do_not_collide_on_a_temp_file` | 8 线程同时 `save_parsed` 同一产物 → 无一失败,内容有效,无 `.tmp` 残留 |
| `test_different_artifacts_do_not_block_each_other` | 锁是按产物分的,不是全局的:4 个不同产物峰值并发 == 4 |
| `test_a_failing_compute_stores_nothing_and_lets_the_next_caller_retry` | 失败不落盘、不被缓存成结果,下次重试 |
| `test_a_hit_never_calls_compute` | 命中缓存时 `compute` 一次都不调(钉住「零 LLM 调用」) |

**副作用说明(可接受,但你应知道):**
1. 同任务多 JD 同时启动时,后到的 JD 会在解析锁上**等待**首个 JD 解析完(数秒),
   然后直接读缓存。这正是「只解析一次」的应有代价,总耗时优于解析两遍。
2. `_locks` 字典按 `(task_id, kind, key)` 累积,进程内不回收。单人本地场景每条仅几十字节,
   量级可忽略;若将来改多用户长驻服务,这里需要加淘汰。

## 决策说明

1. **单列:第三个被动到的文件 —— 删除 `tests_backend/test_runner_a.py`。**
   该文件是**方案 A 的 P7 测试**(非 P1–P6 验收资产),其核心断言与方案 B 直接互斥:
   `test_sequential`(区间不重叠)、`test_never_more_than_one_jd_in_flight`(`peak == 1`)、
   `test_two_tasks_fifo`(跨 task 严格 FIFO)。保留则全量回归必红。
   按「P7 是三方案唯一分叉点」的定位,它随实现一起被 `test_runner_b.py` 取代。
   其中仍然有意义的 4 项(立即返回 / 失败隔离 / 未知 task 跳过 / `wait_idle` 时序)
   **已逐项迁移进 `test_runner_b.py`**,未丢覆盖。

2. **保留 `wait_idle()` 与 `reset()`,新增 `inflight()`。**
   手册方案 B 的 prompt 没提这两个函数,但 **P6 已验收的 `tests_backend/conftest.py`
   (第 19/22/23 行)与 `test_api_flow.py`(第 68 行)直接调用它们**。
   既然不许改这两个文件,runner 就必须继续提供 —— 这是前序冻结接口,不是我的新增偏好。
   `reset()` 语义随实现变化:方案 A 是「清空队列」,方案 B 是
   「取消尚未启动的积压」(已在跑的无法中断,`run_analysis` 是同步调用),docstring 已写明。

3. **关于「不引入任何其他共享可变状态」的张力(手册行为约束 2)。**
   我保留了 `_inflight` / `_idle` / `_pending` 三个模块级变量,与该条字面表述有张力,理由:
   - 手册该条的靶子是**分析状态**(「闭包内变量各自独立」),这一点我严格做到了:
     `_run_jd` 的全部输入经参数传入,worker 之间不共享任何 JD 数据;
     进度写入 100% 经 `task_store`,无第二写入点。
   - 这三个变量是 **runner 自己的记账**(有没有活儿在跑),由独立的 `_state_lock` 保护,
     且是决策 2 里那个冻结接口 `wait_idle` 的唯一可能实现基础。
   若你认为应严格照字面执行,唯一出路是改 P6 的 conftest 与 flow 测试 —— 需你授权。

4. **按批记账,而非逐个记账。** `_enter(len(jobs))` 一次性 claim 整批,再逐个入池。
   否则存在这个窗口:jd1 秒完 → 记账归零 → `wait_idle` 误报空闲 → 而 jd2/jd3 还没交到池里。
   方案 A 同类问题的解法是「`_enter()` 在 `put()` 之前」,方案 B 因为一次 submit 派发 N 个活儿,
   必须整批 claim。`test_inflight_is_claimed_before_submit_returns` 钉住此行为。

5. **进程退出语义与方案 A 不同,已在模块 docstring 写明。**
   方案 A 的 worker 是 daemon 线程,进程退出不等队列。
   `ThreadPoolExecutor` 的线程**不是** daemon(CPython 3.9+ 用
   `threading._register_atexit` 在解释器退出时 join),因此 **Ctrl+C 会等在跑的 JD 结束**
   (最长 ≈ 一个 JD 的分析时间);积压部分不等(`reset()` 可取消)。
   我没有为了对齐方案 A 去 hack 池的线程属性:手册未要求,附录一未验收,
   而 hack 私有属性的代价大于收益。**但这是一个真实的交互体验差异,你应知道。**

6. **`test_parallel_cap` 用 barrier 而非 sleep 测并发。**
   「两个 sleep 恰好重叠」是概率断言,CI 抖动或单核机器上会假绿/假红。
   改成 `threading.Barrier(PARALLEL_N)`:前 `PARALLEL_N` 个到达者互相等到齐,
   峰值被**强制**顶到上限。池若被串行化,barrier 超时(5s)→ `broken=True` +
   `peak==1` → 明确失败而**不是挂死**。连跑 5 次零抖动即此设计的结果。

## 未决问题

1. **真实浏览器演练未执行。** 手册 Phase 7 完成条件含「3 JD 观察两个同时『分析中』」,
   但你本次的验收范围明确列的是「test_runner_b.py + 全量 not live + 附录一方案 B 追加验收」三项,
   浏览器演练不在其中,故未做;它另需真实 Ollama 在线。
   并发缺陷已修,现在演练应能看到两个 JD 同时点亮且不丢 JD —— 建议你亲自过目一遍确认。
2. **真实样本待补项依旧**(P2/P5 的 5 条 `@live` 用例仍 skip),继承自前序,本 phase 未触碰。
   注意:`pytest -m live` 本次**未跑**(无真实样本 + 未验证 Ollama 在线),
   而我改动了 `parse_resume` / `parse_projects` 的缓存路径,虽然 not-live 全绿,
   **补上样本后建议先跑一次 `-m live` 复验**。
3. **`_locks` 字典不回收**(见上「副作用说明 2」),单人本地无影响。

## ⚠️ git:原有历史不存在,已按你的选择重建为两个提交

**发现:** 开工时 `c:\Code\Important\resume reviewer\vb` **不是 git 仓库** —— 本目录及所有
父目录均无 `.git`(`git status` → `fatal: not a git repository`)。本文档上文声称存在
`P1`…`P7` 共 7 个 commit,**但该历史在磁盘上不存在**。我没有擅自 `git init`,
而是就此向你提问;你选择了「两个提交」。

**已执行:**

```
7954f46  P7: scheme B parallel runner
88454d1  P1-P6 + P7 (方案 A): ResumeInsight baseline
```

- `88454d1` 是**重建的方案 A 基线**(P1–P6 + 方案 A runner),用来给 P7 一个可 review 的 diff。
  重建方式是把方案 B 的全部改动逐一还原,并以 **`pytest -m "not live"` = 194 passed**
  (与方案 A 原始基线数字一致)作为还原忠实度的校验。
  提交信息中**明确写明**这是重建的快照,不冒充原本那段 per-phase 历史。
- `7954f46` 即本次交付,含 9 个文件的改动,`git status` 干净。

**两点如实说明:**

1. 中途我曾把并发修复的三个 pipeline 文件误留在基线提交里(数字仍是 194,测试发现不了),
   自查 diff 时发现并 `--amend` 修正,现基线确为**修复前**状态(已用探针复验:
   基线是串行 runner + 无锁 parse_store,两者自洽、不触发缺陷)。
2. 仓库仅有这两个提交,`P1`…`P6` 的独立提交**无法真实重建**。
   若你在别处找到了原始 `.git`,建议以那份为准,本仓库的两个提交可丢弃重来。
