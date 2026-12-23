# ESPRESSO · CellFlow 数据核查

围绕 CCS 2026 论文 [Brewing Under Pressure](https://www.robgjansen.com/publications/espresso-ccs2026.html) 的独立预实验。检查 CellFlow 已给出的配对标签是否完整，演示正样本对比例相同的集合为何会有不同的缺失率，并对已有的分组统计进行配对比较。全程用 CPU，跳过 GTT23。

## 在 Linux 服务器启动

准备 Bash、Git 和 Python 3.10–3.12，安装依赖时需要 pip 和 venv。合成示例只使用 Python 标准库，无需下载数据。

```bash
git clone https://github.com/wwwshuaibiwang/ESPRESSO-CellFlow-Study.git
cd ESPRESSO-CellFlow-Study
bash run.sh setup
bash run.sh preview
```

已有仓库时进入项目目录执行 `git pull --ff-only`，然后再运行上面两条 Bash 命令。`setup` 自动建立专用环境、安装固定依赖并执行测试。`preview` 只取官方压缩文件开头 32 MiB，核对前缀 SHA-256 后，读取前 1,000 行的入口长度，在 `results/preview/report.md` 中输出统计。前缀校验只适用于本版本，不能代替完整文件校验。

完整核查建议预留 35 GiB。可先用 `df -h .` 查看磁盘空间。若要另选磁盘，先执行 `export CELLFLOW_DIR=/mnt/data/cellflow`，随后在同一终端依次运行下面的命令。

```bash
bash run.sh fetch
bash run.sh audit
cat results/full/report.md
```

| 命令 | 做什么 | 输出 |
| --- | --- | --- |
| `bash run.sh demo` | 构造四组已知交集的合成 ID | `results/demo/` |
| `bash run.sh setup` | 创建环境、安装依赖和自测 | 终端测试记录 |
| `bash run.sh preview` | 用 32 MiB 前缀检查真实入口长度并模拟缺失 | `results/preview/` |
| `bash run.sh fetch` | 下载、断点续传、校验、解压 | 默认在 `data/` |
| `bash run.sh audit` | 使用本地 HDF5 做全量检查，不下载数据 | `results/full/` |
| `bash run.sh test` | 用临时小文件测试程序，不下载 CellFlow | 终端测试记录 |
| `bash run.sh sample` | 检查前 1,000 行，仍需整个数据文件 | `results/sample/` |
| `bash run.sh full` | 分批检查全部记录 | `results/full/` |

选择其他 Python 或数据盘可用 `PYTHON=python3.11 CELLFLOW_DIR=/mnt/data/cellflow bash run.sh sample`。在同一目录同时只启动一次下载。缺少服务器网络时，可手工将官方压缩包放到数据目录并保持原名，脚本会先校验再解压。如果已经有可信的 `cellflow.hdf5`，脚本会直接读取，跳过下载和压缩包校验。

## 如何解读结果

快速检查的参考值为 1,000 条入口记录，平均长度 2,799.52 个 cell，中位数 3,318。该结果仅用于核对版本与字段读取，不能据此推断全量分布。

下载超时可重新执行 `bash run.sh fetch`，保留 `.part` 文件。完整核查时，`omissions.csv` 对 10%、50%、90% 三种模拟缺失率分别比较随机保留 100 次的长度均值与两种极端取值。随机分位数描述模拟波动，不是对真实缺失率的估计。重复执行会刷新同一输出目录。

先看 `report.md`，再看 `audit.json` 中的 `full_scan`、`checked_rows` 和 `duplicate_rows`。

- 实测核查依据官方 `README-CellFlow.md` 描述的 `correlated_circuits`。各自统计配对、入口、出口三种 UUID 的空值和重复行数，并汇总两端域名不一致数及长度分布。每批读取 64 行，内存里保留计数器和长度。程序只写汇总信息。
- 一一对应检查要求三组标识在各自列内非空且不重复，两侧长度均大于零。域名一致性单独报告。论文第 4.2 节的 169,432 对是参考值。即使检查通过，也只能说明文件内部的标识关系，不代表现场所有流量均有对应项。
- `controls.csv` 始终是**合成对照**。令入口数为 m、出口数为 n、交集为 k。在部分一一配对假设下，正对比例为 k/(mn)，两侧缺失率分别为 1−k/m 和 1−k/n。四组正对比例都是 0.01%，却有不同的缺失率。该对照不测量真实缺失率，也不证明模型产生偏差。

## 比较已有的实测与推导汇总

可选。若已有符合下文格式的真实统计表，执行 `COUNTS_CSV=data/counts.csv bash run.sh audit`。结果保存在 `results/full_with_counts/`。未提供时程序跳过这个比较，绝不会用演示表冒充实测结果。

```bash
python3 compare.py examples/synthetic.csv
```

示例 CSV 只有四个虚构的数据块，用于检查统计计算。实际使用时，把去标识的汇总表放在本地 `data/` 下，调用 `python3 compare.py data/counts.csv`。程序不产生原始事件，也不自动生成 CellShift 推导数据。

| 列 | 含义 |
| --- | --- |
| `block` | 独立数据块的匿名编号，同一块须包含两行 |
| `condition` | 完整配对用 `complete`，部分配对用 `partial` |
| `gt_events,gt_total` | 实测组的事件数、可评价总数 |
| `cs_events,cs_total` | 推导组的同类事件数、可评价总数 |

例如可以统计两侧记录的长度差超过事先约定范围的比例。同一行两组需要逐项对应，并使用同一事件定义和相同分母。程序可核对分母，无法从汇总表验证样本身份。不能把只对无匹配元素定义的误报率用于完整配对组，因为该组分母为零。

先在各条件内计算 CS 减 GT 的比例差，再计算部分配对减完整配对的差值，单位为百分点。各数据块等权，按块配对重采样 5,000 次，给出百分位区间。若块之间有关联或块数太少，区间只供探索。示例结果为 2 个百分点，完全来自虚构数据。

## 数据来源与范围

数据来自 [Zenodo 19560962](https://zenodo.org/records/19560962) 中的 `cellflow.hdf5.zst`，压缩后 2,755,481,980 字节。HDF5 文件头标明逻辑长度为 27,169,301,960 字节（约 25.3 GiB）。脚本使用发布者的 MD5 值检查完整压缩包，支持断点续传。发现校验错误时请将损坏的文件移出数据目录再重试。默认数据和结果目录已被 Git 忽略。

本仓库仅做离线数据核查、集合模拟和汇总统计。未包含论文训练代码、在线流量采集、身份关联或完整的论文数值复现。若要讨论推导偏差，请区分 [ESPRESSO 第 7.1 节](https://www.robgjansen.com/publications/espresso-ccs2026.pdf#page=8) 的训练数据对照和 [CellShift 第 IV 节](https://www.robgjansen.com/publications/cellshift-ndss2026.pdf#page=8) 的网站指纹分类评估。没有成对实测和推导结果时，应将偏差保留为待验证假设。
