# Gaokao-like

将任意学习材料（自然语言、编程语言、数学/形式系统）按高考英语七大题型（听力替换为概念匹配/连线）构建为独立可运行的交互式网页试卷，配备零 LLM 的确定性自动判分（JS 单元测试、带防 `sorry`/签名校验的 Lean 4 验证器、自然语言规则引擎）与四维语言学诊断报告。

本仓库是**上游源码**：只有引擎、校验器、示例题库模板与测试，**不含任何真实试卷**。你的试卷全部落在仓库内的 `.workspace/`（已 gitignore，见下节）。

## 隔离机制

私有工作区固定在仓库内的 `.workspace/`，靠 `.gitignore` 与 `leak-guard` 与版本库隔离：

| | 仓库 `Gaokao-like/` | 工作区 `.workspace/` |
| --- | --- | --- |
| 内容 | `src/`、`scripts/`、`tests/`、`hooks/`、`samples/` | 镜像的同名源码 + `exams/`、`artifacts/`、`submissions/` |
| 版本控制 | git，可公开推送 | 整个目录被 `.gitignore` 挡掉，永不入库 |
| 试卷 | 永不出现 | 唯一存放位置 |
| 升级 | `git pull` | 不自动同步；显式 `refresh` 才覆盖源码，`exams/` 永不触碰 |

- **升级不影响你的试卷**：上游 `git pull` 或重新分发源码与用户的作品完全隔离，工作区里的 `exams/*.json` 不会被任何上游操作读到或改写。
- **不会暴露到云端**：本工具的任何一个命令都不发网络请求；试卷只落在本机 `.workspace/`。`leak-guard`（pre-commit 强制）会在 `.workspace/` 未被 gitignore、或任何 `exams/`、`artifacts/`、`submissions/`、`.gaokao-workspace.json` 被 `git` 跟踪时报红并拒绝提交。
- **解析顺序**：`GAOKAO_WORKSPACE` 环境变量 → 仓库内 `.workspace` → 旧位置 `<仓库父目录>/Gaokao-like-workspace`（仅当其中已有 `.gaokao-workspace.json`）。「已初始化」（有 marker）与「有试卷」（`exams/*.json`）是两件事：空工作区同样可以用 `path`、`status`、`refresh`，只是没有可构建的试卷。仓库内除 `.workspace` 以外的路径都会被 `init` 拒绝。

## 跑起来

第一次：不传参数即可建出仓库内的 `.workspace/`，并带上三份示例试卷：

```powershell
cd Gaokao-like
python scripts/workspace.py init --adopt-samples
```

想放到别处就加 `--path <dir>`（必须在仓库之外），再用 `GAOKAO_WORKSPACE` 指过去；想从零写卷就去掉 `--adopt-samples`，得到空 `exams/`。

看一眼当前生效的是哪个工作区：

```powershell
python scripts/workspace.py status
python scripts/workspace.py path
```

构建工作区里的全部试卷到 `<workspace>/artifacts/*.html`（浏览器直接打开即可答题与判分）：

```powershell
python scripts/build_exam.py
```

构建单份试卷：

```powershell
python scripts/build_exam.py exams/lin-alg-proofs-lean4.json
```

对 Part VII 外部提交跑确定性 CLI 判分（输出 JSON 可直接导入网页更新总分与四维诊断）：

```powershell
python scripts/grade_part7.py exams/math-logic-lean4.json Part7.lean
python scripts/grade_part7.py exams/math-logic-lean4.json Part7.lean --static-only
```

JS 题型的提交在独立 Node 进程的 `vm` 上下文中执行：没有 `process`/`require`，单个用例超时即中止，死循环与循环引用/BigInt 返回值都会得到结构化失败而不是崩溃。Lean 题型在编译前由判分器追加 `Check.lean` 后缀（`example : <类型> := @<定理>` + `#print axioms`），按公理白名单核验，`sorryAx`、`decide`/`ofReduceBool` 与任何非白名单公理都会被拒绝。

上游升级后同步源码到工作区（`exams/`、`artifacts/`、`submissions/` 不受影响）：

```powershell
git pull
python scripts/workspace.py refresh
```

## 测一遍

```powershell
cd Gaokao-like
python scripts/check.py
python scripts/workspace.py leak-guard
python -m pytest -q tests
```

在 `.workspace/` 里再跑一次同样的三条命令，测试会自动改用工作区里真实存在的试卷；工作区为空时，试卷相关测试会显式提示先 `init --adopt-samples`。

静态检查强制零注释且仅允许 `README.md` 与 `AGENTS.md`，并跳过私有工作区与 `artifacts/`；测试覆盖题库 schema 校验、三类领域试卷的 golden-pass（100%）与 negative-fail、Part VII 的 Lean 4 防作弊与 CLI 判分、独立 HTML 构建（含恶意题面注入）、工作区解析/初始化/防泄漏。

## 目录

```
Gaokao-like/
  README.md       项目说明、隔离机制、运行与测试入口
  AGENTS.md       本项目特有约定
  samples/        三份示例试卷模板（可公开，不含任何个人资料）
  src/
    schema.py     七大题型与四维标签 schema 校验器
    workspace.py  私有工作区解析、初始化、镜像与临时沙箱
    builder.py    独立 HTML 试卷生成器
    graders/      Part VII 确定性判分器（Lean 4 防作弊、Node/规则引擎桥接）
    web/          浏览器与 Node 共用的判分引擎、交互 UI、样式与模板
  scripts/        check.py、workspace.py、build_exam.py、grade_part7.py
  tests/          schema、判分、防作弊、构建与工作区隔离测试
  hooks/          pre-commit：提交前强制跑 check.py、leak-guard 与 pytest
  artifacts/      仅供本仓库静态检查产生的临时文件（不进版本库）
  .workspace/     私有工作区（整个目录被 .gitignore 挡掉）
```

工作区目录结构（`.workspace/`）：

```
exams/        你的试卷 JSON（唯一存放位置，永不进入版本库）
artifacts/    生成的独立 HTML 试卷与临时沙箱（不进 git）
submissions/  考生/外部提交的 Part VII 文件（不进 git）
```
