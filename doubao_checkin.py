#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
豆包「天天领额度」每日签到 —— 白虎面板，兼容青龙
任务名：new Env('豆包签到')

cron: 5 9 * * *

变量：DOUBAO_COOKIE    豆包网页登录 Cookie，必须含 sessionid；多账号用 & 分隔
      DOUBAO_SAMANTHA  UA 里 SamanthaDoubao 的版本号，默认 2.38.18
      DOUBAO_PC_VER    doubao_pc_version 参数，默认 5.76.34
      DOUBAO_DEBUG     设为 1 时把截图与结果 JSON 留在脚本目录
通知：白虎 —— BHPKG_NOTIFY_TOKEN / BHPKG_NOTIFY_CHANNEL，在「消息推送 → 脚本调用」取；
      青龙 —— 面板「系统设置 → 通知配置」启用渠道，脚本自动走 QLAPI。

依赖：pip install playwright
      playwright install chromium
      playwright install-deps chromium

原理：不伪造任何签名。起一个独立 Chromium 载入官方活动页，让页面 SDK
自己生成 msToken / a_bogus，脚本只做三件事——
  1. 用 Emulation.setUserAgentOverride 把 UA 与 userAgentMetadata 一起写成
     豆包 PC 客户端（只改 UA 文本会清空 Client Hints，必失败）；
  2. 注入 Cookie（域必须是 .doubao.com）；
  3. 用原生鼠标事件（move → down → up）点一次「立即签到」。
任一条件不满足，领取接口都会回 710010702，即服务端判定「不可信用户事件」。

点击前还有三道只读关卡，都是为了不把唯一一次提交浪费在错误点击上：
  · 活动页被弹回 /chat/ 时最多重开一次，仍跳走就停止；
  · 按钮先按 data-reward-code="daily_signin" 卡片作用域找，卡片缺失才退回文案；
  · 用 elementFromPoint 确认落点确实属于按钮本身，被浮层挡住就不点。

导航（打开页面、回查）是只读动作，失败按 5/15/30 秒退避重试；领取只提交一次，
失败不重试 —— 重复提交不解决问题，只会加重风控。

定时放在 09:05：官方的当日任务在 9 点后才算新的一天，凌晨或跨午夜点击容易被
判成「提前签到」，签了也不算数。手动跑不受时间限制，什么时候都可以。
"""

import builtins
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("缺少依赖 playwright，请先在面板容器里执行：")
    print("  pip install playwright")
    print("  playwright install chromium")
    print("  playwright install-deps chromium")
    sys.exit(1)

SITE = "豆包"
# enter_method=fixed_entry 是活动页自己的固定入口参数：带它打开，登录态恢复后
# 页面不会在 /pc/agent-explore 与 /chat/ 之间来回跳，少一次白跑。
ACTIVITY_URL = "https://www.doubao.com/pc/agent-explore?enter_method=fixed_entry"
PROBE_URL = "https://www.doubao.com/"
DETAIL_BODY = {"campaign_group_code": "pc_incentive_task_mvp_v3"}

DETAIL_JS = """async ([qs, body]) => {
    const r = await fetch('/alice/ug/campaign/v3/detail/?' + qs, {
        method: 'POST',
        headers: {'Content-Type': 'application/json', 'Agw-Js-Conv': 'str'},
        body: JSON.stringify(body),
        credentials: 'include'
    });
    const t = await r.text();
    try { return {status: r.status, json: JSON.parse(t)}; }
    catch (e) { return {status: r.status, text: t.slice(0, 300)}; }
}"""

META_JS = """async () => {
    const d = navigator.userAgentData;
    if (!d) return null;
    const h = await d.getHighEntropyValues([
        'brands','fullVersionList','fullVersion','platform',
        'platformVersion','architecture','model','bitness','wow64','mobile'
    ]);
    return {ua: navigator.userAgent, ...h};
}"""

ACCOUNTS = [s.strip() for s in os.environ.get("DOUBAO_COOKIE", "").split("&") if s.strip()]
SAMANTHA = os.environ.get("DOUBAO_SAMANTHA", "2.38.18").strip() or "2.38.18"
PC_VER = os.environ.get("DOUBAO_PC_VER", "5.76.34").strip() or "5.76.34"
DEBUG = os.environ.get("DOUBAO_DEBUG", "").strip() in ("1", "true", "yes")


# ---------------------------------------------------------------- 工具

def norm_cookie(raw):
    """规整成 a=b; c=d，去掉 Cookie: 前缀与换行。"""
    s = str(raw or "").strip()
    s = re.sub(r"^\s*cookie\s*:\s*", "", s, flags=re.I)
    s = re.sub(r"[\r\n]+", " ", s)
    return re.sub(r"\s*;\s*", "; ", s).strip().rstrip(";")


def cookie_list(ck):
    out = []
    for part in [x for x in ck.split(";") if "=" in x]:
        k, v = part.split("=", 1)
        out.append({
            "name": k.strip(),
            "value": v.strip(),
            # 必须 .doubao.com：host-only 会让页面在 /pc/agent-explore 与 /chat/ 反复跳
            "domain": ".doubao.com",
            "path": "/",
            "secure": True,
            "sameSite": "None",
        })
    return out


def mask(ck):
    names = [p.split("=", 1)[0].strip() for p in ck.split(";") if "=" in p]
    more = "…" if len(names) > 5 else ""
    return "%d 项（%s%s）" % (len(names), ", ".join(names[:5]), more)


def seed_of(ck):
    import hashlib
    return hashlib.sha256(ck.encode()).hexdigest()[:16]


def fix_brands(items):
    """补上真实 Chrome 的 Google Chrome 声明。

    Playwright 自带 Chromium 的 brands 只有 Chromium + Not/A)Brand，
    无头模式下 UA 还带 HeadlessChrome。真实 Chrome 的 sec-ch-ua 里
    Chromium 与 Google Chrome 同时存在，缺一个就是矛盾指纹。
    """
    fixed = []
    for it in items or []:
        b = str(it.get("brand", ""))
        if "Headless" in b:
            b = "Google Chrome"
        fixed.append({"brand": b, "version": str(it.get("version", ""))})
    if not any(x["brand"] == "Google Chrome" for x in fixed):
        chromium = next((x for x in fixed if x["brand"] == "Chromium"), None)
        if chromium:
            fixed.insert(0, {"brand": "Google Chrome", "version": chromium["version"]})
    seen, uniq = set(), []
    for it in fixed:
        key = (it["brand"], it["version"])
        if key not in seen:
            seen.add(key)
            uniq.append(it)
    return uniq


def build_override(meta, samantha):
    ua = (meta.get("ua") or "").replace("HeadlessChrome", "Chrome")
    if "SamanthaDoubao/" in ua:
        ua = re.sub(r"SamanthaDoubao/[\d.]+", "SamanthaDoubao/" + samantha, ua)
    else:
        ua = ua.strip() + " SamanthaDoubao/" + samantha
    md = {
        "brands": fix_brands(meta.get("brands")),
        "fullVersionList": fix_brands(meta.get("fullVersionList")),
        "fullVersion": meta.get("fullVersion") or "",
        "platform": meta.get("platform") or "Windows",
        "platformVersion": meta.get("platformVersion") or "10.0.0",
        "architecture": meta.get("architecture") or "x86",
        "model": meta.get("model") or "",
        "mobile": bool(meta.get("mobile", False)),
        "bitness": meta.get("bitness") or "64",
        "wow64": bool(meta.get("wow64", False)),
    }
    return ua, md


def apply_override(ctx, page, ua, md):
    """UA 文本与 metadata 必须一起写，Client Hints 才不会被清空。"""
    cdp = ctx.new_cdp_session(page)
    cdp.send("Emulation.setUserAgentOverride", {
        "userAgent": ua,
        "acceptLanguage": "zh-CN,zh;q=0.9",
        "platform": "Win32",
        "userAgentMetadata": md,
    })


def detail_qs(seed, samantha, pc_ver):
    """detail 接口必需的平台参数。

    少了这串 query 服务端回 code=1 / invalid param，很容易被误判成登录失效。
    web_id / tea_uuid 由 Cookie 指纹派生，保证同号稳定、异号不撞。
    """
    import hashlib
    from urllib.parse import urlencode
    h = hashlib.sha256(("doubao-dev:" + seed).encode()).digest()
    return urlencode({
        "version_code": "20800", "language": "zh",
        "device_platform": "web", "doubao_device_platform": "web",
        "aid": "497858", "real_aid": "497858",
        "pkg_type": "release_version",
        "pc_version": samantha, "doubao_pc_version": pc_ver,
        "samantha_web": "1", "web_platform": "desktop",
        "use-olympus-account": "1", "web_tab_id": "0",
        "device_id": "", "region": "", "sys_region": "",
        "web_id": "76" + "".join(str(b % 10) for b in h[:8]),
        "tea_uuid": "".join(str(b % 10) for b in h[8:16]).ljust(16, "7"),
    })


def baihu_notify(title, content):
    """白虎面板「脚本调用」推送。

    只认 BHPKG_NOTIFY_TOKEN / BHPKG_NOTIFY_CHANNEL 两个环境变量，不 import
    baihu 助手库——省掉 baihu builtininstall，也不会因为缺库报错。变量没配
    就返回 False，由调用方退回青龙 QLAPI，两个面板共用同一份脚本。
    """
    token = os.environ.get("BHPKG_NOTIFY_TOKEN", "").strip()
    channel = os.environ.get("BHPKG_NOTIFY_CHANNEL", "").strip()
    if not (token and channel):
        return False

    url = (os.environ.get("BHPKG_NOTIFY_URL", "").strip()
           or "http://localhost:8052/api/v1/notify/send")
    body = json.dumps({"channel_id": channel, "title": title,
                       "content": content}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "notify-token": token})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            status, raw = r.status, r.read().decode("utf-8", "replace")
    except Exception as e:
        print("[通知] 白虎推送异常：%s" % e)
        return False

    try:
        js = json.loads(raw) if raw.strip().startswith("{") else {}
    except ValueError:
        js = {}
    if status >= 300 or js.get("code", 200) != 200:
        print("[通知] 白虎推送失败：%s" % (raw[:200] or "HTTP %s" % status))
        return False
    return True


def notify(title, content):
    content = "" if content is None else str(content)
    print("\n===== %s =====\n%s" % (title, content))

    if baihu_notify(title, content):
        return

    # QLAPI 由青龙注入在 builtins，不在模块 globals
    qlapi = getattr(builtins, "QLAPI", None) or globals().get("QLAPI")
    if qlapi is None:
        return
    for fn in ("systemNotify", "notify"):
        f = getattr(qlapi, fn, None)
        if not callable(f):
            continue
        try:
            res = f({"title": title, "content": content})
        except Exception as e:
            print("[通知] 推送异常：%s" % e)
            continue
        if not isinstance(res, dict) or res.get("code", 200) == 200:
            return
        print("[通知] 推送失败(code=%s)：%s —— 请到面板的通知配置里启用并测试一个渠道"
              % (res.get("code"), res.get("message") or "未知原因"))
        return


def save_debug(name, page, data):
    if not DEBUG:
        return
    try:
        base = Path(__file__).resolve().parent
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        png = base / ("doubao-%s-%s.png" % (name, ts))
        page.screenshot(path=str(png))
        (base / ("doubao-%s-%s.json" % (name, ts))).write_text(
            json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print("[调试] 已保存 %s" % png.name)
    except Exception as e:
        print("[调试] 保存失败：%s" % e)


# ---------------------------------------------------------------- 单账号

NAV_BACKOFF = (5, 15, 30)
CLICK_LABELS = ("立即签到", "签到领额度")


def goto_retry(page, url, who, label, timeout, backoff=NAV_BACKOFF,
               wait_until="domcontentloaded"):
    """打开页面失败时按退避重试。

    只用于导航这类只读动作：重试不会发出领取请求，最多多拉几次活动页。
    """
    last = None
    for i in range(len(backoff) + 1):
        try:
            page.goto(url, wait_until=wait_until, timeout=timeout)
            return
        except Exception as e:
            last = e
            if i >= len(backoff):
                break
            print("[%s] %s失败：%s —— %d 秒后重试（第 %d/%d 次）"
                  % (who, label, str(e).splitlines()[0][:120],
                     backoff[i], i + 1, len(backoff)))
            time.sleep(backoff[i])
    raise last


BUTTON_JS = """() => {
    const WANTED = %s;
    const norm = (s) => (s || '').replace(/\\s/g, '');
    if (location.origin !== 'https://www.doubao.com'
        || location.pathname !== '/pc/agent-explore') {
        return {wrongOrigin: true, href: location.href.slice(0, 120)};
    }
    const usable = (el) => !el.disabled
        && el.getAttribute('aria-disabled') !== 'true'
        && el.getClientRects().length > 0
        && getComputedStyle(el).visibility !== 'hidden'
        && getComputedStyle(el).display !== 'none';
    const CARDS = '[data-reward-code="daily_signin"]';

    // 1) 卡片作用域：data-reward-code 是页面自己给的稳定标记，比文案可靠
    const pool = [];
    let via = 'card';
    for (const card of document.querySelectorAll(CARDS)) {
        for (const el of card.querySelectorAll('button, [role="button"]')) {
            if (usable(el) && /签到|领取/.test(norm(el.textContent))) pool.push(el);
        }
    }
    // 2) 卡片缺失或卡片内没有可用按钮时，退回全文案精确匹配
    if (!pool.length) {
        via = 'label';
        for (const el of document.querySelectorAll('button, [role="button"]')) {
            if (usable(el) && WANTED.includes(norm(el.textContent))) pool.push(el);
        }
    }
    if (pool.length !== 1) {
        return {count: pool.length, via: via, cards: document.querySelectorAll(CARDS).length};
    }
    // 3) 落点校验：滚到视口中央再取中心点，确认这个点确实属于按钮本身
    const el = pool[0];
    el.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
    const r = el.getBoundingClientRect();
    const x = r.x + r.width / 2, y = r.y + r.height / 2;
    const hit = document.elementFromPoint(x, y);
    // 只认「按钮自己」或按钮内部的子元素；命中的是别的（浮层、父容器、
    // pointer-events:none 时透出的底层）都算点不到
    const onButton = Boolean(hit) && (hit === el || el.contains(hit));
    return {
        count: 1, via: via, label: norm(el.textContent).slice(0, 20),
        x: x, y: y,
        blocked: !(x >= 0 && y >= 0 && x < innerWidth && y < innerHeight) || !onButton,
        hit: hit ? (hit.tagName + '.' + String(hit.className || '').slice(0, 40)) : '',
    };
}""" % json.dumps(list(CLICK_LABELS), ensure_ascii=False)


def probe_button(page):
    """探查签到按钮的落点，返回 {count, via, x, y, blocked, wrongOrigin...}。

    先按 data-reward-code="daily_signin" 卡片作用域找，卡片缺失或卡片内没有可用
    按钮时退回「立即签到 / 签到领额度」精确文案。只接受唯一命中：0 个或多个都
    不点；落点被浮层挡住（elementFromPoint 命中的不是按钮）也不点。
    """
    return page.evaluate(BUTTON_JS) or {}


def run_one(browser, raw):
    ck = norm_cookie(raw)
    tag = seed_of(ck)
    who = "Cookie " + mask(ck) + " 指纹 " + tag

    if "sessionid=" not in ck:
        return {"status": "配置缺失",
                "err": "Cookie 里没有 sessionid=，这不是豆包登录态。\n"
                       "sessionid 是 HttpOnly，控制台读不到，要从 F12 → Network → "
                       "任意请求 → Request Headers 里的 Cookie 整行复制。"}

    ctx = browser.new_context(
        viewport={"width": 1280, "height": 1000},
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        # 不传 user_agent：UA 只能在 CDP 层与 metadata 一起改
    )
    page = ctx.new_page()
    print("[%s] 开始" % who)
    try:
        # 1) 读浏览器真实 UA 元数据，注入客户端指纹
        goto_retry(page, PROBE_URL, who, "打开探测页", 60000, backoff=(5, 15))
        meta = page.evaluate(META_JS)
        if not meta:
            return {"status": "环境异常",
                    "err": "读不到 navigator.userAgentData，浏览器不是 Chromium 内核。"}

        ua, md = build_override(meta, SAMANTHA)
        apply_override(ctx, page, ua, md)

        # 2) 回读确认注入生效，不生效就没必要往下走
        goto_retry(page, PROBE_URL, who, "回读探测页", 60000, backoff=(5, 15))
        chk = page.evaluate(META_JS) or {}
        got_ua = chk.get("ua", "")
        brands = json.dumps(chk.get("brands"), ensure_ascii=False)
        if "SamanthaDoubao/" + SAMANTHA not in got_ua or "Headless" in brands:
            return {"status": "环境异常",
                    "err": "UA / Client Hints 注入未生效：\n  UA: %s\n  brands: %s"
                           % (got_ua, brands)}

        # 3) 注入 Cookie 并打开活动页
        ctx.add_cookies(cookie_list(ck))
        goto_retry(page, ACTIVITY_URL, who, "打开活动页", 90000)
        page.wait_for_timeout(6000)

        try:
            body = page.inner_text("body")
        except Exception:
            body = ""

        if "仅支持在豆包电脑版参与" in body:
            return {"status": "环境异常",
                    "err": "活动页判定当前不是豆包电脑版，签到任务不出现。\n"
                           "把 DOUBAO_SAMANTHA 改成你客户端「关于」里的版本号再跑。"}

        # 4) 只读查状态
        qs = detail_qs(seed_of(ck), SAMANTHA, PC_VER)
        st = page.evaluate(DETAIL_JS, [qs, DETAIL_BODY])
        if st.get("text"):
            return {"status": "查询失败",
                    "err": "活动查询返回非 JSON（HTTP %s）：%s"
                           % (st.get("status"), st["text"][:200])}
        js = st.get("json") or {}
        code = js.get("code")
        if code == 710012001:
            return {"status": "登录失效",
                    "err": "Cookie 过期，请重新从浏览器抓一次 sessionid。"}
        if code not in (0, None):
            return {"status": "查询失败",
                    "err": "活动查询 code=%s msg=%s" % (code, js.get("msg"))}

        data = js.get("data") or {}
        tasks = data.get("tasks") or []
        sign = next((t for t in tasks if t.get("task_kind") == "daily_signin"), None)
        if not sign:
            kinds = [t.get("task_kind") for t in tasks]
            return {"status": "无签到任务",
                    "err": "账号没有「每日签到」任务，现有任务：%s\n"
                           "该玩法只对个人版豆包开放，工作版 / 飞书企业号没有。" % kinds}

        dc = sign.get("daily_checkin") or {}
        reward = (dc.get("reward") or {}).get("reward_amount")
        total = (data.get("progress") or {}).get("total_amount")
        streak = dc.get("continuous_days")
        print("[%s] 今日已签=%s 奖励=%s 累计=%s"
              % (who, dc.get("checked_in_today") is True, reward, total))

        def lines(extra=()):
            out = list(extra)
            if total is not None:
                out.append("【累计：%s 额度】" % total)
            if streak not in (None, ""):
                out.append("【连续签到：%s 天】" % streak)
            return out

        if dc.get("checked_in_today") is True:
            last = dc.get("last_checkin_date")
            extra = ["【今日：已签到】"]
            if last:
                extra.append("【签到日期：%s】" % last)
            return {"status": "已签到", "body": lines(extra)}

        # 5) 原生鼠标事件点一次，不重试
        # 点之前把落点确认干净：被弹回 /chat/ 就重开一次活动页，按钮被浮层挡住
        # 就等一会儿再探。这些动作都不发领取请求，只有「点」那一下是唯一的。
        reopened = False
        spot, probe = None, {}
        for _ in range(4):
            probe = probe_button(page)
            if probe.get("wrongOrigin"):
                if reopened:
                    save_debug("bounce", page, {"probe": probe})
                    return {"status": "环境异常",
                            "err": "活动页重开一次后仍被弹回（%s），已停止，"
                                   "没有发出领取请求。请手动打开活动页确认状态。"
                                   % probe.get("href", "?")}
                reopened = True
                print("[%s] 活动页被弹回，重开一次" % who)
                goto_retry(page, ACTIVITY_URL, who, "重开活动页", 90000)
                page.wait_for_timeout(6000)
                continue
            if probe.get("count") == 1 and not probe.get("blocked"):
                spot = probe
                break
            if (probe.get("count") or 0) > 1:
                break                       # 多个命中，说明页面变了，不猜
            page.wait_for_timeout(1500)     # 可能还在渲染，或浮层未散，重探一次

        if spot is None:
            save_debug("button", page, {"probe": probe})
            if (probe.get("count") or 0) > 1:
                err = "页面上有 %d 个可用的签到按钮，无法确认点哪个，已停止。" % probe["count"]
            elif probe.get("blocked"):
                err = "签到按钮的落点被浮层挡住或不在视口内，点了也是空点，已停止。"
            else:
                err = "找不到「立即签到」按钮，不做猜测性点击。"
            return {"status": "领取失败",
                    "err": err + "\n探测：%s" % json.dumps(probe, ensure_ascii=False)}

        cx, cy = spot["x"], spot["y"]
        print("[%s] 落点 (%.0f, %.0f) 来源=%s 文案=%s"
              % (who, cx, cy, spot.get("via"), spot.get("label")))

        hits = []

        def on_resp(r):
            if "landing/checkin" in r.url:
                try:
                    body_text = r.text()[:600]
                except Exception:
                    body_text = "<body unavailable>"
                hits.append({"status": r.status, "body": body_text})

        page.on("response", on_resp)
        page.mouse.move(cx, cy, steps=10)   # 制造真实移动轨迹
        page.wait_for_timeout(120)
        page.mouse.down()
        page.wait_for_timeout(70)
        page.mouse.up()
        page.wait_for_timeout(8000)

        ok = False
        for h in hits:
            print("[%s] 领取响应 HTTP %s %s" % (who, h["status"], h["body"]))
            try:
                b = json.loads(h["body"])
                d = b.get("data") or {}
                if b.get("code") == 0 and (d.get("idempotent") is False
                                           or d.get("checked_in") is True):
                    ok = True
            except Exception:
                pass

        # 6) 回查确认是否真到账（只读，可退避重试）
        goto_retry(page, ACTIVITY_URL, who, "回查活动页", 90000, backoff=(5, 15))
        page.wait_for_timeout(4000)
        after = page.evaluate(DETAIL_JS, [qs, DETAIL_BODY]).get("json") or {}
        d2 = after.get("data") or {}
        t2 = next((t for t in (d2.get("tasks") or [])
                   if t.get("task_kind") == "daily_signin"), None)
        dc2 = (t2 or {}).get("daily_checkin") or {}
        ok2 = dc2.get("checked_in_today")
        total2 = (d2.get("progress") or {}).get("total_amount")
        print("[%s] 回查 今日已签=%s 累计=%s（点击前 %s）" % (who, ok2, total2, total))

        if not (ok or ok2 is True):
            save_debug("fail", page, {"hits": hits, "after": after})
            return {"status": "领取失败",
                    "err": "领取被服务端拒绝%s。这通常是环境或账号限制，"
                           "连续重试只会加重风控，请勿反复运行。"
                           % (("（%s）" % hits[0]["body"][:120]) if hits else "（无请求发出）")}

        # 通知里的累计与连续天数以回查为准
        if isinstance(total2, int):
            total = total2
        if dc2.get("continuous_days") not in (None, ""):
            streak = dc2["continuous_days"]

        got = dc2.get("reward_amount") or reward
        extra = ["【奖励：%s 额度】" % (got if got not in (None, "") else "已领取"),
                 "【签到日期：%s】" % (dc2.get("checkin_date")
                                   or datetime.now().strftime("%Y-%m-%d"))]
        return {"status": "签到成功", "body": lines(extra)}
    finally:
        try:
            ctx.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 入口

def main():
    if not ACCOUNTS:
        notify(SITE + " 【配置缺失】",
               "请配置环境变量 DOUBAO_COOKIE，格式 sessionid=...; sessionid_ss=...，"
               "多账号用 & 分隔。")
        return

    print("豆包签到：%d 个账号，SamanthaDoubao/%s，doubao_pc_version=%s"
          % (len(ACCOUNTS), SAMANTHA, PC_VER))

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage",
                      "--disable-blink-features=AutomationControlled"],
            )
            results = []
            for raw in ACCOUNTS:
                try:
                    results.append(run_one(browser, raw))
                except Exception as e:
                    results.append({"status": "执行失败", "err": "执行异常：%s" % e})
            browser.close()
    except Exception as e:
        notify(SITE + " 【环境异常】",
               "浏览器启动失败：%s\n\n请在面板容器里执行：\n"
               "pip install playwright\n"
               "playwright install chromium\n"
               "playwright install-deps chromium" % str(e).splitlines()[0][:200])
        return

    many = len(results) > 1
    has_err = any(r.get("err") for r in results)
    statuses = {r["status"] for r in results if not r.get("err")}
    if many:
        head = SITE + " 【%s】" % (
            statuses.pop() if not has_err and len(statuses) == 1 else "签到结果")
    else:
        head = SITE + " 【%s】" % ("执行失败" if has_err else results[0]["status"])

    blocks = []
    for i, r in enumerate(results):
        who = "[账号%d]\n" % (i + 1) if many else ""
        blocks.append(who + (r["err"] if r.get("err") else "\n".join(r.get("body") or [])))
    notify(head, "\n\n".join(blocks))


if __name__ == "__main__":
    main()
