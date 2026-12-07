# convert_to_libretv.py
import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

# 默认保留的直播源（供 LibreTV 使用）
DEFAULT_LIVE_SOURCES = [
    {
        "name": "国内电视 · IPTV-org",
        "url": (
            "https://iptv-org.github.io/"
            "iptv/countries/cn.m3u"
        ),
    },
    {
        "name": "港澳台及海外 · YueChan",
        "url": (
            "https://raw.githubusercontent.com/"
            "YueChan/Live/main/GNTV.m3u"
        ),
    },
]

# 默认保留的 LunaTV 豆瓣自定义栏目
DEFAULT_CUSTOM_CATEGORIES = [
    {"name": "豆瓣高分", "type": "movie", "query": "豆瓣高分"},
    {"name": "悬疑电影", "type": "movie", "query": "悬疑"},
    {"name": "科幻电影", "type": "movie", "query": "科幻"},
    {"name": "华语电影", "type": "movie", "query": "华语"},
    {"name": "国产剧", "type": "tv", "query": "国产剧"},
    {"name": "美剧", "type": "tv", "query": "美剧"},
    {"name": "韩剧", "type": "tv", "query": "韩剧"},
    {"name": "日本动画", "type": "tv", "query": "日本动画"},
]

# 成人源识别关键词，按需增删
ADULT_KEYWORDS = (
    "",
)

# 比特币标准 Base58 字母表（与 LunaTV 解码逻辑一致）
BASE58_ALPHABET = (
    "123456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    "abcdefghijkmnopqrstuvwxyz"
)


def b58encode(raw: bytes) -> str:
    """使用标准 Base58 编码字节串"""
    if not raw:
        return ""
    num = int.from_bytes(raw, "big")
    chars: list[str] = []
    while num > 0:
        num, rem = divmod(num, 58)
        chars.append(BASE58_ALPHABET[rem])
    for byte in raw:
        if byte == 0:
            chars.append(BASE58_ALPHABET[0])
        else:
            break
    return "".join(reversed(chars))


def is_adult_source(item: dict[str, Any]) -> bool:
    """判断是否为成人源"""
    tags = item.get("tags") or []
    parts = [
        str(item.get("name", "")),
        str(item.get("description", "")),
        str(item.get("api", "")),
        " ".join(str(t) for t in tags),
    ]
    text = " ".join(parts).lower()
    return any(kw in text for kw in ADULT_KEYWORDS)


def normalize_api_url(raw_url: str) -> str:
    """去掉接口末尾多余斜杠"""
    url = raw_url.strip()
    if len(url) > 8 and url.endswith("/"):
        return url.rstrip("/")
    return url


def make_site_key(
    api_url: str,
    used_keys: set[str],
) -> str:
    """根据域名生成稳定的 LunaTV api_site key"""
    host = urlparse(api_url).netloc.split(":")[0].lower()
    base = re.sub(r"[^a-z0-9]+", "_", host).strip("_")
    if not base:
        base = "source"
    key = base
    idx = 2
    while key in used_keys:
        key = f"{base}_{idx}"
        idx += 1
    used_keys.add(key)
    return key


def find_latest_monitor_file(data_dir: Path) -> Path:
    """查找最新的监控输出 JSON"""
    candidates = list(data_dir.glob("monitor_*.json"))
    for name in ("latest.json", "resources.json"):
        p = data_dir / name
        if p.exists():
            candidates.append(p)
    if candidates:
        return max(
            candidates,
            key=lambda p: p.stat().st_mtime,
        )
    existing = [p.name for p in data_dir.glob("*.json")]
    raise FileNotFoundError(
        f"未在 {data_dir} 找到监控 JSON，已有: {existing}"
    )


def extract_sorted_items(
    raw_data: dict[str, Any],
    only_alive: bool = True,
) -> list[dict[str, Any]]:
    """过滤、去重并按响应延迟升序返回监控条目"""
    resources = raw_data.get("resources") or []
    scored: list[tuple[float, dict[str, Any]]] = []

    for item in resources:
        if not isinstance(item, dict):
            continue
        api = normalize_api_url(str(item.get("api") or ""))
        if not api:
            continue

        health = item.get("health") or {}
        if "is_alive" in health:
            alive = health.get("is_alive") is True
        else:
            alive = item.get("status") == "ok"
        if only_alive and not alive:
            continue

        lat = health.get("response_time_ms")
        if lat is None:
            lat = item.get("responseTime")
        is_num = isinstance(lat, (int, float))
        sort_key = float(lat) if is_num else float("inf")
        scored.append((sort_key, item))

    scored.sort(key=lambda pair: pair[0])

    deduped: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for _, item in scored:
        api = normalize_api_url(str(item["api"]))
        if api in seen_urls:
            continue
        seen_urls.add(api)
        deduped.append(item)
    return deduped


def build_libretv_payload(
    raw_data: dict[str, Any],
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    """构建 LibreTV 双源合集 JSON"""
    sources: list[dict[str, Any]] = []
    for item in items:
        api = normalize_api_url(str(item["api"]))
        entry: dict[str, Any] = {
            "name": str(item.get("name") or api).strip(),
            "url": api,
        }
        link = str(item.get("link") or "").strip()
        if link:
            entry["detail"] = link
        entry["isAdult"] = is_adult_source(item)
        sources.append(entry)

    ts = str(raw_data.get("timestamp") or "")
    tz_cn = timezone(timedelta(hours=8))
    today_cn = datetime.now(tz_cn).strftime("%Y-%m-%d")
    snap_date = ts[:10] if len(ts) >= 10 else today_cn

    return {
        "name": "LibreTV 双源合集",
        "version": 2,
        "snapshotDate": snap_date,
        "preparedDate": today_cn,
        "upstreamCommits": {},
        "sources": sources,
        "liveSources": DEFAULT_LIVE_SOURCES,
    }


def build_lunatv_payload(
    items: list[dict[str, Any]],
    include_adult: bool = False,
) -> dict[str, Any]:
    """构建 LunaTV 配置 JSON（api_site + 自定义分类）"""
    api_site: dict[str, dict[str, str]] = {}
    used_keys: set[str] = set()

    for item in items:
        if not include_adult and is_adult_source(item):
            continue
        api = normalize_api_url(str(item["api"]))
        key = make_site_key(api, used_keys)
        site: dict[str, str] = {
            "api": api,
            "name": str(item.get("name") or api).strip(),
        }
        link = str(item.get("link") or "").strip()
        if link:
            site["detail"] = link
        api_site[key] = site

    return {
        "cache_time": 7200,
        "api_site": api_site,
        "custom_category": DEFAULT_CUSTOM_CATEGORIES,
    }


def write_json(path: Path, data: dict[str, Any]) -> None:
    """格式化写入 JSON 文件"""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    path.write_text(text, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="将 ziyuanzu JSON 转为 LibreTV/LunaTV"
    )
    parser.add_argument(
        "-i",
        "--input",
        help="输入 JSON 文件路径",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="docs/libretv.json",
        help="输出 LibreTV JSON 路径",
    )
    parser.add_argument(
        "--lunatv-output",
        default="docs/lunatv.json",
        help="输出 LunaTV 明文 JSON 路径",
    )
    parser.add_argument(
        "--lunatv-sub",
        default="docs/lunatv_sub.txt",
        help="输出 LunaTV Base58 订阅路径",
    )
    parser.add_argument(
        "--include-dead",
        action="store_true",
        help="是否包含离线源",
    )
    parser.add_argument(
        "--lunatv-include-adult",
        action="store_true",
        help="LunaTV 是否保留成人源",
    )
    args = parser.parse_args()

    data_dir = Path("docs/data")
    if args.input:
        in_path = Path(args.input)
    else:
        in_path = find_latest_monitor_file(data_dir)

    raw_text = in_path.read_text(encoding="utf-8")
    raw_data = json.loads(raw_text)
    items = extract_sorted_items(
        raw_data,
        only_alive=not args.include_dead,
    )

    # 1. 输出 LibreTV 格式
    libretv_data = build_libretv_payload(raw_data, items)
    out_libre = Path(args.output)
    write_json(out_libre, libretv_data)

    # 2. 输出 LunaTV 明文与 Base58 订阅文件
    lunatv_data = build_lunatv_payload(
        items,
        include_adult=args.lunatv_include_adult,
    )
    out_luna = Path(args.lunatv_output)
    write_json(out_luna, lunatv_data)

    compact_json = json.dumps(
        lunatv_data,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    b58_text = b58encode(compact_json.encode("utf-8"))
    out_sub = Path(args.lunatv_sub)
    out_sub.parent.mkdir(parents=True, exist_ok=True)
    out_sub.write_text(b58_text, encoding="utf-8")

    n_libre = len(libretv_data["sources"])
    n_luna = len(lunatv_data["api_site"])
    print(f"LibreTV 输出: {out_libre} ({n_libre}条)")
    print(f"LunaTV 输出: {out_luna} / {out_sub} ({n_luna}条)")


if __name__ == "__main__":
    main()
