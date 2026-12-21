# 固定上游参照

参照为 Pi `v1.0.0`，提交 `a13d35a742c6ef8462812a28fbe1d8c8b7431c32`。`runner.ts` 导入并实际实例化该提交的 `Agent`，只注入模拟流、假工具、钩子和队列操作。它不重写执行循环。

```bash
uv sync --locked
uv run python scripts/bootstrap_reference.py
uv run python scripts/bootstrap_followup_reference.py
node --import ./reference/register.mjs reference/runner.ts compat/fixtures/C01-text.json
uv run python scripts/conformance.py
uv run python scripts/verify.py
uv run python scripts/linux_verify.py
```

参照需要 Node 24.4.1（本次实际使用），上游声明最低 22.19.0。`register.mjs` 只把包导入定位到固定源码。Node 不进入 Python 包运行依赖。`bootstrap_reference.py` 核查 tag、21 个源码摘要，使用固定源码里的 `package-lock.json` 执行 `npm ci --ignore-scripts`。

上游源码包不含生成的模型目录，完整编译最初失败。开发时使用上游 `hydrate-model-data` 成功生成数据后，将它归档为 `model-data.tar.gz`，摘要见 `model-data.json`。重建使用归档，不重新获取浮动模型目录。它只用于上游现有单元测试的模型元数据；所有差分都使用模拟 Provider，不请求真实模型。

`pi/` 与安装依赖由重建脚本生成并被 Git 忽略。锁文件摘要保存在 `lock-manifest.json`。上游 MIT 版权保存在根目录 LICENSE 和 NOTICE，也包含在 wheel 中。生成目录的归档不表示整个上游应用被移植。

## Pi v1.10.0 请求字段复现

保留原始 v1.4.0 输出和 v1.5.2 effort 对照。`provider-1.10-probe.mjs` 用官方发布包处理同一批具名输入，在 `onPayload` 截获请求并停止，不发送网络请求。`scripts/provider_conformance.py` 只在记录的字段路径上使用新的观测值，其余内容仍与原参照比较。当前输入覆盖显式 Codex 输出上限、第三方 Chat Completions 的指令角色以及 Anthropic 初始与动态工具的 `additionalProperties`；`$schema` 另由 Python 回归测试覆盖。

```sh
tmp=$(mktemp -d)
npm install --prefix "$tmp" --ignore-scripts @earendil-works/pi-ai@1.10.0
node reference/provider-1.10-probe.mjs "$tmp/node_modules/@earendil-works/pi-ai" > "$tmp/fields.json"
diff -u compat/provider-1.10-fields.json "$tmp/fields.json"
node reference/cache-1.10-probe.mjs "$tmp/node_modules/@earendil-works/pi-ai" > "$tmp/cache.json"
diff -u compat/cache-1.10.json "$tmp/cache.json"
npm pack --ignore-scripts --pack-destination "$tmp" @earendil-works/pi-ai@1.10.0
uv run python scripts/merge_catalog_1_10.py "$tmp/earendil-works-pi-ai-1.10.0.tgz" > "$tmp/models.json"
diff -u src/pi_python/data/models.json "$tmp/models.json"
```

发布包 integrity：`sha512-hLqgzg3X5kNHgNAHo38LX/er0U3nDpsoO/bWRpGu79LcHzXv95oN1kuGx3xJBBIOu4TdEWhbZ0os2Bz7DEon8g==`。Node 仅用于开发对照。

`cache-1.10-probe.mjs` 使用发布包和模拟 WebSocket，在旧工具循环输入上用 `gpt-6.1-terra` 比较四轮：初始 high、修改输出限额、切换 low、改变温度触发完整重放并切到 off。`scripts/websocket_conformance.py` 保留两组原 v1.4.0 实测，另对照这四帧（仍仅排除 `stream`）、连接序号和停止原因。探针还拦截 Responses 请求头和 OAuth 工具声明，由 `tests/test_provider_followup.py` 比较，不访问真实账户。模型重建需本地已有 v0.12.1 提交对象；脚本校验 tarball 摘要后增量合并，不重新生成旧目录，不删除记录。新增 Codex URL 补 `/codex` 以适配 Python 的路径拼接。

## 比较规则

共享输入位于 `compat/fixtures/`。输入包含脚本模型响应、工具结果、执行模式、钩子与事件触发的排队操作或取消。响应可以先流出文本再失败或等待取消；参照运行器在取消信号已触发时像真实 Provider 一样立即返回 aborted 回答，不记为一次请求。并发完成顺序用事件屏障安排，不依赖短暂 sleep。每个实际输出位于 `compat/results/<fixture>.upstream.json` 和 `.python.json`；`conformance.json` 记录逐项命令、退出码与比较结果。

比较保留每次模型请求、模型标识、工具实际参数和次数、事件顺序、完整消息及运行状态。允许的转换是字段命名、去除时间（含新增 duration_ms，另有行为测试）与随机 ID、用户纯文本块与字符串之间的等价表示、明确识别的错误类别，以及流式回答开始时 `message_start` 的结束原因（上游此时为 `stop`，Python 为 `pending`）。流中的部分快照不比较，提交的消息逐项比较。错误映射保留调用 ID、工具名和输入相关错误文字；未识别的错误不会被泛化成同一文本。实现见 `compat/runner.py::map_errors`。

对照输入与结果分开维护。`scripts/make_fixtures.py` 只生成输入；预期输出必须来自 `runner.ts` 的真实运行。`pytest` 使用已保留的上游输出比较当前 Python 代码，Linux 安装验证因此不需要 Node。

## 候选版本接收

接收程序不自动轮询，也不自动更新基线：

```bash
uv run python scripts/check_candidate.py candidate.json
```

程序先按设计 schema 验证数据，再独立获取官方 release、解析远端 tag，并按固定提交下载前后源码。它重新计算完整文件差异与 SHA-256。通过形状校验不等于通过来源核查。路径、重复项、过期基线、移动 tag、摘要和增删改名的对应关系均被检查；release notes 仅作为字符串数据。

纯校验函数为 `compat.release.validate_candidate`。其输入 `release`、`resolved_commit`、`before` 和 `after` 必须由独立获取的证据提供，不能直接复用候选内的声明。此模块和接收脚本属于开发工具，不随 `pi_python` 导入。

本次升级接口验收包括真实基线的无需操作候选，以及测试中明确标识的合成升级。合成测试验证新增、修改、删除、改名与拒绝分支；不宣称已经适配基线之后的真实版本。真正更新基线仍应按设计完成新旧参照比较、Python 回归及安装检查。

## 新增 Provider 协议对照

`provider-runner.ts` 直接导入固定源码中的 Anthropic/OpenAI `stream` 和 agent 的 `streamProxy`。通过可注入 fetch 接收 `compat/provider-fixtures` 中同一份 SSE 数据，再用 `scripts/provider_conformance.py` 与 Python 比较最终内容、签名和停止原因。签名不通过解析 JSON 来放宽比较，序列化字符串也须一致。

```bash
uv sync --locked --extra providers
uv run python scripts/provider_conformance.py
```

新增测试不请求外部模型；真实 OAuth 和付费模型调用尚待账号联调。

## 插件资源对照

`plugin-runner.ts` 导入固定源码里 coding-agent 的 `substituteArgs`、`parseCommandArgs`、`expandPromptTemplate`、`loadPromptTemplates`、`loadSkillsFromDir`、`formatSkillsForPrompt` 和 `parseFrontmatter`，在 `compat/plugin-cases.json` 与 `compat/plugin-fixtures/` 上运行，输出保存在 `compat/results/plugins.upstream.json`。`scripts/plugin_conformance.py` 重新生成这份输出并运行 `tests/test_plugin_conformance.py` 比较。

```bash
uv run python scripts/plugin_conformance.py
```

## 本轮选择性跟进（2026-10-28）

核心基线仍为 v1.0.0，未宣称完整升级 core 到 v1.4.0。Provider、WebSocket 与插件差分通过 `register-followup.mjs` 使用 v1.4.0 / `4a080252f06caf63a525d7873c5d94d3c23887e0`；运行前校验 `followup/source-manifest.json`。`bootstrap_followup_reference.py` 校验固定源码归档 SHA-256、npm 发布包 SHA-512 和所用源文件摘要，再安装固定依赖及构建 telemetry；它不修改旧基线。`pi-followup/` 不入库。

恢复分类器另用 `followup/retry.ts`（v1.4.0）及 `followup/overflow.ts`（固定 main 提交），原样源码及摘要见 `followup/manifest.json`。`scripts/recovery_conformance.py` 运行真实来源，写出共享 55 例的结果。模型目录以 npm v1.4.0 发布包为基线，按上文选择性合并固定 v1.10.0 的聊天模型，不能用浮动在线目录替换。来源、兼容性迁移及未跟进事项见 [跟进说明](../docs/UPSTREAM_FOLLOWUP.md)。
