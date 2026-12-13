"""百度贴吧核心只读查询与进吧查找引擎（免登录可用，可选 BDUSS）。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import time
import unicodedata
import urllib.request
from typing import Any, Optional
from urllib.parse import quote

import aiotieba

logging.getLogger("aiotieba").setLevel(logging.ERROR)

BDUSS_FILE = os.path.expanduser("~/.tieba_bduss")


def _patch_aiotieba_enums() -> None:
    """兼容贴吧服务端新增的未知枚举值，避免整页解析因 ValueError 失败。"""
    from aiotieba import enums as E

    targets = (
        (E.PrivReply, E.PrivReply.ALL),
        (E.PrivLike, E.PrivLike.PUBLIC),
        (E.Gender, E.Gender.UNKNOWN),
    )
    for enum_cls, fallback in targets:
        v2m = enum_cls._value2member_map_
        for v in range(0, 64):
            v2m.setdefault(v, fallback)


_patch_aiotieba_enums()


def resolve_bduss(explicit_bduss: str = "") -> str:
    """BDUSS 来源优先级：命令行 --bduss > 环境变量 TIEBA_BDUSS > ~/.tieba_bduss。只读查询可为空。"""
    if explicit_bduss and explicit_bduss.strip():
        return explicit_bduss.strip()
    env_b = os.environ.get("TIEBA_BDUSS", "").strip()
    if env_b:
        return env_b
    try:
        with open(BDUSS_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _client(bduss: str = "") -> aiotieba.Client:
    return aiotieba.Client(resolve_bduss(bduss))


def parse_tid(raw: str | int) -> int:
    """解析帖子 tid，支持纯数字或贴吧链接（如 https://tieba.baidu.com/p/1234567890）。"""
    s = str(raw).strip()
    if s.isdigit():
        return int(s)
    m = re.search(r"/p/(\d+)", s)
    if m:
        return int(m.group(1))
    m = re.search(r"(?:^|[?&])kz=(\d+)", s)
    if m:
        return int(m.group(1))
    raise ValueError(f"无法解析帖子 tid: {raw}（请传入纯数字 tid 或 tieba.baidu.com/p/xxx 链接）")


def parse_time(s: Optional[str]) -> Optional[int]:
    """解析时间字符串：'2026-01-01' / '2026-01-01 12:00' / '7d' / '24h' / '30m' / Unix 时间戳。"""
    if not s:
        return None
    s = s.strip()
    if s.isdigit():
        return int(s)
    m = re.match(r"^(\d+)\s*(d|h|m)$", s, re.IGNORECASE)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        secs = {"d": 86400, "h": 3600, "m": 60}[unit]
        return int(time.time()) - n * secs
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return int(time.mktime(time.strptime(s, fmt)))
        except ValueError:
            continue
    raise ValueError(f"无法解析时间: {s}（支持 7d / 24h / 30m / 2026-01-01）")


def _ts_str(ts: int) -> str:
    if not ts:
        return ""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").lower()


def _user_names(user_obj: Any) -> tuple[str, str, str]:
    """返回 (显示名, 用户名, 昵称)。"""
    if not user_obj:
        return "?", "", ""
    uname = getattr(user_obj, "user_name", "") or ""
    nick = (
        getattr(user_obj, "nick_name_new", "")
        or getattr(user_obj, "nick_name", "")
        or getattr(user_obj, "show_name", "")
        or ""
    )
    show = nick or uname or "?"
    return show, uname, nick


def _extract_images(obj: Any) -> list[str]:
    """提取帖子或楼层中的图片 URL 列表。"""
    contents = getattr(obj, "contents", None)
    imgs = getattr(contents, "imgs", None) if contents is not None else None
    if not imgs:
        return []
    urls: list[str] = []
    for img in imgs:
        url = (
            getattr(img, "origin_src", "")
            or getattr(img, "big_src", "")
            or getattr(img, "src", "")
        )
        if url:
            urls.append(url)
    return urls


# ── 贴吧信息与分区 ──────────────────────────────────────────────────────────


async def get_tabs(fname: str, bduss: str = "") -> list[dict[str, Any]]:
    """获取吧内分区列表：[{id, name}]。"""
    async with _client(bduss) as c:
        res = await c.get_tab_map(fname)
        raw = getattr(res, "map", None)
        if raw is None:
            raw = res if isinstance(res, dict) else {}
        return [
            {"id": int(i), "name": n}
            for n, i in raw.items()
            if n and str(i).isdigit() and int(i) > 0
        ]


async def get_forum_info(fname: str, bduss: str = "") -> dict[str, Any]:
    """获取贴吧基本信息与分区表。"""
    async with _client(bduss) as c:
        info = await c.get_forum_detail(fname)
        tabs_res = await c.get_tab_map(fname)
        raw_tabs = getattr(tabs_res, "map", None)
        if raw_tabs is None:
            raw_tabs = tabs_res if isinstance(tabs_res, dict) else {}
        tabs = [
            {"id": int(i), "name": n}
            for n, i in raw_tabs.items()
            if n and str(i).isdigit() and int(i) > 0
        ]
        return {
            "fname": getattr(info, "fname", "") or fname,
            "fid": getattr(info, "fid", 0),
            "member_num": getattr(info, "member_num", 0),
            "post_num": getattr(info, "post_num", 0),
            "tabs": tabs,
        }


# ── 帖子列表与进吧扫描 ─────────────────────────────────────────────────────


async def get_threads(
    fname: str,
    count: int = 20,
    page: int = 1,
    sort: int = 0,
    good_only: bool = False,
    after: Optional[int] = None,
    before: Optional[int] = None,
    tab: Optional[str] = None,
    max_pages: int = 1,
    concurrency: int = 5,
    skip_top: bool = False,
    bduss: str = "",
) -> list[dict[str, Any]]:
    """获取贴吧帖子列表，支持分区过滤、时间过滤与并发翻页。"""
    tab_id = None
    if tab not in (None, "", 0, "0"):
        if str(tab).isdigit():
            tab_id = int(tab)
        else:
            tabs = await get_tabs(fname, bduss=bduss)
            name2id = {t["name"]: t["id"] for t in tabs}
            if tab not in name2id:
                raise RuntimeError(
                    f"该吧没有名为「{tab}」的分区；可用分区: {'、'.join(name2id) or '无'}"
                )
            tab_id = name2id[tab]

    pages_budget = max(1, int(max_pages or 1))
    rn = 30
    width = 1 if pages_budget == 1 else max(1, min(int(concurrency or 5), 10))

    async with _client(bduss) as c:
        async def fetch(p: int):
            try:
                th = await c.get_threads(fname, pn=p, rn=rn, sort=sort, is_good=good_only)
                has_more = bool(getattr(getattr(th, "page", None), "has_more", False))
                return p, list(th), has_more, getattr(th, "err", None)
            except Exception as e:
                return p, [], True, e

        async def fetch_retry(p: int):
            res = await fetch(p)
            for backoff in (0.8, 2.0, 4.0):
                if res[3] is None:
                    break
                await asyncio.sleep(backoff)
                res = await fetch(p)
            return res

        pages_out = []
        failed_pages = []
        read = 0
        pn = max(1, int(page or 1))
        stop = False
        while not stop and read < pages_budget:
            batch = [pn + i for i in range(min(width, pages_budget - read))]
            results = await asyncio.gather(*(fetch_retry(p) for p in batch))
            for bp, items, has_more, err in sorted(results, key=lambda r: r[0]):
                read += 1
                if err is not None:
                    failed_pages.append(bp)
                    if not items:
                        continue
                if items:
                    pages_out.append((bp, items))
                if not has_more:
                    stop = True
            pn += len(batch)

    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    limit = max(1, int(count or 20))
    for _bp, page_items in sorted(pages_out, key=lambda x: x[0]):
        for t in page_items:
            if skip_top and getattr(t, "is_top", False):
                continue
            if tab_id is not None and getattr(t, "tab_id", 0) != tab_id:
                continue
            ct = getattr(t, "create_time", 0)
            if after and ct < after:
                continue
            if before and ct > before:
                continue
            tid = getattr(t, "tid", None)
            if tid in seen:
                continue
            seen.add(tid)
            show, uname, nick = _user_names(getattr(t, "user", None))
            result.append({
                "tid": tid,
                "pid": getattr(t, "pid", None),
                "title": getattr(t, "title", ""),
                "author": show,
                "nick_name": nick,
                "user_name": uname,
                "author_id": getattr(t, "author_id", 0),
                "reply_num": getattr(t, "reply_num", 0),
                "view_num": getattr(t, "view_num", 0),
                "agree": getattr(t, "agree", 0),
                "create_time": ct,
                "last_time": getattr(t, "last_time", 0),
                "text": (getattr(t, "text", "") or "")[:500],
                "is_top": bool(getattr(t, "is_top", False)),
                "is_good": bool(getattr(t, "is_good", False)),
                "tab_id": getattr(t, "tab_id", 0),
                "url": f"https://tieba.baidu.com/p/{tid}" if tid else "",
            })
            if len(result) >= limit:
                break
        if len(result) >= limit:
            break

    if failed_pages:
        print(f"[warn] 以下页抓取失败已跳过: {failed_pages}", file=sys.stderr)
    return result


async def scan_forum(
    fname: str,
    keyword: str = "",
    use_regex: bool = False,
    author: str = "",
    pages: int = 5,
    start_page: int = 1,
    sort: int = 1,
    good_only: bool = False,
    tab: Optional[str] = None,
    after: Optional[int] = None,
    before: Optional[int] = None,
    min_replies: int = 0,
    limit: int = 50,
    concurrency: int = 5,
    deep_floors: int = 0,
    bduss: str = "",
) -> list[dict[str, Any]]:
    """进吧本地翻页扫描找东西：不依赖百度残缺搜索索引，直接并发翻页 + 本地过滤。

    支持：关键词/正则匹配标题与正文、作者筛选（NFKC 规范化）、分区、时间范围、最低回复数；
    当 deep_floors > 0 且提供了 keyword 时，还会对未在主楼命中的帖子抽查前 N 楼正文。
    """
    raw_threads = await get_threads(
        fname=fname,
        count=max(pages * 35, limit),
        page=start_page,
        sort=sort,
        good_only=good_only,
        after=after,
        before=before,
        tab=tab,
        max_pages=pages,
        concurrency=concurrency,
        skip_top=False,
        bduss=bduss,
    )

    pat = None
    kw_norm = ""
    if keyword:
        if use_regex:
            pat = re.compile(keyword, re.IGNORECASE)
        else:
            kw_norm = _norm(keyword)

    author_norm = _norm(author) if author else ""

    def text_match(text: str) -> bool:
        if not keyword:
            return True
        if pat is not None:
            return bool(pat.search(text or ""))
        return kw_norm in _norm(text)

    def author_match(t: dict[str, Any]) -> bool:
        if not author_norm:
            return True
        if author.strip().isdigit() and str(t.get("author_id", "")) == author.strip():
            return True
        return (
            author_norm in _norm(t.get("author", ""))
            or author_norm in _norm(t.get("user_name", ""))
            or author_norm in _norm(t.get("nick_name", ""))
        )

    matched: list[dict[str, Any]] = []
    candidates_for_deep: list[dict[str, Any]] = []

    for t in raw_threads:
        if min_replies > 0 and int(t.get("reply_num", 0)) < min_replies:
            continue
        if not author_match(t):
            continue
        haystack = f"{t.get('title', '')}\n{t.get('text', '')}"
        if text_match(haystack):
            item = dict(t)
            item["match_in"] = "title/text"
            matched.append(item)
            if len(matched) >= limit:
                break
        elif deep_floors > 0 and keyword:
            candidates_for_deep.append(t)

    if deep_floors > 0 and keyword and len(matched) < limit and candidates_for_deep:
        sem = asyncio.Semaphore(max(1, min(concurrency, 6)))
        async with _client(bduss) as c:
            async def check_floors(t: dict[str, Any]):
                async with sem:
                    try:
                        posts = await c.get_posts(int(t["tid"]), rn=min(deep_floors, 30), pn=1)
                        hits = []
                        for p in posts:
                            txt = getattr(p, "text", "") or ""
                            if text_match(txt):
                                show, _, _ = _user_names(getattr(p, "user", None))
                                hits.append({
                                    "floor": getattr(p, "floor", 0),
                                    "pid": getattr(p, "pid", 0),
                                    "author": show,
                                    "text": txt[:200],
                                })
                        return t, hits
                    except Exception:
                        return t, []

            deep_results = await asyncio.gather(*(check_floors(t) for t in candidates_for_deep[:60]))
            for t, hits in deep_results:
                if hits:
                    item = dict(t)
                    item["match_in"] = "floor"
                    item["matched_floors"] = hits[:5]
                    matched.append(item)
                    if len(matched) >= limit:
                        break

    return matched[:limit]


# ── 看帖与楼中楼 ───────────────────────────────────────────────────────────


async def get_posts(
    tid: int | str,
    count: int = 30,
    page: int = 1,
    with_comments: bool = False,
    only_lz: bool = False,
    sort: int = 0,
    bduss: str = "",
) -> dict[str, Any]:
    """获取帖子详情（标题、各楼层、可选楼中楼预览与图片链接）。"""
    tid_int = parse_tid(tid)
    async with _client(bduss) as c:
        posts = await c.get_posts(
            tid_int,
            rn=max(1, min(int(count or 30), 30)),
            pn=max(1, int(page or 1)),
            sort=sort,
            only_thread_author=only_lz,
        )
        thread = getattr(posts, "thread", None)
        title = getattr(thread, "title", "") if thread else ""
        fname = getattr(getattr(posts, "forum", None), "fname", "") or ""
        has_more = bool(getattr(getattr(posts, "page", None), "has_more", False))
        total_page = int(getattr(getattr(posts, "page", None), "total_page", 1) or 1)

        items: list[dict[str, Any]] = []
        for p in posts:
            show, uname, nick = _user_names(getattr(p, "user", None))
            reply_num = int(getattr(p, "reply_num", 0) or 0)
            item: dict[str, Any] = {
                "floor": getattr(p, "floor", 0),
                "pid": getattr(p, "pid", 0),
                "author": show,
                "user_name": uname,
                "nick_name": nick,
                "author_id": getattr(p, "author_id", 0),
                "text": getattr(p, "text", "") or "",
                "agree": getattr(p, "agree", 0),
                "reply_num": reply_num,
                "create_time": getattr(p, "create_time", 0),
                "images": _extract_images(p),
            }
            if with_comments and reply_num > 0:
                try:
                    comments = await c.get_comments(tid_int, p.pid, pn=1)
                    item["comments"] = [
                        {
                            "cid": getattr(cm, "pid", 0),
                            "author": _user_names(getattr(cm, "user", None))[0],
                            "author_id": getattr(cm, "author_id", 0),
                            "text": getattr(cm, "text", "") or "",
                            "create_time": getattr(cm, "create_time", 0),
                        }
                        for cm in list(comments)[:5]
                    ]
                except Exception:
                    item["comments"] = []
            items.append(item)

        return {
            "tid": tid_int,
            "fname": fname,
            "title": title,
            "page": page,
            "total_page": total_page,
            "has_more": has_more,
            "url": f"https://tieba.baidu.com/p/{tid_int}",
            "posts": items,
        }


async def get_comments(
    tid: int | str,
    pid: int | str,
    page: int = 1,
    bduss: str = "",
) -> dict[str, Any]:
    """展开指定楼层的全部楼中楼（支持翻页）。"""
    tid_int = parse_tid(tid)
    pid_int = int(str(pid).strip())
    async with _client(bduss) as c:
        comments = await c.get_comments(tid_int, pid_int, pn=max(1, int(page or 1)))
        has_more = bool(getattr(comments, "has_more", False))
        items = []
        for cm in comments:
            show, uname, nick = _user_names(getattr(cm, "user", None))
            items.append({
                "cid": getattr(cm, "pid", 0),
                "author": show,
                "user_name": uname,
                "nick_name": nick,
                "author_id": getattr(cm, "author_id", 0),
                "text": getattr(cm, "text", "") or "",
                "create_time": getattr(cm, "create_time", 0),
            })
        return {
            "tid": tid_int,
            "pid": pid_int,
            "page": page,
            "has_more": has_more,
            "comments": items,
        }


# ── 吧内官方搜索 ───────────────────────────────────────────────────────────


async def search_threads(
    fname: str,
    keyword: str,
    count: int = 20,
    only_thread: bool = False,
    pages: int = 1,
    concurrency: int = 4,
    bduss: str = "",
) -> list[dict[str, Any]]:
    """吧内官方搜索（支持多页并发抓取）。"""
    async with _client(bduss) as c:
        async def one(pn: int):
            try:
                res = await c.search_exact(
                    fname,
                    keyword,
                    pn=pn,
                    rn=max(1, min(int(count or 20), 30)),
                    only_thread=only_thread,
                )
                return pn, list(res), getattr(res, "err", None)
            except Exception as e:
                return pn, [], e

        collected = []
        total_pages = max(1, int(pages or 1))
        step = max(1, min(int(concurrency or 4), 8))
        for start in range(1, total_pages + 1, step):
            batch = list(range(start, min(start + step, total_pages + 1)))
            for pn, items, _err in await asyncio.gather(*(one(p) for p in batch)):
                if items:
                    collected.append((pn, items))

        merged = []
        for _pn, items in sorted(collected, key=lambda r: r[0]):
            merged.extend(items)

        out = []
        for t in merged:
            tid = getattr(t, "tid", None)
            out.append({
                "tid": tid,
                "pid": getattr(t, "pid", None),
                "title": getattr(t, "title", "") or "",
                "author": getattr(t, "show_name", "") or "",
                "is_comment": bool(getattr(t, "is_comment", False)),
                "fname": getattr(t, "fname", "") or fname,
                "create_time": getattr(t, "create_time", 0),
                "text": (getattr(t, "text", "") or "")[:300],
                "url": f"https://tieba.baidu.com/p/{tid}" if tid else "",
            })
        return out


# ── 查用户 / 搜用户 / 吧内找人 ─────────────────────────────────────────────


async def get_user_profile(
    ident: str,
    is_tieba_uid: bool = False,
    threads_count: int = 5,
    posts_count: int = 10,
    bduss: str = "",
) -> dict[str, Any]:
    """查询贴吧用户画像：基础资料 + 最近主题帖 + 最近回复 + 关注的吧。"""
    key = str(ident).strip()
    if not key:
        raise ValueError("用户标识不能为空")

    async with _client(bduss) as c:
        u = None
        if key.isdigit() and is_tieba_uid:
            u = await c.tieba_uid2user_info(int(key))
        else:
            u = await c.get_user_info(int(key) if key.isdigit() else key)
            if not getattr(u, "user_id", 0) and key.isdigit():
                u = await c.tieba_uid2user_info(int(key))

        if not u or not getattr(u, "user_id", 0):
            raise RuntimeError(
                f"未找到用户「{ident}」。提示：昵称无法直接查，请先用 user-search 或 find-user 拿 uid；"
                "若是贴吧名片里的「贴吧号」请加 --tieba-uid。"
            )

        if not hasattr(u, "post_num"):
            u = await c.get_user_info(u.user_id)

        show, uname, nick = _user_names(u)
        profile: dict[str, Any] = {
            "user_id": u.user_id,
            "tieba_uid": getattr(u, "tieba_uid", 0) or 0,
            "portrait": getattr(u, "portrait", "") or "",
            "user_name": uname,
            "nick_name": nick,
            "show_name": show,
            "age": getattr(u, "age", 0),
            "post_num": getattr(u, "post_num", 0),
            "agree_num": getattr(u, "agree_num", 0),
            "fan_num": getattr(u, "fan_num", 0),
            "glevel": getattr(u, "glevel", 0),
            "ip": getattr(u, "ip", "") or "",
            "is_blocked": bool(getattr(u, "is_blocked", False)),
            "is_god": bool(getattr(u, "is_god", False)),
            "sign": getattr(u, "sign", "") or "",
            "threads": [],
            "posts": [],
            "forums": [],
        }

        if threads_count > 0:
            try:
                ths = list(await c.get_user_threads(u.user_id))[:threads_count]
                profile["threads"] = [
                    {
                        "tid": t.tid,
                        "fname": getattr(t, "fname", ""),
                        "title": getattr(t, "title", ""),
                        "text": (getattr(t, "text", "") or "").replace("\n", " ")[:120],
                        "create_time": getattr(t, "create_time", 0),
                        "url": f"https://tieba.baidu.com/p/{t.tid}",
                    }
                    for t in ths
                ]
            except Exception:
                pass

        if posts_count > 0:
            try:
                groups = await c.get_user_posts(u.user_id, rn=posts_count * 2)
                flat = []
                for g in groups:
                    for po in getattr(g, "objs", []):
                        flat.append({
                            "tid": g.tid,
                            "pid": getattr(po, "pid", 0),
                            "is_comment": bool(getattr(po, "is_comment", False)),
                            "text": (getattr(po, "text", "") or "").replace("\n", " ")[:120],
                            "create_time": getattr(po, "create_time", 0),
                        })
                flat.sort(key=lambda x: x["create_time"], reverse=True)
                profile["posts"] = flat[:posts_count]
            except Exception:
                pass

        try:
            forums = list(await c.get_follow_forums(u.user_id))[:20]
            profile["forums"] = [
                {"fname": f.fname, "level": getattr(f, "level", 0)} for f in forums
            ]
        except Exception:
            pass

        return profile


async def search_users(keyword: str, count: int = 10) -> list[dict[str, Any]]:
    """按昵称或用户名模糊搜索贴吧用户（返回候选 uid 列表）。"""
    kw = keyword.strip()
    if not kw:
        raise ValueError("关键词不能为空")
    limit = max(1, min(int(count or 10), 20))
    url = "https://tieba.baidu.com/mo/q/search/user?word=" + quote(kw)
    headers = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X)"}

    def _fetch() -> dict[str, Any]:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    data = await asyncio.to_thread(_fetch)

    if data.get("no") != 0:
        raise RuntimeError(f"用户搜索失败: {data.get('error', '未知错误')}")

    payload = data.get("data") or {}
    out: list[dict[str, Any]] = []
    seen: set[int] = set()

    em = payload.get("exactMatch") or {}
    if em.get("id"):
        uid = int(em["id"])
        seen.add(uid)
        out.append({
            "uid": uid,
            "user_name": em.get("name", "") or "",
            "nick_name": em.get("show_nickname", "") or "",
            "exact": True,
        })

    for u in payload.get("fuzzyMatch") or []:
        if len(out) >= limit:
            break
        uid_raw = u.get("id")
        if not uid_raw:
            continue
        uid = int(uid_raw)
        if uid in seen:
            continue
        seen.add(uid)
        out.append({
            "uid": uid,
            "user_name": u.get("name", "") or "",
            "nick_name": u.get("show_nickname", "") or "",
            "exact": False,
        })

    return out


async def find_user_in_forum(
    fname: str,
    nickname: str,
    pages: int = 3,
    bduss: str = "",
) -> dict[str, Any]:
    """在指定贴吧最近发帖者中按昵称/用户名本地 NFKC 规范化找人（花体字/特殊符号昵称也能搜到）。"""
    q = _norm(nickname.strip())
    if not q:
        raise ValueError("昵称关键词不能为空")
    max_p = max(1, min(int(pages or 3), 10))

    seen: dict[int, tuple[str, str, int, str]] = {}
    async with _client(bduss) as c:
        for pn in range(1, max_p + 1):
            threads = await c.get_threads(fname, pn=pn, rn=100, sort=1)
            for th in threads:
                u = getattr(th, "user", None)
                if u and getattr(u, "user_id", 0) and u.user_id not in seen:
                    _, uname, nick = _user_names(u)
                    seen[u.user_id] = (uname, nick, th.tid, getattr(th, "title", ""))

    matches = []
    for uid, (uname, nick, sample_tid, sample_title) in seen.items():
        if q in _norm(nick) or q in _norm(uname):
            matches.append({
                "uid": uid,
                "user_name": uname,
                "nick_name": nick,
                "sample_tid": sample_tid,
                "sample_title": sample_title,
            })

    return {
        "fname": fname,
        "query": nickname,
        "scanned_authors": len(seen),
        "matches": matches,
    }


# ── 人类可读文本格式化 ─────────────────────────────────────────────────────


def format_forum_info(info: dict[str, Any]) -> str:
    tabs = "、".join(f"{t['name']}({t['id']})" for t in info.get("tabs", [])) or "无"
    return (
        f"【{info['fname']}吧】\n"
        f"  fid: {info['fid']}  关注: {info['member_num']}  总贴数: {info['post_num']}\n"
        f"  分区: {tabs}"
    )


def format_tabs(tabs: list[dict[str, Any]], forum: str = "") -> str:
    if not tabs:
        return f"{forum}吧没有配置分区"
    lines = [f"【{forum}吧分区列表】"]
    for t in tabs:
        lines.append(f"  {t['name']}\tid={t['id']}")
    return "\n".join(lines)


def format_threads(threads: list[dict[str, Any]], forum: str = "", header: str = "") -> str:
    if not threads:
        return f"{forum}吧没有找到符合条件的帖子"
    title_line = header or (f"【{forum}吧帖子列表】（共 {len(threads)} 条）" if forum else f"帖子列表（共 {len(threads)} 条）")
    lines = [title_line]
    for i, t in enumerate(threads, 1):
        flags = []
        if t.get("is_top"):
            flags.append("置顶")
        if t.get("is_good"):
            flags.append("精")
        flag_str = f"[{'|'.join(flags)}] " if flags else ""
        lines.append(
            f"\n{i}. {flag_str}{t['title']}\n"
            f"   作者: {t['author']} (uid={t.get('author_id', '?')})  "
            f"回复: {t.get('reply_num', 0)}  赞: {t.get('agree', 0)}  "
            f"时间: {_ts_str(t.get('create_time', 0))}\n"
            f"   tid={t['tid']}  {t.get('url', '')}"
        )
        preview = (t.get("text") or "").replace("\n", " ").strip()
        if preview:
            lines.append(f"   摘要: {preview[:160]}")
        for mf in t.get("matched_floors") or []:
            lines.append(f"   ↳ 命中 [{mf['floor']}楼] {mf['author']}: {mf['text'][:120]}")
    return "\n".join(lines)


def format_posts(data: dict[str, Any]) -> str:
    posts = data.get("posts") or []
    if not posts:
        return f"帖子 {data.get('tid')} 没有内容（可能已被删除或页码超出范围）"
    head = (
        f"【{data['title']}】" if data.get("title") else f"【帖子 {data['tid']}】"
    )
    meta = f"tid={data['tid']}  第 {data['page']}/{data['total_page']} 页  {data.get('url', '')}"
    lines = [head, meta]
    for p in posts:
        rn = p.get("reply_num", 0)
        img_cnt = len(p.get("images") or [])
        extra = []
        if rn > 0:
            extra.append(f"pid={p['pid']} 楼中楼{rn}条")
        if img_cnt > 0:
            extra.append(f"图{img_cnt}张")
        extra_str = f" ({', '.join(extra)})" if extra else ""
        text = (p.get("text") or "").strip()
        lines.append(
            f"\n[{p['floor']}楼]{extra_str} {p['author']} (uid={p.get('author_id', '?')}) "
            f"[{_ts_str(p.get('create_time', 0))}] 赞:{p.get('agree', 0)}\n{text}"
        )
        for img_url in (p.get("images") or [])[:3]:
            lines.append(f"  [图] {img_url}")
        for cm in p.get("comments") or []:
            lines.append(f"  └ {cm['author']}: {cm['text'][:120]}")
        if rn > 5 and p.get("comments"):
            lines.append(f"  └ ...共 {rn} 条，可用 `tieba comments {data['tid']} {p['pid']}` 查看全部")
    return "\n".join(lines)


def format_comments(data: dict[str, Any]) -> str:
    comments = data.get("comments") or []
    if not comments:
        return f"楼层 pid={data['pid']} 第 {data['page']} 页没有楼中楼"
    more = "，还有下一页（加 -p 翻页）" if data.get("has_more") else "，已是末页"
    lines = [f"【楼中楼】tid={data['tid']} pid={data['pid']} 第{data['page']}页（{len(comments)}条{more}）"]
    for cm in comments:
        lines.append(
            f"  [{_ts_str(cm.get('create_time', 0))}] {cm['author']} "
            f"(uid={cm.get('author_id', '?')}): {cm['text']}"
        )
    return "\n".join(lines)


def format_search(results: list[dict[str, Any]], forum: str = "", keyword: str = "") -> str:
    if not results:
        return f"{forum}吧未搜到「{keyword}」（百度官方搜索索引可能漏新帖，可改用 `tieba scan {forum} -k {keyword}` 本地翻页扫描）"
    lines = [f"【{forum}吧搜「{keyword}」】（共 {len(results)} 条）"]
    for i, t in enumerate(results, 1):
        kind = "回复" if t.get("is_comment") else "主题"
        lines.append(
            f"\n{i}. [{kind}] {t['title'] or '(无标题)'}\n"
            f"   作者: {t['author']}  时间: {_ts_str(t.get('create_time', 0))}  tid={t['tid']}\n"
            f"   {t['text'][:180]}\n"
            f"   {t.get('url', '')}"
        )
    return "\n".join(lines)


def format_user_profile(u: dict[str, Any]) -> str:
    shown = u["show_name"]
    nick_note = (
        f"（用户名: {u['user_name']}）"
        if u["user_name"] and u["user_name"] != shown
        else ("（无用户名，仅昵称）" if not u["user_name"] else "")
    )
    badges = []
    if u.get("is_blocked"):
        badges.append("当前被封禁")
    if u.get("is_god"):
        badges.append("大神")
    badge_str = f"  [{'|'.join(badges)}]" if badges else ""
    lines = [
        f"【用户画像】{shown}{nick_note}{badge_str}",
        f"  uid: {u['user_id']}" + (f"  贴吧号: {u['tieba_uid']}" if u.get("tieba_uid") else ""),
        f"  吧龄: {u['age']}年  总发帖: {u['post_num']}  获赞: {u['agree_num']}  "
        f"粉丝: {u['fan_num']}  成长等级: {u['glevel']}",
        f"  IP属地: {u['ip'] or '未知'}" + (f"  签名: {u['sign'][:60]}" if u.get("sign") else ""),
    ]
    if u.get("threads"):
        lines.append(f"\n最近主题帖（{len(u['threads'])}条）:")
        for t in u["threads"]:
            lines.append(
                f"  [{_ts_str(t['create_time'])}] {t['fname']}吧【{t['title']}】tid={t['tid']}"
                + (f" | {t['text'][:80]}" if t.get("text") else "")
            )
    else:
        lines.append("\n最近主题帖: 无（或隐私设置不可见）")

    if u.get("posts"):
        lines.append(f"\n最近回复（{len(u['posts'])}条）:")
        for p in u["posts"]:
            kind = "楼中楼" if p["is_comment"] else "回帖"
            lines.append(f"  [{_ts_str(p['create_time'])}] ({kind}, tid={p['tid']}) {p['text'][:80]}")
    else:
        lines.append("\n最近回复: 无（或隐私设置不可见）")

    if u.get("forums"):
        lines.append(
            "\n关注的吧: " + "、".join(f"{f['fname']}({f['level']}级)" for f in u["forums"])
        )
    else:
        lines.append("\n关注的吧: 不可见（多为隐私设置）")
    return "\n".join(lines)


def format_user_search(users: list[dict[str, Any]], keyword: str = "") -> str:
    if not users:
        return (
            f"未搜到用户「{keyword}」。花体字/特殊符号昵称百度不索引，"
            "若知道 TA 活跃的贴吧可改用 `tieba find-user <吧名> <昵称片段>`。"
        )
    lines = [f"【搜用户「{keyword}」】（共 {len(users)} 个，用 `tieba user <uid>` 查详情）"]
    for u in users:
        tag = "[精确] " if u.get("exact") else ""
        lines.append(f"  {tag}{u['user_name'] or '(无用户名)'} | 昵称: {u['nick_name']} | uid={u['uid']}")
    return "\n".join(lines)


def format_find_user(data: dict[str, Any]) -> str:
    matches = data.get("matches") or []
    if not matches:
        return (
            f"在 {data['fname']}吧 最近 {data['scanned_authors']} 位发帖者中"
            f"未找到昵称含「{data['query']}」的用户（可加 --pages 扩大扫描范围）。"
        )
    lines = [
        f"【{data['fname']}吧内找人「{data['query']}」】"
        f"扫描 {data['scanned_authors']} 位发帖者，命中 {len(matches)} 人（用 `tieba user <uid>` 查详情）："
    ]
    for m in matches[:20]:
        lines.append(
            f"  {m['user_name'] or '(无用户名)'} | 昵称: {m['nick_name']} | uid={m['uid']}"
            f"  (示例帖 tid={m['sample_tid']}《{m['sample_title'][:30]}》)"
        )
    return "\n".join(lines)


def sync(coro):
    return asyncio.run(coro)
