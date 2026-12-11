# Stability validation and runtime controls

English first · 简体中文见下方。

This document describes implemented mechanisms and ongoing acceptance work. It
is **not** a declaration that the entire development or held-out benchmark passes.

## Evidence and result scope

`scripts/benchmarks/development.py` replays registered, deduplicated PDF pages,
including detector failures. `--width-mm 183` is a distinct configuration from
the historical 50 mm single-panel stress configuration. Reports retain the
requested width and source hashes. A run during source changes is marked
`frozen_run: false` and cannot serve as final acceptance or an independent test.

`scripts/benchmarks/synthetic.py` generates seeded Matplotlib, Seaborn and Scanpy
fixtures. Artist-space point coordinates and RGBA values are recorded before PDF
export. `synthetic.R` generates Base R, ggplot2 and ComplexHeatmap fixtures; the
current R ground truth is incomplete for geometry outside the Base R centers.
`synthetic_validate.py` verifies registered hashes, converts files, and records
separate marker, glyph and path checks. Successful conversion is not a complete
object-fidelity verdict. External held-out and commercial plotting-source
coverage remain separate, unfinished acceptance requirements.

The marker paint check initially uses a 0.0002 channel tolerance: the source
Scanpy DeviceGray PDF itself differs from its artist RGB by about 0.000107 under
MuPDF color conversion. The explicit RGB writer regression uses 0.000001.
These are synthetic calibration values, not yet frozen held-out thresholds.

The existing path-signature comparison is diagnostic. It does not yet normalize
all equivalent clipping, transparency groups or fill/stroke splits. A mismatch
must be investigated; it is neither automatic evidence of lost data nor permission
to ignore a difference. Illustrator reopening is recorded only when actually run.

## Reused backend behavior

The adapter preserves unambiguous original RGB values for the PROOF boundary.
The pinned writer handles `color(srgb …)` precisely; the legacy percentage RGB
path loses fractional precision. Legacy Inkscape queries run before this final
serialization adaptation.

Atomic PDF fill/stroke pairs require different compositing from two independent
SVG paints. The adapter retains source knockout evidence, reuses PROOF's existing
native knockout groups, and applies the accompanying PDF preview patch. See the
[PDF Association's atomic fill/stroke reference](https://github.com/pdf-association/pdf-differences/blob/main/Atomic-Fill%2BStroke/README.md)
and [PROOF patch notes](../patches/proof/README.md). No new AI writer or Adobe runtime is introduced.

## Worker controls

Composer conversion runs in Linux/WSL child processes. Configure limits with:

The default is one conversion at a time; additional jobs wait in the queue.
Each worker uses at most two CPU cores by default. Its process-group memory
budget and the Docker backend memory budget are enforced separately, not as
one combined machine-wide limit. Explicitly increasing concurrency increases
the possible total resource usage. Changes take effect on the next server start.

默认同时只运行一个转换，其余任务排队；每个 Worker 默认最多使用两个 CPU 核。
进程组与 Docker 后端的内存预算分别执行，不是整机统一上限。
显式提高并发会增加总资源需求；配置变更在下次启动服务器时生效。

```bash
export FIGURECLEAN_WORKER_LIMITS='{"timeout_seconds":600,"cpu_seconds":600,"memory_mb":8192,"output_mb":1024,"isolate_network":true}'
export FIGURECLEAN_WORKERS=1
export FIGURECLEAN_MAX_PENDING_JOBS=32
export FIGURECLEAN_CACHE_MB=2048
export FIGURECLEAN_CACHE_TTL_HOURS=24
```

The network namespace requires `unshare`. Cancellation terminates the process
group. The local Docker development backend also uses a disposable container,
network disabled, read-only backend/font mounts, one writable project workspace,
resource limits, and forced container removal on cancellation. It never pulls an
image automatically. The local runtime image is configured by
`FIGURECLEAN_PROOF_IMAGE` (default `figureclean-proof-runtime:local-validation`).
For this development workstation it was built from the installed non-Adobe
backend environment; it is not bundled or published. Other installations should
configure a locally built `FIGURECLEAN_PROOF` executable or prepare a compatible
runtime image explicitly. This does not constitute public-hosting certification.

Stage caches use content hashes, integrity manifests, leases and bounded LRU/TTL
pruning. Concurrent preparation/preview writers in the same workspace are
serialized; separate projects can proceed concurrently. Source font discovery
uses Fontconfig's index and verifies candidate PostScript names instead of opening
every installed font file. Download manifests bind output bytes to a project
revision. Changed, cancelled or failed jobs cannot publish an old export as a
current successful result.

---

## 中文：稳定性验证与运行限制

本文说明已实现机制及正在进行的验收，**不代表全部开发集或独立测试集已经通过**。

开发基准逐页运行去重后的输入，包括检测失败案例。183 mm 配置与历史单图 50 mm 压力配置分别报告；运行期间代码有变化时标记为 `frozen_run: false`，不能用作最终验收或独立泛化证据。

合成基准已经包含 Matplotlib、Seaborn、Scanpy 的固定随机种子、数据点坐标和 RGBA，以及 Base R、ggplot2、ComplexHeatmap 的生成脚本。R 部分除 Base R 数据点中心外，完整几何 ground truth 尚未补齐。转换成功、字形校验、数据点检查和完整对象保真分别记录；外部 held-out 与商业绘图软件覆盖仍是未完成的独立验收项。

标记颜色暂采用 0.0002 通道容差，因为 Scanpy 原始 DeviceGray PDF 经 MuPDF 转换后，与绘图对象 RGB 本身就存在约 0.000107 的误差；显式 RGB Writer 回归采用 0.000001。这些属于合成基准校准，尚未冻结为 held-out 阈值。路径签名比较仍是诊断工具，尚不能统一处理所有等价裁剪、透明分组和填充/描边拆分；发现差异必须调查，不能直接认为丢图，也不能直接忽略。Illustrator 重开仅在实际执行后记录通过。

适配器在最终 Writer 输入阶段保留原始 RGB 精度。PDF 的一次填充加描边绘制使用已有 PROOF knockout 原生分组，并通过附带的小补丁让 PDF 预览保留同一语义；不重写 AI Writer，不引入 Adobe 生产依赖。

上方环境变量可配置 Worker 时间、CPU、内存、输出文件限制、并发数、队列长度与缓存容量。Linux/WSL 子进程使用 `unshare` 网络隔离；取消时终止进程组。开发用 Docker Writer 另用临时容器，禁用网络，后端与字体只读，仅当前项目目录可写，并在取消时强制移除容器。不会自动拉取镜像。当前本地镜像未打包、未发布，其他环境需要显式配置本地 PROOF 或兼容镜像；这不等于已经通过公开网站部署验收。

缓存具有内容哈希、完整性清单、租约、容量和过期清理。同项目的阶段写入串行化，不同项目可以并发。字体查找使用 Fontconfig 索引后验证 PostScript 名称，避免每次打开所有字体。下载产物绑定项目修订和文件哈希；失败、取消或过期任务不能把旧导出当作当前成功结果。
