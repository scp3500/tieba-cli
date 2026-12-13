#!/usr/bin/env python3
"""百度贴吧进吧查找 CLI — 看吧、扫帖、搜词、看楼、查人，免登录开箱即用。"""

from __future__ import annotations

import argparse
import json
import sys

from tieba_finder import __version__
from tieba_finder.core import (
    find_user_in_forum,
    format_comments,
    format_find_user,
    format_forum_info,
    format_posts,
    format_search,
    format_tabs,
    format_threads,
    format_user_profile,
    format_user_search,
    get_comments,
    get_forum_info,
    get_posts,
    get_tabs,
    get_threads,
    get_user_profile,
    parse_time,
    scan_forum,
    search_threads,
    search_users,
    sync,
)


def _setup_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _output(data, fmt: str, output_file: str | None = None) -> None:
    if fmt == "text":
        out = data
    else:
        out = json.dumps(data, ensure_ascii=False, indent=2)

    if output_file:
        with open(output_file, "w", encoding="utf-8") as f:
            f.write(out)
            if not out.endswith("\n"):
                f.write("\n")
        print(f"已保存到 {output_file}", file=sys.stderr)
    else:
        sys.stdout.write(out)
        if not out.endswith("\n"):
            sys.stdout.write("\n")
        sys.stdout.flush()


def _make_common_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-f", "--format", choices=["text", "json"], default=None,
                        help="输出格式：text(默认，人类可读) / json(脚本与AI友好)")
    common.add_argument("--json", action="store_true", default=False,
                        help="以 JSON 格式输出（等同 -f json）")
    common.add_argument("-o", "--output", default=None, help="将结果保存到指定文件")
    common.add_argument("--bduss", default="", help="可选：手动指定 BDUSS（常规查帖/搜索不需要）")
    return common


def build_parser() -> argparse.ArgumentParser:
    common = _make_common_parser()
    ap = argparse.ArgumentParser(
        prog="tieba",
        description="百度贴吧进吧查找 CLI — 看吧、扫帖、搜词、看楼、查人（免登录可用）",
        parents=[common],
    )
    ap.add_argument("-V", "--version", action="version", version=f"tieba {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    # threads
    p = sub.add_parser("threads", aliases=["ls"], parents=[common],
                       help="查看贴吧帖子列表（支持分区/精品/时间过滤）")
    p.add_argument("forum", help="贴吧名（不带“吧”字，如 python）")
    p.add_argument("-n", "--count", type=int, default=20, help="返回条数（默认 20）")
    p.add_argument("-p", "--page", type=int, default=1, help="起始页码（默认 1）")
    p.add_argument("-s", "--sort", type=int, default=0, choices=[0, 1, 3],
                   help="排序：0=最新回复(默认), 1=发帖时间, 3=热门")
    p.add_argument("--good", action="store_true", help="只看精品帖")
    p.add_argument("--no-top", action="store_true", help="跳过置顶帖")
    p.add_argument("--after", type=parse_time, help="只看此时间之后（如 24h / 7d / 2026-01-01）")
    p.add_argument("--before", type=parse_time, help="只看此时间之前")
    p.add_argument("--tab", help="按分区名或分区 id 过滤（自动向后翻页）")
    p.add_argument("--pages", type=int, default=None,
                   help="最多翻页数（默认 1；指定 --tab 时默认 20）")
    p.add_argument("--concurrency", type=int, default=5, help="并发抓页数（默认 5）")

    # scan (进吧本地翻页找东西)
    p = sub.add_parser("scan", aliases=["find"], parents=[common],
                       help="进吧并发翻页本地找东西（比官方搜索更新更全，支持关键词/正则/作者/扫楼层）")
    p.add_argument("forum", help="贴吧名")
    p.add_argument("-k", "--keyword", default="", help="筛选关键词（匹配标题与正文，不区分大小写）")
    p.add_argument("--regex", action="store_true", help="将 -k 作为正则表达式匹配")
    p.add_argument("--author", default="", help="按作者昵称/用户名/uid 过滤（支持花体字规范化）")
    p.add_argument("--pages", type=int, default=5, help="扫描页数（每页约30帖，默认 5）")
    p.add_argument("-p", "--page", type=int, default=1, help="起始页码（默认 1）")
    p.add_argument("-s", "--sort", type=int, default=1, choices=[0, 1, 3],
                   help="翻页排序：1=发帖时间(默认), 0=最新回复, 3=热门")
    p.add_argument("--good", action="store_true", help="只扫精品帖")
    p.add_argument("--tab", help="限定分区名或分区 id")
    p.add_argument("--after", type=parse_time, help="时间起始（如 24h / 7d / 2026-01-01）")
    p.add_argument("--before", type=parse_time, help="时间截止")
    p.add_argument("--min-replies", type=int, default=0, help="最低回复数过滤")
    p.add_argument("-n", "--limit", type=int, default=50, help="最多返回条数（默认 50）")
    p.add_argument("--deep", type=int, default=0, metavar="FLOORS",
                   help="深度扫楼层：主楼未命中时再查前 N 楼正文（如 --deep 15）")
    p.add_argument("--concurrency", type=int, default=5, help="并发数（默认 5）")

    # search (官方吧内搜索)
    p = sub.add_parser("search", parents=[common], help="贴吧官方吧内搜索（可搜历史旧帖与回复）")
    p.add_argument("forum", help="贴吧名")
    p.add_argument("keyword", help="搜索关键词")
    p.add_argument("-n", "--count", type=int, default=20, help="每页条数（默认 20，上限 30）")
    p.add_argument("--only-thread", action="store_true", help="只搜主题帖，不搜回复")
    p.add_argument("--pages", type=int, default=1, help="搜索页数（默认 1）")
    p.add_argument("--concurrency", type=int, default=4, help="并发页数（默认 4）")

    # post (看帖详情)
    p = sub.add_parser("post", aliases=["view"], parents=[common],
                       help="查看帖子详情（支持直接传 tid 或贴吧链接）")
    p.add_argument("tid", help="帖子 tid 或完整链接（如 https://tieba.baidu.com/p/1234567890）")
    p.add_argument("-n", "--count", type=int, default=30, help="每页楼层数（默认 30）")
    p.add_argument("-p", "--page", type=int, default=1, help="楼层页码（默认 1）")
    p.add_argument("-s", "--sort", type=int, default=0, choices=[0, 1, 2],
                   help="楼层排序：0=正序(默认), 1=倒序, 2=热门")
    p.add_argument("--comments", action="store_true", help="附带每楼前 5 条楼中楼预览")
    p.add_argument("--only-lz", action="store_true", help="只看楼主")

    # comments (展开楼中楼)
    p = sub.add_parser("comments", parents=[common], help="展开指定楼层的全部楼中楼（支持翻页）")
    p.add_argument("tid", help="帖子 tid 或链接")
    p.add_argument("pid", help="楼层 pid（从 post 输出中获取）")
    p.add_argument("-p", "--page", type=int, default=1, help="楼中楼页码（默认 1）")

    # tabs (分区表)
    p = sub.add_parser("tabs", aliases=["tab"], parents=[common], help="列出贴吧内所有分区名称与 ID")
    p.add_argument("forum", help="贴吧名")

    # forum (吧信息)
    p = sub.add_parser("forum", aliases=["info"], parents=[common], help="查看贴吧基本信息与分区")
    p.add_argument("forum", help="贴吧名")

    # user (查用户画像)
    p = sub.add_parser("user", parents=[common],
                       help="查用户画像：资料 + 最近主题帖 + 最近回复 + 关注的吧")
    p.add_argument("ident", help="用户名 / uid / 贴吧号 / portrait")
    p.add_argument("--tieba-uid", action="store_true",
                   help="传入的是贴吧分享名片里的「贴吧号」时加上此项")
    p.add_argument("--threads", type=int, default=5, help="最近主题帖条数（默认 5）")
    p.add_argument("--posts", type=int, default=10, help="最近回复条数（默认 10）")

    # user-search (全站搜用户)
    p = sub.add_parser("user-search", parents=[common], help="按昵称或用户名全站模糊搜用户拿 uid")
    p.add_argument("keyword", help="昵称或用户名")
    p.add_argument("-n", "--count", type=int, default=10, help="候选数量（默认 10，上限 20）")

    # find-user (吧内找人，支持花体字)
    p = sub.add_parser("find-user", parents=[common],
                       help="在指定贴吧最近发帖者里找人（支持花体字/特殊符号昵称）")
    p.add_argument("forum", help="贴吧名")
    p.add_argument("nickname", help="昵称或用户名片段")
    p.add_argument("--pages", type=int, default=3, help="扫描最近发帖页数（每页约100人，默认 3，上限 10）")

    return ap


def main() -> None:
    _setup_utf8_stdio()
    ap = build_parser()
    args = ap.parse_args()

    fmt = "json" if args.json else (args.format or "text")
    bduss = args.bduss or ""

    try:
        if args.cmd in ("threads", "ls"):
            pages = args.pages if args.pages is not None else (20 if args.tab else 1)
            data = sync(get_threads(
                args.forum,
                count=args.count,
                page=args.page,
                sort=args.sort,
                good_only=args.good,
                after=args.after,
                before=args.before,
                tab=args.tab,
                max_pages=pages,
                concurrency=args.concurrency,
                skip_top=args.no_top,
                bduss=bduss,
            ))
            out = format_threads(data, args.forum) if fmt == "text" else data

        elif args.cmd in ("scan", "find"):
            data = sync(scan_forum(
                args.forum,
                keyword=args.keyword,
                use_regex=args.regex,
                author=args.author,
                pages=args.pages,
                start_page=args.page,
                sort=args.sort,
                good_only=args.good,
                tab=args.tab,
                after=args.after,
                before=args.before,
                min_replies=args.min_replies,
                limit=args.limit,
                concurrency=args.concurrency,
                deep_floors=args.deep,
                bduss=bduss,
            ))
            header = f"【{args.forum}吧扫描结果】（扫描 {args.pages} 页，命中 {len(data)} 条）"
            out = format_threads(data, args.forum, header=header) if fmt == "text" else data

        elif args.cmd == "search":
            data = sync(search_threads(
                args.forum,
                args.keyword,
                count=args.count,
                only_thread=args.only_thread,
                pages=args.pages,
                concurrency=args.concurrency,
                bduss=bduss,
            ))
            out = format_search(data, args.forum, args.keyword) if fmt == "text" else data

        elif args.cmd in ("post", "view"):
            data = sync(get_posts(
                args.tid,
                count=args.count,
                page=args.page,
                with_comments=args.comments,
                only_lz=args.only_lz,
                sort=args.sort,
                bduss=bduss,
            ))
            out = format_posts(data) if fmt == "text" else data

        elif args.cmd == "comments":
            data = sync(get_comments(args.tid, args.pid, page=args.page, bduss=bduss))
            out = format_comments(data) if fmt == "text" else data

        elif args.cmd in ("tabs", "tab"):
            data = sync(get_tabs(args.forum, bduss=bduss))
            out = format_tabs(data, args.forum) if fmt == "text" else data

        elif args.cmd in ("forum", "info"):
            data = sync(get_forum_info(args.forum, bduss=bduss))
            out = format_forum_info(data) if fmt == "text" else data

        elif args.cmd == "user":
            data = sync(get_user_profile(
                args.ident,
                is_tieba_uid=args.tieba_uid,
                threads_count=args.threads,
                posts_count=args.posts,
                bduss=bduss,
            ))
            out = format_user_profile(data) if fmt == "text" else data

        elif args.cmd == "user-search":
            data = sync(search_users(args.keyword, count=args.count))
            out = format_user_search(data, args.keyword) if fmt == "text" else data

        elif args.cmd == "find-user":
            data = sync(find_user_in_forum(args.forum, args.nickname, pages=args.pages, bduss=bduss))
            out = format_find_user(data) if fmt == "text" else data

        else:
            ap.print_help()
            sys.exit(1)

        _output(out, fmt, args.output)

    except KeyboardInterrupt:
        print("\n已取消", file=sys.stderr)
        sys.exit(130)
    except Exception as e:
        print(f"错误: {e or type(e).__name__}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
