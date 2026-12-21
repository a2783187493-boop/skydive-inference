# Qwen4-35B-A3B 引擎横评：RTX 5060 Ti 8GB + 32GB RAM（node6 / Windows）

日期：2026-12-20 06:14–06:50（本地时间，约 36 分钟）
机器：**node6**（<lan-ip>，DESKTOP-0733030，Windows x64）
- GPU：RTX 5060 Ti **8 GB**（8151 MiB），驱动 591.74（CUDA 13.1），空闲时 WDDM 桌面占 ~0.8 GiB
- CPU：Intel Core i5-14400F（**无 AVX-512**，AVX2），RAM 31.85 GiB，D: 测试前 507 GB 空闲
- 网络（node6 实测）：`huggingface.co` / `raw.githubusercontent.com` / `objects.githubusercontent.com`（GitHub release 资产）**不通**；`github.com`、`api.github.com`、`hf-mirror.com`（~13 MB/s）、`www.modelscope.cn`（**~35–45 MB/s**）、PyPI、NVIDIA redist 通。

---

## 结论（先看这里）

| 引擎 | 装成？ | 短 prompt decode | 长上下文 decode | prefill | 峰值显存 | 峰值 RAM | 最大上下文实测 |
|---|---|---|---|---|---|---|---|
| **Basalt v0.10.0**（NVFP4 pack 34.4 GB） | ✅ | **80.8 冷 / 115.9 热 tok/s**（引擎日志 77.8 / 107.7；community 标准行 conv 93.3 / struct 203.1 / prose 99.3 → 加权 **161.3**） | 50–58 tok/s @ 57K–99K prompt | **3,520–4,820 tok/s**（community 16K **5,276** / 64K **4,616**） | **7.02 GiB**（7.53 GB） | 21.7 GiB WS（+0.2 GiB server） | 131072（实测 99,448-token prompt 通过，TTFT 21.8 s） |
| **PolyStrata v0.2.20-poly.16**（`strata-poly`，UD-IQ2_XS 24.5 GB） | ✅（需 3 处绕行） | 62.4 tok/s 默认 / **69.1** 调优 / **80.5** BasinKV | 54.2 默认 @ 31.7K / 68.3 调优 @ 31.7K / **94.4** BasinKV @ **106,411** tokens | **805–918 tok/s** | 5.84 GiB 默认 / 7.32–7.34 GiB 调优+BasinKV | 16.4–20.1 GiB | 131072（实测 106,411-token prompt 通过，TTFT 132.4 s） |
| extensa v0.7.3 | ❌ 未尝试 | — | — | — | — | — | —（需 MSVC+VS2022+CUDA13 Toolkit+vcpkg 编译，node6 全无；release 无预编译包；模型 ~46 GB） |
| qwen4_fast v0.4.1 | ❌ 未测 | — | — | — | — | — | —（Windows 预编译 zip 596 MB 已下到 Mac；权重只在 HF，不在 ModelScope；hf-mirror 13 MB/s × 27 GB ≈ 35 min，时间盒不够） |

**推荐（6 台 5060Ti 要不要换引擎）：要换，主推 Basalt。**
1. **Basalt 是这次实测的综合赢家**：短 prompt decode 80–116 tok/s（比 PolyStrata 默认 62 快 30–85%）、prefill 3.5–4.8K tok/s（是 PolyStrata 的 **4.5–5.5 倍**）、99K-token prompt 22 s 读完、显存峰值 7.0 GiB、RAM 21.7 GiB 留在 32 GB 以内；且权重是 **NVFP4（4-bit 专家）**，质量天然好于 PolyStrata 这次的 2-bit `UD-IQ2_XS`。缺点：长上下文（57K–99K）decode 掉到 50–58 tok/s；需要 cuBLAS 13 DLL + `uv sync`（都是一次性小步骤）；8GB 卡上每台 RAM 只剩 ~6 GiB 余量。
2. **PolyStrata 只在「100K+ 超长上下文 + 要 90+ tok/s decode」的场景更香**：`--basinkv` 稀疏 KV（近似）让 106K prompt 下 decode 94.4 tok/s、显存 7.34 GiB——这点 Basalt（50–58 tok/s）比不了。但它的 prefill 只有 ~0.8–0.9K tok/s（31.7K prompt 要 35 s，Basalt 只要 ~7 s），默认量化 IQ2_XS 只有 2-bit；安装还得绕 GitHub release 被墙 + main 分支 source hash 与 release 不匹配（必须用 tag checkout `v0.2.20-poly.16`）。
3. 建议：**6 台统一装 Basalt v0.10.0**；如果 agent/长文档场景主要吃 80K–100K+ 上下文且可接受 2-bit 量化，可在个别机器上保留 PolyStrata + BasinKV 作为「长上下文模式」。两者都开 OpenAI(+Anthropic) 兼容 API，可直接替换。
4. 注意：本次没做质量对比（KLD/评测集），结论按速度/显存/上下文/可用性；质量参考官方文档：Basalt NVFP4 KLD 0.0711 vs BF16；PolyStrata UD-IQ2_XS 是 Unsloth 2-bit 动态量化（另有 UD-IQ4_XS 32 GB / UD-Q4_K_XL 36.2 GB 档，但 32 GB RAM 机器余量更紧）。

---

## 0. 腾 VRAM：停 UI-Venus grounder（已恢复，见 §6）

- 任务名 `uivenus-grounder-node6`：每 2 分钟触发 `wscript.exe //B //Nologo D:\ml\scripts\grounder_runner.vbs` → `run_grounder_uivenus.bat` → `python D:\ml\grounder_server_uivenus.py --host 0.0.0.0 --port 8791 --model D:\ml\models\UI-Venus-1.5-2B ...`。
- 操作：`Disable-ScheduledTask -TaskName 'uivenus-grounder-node6'`（成功），再 kill 4 个进程：wscript 684 / cmd 6168 / python 12732 / python 13332。
- 效果：`nvidia-smi` 5261 MiB → **805 MiB**（8151 MiB 总），port 8791 不再响应。

---

## 1. PolyStrata（simplexai-labs/PolyStrata，`strata-poly` 引擎）

### 安装（最终成功，用了 3 处绕行）
1. **必须用 release tag 源码**：main 分支的 source hash 是 `e6704d933a226b45`，release 只有 `strata-poly-windows-x64-5b8b827ef8390f97.zip`，setup 拒绝。→ 用 `PolyStrata-0.2.20-poly.16` 的 tag zip（Mac 下载 65 MB → LAN HTTP 推给 node6）。
2. **预编译引擎 zip 本地供给**：GitHub release 资产从 node6 不可达。Mac 下好 `strata-poly-windows-x64-5b8b827ef8390f97.zip`（122 MB）→ `D:\engines\poly_engine\`，设 `STRATA_POLY_PREBUILT_URL=D:/engines/poly_engine`（setup 识别 local folder，跳过 SHA 校验）。
3. **模型走 ModelScope**：`--source modelscope`（setup 原生支持），`unsloth/Qwen4-35B-A3B-GGUF` 的 `UD-IQ2_XS` 两片（12.95 GB + 11.52 GB），setup 自带 SHA-256 校验通过。

最终命令（bat 里）：`python setup.py --family qwen4 --model UD-IQ2_XS --source modelscope --data-dir D:\engines\PolyStrata-data --vision no --yes --no-start`
- 结果：`terminal\.venv` 没建（直接用系统 Python 3.12 全局 pip：numpy/jinja2/... + `nvidia-cublas==13.0.2.14`、`nvidia-cuda-runtime==13.0.96`）；`engine-poly\strata-poly.exe` 就位；写入 `terminal\strata-qwen4-ud-iq2_xs.json` + `run-qwen4-ud-iq2_xs.bat`；自动选 context 32768、embedded MTP drafter、`--vram-reserve-mib 640`、`--expert-profile`。
- 服务：`http://127.0.0.1:8080/v1`（OpenAI）、`/v1/messages`（Anthropic）、`/health`、`/metrics`。benchmark：`python polystrata.py benchmark --model qwen4 --prompt-tokens 24000 --json ...`（自带，起停 server）。

### 实测（`polystrata.py benchmark`，greedy，max_tokens 256，温度 0）

| 配置 | prompt tokens | TTFT | prefill tok/s | decode tok/s | cache hit | MTP accept | VRAM peak | RAM peak |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **默认**（ctx 32768） | 33 | 1.25 s | 26.6* | 62.4 | 0.60 | 71.4% | 5.84 GiB | 17.85 GiB |
| | 31,691 | 34.57 s | 918.2 | 54.2 | 0.334 | 68.4% | 5.83 GiB | 20.13 GiB |
| **调优** `--vram-pool --kv q8_0 --tail-skip 4 --defer-rank 4`（ctx 32768） | 33 | 3.65 s† | 9.1* | **69.1** | 0.901 | 63.5% | 7.33 GiB | 16.79 GiB |
| | 31,691 | 36.10 s | 878.6 | **68.3** | 0.899 | 55.9% | 7.32 GiB | 19.02 GiB |
| **长上下文** ctx 131072, `--basinkv --vram-pool --tail-skip 4 --defer-rank 4`（**无 --kv**） | 33 | 0.81 s | 41.2* | **80.5** | 0.903 | 69.7% | 7.32 GiB | 16.38 GiB |
| | **106,411** | **132.35 s** | **804.6** | **94.4** | 0.957 | 65.6% | 7.34 GiB | 19.96 GiB |

\* 短 prompt 的 prefill 数字没意义（分段读）。† 首个请求偏慢（可能冷启动/切页）。VRAM/RAM 是整机峰值（含 OS/桌面 ~0.8 GiB VRAM）。
引擎日志原文：`prompt 106411 tokens read in 132257 ms (804.6 tok/s), 256 generated in 2711 ms (94.4 tok/s), drafts accepted 145 of 221`。
- 注意：`--basinkv` 是**近似稀疏 KV**（2K hot slab + top blocks），质量与精确 KV 不同；`--tail-skip 4 / --defer-rank 4` 也是近似路由开关（官方 8GB 推荐调优）。
- 坑：`--basinkv` 不能和 `--kv q8_0` 同用（引擎报错，去掉 `--kv`）；把 args 追加进 JSON 时别用 PowerShell `-notcontains` 去重（会把第二个 `4` 吃掉 → `--defer-rank` 吞掉下个参数报 `unknown option 7168`）；模型目录 `D:\engines\PolyStrata-data`（41 GB），引擎/SDK 在 `D:\engines\PolyStrata-0.2.20-poly.16\terminal\`。
- 载入：server 启动 + 引擎加载 ~30–45 s（第一次）；每轮 benchmark 起停 server。

---

## 2. Basalt v0.10.0（jesdga95/basalt，Windows x64 预编译）

### 安装（顺利）
1. Mac 下 `basalt-v0.10.0-windows-x64.zip`（98.3 MB）→ 推到 `D:\engines\basalt\basalt-v0.10.0-windows-x64\`（bin/、serve/、data/、docs/、uv.lock、pyproject.toml）。
2. **cuBLAS 13 DLL**：node6 无 CUDA Toolkit → 从 NVIDIA redist 下 `libcublas-windows-x86_64-13.1.1.3-archive.zip`（404 MB，node6 直连 10.7 s）→ `cublas64_13.dll`、`cublasLt64_13.dll` 复制到 `bin\`（和 basalt.exe 同目录）。
3. `python -m pip install uv`（0.14.0）→ 在 basalt 目录 `python -m uv sync`（10 个包，4.8 s，建 `.venv`，Python 3.12.10）。
4. `bin\basalt.exe doctor` → `no problems found`（driver 591.74 / GPU RTX 5060 Ti (12.0) / cuBLAS 13.1.1 / RAM 31 GiB / Python ok）。
5. **模型**：`jesdga/Qwen4-35B-A3B-Basalt` → `Qwen4-35B-A3B-NVFP4.basalt`，**34,384,266,513 B（32.02 GiB）**，从 ModelScope 下载（单连接被限速后改 10 路 range 分片 + `copy /b` 合并，~7.5 min；**SHA-256 = 09bc931b…07c0 与 ModelScope 元数据一致**）。放 `D:\engines\models\Qwen4-35B-A3B-NVFP4.basalt`。
   - （另有 STQ 8/12/16GB 档：`florian862-art/Qwen4-35B-A3B-STQ-Basalt` 24.7–26.6 GiB，只在 HF、不在 ModelScope，没下。）
6. 配置 `basalt_config.json`：`alias qwen4, gpu 0, kv int8, max-context 32768`，`server.port 8082`（避开 PolyStrata 的 8080）；长上下文版 `basalt_config_long.json` 只改 `max-context 131072`。
   - 启动：`bin\basalt.exe serve --config basalt_config.json`（`serve` 自身在 127.0.0.1:8082 提供 OpenAI + Anthropic API、`/health`、`/metrics?format=prometheus`、`/tokenize`）。

### 实测
加载：**11.6–14.0 s** 载入 19.6 GiB（`cuda0=5.0GiB ram=14.6GiB`）；`kv 0.1/0.4GiB cuda0 elastic slots=1 ceiling=32768`（长版：`0.1/1.5GiB ceiling=131072`）。
警告（有参考价值）：`this CPU has no AVX-512: the expert kernels run on AVX-2`（i5-14400F）。
进程内存：basalt.exe WorkingSet **21.7 GiB**（Private 24.8 GiB）+ python server 0.19 GiB；`basalt_ram_experts_bytes` 15.38 GB（14.33 GiB）。
显存（/metrics）：`basalt_gpu_memory_used_bytes_peak` = 7,535,837,184（**7.02 GiB**，8151 MiB 总）。

| 场景（ctx 131072 服务器） | prompt tokens | TTFT | prefill tok/s | decode tok/s | 备注 |
|---|---:|---:|---:|---:|---|
| 短 prompt 冷（ctx 32768 服务器） | 34 | 0.82 s | — | 80.8 | 引擎日志 77.8；DFlash2 acc 52%, dl 2.1 |
| 短 prompt 热（同） | 34 | 0.10 s | — | **115.9** | 引擎日志 107.7；acc 55%, dl 2.3；hit 79.4% |
| 14,186 | 4.03 s | **3,520** | 47.4（32 tok 样本） | 引擎日志 3,684 tok/s；hit 53.5%, pcie 0% |
| 56,817 | 11.9 s | **4,765** | 56.0 | |
| 88,768 | 18.4 s | **4,820** | 49.5 | 引擎日志 4,858 tok/s；acc 43% |
| **99,448** | **21.8 s** | **4,569** | **58.0**（引擎日志 50.4） | acc 48%, hit 49.4%, ssd 10.2% |

- `/metrics`: `basalt_kv_cache_used_tokens_peak` = **99,459**，capacity 131,072。
- 健康检查：`{"loaded": true, "max_context": 131072, "model": "qwen4", ...}`；`/v1/chat/completions` 的 `usage` 带 `timings`（`prompt_per_second`, `predicted_per_second`, `draft_n/draft_n_accepted` 等）。
- 冒烟：`"Reply with the word ready."` → content `"ready"`，`reasoning_tokens 0`（`reasoning_effort: "none"`）。
- 上下文：文档说可到 1,048,576（`--kv nvfp4` 更省，7 KB/token vs int8 11.8 KB）；本次只实测到 131072（99,448 token prompt 通过，elastic KV 自动涨到 1.5 GiB 没把显存顶爆，峰值仍 7.02 GiB）。
- 未跑完/未验证：`basalt-bench --community` 标准行（见 §4 结果若完成）。

---

## 3. 没做的两条线（如实说）

### extensa（dialectmaterial/extensa v0.7.3）
- 只看文档 + metadata：最新 release **没有任何预编译资产**（只能源码构建），Windows 需要 **Visual Studio 2022/2026 C++ (cl.exe) + CUDA Toolkit 12.x/13.0 + ninja + python3 + vcpkg 的 pcre2**；node6 上 `cl/nvcc/ninja/vcpkg` 全都没有（装齐约 8–10 GB、15–40 min 且要管理员权限）。
- 权重是 raw safetensors：`RadixArk/Qwen4-35B-A3B-NVFP4`（~44 GB，ModelScope 有）+ DFlash2（~2 GB）。
- 它在 RTX 5060 Laptop 8GB 上自报 160.7 tok/s（T=0.7，6-prompt 均值；code 202–220）、prefill 5,200–5,659 tok/s @8.4K、1M ctx、KLD 0.0226——数字很漂亮但**未在本机验证**；时间盒内放弃。

### qwen4_fast（chenwainuo/qwen4_fast v0.4.1）
- Windows 预编译 zip 596 MB（含 cublas12/cudart DLL + `qwen4_fast_iq.exe`）已下到 Mac `/tmp/engbench/qwen4fast-win.zip`，未推到 node6。
- 权重 `chenwainuo/Qwen4-35B-A3B-qwen4_fast`（Apache-2.0，8GB 档是 `iq3_xxs/` ~27 GB）**不在 ModelScope**，hf-mirror 13 MB/s ⇒ ~35 min，时间盒不够；另外它的 `deploy.ps1` 走 GitHub release（node6 不通）也需要绕。
- 自报（RTX 3070 8GB，IQ3_XXS，32K ctx）：154–176 tok/s；RTX 5060 Ti 16GB：402 tok/s avg。属「下一轮可补测」。

---

## 4. 标准基准行：`basalt-bench --community`（成功，portable 结果）

命令：`bin\basalt-bench.exe --community --model D:\engines\models\Qwen4-35B-A3B-NVFP4.basalt --submitter node6bench --community-dir D:\engines\dl\community`
行文件：node6 `D:\engines\dl\community\runs\qwen4-35b-a3b\9a9c10b01033.json`（本机副本 `/tmp/engbench/results/basalt_community_row.json`）。3 个全新引擎进程（每个 load 11–17 s），模型 Qwen4-35B-A3B / quant **NVFP4** / kv int8 / `--max-context 66661 --gpu 0`。

| 指标 | 值 |
|---|---:|
| `decode_tps`（3 fixture 按 token 加权） | **161.3 tok/s** |
| conv / struct / prose | 93.3 / **203.1** / 99.3 tok/s（1200 / 7230 / 975 tokens） |
| draft 接受率 conv / struct / prose | 58.7% / 93.6% / 52.1%（draft_len 2.9 / 6.9 / 2.0） |
| `prefill_16k_tps` / `prefill_64k_tps` | **5,275.5** / **4,615.9** tok/s |
| GPU | RTX 5060 Ti 8 GB, 180 W, **PCIe 4.0 x8**, H2D 13.4 GB/s, SM 2,842 MHz / Mem 13,801 MHz |
| CPU / RAM / RAM 带宽 / OS | Intel Core i5-14400F 10 cores / 32 GiB / 36.5 GB/s / Windows |

（对照：官方 community 表里 16GB 5060 Ti 用 `IQ3_XXS` 的行是 `qwen4_fast` 的 402 tok/s avg——不同引擎/不同量化，不可直接比。我们这行是 Basalt 自己的社区表格式，可直接 PR。）

---

## 5. 给 6 台 5060Ti 的落地建议

1. **引擎：换 Basalt v0.10.0**（Windows x64 预编译 + `uv sync` + cuBLAS 13 DLL），模型 `jesdga/Qwen4-35B-A3B-Basalt` 的 `Qwen4-35B-A3B-NVFP4.basalt`（34.4 GB）。每台准备：98 MB zip + 404 MB libcublas zip + 34.4 GB 模型（ModelScope 多线程分片，~10–15 min/台@35–45 MB/s；单连接会被限速，用 8–10 路 range）。
2. **配置**：`kv: int8`、`max-context: 131072`（elastic KV 实测 99K prompt OK，峰值 7.02 GiB VRAM）；`port 8082` 或按现有端口规划；`--ple-io direct`（默认，不占 10.7 GiB RAM）；CPU 有 AVX-512 的机器 expert kernel 会更快（node6 的 i5-14400F 只用上 AVX2）。
3. **RAM 余量**：Basalt 进程 WorkingSet ~21.7 GiB / 31.8 GiB，能跑但别再同机跑重物；如果某台机要省 RAM，可考虑 `--ram-experts-mib`/`resident-budget-gib`（未测）或让别的机器跑。
4. **长上下文 90+ tok/s 需求**：PolyStrata `strata-poly` + `UD-IQ2_XS` + `--basinkv --vram-pool --tail-skip 4 --defer-rank 4`（ctx 131072，106K prompt @94.4 tok/s、7.34 GiB VRAM、19.96 GiB RAM）可以作备选/对照；代价：2-bit 量化、prefill 只有 ~0.8K tok/s、安装要 tag checkout + 本地引擎 zip + `--source modelscope`。
5. **6 台统一后建议再做**：同一套 prompt 的答案质量抽检（Basalt NVFP4 vs PolyStrata IQ2_XS vs 现在的引擎），以及 `basalt-bench --community` 出一行公开可比数据。

---

## 6. 收尾 / 恢复记录

- **grounder 恢复（已执行并验证）**：`Enable-ScheduledTask -TaskName 'uivenus-grounder-node6'` + `Start-ScheduledTask -TaskName 'uivenus-grounder-node6'` → `Get-ScheduledTask` State = Running；30 s 后验证 `http://127.0.0.1:8791/health` 返回 **200**，`nvidia-smi` 显存 **5025 MiB / 8151**（与测试前 5261 MiB 基本一致），任务保持 Enabled。恢复命令（如需重来）：`powershell -NoProfile -Command "Enable-ScheduledTask -TaskName 'uivenus-grounder-node6'; Start-ScheduledTask -TaskName 'uivenus-grounder-node6'"`。
- 服务进程：收尾时已确认无残留 `basalt.exe` / `strata-poly.exe` / `server.py`（community bench 自己起来的引擎进程也已退出）；GPU 回到 grounder 占用。
- node6 新增文件（都可删，D: 现在约剩 ~400 GB）：
  - `D:\engines\basalt\basalt-v0.10.0-windows-x64\`（引擎 + .venv + cuBLAS DLL + 两个 config）
  - `D:\engines\models\Qwen4-35B-A3B-NVFP4.basalt`（34.4 GB）
  - `D:\engines\PolyStrata-0.2.20-poly.16\`（tag 源码 + terminal\engine-poly\strata-poly.exe + strata-qwen4-ud-iq2_xs.json；同目录有 `PolyStrata-main` 旧 main 副本可删）
  - `D:\engines\PolyStrata-data\`（24.5 GB GGUF + tokenizer pack）
  - `D:\engines\poly_engine\strata-poly-windows-x64-5b8b827ef8390f97.zip`、`D:\engines\dl\`（下载缓存：zip、libcublas 解压、日志、poly 引擎 zip）
  - `C:\temp\n6_*.ps1`、`D:\engines\dl\*.bat`、`*.py`（脚本/日志）
  - 系统 Python 3.12 全局 site-packages：装了 PolyStrata 的包（numpy/jinja2/regex/pyyaml/tqdm/requests/cmake/ninja/pillow/psutil/colorama/certifi/truststore/...）+ `nvidia-cublas==13.0.2.14` + `nvidia-cuda-runtime==13.0.96` + `uv`
- Mac 侧：`/tmp/engbench/`（README/docs/引擎 zip/结果 JSON）、`/tmp/bootdir/`（脚本 + Mac 上起的 8765 HTTP 文件服务，用得着再关）。
- 原始日志/JSON：node6 `D:\engines\dl\poly_bench*.{log,json}`、`basalt_serve*.log`、`basalt_community.log`；Mac `/tmp/engbench/results/`。