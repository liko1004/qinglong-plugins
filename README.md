# qinglong-plugins

自用签到脚本，共 7 个，适配 **白虎面板**（[baihu-panel](https://github.com/engigu/baihu-panel)），同时兼容青龙。

## 脚本一览

| 脚本 | 站点 | 干什么 | 环境变量 |
|---|---|---|---|
| `99code.js` | gpt.api456.me | 领每日公益额度 | `CODE99_COOKIE` |
| `pttime.js` | www.pttime.org | PT 每日签到 | `PTTIME_COOKIE` |
| `u2-dmhy.js` | u2.dmhy.org | PT 每日签到 | `U2_COOKIE` |
| `azusa.js` | azusa.wiki | 无签到，只保号 | `AZUSA_COOKIE` |
| `xianyushop.js` | api.xianyushop.shop | 每日签到领余额 | `XIANYU_REFRESH_TOKEN` |
| `hyperdown_checkin.py` | hyperdown.net | 每日签到领流量 | `HYPERDOWN_COOKIE` |
| `doubao_checkin.py` | www.doubao.com | 天天领额度签到 | `DOUBAO_COOKIE` |

## 接白虎面板

**在面板 UI 里建最省事**：「定时任务 → 新建任务」，执行位置选本地，类型选 **仓库同步**，填：

```
https://github.com/liko1004/qinglong-plugins.git
```

保存后同步一次，白虎会扫每个脚本**头部前 15 行**的注释：

| 注释 | 作用 | 本仓库的写法 |
|---|---|---|
| `new Env('任务名')` | 任务名 | `任务名：new Env('豆包签到')` |
| `cron: 5 9 * * *` | 定时（5 位会自动补成 6 位秒级） | 脚本头部前 15 行内，本仓库在第 7 行 |
| 都抓不到时 | 回退用第一行注释或文件名 | —— |

三个前提条件：

1. **「目标路径」必须填成真实绝对路径**，比如 `/app/data/scripts`，不能留空、也不能填 `$SCRIPTS_DIR$`。留空时面板同步侧会把占位符替换掉，但注册侧不替换，会拿字面量 `$SCRIPTS_DIR$` 去 `pathExists`，判定不存在后**静默返回、一行日志都不打**。这个字段本地模式下是目录树选择器，手打无效，得在树里点到那个目录；
2. 仓库同步任务的 **「自动添加任务并解析元数据」** 开关必须打开（对应 `auto_add_cron`），**默认是关闭的**，不开就只拉文件、一个任务都不建；
3. 打开这个开关后，**必须在同一个对话框里至少选一个「运行语言环境」**（Python 3.13 / Node 23 之类），否则保存时会被拦下并提示「请先至少添加并选择一个运行语言环境和版本」。

开关在「调度策略」分组里，打开后提示语会变成「同步后将自动识别脚本中的 new Env("xxx") 和 cron 信息并注册任务」。它同时会把 `commenttotask` 一起置为 `true`——标准 Git 源少了这一项，解析器直接返回空。

任务执行命令由扩展名推断：`.py` → `python xxx.py`，`.js` → `node xxx.js`。容器里若只有 `python3` 没有 `python`，去任务里把命令改成 `python3 doubao_checkin.py` 这种。

同步完想确认有没有建上，看仓库同步任务这一次的执行日志，正常长这样：

```
开始扫描脚本并自动注册定时任务
[新增] 任务: 豆包签到 (doubao_checkin.py)
[新增] 任务: PTtime签到 (pttime.js)
...
扫描完成: [新增 7] [更新 0] [移除 0]
```

如果出现「扫描完成: [新增 0]」，说明开关没生效或没选语言环境，任务会在保存时被静默放弃。

> CLI 单独跑 `baihu reposync` 只同步文件、不注册任务（要带 `--task-id` 才走注册逻辑），日常用 UI 就行。

白虎不解析脚本里的环境变量名，`DOUBAO_COOKIE` 这些仍要在「环境变量 / 机密」里手动建。

## 接青龙面板

订阅管理里填同一个地址即可，任务名和 cron 的解析规则与上面一致。

两边有一点差别：青龙不会更新已建任务的名称和周期，改了声明要**删掉旧任务再同步**；白虎按脚本路径做 upsert，名字和 cron 会跟着仓库更新。

## 定时与任务名

| 脚本 | 任务名 | 定时 |
|---|---|---|
| `pttime.js` | PTtime签到 | 每天 07:50 |
| `u2-dmhy.js` | U2动漫花园签到 | 每天 07:51 |
| `azusa.js` | azusa保号 | 每天 07:52 |
| `99code.js` | 99code签到 | 每天 07:53 |
| `xianyushop.js` | 闲鱼接口API签到 | 每天 07:54 |
| `hyperdown_checkin.py` | Hyperdown签到 | 每天 07:55 |
| `doubao_checkin.py` | 豆包签到 | 每天 09:05 |

豆包的 09:05 是刻意的：官方的当日任务 9 点后才算新的一天，凌晨或跨午夜点击容易被判成「提前签到」，签了也不计数。手动跑不受这个限制。

cron 按容器时区解释，容器若是 UTC 会差 8 小时，记得 `TZ=Asia/Shanghai`。

## 依赖

纯 HTTP 的脚本只需要语言本体和个别 pip 包：

| 脚本 | 需要 |
|---|---|
| `hyperdown_checkin.py` | `pynacl` |
| `doubao_checkin.py` | `playwright` + Chromium（约 150MB） |
| 其余 | 无第三方依赖 |

白虎的装法：「语言依赖」页确认 Python 3 / Node 已就绪 →「依赖管理」里给对应语言装 `pynacl`、`playwright`。Chromium 得进「终端命令」执行：

```bash
# 白虎基础镜像是 debian bookworm-slim，缺 libatomic1，不装这步下面两条都会报
# "error while loading shared libraries: libatomic.so.1"
apt-get update && apt-get install -y libatomic1

python -m playwright install chromium
python -m playwright install-deps chromium
```

**一定要用 `python -m playwright`，不要直接敲 `playwright`。** 白虎的 Python 由 mise 托管在 `/opt/mise-base`，pip 装出来的 `playwright` 可执行文件落在解释器自己的 `bin` 目录里，不在 PATH 上，直接敲会报 `playwright: command not found`。`python -m playwright` 走的是同一份包，一定能找到。

下载慢就套镜像：

```bash
PLAYWRIGHT_DOWNLOAD_HOST=https://cdn.npmmirror.com/binaries/playwright python -m playwright install chromium
```

浏览器默认落在 `~/.cache/ms-playwright`（容器内即 `/root/.cache/ms-playwright`）。容器重建会丢，想跟着数据卷持久化就在安装和执行两边都设 `PLAYWRIGHT_BROWSERS_PATH=/app/data/ms-playwright`。

青龙同样的命令，进容器 `docker exec -it ql bash` 执行即可。

## Cookie 怎么拿（控制台一行命令）

绝大多数站点的套路都一样：浏览器登录后按 `F12`，切到 **Console（控制台）**，粘一行命令回车，把输出整段复制到面板的环境变量/机密里。

通用命令，绝大多数站点直接可用：

```js
document.cookie
```

输出形如 `c_secure_uid=xxxx; c_secure_pass=yyyy; c_secure_ssl=zzzz`，**整行照抄**就是变量的值。

嫌手动选文字麻烦，就在前面套一层 `copy()`，回车后已经进剪贴板了：

```js
copy(document.cookie)
```

PT 站（pttime / u2 / azusa）如果页面上还混着统计、广告之类的 cookie，只取登录用的那几个更干净：

```js
document.cookie.split('; ').filter(s => /^c_secure_/.test(s)).join('; ')
```

> 有两点要注意：
> - 标了 `HttpOnly` 的 Cookie 控制台读不到，这时输出会偏少甚至为空，改用 **Network → 刷新 → 任意请求 → Request Headers → `Cookie:`** 整行复制，那一段一定完整；
> - 命令要在站点自己的域名页面下执行（比如 `www.pttime.org`），在别的标签页跑拿到的会是别的站点的 cookie。

## 各脚本的凭证格式

### 99code.js —— `CODE99_COOKIE`

这个站除了 Cookie 还要一个 UID，两者必须属于同一账号，所以拼在同一个变量里，格式：

```
UID=<用户ID>,session=<会话值>
```

控制台粘这一行，直接把拼好的完整值放进剪贴板：

```js
copy('UID=' + JSON.parse(localStorage.user).id + ',session=' + (document.cookie.match(/session=([^;]*)/) || ['', ''])[1])
```

如果输出里 `session=` 后面是空的，说明它是 HttpOnly，去 **Application → Cookies → session** 复制值，手工拼成 `UID=xxx,session=yyy`。

> 站点强制校验 `New-Api-User` 请求头，UID 和 Cookie 对不上会直接 401。

### pttime.js —— `PTTIME_COOKIE`

控制台执行 `copy(document.cookie)`，粘到环境变量里即可，值形如：

```
c_secure_uid=xxxx; c_secure_pass=yyyy; c_secure_ssl=zzzz; c_secure_login=...
```

站点按 Cookie 认人，**不需要**填 UID（`PTTIME_UID` 是历史兼容项，不用管）。

### u2-dmhy.js —— `U2_COOKIE`

同 pttime，在 `u2.dmhy.org` 页面执行 `copy(document.cookie)`，整条粘进去：

```
c_secure_uid=xxxx; c_secure_pass=yyyy; ...
```

### azusa.js —— `AZUSA_COOKIE`

同 pttime，在 `azusa.wiki` 页面执行 `copy(document.cookie)`，整条粘进去。该站没有签到按钮，脚本只访问一次首页确认登录态、取一下魔力值，用于保号。

### xianyushop.js —— `XIANYU_REFRESH_TOKEN`

不是 Cookie，是登录后存在 localStorage 里的刷新令牌。登录 `api.xianyushop.shop` 后控制台执行：

```js
copy(localStorage.getItem('api_refresh_token'))
```

令牌已进剪贴板，**复制完立刻关掉这个标签页**——页面自动续期会把这条值轮换掉，标签页留着就会失效。

令牌是轮换式的，脚本会把续期后的新值存盘，下次优先读存档。存档路径按顺序取：

1. 环境变量 `XIANYU_TOKEN_FILE` 指定的路径；
2. 青龙：`$QL_DIR/data/token/xianyushop-token.json`；
3. 白虎等非青龙面板：脚本同目录下的 `xianyushop-token.json`。

路径不可写时脚本会直接中止（否则等于把令牌烧掉），此时设 `XIANYU_TOKEN_FILE` 指到一个可写目录。

### hyperdown_checkin.py —— `HYPERDOWN_COOKIE`

这个站没有可复用的 Cookie，变量里填**账号密码**：

```
账号,密码
```

依赖 `pynacl`，见上面「依赖」一节。

### doubao_checkin.py —— `DOUBAO_COOKIE`

纯 Cookie，但**必须含 `sessionid`**，而它是 `HttpOnly`，控制台里 `document.cookie` 读不到。正确拿法：

1. 在 `www.doubao.com` 登录，按 `F12` 切到 **Network**；
2. 刷新页面，随便点开一条 `doubao.com` 的请求；
3. **Request Headers → `Cookie:`** 整行复制，粘进环境变量。

值形如 `sessionid=xxxx; sessionid_ss=yyyy`，多余字段留着无妨，脚本只取登录态。

这个脚本要走浏览器，依赖比其他的重，见上面「依赖」一节。脚本已自带 `--no-sandbox` 与 `--disable-dev-shm-usage`，root 容器直接能跑。

可选变量：

- `DOUBAO_SAMANTHA` —— UA 里 `SamanthaDoubao/<版本>` 的版本号，默认 `2.38.18`。活动页靠这个标记判断是不是豆包电脑版，版本对不上会显示「该活动仅支持在豆包电脑版参与」，签到任务根本不出现。失败时优先照客户端「关于」里的版本号改。
- `DOUBAO_PC_VER` —— `doubao_pc_version` 参数，默认 `5.76.34`，一般不用动。
- `DOUBAO_DEBUG=1` —— 失败时把截图和结果 JSON 留在脚本目录，方便排查。

> 它走的是浏览器路线：起一个无头 Chromium 载入官方活动页，签名由页面自己算，脚本只用原生鼠标事件点一次「立即签到」。**纯 HTTP 请求一定失败**——服务端要验 Client Hints 自洽与事件可信度（`isTrusted`），缺任一项都回 `710010702`。
>
> 节流分两种：**页面导航**（打开活动页、签到后回查）失败会按 5/15/30 秒退避重试，导航是只读动作，多拉几次页面不会发出领取请求；**领取只提交一次、失败不重试**，重复点击只会加重风控。
>
> 点之前还有三道只读关卡，都是为了不把唯一一次提交浪费在错误点击上：
>
> 1. **被弹回就重开一次** —— 活动页若跳回 `/chat/`（登录态被踢回对话页），重开一次 `agent-explore?enter_method=fixed_entry`；再跳走就停手报错，绝不在错误页面上点。
> 2. **按钮先认标记再认文案** —— 优先在 `data-reward-code="daily_signin"` 卡片作用域里找（页面自己给的稳定标记，两个独立项目都在用），卡片缺失或卡片内没有可用按钮时，才退回「立即签到 / 签到领额度」精确文案。只接受唯一命中，0 个或多个都报错，不猜着点。
> 3. **落点要真属于按钮** —— 先 `scrollIntoView` 到视口中央，再用 `elementFromPoint` 确认按钮中心点上命中的确实是这个按钮。被活动弹窗、悬浮浮层盖住时算「点不到」，等 1.5 秒重探，最多探四次，仍被挡就停手。

## 多账号怎么配

统一规则：**同一个环境变量里用 `&` 分隔**，脚本按顺序逐个执行（串行，不并发）。

```
PTTIME_COOKIE   = cookie1&cookie2
U2_COOKIE       = cookie1&cookie2
AZUSA_COOKIE    = cookie1&cookie2
CODE99_COOKIE   = UID=1,session=aaa&UID=2,session=bbb
XIANYU_REFRESH_TOKEN = token1&token2
HYPERDOWN_COOKIE     = a@x.com,pw1&b@x.com,pw2
DOUBAO_COOKIE        = sessionid=aaa; sessionid_ss=bbb&sessionid=ccc; sessionid_ss=ddd
```

注意两点：

- Cookie 内部用 `;` 分隔各项，本身不含 `&`，所以用 `&` 拆分是安全的（豆包同理，`sessionid` 是纯十六进制）；
- 多账号时通知正文会按 `[账号1]`、`[账号2]` 分块，方便看哪个号出了问题。

## 通知

脚本自己排版并推送，标题形如 `豆包 【签到成功】`，正文每行一个全角 `【键：值】`：

```
【奖励：200 额度】
【签到日期：2026-12-05】
【累计：3100 额度】
【连续签到：2 天】
```

### 白虎面板

两种路子，二选一，**别同时开**：

**① 任务绑定通知（零代码，推荐）** ——「定时任务 → 编辑 → 通知配置」，勾选「成功时 / 失败时」，开「附带日志」。面板会把脚本 stdout 整段塞进「执行结果」推出来，省事；缺点是正文是原始日志，多一行 `===== 豆包 【签到成功】 =====` 这样的标题。

**② 脚本调用（保留干净排版）** —— 需要三个变量：

| 变量 | 在哪拿 |
|---|---|
| `BHPKG_NOTIFY_TOKEN` | 「消息推送 → 脚本调用说明」页可复制 |
| `BHPKG_NOTIFY_CHANNEL` | 「消息推送 → 渠道列表」里每个渠道的 ID |
| `BHPKG_NOTIFY_URL` | 可选，默认 `http://localhost:8052/api/v1/notify/send`；改过 `BH_SERVER_PORT` 才需要填 |

脚本直接 POST 到上面这个接口，**不需要** `baihu builtininstall` 装助手库。

> 如果只用了 ①，**不要**再配 `BHPKG_NOTIFY_TOKEN`，否则面板和脚本各推一次，微信会收到两条。

### 青龙面板

「系统设置 → 通知配置」启用并测试一个渠道即可，脚本自动走 `QLAPI`。

两边都没配时脚本静默跳过推送，日志里不留任何提示，退出状态不受影响。

## 安全

Cookie、token、账号密码只放在面板的环境变量/机密里，不要写进脚本，也不要提交到仓库（`.gitignore` 已屏蔽 `cookie*`、`ck*`、`*.token`、`xianyushop-token.json` 等文件）。
