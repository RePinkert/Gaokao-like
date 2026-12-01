# Gaokao-like 项目约定

## 自带硬约束

本项目已独立于苗圃，以下规则由 `scripts/check.py` 与 `hooks/pre-commit` 强制：

- 代码零注释（PowerShell 的 `#Requires` 等可执行指令除外）。
- 文档只有顶层 `README.md`（≤ 6 KB）与 `AGENTS.md`（≤ 4 KB），脚本生成的产物不算文档。
- 静态检查 `scripts/check.py` 与测试由 `hooks/pre-commit` 强制，红了不许提交（`core.hooksPath=hooks`）。
- 源码 / 一次性脚本 / 生成产物三分；产物、日志、缓存由 `.gitignore` 挡住。
- 凭据只进 `.secrets/`（不进版本库），源码里只有 `.example` 模板。
- 提交信息遵循 Conventional Commits v1.0.0：英文祈使句、主题行 ≤ 72 字符、一个 commit 一件事。

本项目特有：

- **公共仓库不含试卷**：本仓库只有引擎、校验器、测试与 `samples/` 示例模板。任何真实试卷、考生提交、判分产物只能存在于 `.workspace/`（整个目录被 `.gitignore` 挡掉；`GAOKAO_WORKSPACE` 可以指到仓库外的目录）。`.workspace/` 未进 `.gitignore`、或 `exams/`、`artifacts/`、`submissions/`、`.gaokao-workspace.json` 出现在 git 跟踪列表里就是违规，由 `python scripts/workspace.py leak-guard`（pre-commit 强制执行）拦截。
- **单一读写入口**：代码只能通过 `src/workspace.py` 解析路径（`resolve_workspace` / `exams_dir` / `artifacts_dir` / `temp_dir`），不得自行拼 `Path(__file__).parents[2] / "exams"` 或写 `%TEMP%`。工作区内部同样如此，保证同一份代码在哪里都能跑。
- **升级单向**：`workspace.py init` 只把源码镜像进工作区一次；之后是否同步由用户显式执行 `workspace.py refresh`。`refresh` 只覆盖 `MIRRORED` 列出的源码与文档，永不触碰 `exams/`、`artifacts/`、`submissions/`。
- **零网络**：所有脚本与测试不得发起任何网络请求；试卷内容只留在本机。
- **零 LLM 判分**：Part I–VII 全部走确定性判分（精确/归一化匹配、正则规则引擎、可执行单元测试、Lean 4 形式化校验）。不允许引入任何基于大模型的评分分支。
- **数据与 UI 解耦**：所有题目、答案、解析、知识点（`kp`）与语言学维度（`lexicon` / `morphosyntax` / `discourse` / `output`）一律存放在工作区的 `exams/*.json`，不得硬编码进 `src/web/ui.js` 或 `src/web/grader.js`。
- **同源判分引擎**：`src/web/grader.js` 同时供浏览器内联与 Node 自动化测试加载，保证网页判分与 pytest 的 golden-pass / negative-fail 行为一致。
- **Lean 4 防作弊不可绕过**：`src/graders/lean4.py` 与前端静态校验都必须先剥离注释，再拒绝 `sorry`、`admit`、`axiom`、`unsafe`、`implemented_by`、`extern` 并严格校验目标定理签名；调用 `lean` 编译器时还必须检查 `uses 'sorry'` 警告，并处理超时。
- **临时文件落在工作区内**：CLI 判分与测试产生的临时文件一律写入工作区的 `artifacts/` 下并及时清理；测试用 `GAOKAO_TEST_SCRATCH` 指向的独占目录，二者都不进版本库。
- **产物不进版本库**：工作区 `artifacts/` 下生成的 `*.html` 可由 `python scripts/build_exam.py` 随时重生成。
- **测试两种模式都要绿**：在仓库内（无工作区）跑 `pytest` 只验证引擎与工作区机制；在工作区内跑同一套 `pytest` 会自动改用真实试卷验证 golden-pass / negative-fail。改判分逻辑时两边都要跑。
