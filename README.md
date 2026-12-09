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

`npm test` 运行原生 Python 单测和独立 Chrome/Edge 进程。可用 `ORIGIN_CHROME` 指定浏览器可执行文件，用 `ORIGIN_BROWSER_REPORT` 指定时序和资源明细 JSON 文件，用 `ORIGIN_STAGE` 让浏览器测试启动独立的构建目录。浏览器探针使用临时本地数据库及独立浏览器配置目录。

## 样本操作

1. 在「构建档案」打开冬季主构建的展厅地图。跟踪地图、调色及展品名称块。展开块或点击源文件可看责任、修订、导出和反向消费关系。
2. 将主构建地图选入工作篮。放行后点击「合入发布包」，在「发布留档」下载 ZIP。加入主构建语音导览再生成一版，查看两版差异。展品名称只收录一次，同时保留两条消费关系。
3. 工作篮中改选「冬季构建 · 缺修订证据」的地图，保存预检后会显示调色输入修订不符。主馆和附馆地图同时收录会出现同路径冲突。
4. 点击源文件的「查此修订」可找到已经封包的实际使用。目标发布切换为春季后可处理独立的大厅自助台。

`samples/inputs` 是可维护的原始小模块。用 `py -3.12 -B scripts/make_samples.py` 重建三类证据和产物，原始及输出样本均随基线提供。应用安装清单只指向这些合成构建。

## 入口与持久化

- `service.httpd` 提供回环 UI 与 JSON API。读档从 `/api/library`、`/api/build`、`/api/trace`、`/api/chunk` 和 `/api/source` 进入。
- 工作篮使用 `/api/basket`。选择保存时携带当前修订，封包通过 `/api/seal` 绑定同一修订及预检指纹。已成功的同一批准可幂等重试。
- `/api/history`、`/api/receipt`、`/api/package`、`/api/usage` 和 `/api/compare` 读取实际留档。`/api/audit` 核对包体、回执与成员索引，`/api/footprint` 区分入口的独占和共享输出，`/api/reconcile` 将已封存来源与现场构建进行只读复查。ZIP 中的 `origin.json` 记录合同、构建指纹和每个输出的责任来源。

项目代码及本仓编写的合成样本采用 [MIT 许可](LICENSE)。
