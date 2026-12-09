# ArtifactOrigin · 构建来源台

ArtifactOrigin 审查本仓自制、可再分发的展馆前端构建。它读取本地安装目录的 manifest、模块导出与源文件引用，按发布合同决定收录范围，并将结果封为含来源清单的 ZIP。样本模块作为构建字节核对，工作台不执行这些模块。

## Windows 本机

需要 CPython 3.12（可通过 Windows Python Launcher 的 `py -3.12` 调用）、Node.js 22.4 或以上、npm，以及 Chrome 或 Edge。运行时只使用 Python 标准库和浏览器原生模块。没有 npm 安装依赖，空依赖树锁在 `package-lock.json`。

```powershell
npm run build
npm test
py -3.12 -B -m service.httpd
```

访问 [http://127.0.0.1:8120](http://127.0.0.1:8120)。可通过 `--port` 指定端口、用 `--db` 指定 SQLite 库。默认将工作篮、版次及包体放在 `.local/editions.sqlite`。停止后用原命令可继续查看留档。构建命令生成独立的 `dist/artifact-origin`，切换到该目录后使用相同的 Python 启动命令。

`npm test` 运行原生 Python 单测、`tests/browser.mjs` 的经典合入流程 Chrome/Edge 探针，以及 `tests/browser-candidates.mjs` 的两份候选流程探针。两个浏览器探针都使用临时本地数据库及独立浏览器配置目录。可用 `ORIGIN_CHROME` 指定浏览器可执行文件，用 `ORIGIN_BROWSER_REPORT` 指定经典探针的时序和资源明细 JSON 文件，用 `ORIGIN_STAGE` 让浏览器测试启动独立的构建目录；候选探针可用 `ORIGIN_CANDIDATE_REPORT` 保存结果 JSON、用 `ORIGIN_CANDIDATE_SHOTS` 指定截图目录。在缺少沙箱权限的容器中，可把 `ORIGIN_CHROME` 指向加了 `--no-sandbox --disable-dev-shm-usage` 的 Chromium 包装脚本。

## 样本操作

1. 在「构建档案」打开冬季主构建的展厅地图。跟踪地图、调色及展品名称块。展开块或点击源文件可看责任、修订、导出和反向消费关系。
2. 将主构建地图选入工作篮。放行后点击「合入发布包」，在「发布留档」下载 ZIP。加入主构建语音导览再生成一版，查看两版差异。展品名称只收录一次，同时保留两条消费关系。
3. 工作篮中改选「冬季构建 · 缺修订证据」的地图，保存预检后会显示调色输入修订不符。主馆和附馆地图同时收录会出现同路径冲突。
4. 点击源文件的「查此修订」可找到已经封包的实际使用。目标发布切换为春季后可处理独立的大厅自助台。
5. 主馆同一次冬季发布为地图生成了两份独立候选构建。在「合入工作篮」顶部「一次提交两份候选」面板中，用主候选/备选候选两个下拉框各选一个地图入口并提交；系统对两份候选分别做独立闭环预检，绝不把两份候选的依赖拼成一个联合计划。页面按四种决议状态呈现：
   - **仅一份可独立通过（`one-ready`）**：例如主候选选 `winter-incomplete:map`（调色输入修订不符）、备选选 `winter-main:map`（证据齐全）。横幅给出「核准备选候选并封包」按钮；也可直接点通过的那张候选卡片。封包回执的 `selection` 只有该候选一个入口，ZIP 字节与单独规划该候选完全一致，缺失主候选的任何来源都不会进入包体；交换两份顺序时结论随可通过的那一份走。
   - **两份均通过但内容或来源不一致（`choice-required`）**：提交 `winter-cand-alpha:map`（候选甲，配色 `#5d7a52`，来源 `exhibit/candidates/alpha-*.mjs`，责任方 venue）与 `winter-cand-beta:map`（候选乙，配色 `#2f4573`，来源 `exhibit/candidates/beta-*.mjs`，责任方 visitor）。此时没有默认封包按钮；不带 `choice` 调用 `/api/seal` 返回 422 `choice-required`。发布人必须在其中一张卡片上点「核准此候选并独立封包」（或在 API 载荷中以 `choice` 指定 `primary`/`backup`、`0`/`1`、`candidate-0`、`build:entry` 或 `{build,entry}`），封包只来自择定的一份。
   - **两份各自缺少不同入口依赖（`none-ready`）**：`winter-cand-gap-palette:map` 的地图块声明需要 `palette` 但未安装调色块（`missing-chunk → palette`），`winter-cand-gap-labels:map` 对称地缺少 `labels`。两张卡片同时展示各自的阻断明细，封包按钮均禁用；默认封包返回 422 `none-ready`，不会把甲的调色块与乙的名称块跨候选拼接成可发布包。
   - **两份内容与来源一致（`equivalent`）**：`winter-cand-alpha-twin:map` 是候选甲的同字节、同来源副本（构建 id 与标题不同）。包体签名（成员摘要、字节与排序后的责任记录）一致时自动采用主候选，仍可在卡片上改选备选。

`samples/inputs` 是可维护的原始小模块。用 `py -3.12 -B scripts/make_samples.py` 重建 manifest/exports/sources 三类证据、产物以及全部样本构建（四个经典构建加五个 `winter-cand-*` 候选构建和 `samples/catalog.json` 目录），重复运行字节幂等。候选的可维护源模块在 `samples/inputs/candidates/`；原始及输出样本均随基线提供。应用安装清单只指向这些合成构建。

## 入口与持久化

- `service.httpd` 提供回环 UI 与 JSON API。读档从 `/api/library`、`/api/build`、`/api/trace`、`/api/chunk` 和 `/api/source` 进入。
- 工作篮使用 `/api/basket`。选择保存时携带当前修订，封包通过 `/api/seal` 绑定同一修订及预检指纹。已成功的同一批准可幂等重试。
- 一次提交两份候选时，`POST /api/basket` 载荷携带 `candidates: [{build, entry}, {build, entry}]`（恰好两个不同入口，顺序即主/备；也接受 `candidatePair`/`pair` 键、`mode:"candidates"` 加 `selection`，以及每行嵌套 `pick` 的记录）。响应在普通 `basket`/`plan` 之外包含 `candidates[]`（每份候选各自的单入口 `plan`、`findings`、`ready`）、`decision` 与 `review`（状态 `one-ready`/`choice-required`/`equivalent`/`none-ready`）。`GET /api/candidates` 与 `/api/basket` 同义，`POST /api/candidates`、`POST /api/candidate-seal` 是别名路由。候选封包仍走 `/api/seal`：载荷带所选候选自己的 `stamp` 和 `choice`；仅一份通过或缺省等价时可省略 `choice`，分歧对未择定返回 422 `choice-required`，两份均不可封包返回 422 `none-ready`，错误体附带 `review`/`decision`/`candidates`。候选工作篮保存在 `baskets.candidates` 列（SQLite `user_version` 2，旧库启动时自动加列迁移）；候选封包成功后工作篮折叠为所选的单一入口并递增修订，因此回执、下载、审计、足迹、对账与版本对比流程对候选封包完全沿用。
- `/api/history`、`/api/receipt`、`/api/package`、`/api/usage` 和 `/api/compare` 读取实际留档。`/api/audit` 核对包体、回执与成员索引，`/api/footprint` 区分入口的独占和共享输出，`/api/reconcile` 将已封存来源与现场构建进行只读复查。ZIP 中的 `origin.json` 记录合同、构建指纹和每个输出的责任来源。

项目代码及本仓编写的合成样本采用 [MIT 许可](LICENSE)。
