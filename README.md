# WarOfChronos
### 一个面向机房摸鱼与局域网联机的网页卡牌游戏

## 游戏背景
平行宇宙的人类文明爆发冲突，双方都掌握时间旅行能力，于是在各个时间线进行战斗，并通过各种手段篡改时间线,并《适当》融入三体世界观

## 游戏规则
以下是游戏规则
### 胜利
双方初始持有一个防御力30的指挥部，率先摧毁敌方指挥部的一方胜利
### 战场
和KARDS相似

-----总部A-----

-----前线-----

-----总部B-----

双方总部所在阵线叫做指挥阵线，指挥阵线无法被对方占领，前线可争夺，一条阵线只有被A占领，被B占领与中立3种状态.其中前线可容纳4个单位，指挥阵线为6个，总部不算单位
### 回合与行动
同KARDS

### 断后
当你在当前时间线的存活单位数少于对手，或手牌中没有能在当前时间线打出的牌时，可以执行「断后」：
- 每回合限一次，消耗 1 行动点；
- 牺牲当前时间线的一个友方单位（正常触发亡计）；
- 选择另一条时间线并切换过去。

这是留给劣势方的紧急逃生手段，不会替代「穿梭」牌；更强的牌仍然提供更灵活、更有收益的换线方式。

### 时间线系统
**整个对局有三条时间线，分别为：1990前，1991-2050，2050后**
每条时间线有一个对应战场，共三个战场
以下内容用ABC指代三条时间线
#### 历史事件系统
双方玩家可以篡改对方在此时间线发生的历史事件从而产生影响
如：美苏和平：关停美苏冷战

**以下是具体事件**
##### 大航海（A）0
**开启：**
无效果

**关闭：**
每回合失去一个行动点
##### 第二次世界大战（A）1
**开启：**
无效果

**关闭：**
本时间段所有单位具有+2+2，A后时间段所有单位具有-1-1
##### 美苏冷战（A）2
**开启：**
无效果

**关闭：**
回合开始时若处于本时间段及以后，额外获得2个行动点。B所有单位具有-1-1
##### 第三次世界大战（B）3
**开启：**
本时间段双方单位具有-1行动花费，A时双方所有手牌具有-2花费，C所有单位具有-3-2

**关闭：**
无效果

### 卡牌种类
**A**
#### 步兵
每回合选择移动或攻击一次

**A,B,C**
#### 坦克
一回合可以攻击与行动一次
#### 轰炸机
行动同步兵，攻击时无视距离限制，若该阵线有敌方战斗机，则无法攻击。攻击时不会受到反击伤害，无视“被守护”，被攻击时不会造成反击伤害
#### 战斗机
行动同步兵，攻击时无距离限制，可以主动攻击敌方轰炸机；轰炸机攻击目标阵线时若该阵线有敌方战斗机，会被战斗机拦截而无法攻击
#### 炮兵
同战斗机，攻击时不会受到反击伤害，无视“被守护”



### 词条
#### 闪击
具有**闪击**的单位部署后可立即行动
#### 预备
具有**预备**的单位可以直接部署至前线，**预备**单位不能拥有**闪击**
#### 灵活X
具有**灵活**的单位一回合可以移动X次且可以后退，一个单位最多可以拥有3**灵活**
#### 守护
具有**守护**的单位会使该阵线所有单位获得**被守护**，具有**被守护**的单位不能被单位攻击，**守护**单位不能具有**被守护**
#### 穿梭
具有**穿梭**的牌使用后可以选择并更改当前所处时间线。指令的穿梭先切换时间线，再在新时间线中结算效果；穿梭单位在部署时先切换时间线，再部署到新时间线并触发部署效果。
#### 部署
具有**部署**的单位部署时触发后续描述
#### 亡计
具有**亡计**的单位死亡后触发后续描述

---

## 运行

需要 Python 3.10+。

```powershell
python -m pip install -r requirements.txt
python run_game.py                      # 默认监听 0.0.0.0:8000，exe 模式下自动打开浏览器
python run_game.py --no-browser --port 8000
```

也可以使用 `launch_local.bat` / `launch_online.bat`。打包后的 exe 直接运行即可，局域网玩家用本机 IP + 端口访问。

> 如果更新前端后 Edge 等浏览器仍显示旧行为，先重启服务并在页面里按 `Ctrl+F5` 强制刷新一次。服务端已对首页和 `/static` 资源发送 `no-store`，`index.html` 里的本地 JS/CSS 也带版本参数，避免新旧文件混用。

## 开发与维护

### 卡牌数据与前后端同步

`game/Cards.py` 是卡牌效果、数值、文案的唯一来源：

- 服务端 `/api/card_info` 实时从 `Cards.py` 生成卡牌展示数据，前端优先请求这个接口；
- `frontend/js/card_info.json` 只作为接口不可用时的静态兜底；
- 修改 `Cards.py` 后重新导出静态兜底文件，并用 `--check` 确认已经同步：

```powershell
python tools/export_card_info.py
python tools/export_card_info.py --check
```

### DEBUG 与彩蛋牌

`game/Constants.json` 控制 DEBUG 开关（当前仓库内是 `true`，方便开发测试）：

- DEBUG 开启：彩蛋牌进入牌池（目前是 68 号「圣诞停火」，正式牌池会移除它）、整副牌池翻倍、双方初始行动点槽为 12；
- 可以在不改文件的情况下用环境变量覆盖：PowerShell `$env:WOC_DEBUG='1'`，cmd `set WOC_DEBUG=1`；
- 三个打包脚本会在 `dist` 中写入 `{"debug": false}` 的 `Constants.json`，并把 `bot_params.json` 放在 exe 同目录。正式发布后想开彩蛋，把 exe 旁边 `Constants.json` 改成 `true` 再启动即可。

### 人机参数与 (μ+λ) 进化训练

人机的启发式权重保存在 `server/bot_params.json`（打包后优先读取 exe 同目录的 `bot_params.json`），可以在不重新打包的情况下直接调整。

```powershell
# 默认 μ=24、λ=24（λ 默认等于 μ）；每代评估 μ+λ 个个体
python train_bot.py --generations 15 --population 24 --offspring 24 --games 12

# 也可以用 --mu/--lambda 别名，并限制同时运行的进程数
python train_bot.py --generations 30 --mu 16 --lambda 16 --games 12 --workers 8 --seed 42
python train_bot.py --out server/bot_params.json --baseline server/bot_params.json --init server/bot_params.json

# 想在 DEBUG 规则（彩蛋牌、12 行动点槽）下训练
python train_bot.py --debug --generations 10 --population 16 --offspring 16 --games 8
```

- 对局完全在内存中进行，不走 WebSocket、不做状态序列化、不渲染前端；
- 这是 (μ+λ) 进化策略：每代重新读取 `server/bot_params.json` 中上一代保存的冠军作为对手；μ 个父代通过随机复制 + 高斯变异产生 λ 个子代；父代和子代共 μ+λ 个都跟这个对手打；按适应度排序后，取前 μ 个作为下一代父代，训练不做交叉或锦标赛选择；
- 本代第一名立即写回 `server/bot_params.json`，下一代再以它为对手（第一代对手默认是现有参数/内置默认值）；
- 每代所有 μ+λ 个个体一次性提交给并行池评估。默认 `--workers` 等于 μ+λ；底层使用进程池而不是线程，因为对局是纯 Python CPU 密集型，线程会受 GIL 限制，并且当前游戏引擎使用进程级全局随机数和牌池状态；
- 人机在选择穿梭目标时会考虑目标时间线的可打手牌、双方兵力和场面价值，以及少量可进化偏好，避免永远忽略某条时间线；
- 人机的「断后」决策和亡计价值也纳入了参数训练：训练会进化 `rearguard_bias`、`rearguard_target_weight`、`rearguard_sacrifice_weight`、`rearguard_no_playable_bonus`、`rearguard_deathrattle_weight`，以及 `deathrattle_bias`、`deathrattle_draw_weight`、`deathrattle_ap_weight`；不再用固定阈值决定是否在卡手时逃生；
- 旧的 `server/bot_params.json` 缺少这些新基因时会先用默认值补齐；下一次训练会把它们一起进化并写回参数文件；
- 每个个体和对手打时左右手互换，按 `win_rate + 0.1 * 平均总部血量差` 计算适应度；
- 训练最后再用一组新的验证局，在最后一代对手和最后一代前几名中确认最终写入的参数；
- 服务器每个 AI 回合开始时都会重新读取参数文件，训练写入采用临时文件替换，因此后台训练无需重启服务器即可让 AI 用上新参数；
- 按 `Ctrl+C` 会中断训练并保存当前已得到的最优参数。

Windows 下让训练在后台跑、日志写入文件：

```powershell
Start-Process python -ArgumentList "train_bot.py --generations 20 --population 16 --offspring 16 --games 12" `
    -WorkingDirectory (Get-Location) -RedirectStandardOutput bot_train.log -RedirectStandardError bot_train.err
```

或 cmd：

```bat
start /B python train_bot.py --generations 20 --population 16 --offspring 16 --games 12 > bot_train.log 2>&1
```

平衡性统计工具（同样无头运行）：

```powershell
python tools/balance_report.py --games 400 --workers 8 --json-out balance.json
```

`deck_win_rate` 统计的是「这张牌分到某方初始牌堆时该方的胜率」（非 DEBUG 下每张牌每局只会分到一方牌堆，因此样本量接近对局数）；`play_win_rate` 是「这张牌被使用时使用方的胜率」，只作辅助参考。注意人机对事件开关类指令和 647 号宇宙这类功能牌的评价比较粗略，`plays` 或 `play_win_rate` 偏低可能只是 AI 不会用，不能直接当作卡牌强度结论。

本轮根据自对弈牌堆胜率做过的调整（详细数值以 `game/Cards.py` 为准）：

- 强-5 强击机：5/4 → 4/4；
- 豹2A4：6/6 → 6/5；
- ZTZ99A 主战坦克：6/7 → 6/6；
- 预备役部队：行动花费 0 → 1；
- 征兵动员：费用 2 → 3；
- 上甘岭战役：费用 4 → 3；
- 沙漠风暴：费用 5 → 4；
- 古筝行动：费用 6 → 4；
- 近卫第13步兵师：费用 5 → 6；
- 第120穿梭特遣队：费用 2 → 3。

本次新增的亡计单位：

- 断后通信兵：1 费 1/1，行动花费 1，A/B；亡计：抽 1 张牌；
- 时序工兵：2 费 2/2，行动花费 1，B/C；亡计：获得 1 个行动点。

这两张牌是给「断后」准备的牺牲素材：通信兵被牺牲后补一张牌，工兵在己方回合被断后时正好返还行动点。工兵如果在对方回合阵亡，获得的行动点通常会在己方下个回合开始时被重置，因此不会变成通用的跳费手段。两张新卡目前的插画是临时改绘占位，正式图可直接覆盖 `assets/cards/75.webp` 和 `assets/cards/76.webp`。

人机自对弈的卡牌胜率会随 AI 策略和整体环境变化，后续可以用上面的统计工具继续迭代，而不是只看单次结果改数值。

### 贴图压缩

`assets/cards` 下的卡图已经统一压缩为 WebP（最长边不超过 640，宽不超过 480），整体从约 134 MB 降到约 2.5 MB。替换或新增卡图后重新生成：

```powershell
python -m pip install pillow
python tools/compress_card_images.py
python tools/compress_card_images.py --quality 82 --max-width 480 --max-height 640 --keep-source
```

默认会生成 `assets/cards/<id>.webp` 并删除同名 png/jpg 源文件；前端引用的是 `.webp`。需要保留原图时加 `--keep-source`。原始 PNG 仍在 git 历史中，需要重新导出原图时可以从历史提交里找回。

### 自检与测试

```powershell
python tools/export_card_info.py --check
python -m unittest discover -s tests -v
```

测试会强制以正式规则（`WOC_DEBUG=0`）运行，覆盖卡牌数据同步、正式牌池完整切分、DEBUG 彩蛋牌、卡牌文案与效果实现、时间线事件的双方生效、房间生命周期、断线判负以及无头人机对局。

项目根目录的 `pyrightconfig.json` 固定了 `typeCheckingMode: strict`，与 VS Code/Pylance 的严格类型检查一致；当前全项目（包括 tests 和 tools）用 Pyright 1.1.414 检查为 0 errors。

### 部署与打包

- `build_exe.bat`：Windows x64；
- `build_win_x86.bat`：Windows x86（需要 32 位 Python 3.12）；
- `build_uos.sh`：UOS/Linux；
- 打包脚本都会把正式版 `Constants.json`（DEBUG 关闭）和 `bot_params.json` 放到输出目录；
- `WarOfChronos.spec` 是 PyInstaller 的参考 spec，包含前端、资源、常量和人机参数文件。


