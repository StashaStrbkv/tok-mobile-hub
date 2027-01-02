#!/usr/bin/env python3
"""
Автообновление личного Контент-Хаба проекта «ТОК» (0 ₽/мес, 0 ИИ-токенов).
- Читает токен @Tok_vnutri_bot строго локально из ~/.config/tok_bot/token (никогда не пишет в HTML/JS/git).
- Подтягивает живой счётчик подписчиков @tok_vnutri и статусы готовых мастеров из 05_Pilot_Demos/.
- Собирает автономный TOK_Hub.html в 06_TOK_Hub/ и пушит чистую статику в GitHub Pages (tok-mobile-hub).
"""
import datetime
import hashlib
import html as html_lib
import json
import os
import pathlib
import re
import shutil
import subprocess
import urllib.request

HOME = pathlib.Path.home()
PROJECT_DIR = HOME / "Documents" / "TOK_Esoteric_Blog"
IS_CLOUD = os.environ.get("GITHUB_ACTIONS") == "true"
REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent if IS_CLOUD else (HOME / ".tok-hub-sync" / "tok-mobile-hub")
HUB_DIR = (REPO_ROOT / "cloud" / "data") if IS_CLOUD else (PROJECT_DIR / "06_TOK_Hub")
TPL_DIR = (REPO_ROOT / "cloud") if IS_CLOUD else HUB_DIR
PILOTS_DIR = PROJECT_DIR / "05_Pilot_Demos"
AVATAR_SRC = PROJECT_DIR / "04_Visual_Concepts" / "APPROVED_CAPSULE" / "TOK_AVATAR_V10_LEICA_BW_1080.jpg"

SYNC_DIR = (REPO_ROOT / "cloud") if IS_CLOUD else (HOME / ".tok-hub-sync")
PAGES_REPO = REPO_ROOT if IS_CLOUD else (SYNC_DIR / "tok-mobile-hub")
CACHE_DIR = SYNC_DIR / "cache"
STAMP_FILE = SYNC_DIR / ".last_push.sha256"
TOKEN_FILE = HOME / ".config" / "tok_bot" / "token"
CHATPLACE_KEY_FILE = HOME / ".config" / "tok_bot" / "chatplace_key"
VK_TOKEN_FILE = HOME / ".config" / "tok_bot" / "vk_token"
VK_GROUP_ID = 244583685
IG_BOT_ID = "01a2c685-d781-7128-821a-cdda452934b6"
CHATPLACE_MCP_URL = "https://mcp.chatplace.io/mcp"
MSK_TZ = datetime.timezone(datetime.timedelta(hours=3))


def get_secret(env_name: str, file_path: pathlib.Path) -> str:
    val = os.environ.get(env_name, "").strip()
    if val:
        return val
    try:
        if file_path.exists():
            return file_path.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return ""


def now_msk() -> str:
    return datetime.datetime.now(MSK_TZ).strftime("%d.%m.%Y · %H:%M МСК")


def read_json_cached(src: pathlib.Path, cache_name: str, default: dict) -> dict:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_p = CACHE_DIR / cache_name
    try:
        if src.exists():
            raw = src.read_text(encoding="utf-8")
            cache_p.write_text(raw, encoding="utf-8")
            return json.loads(raw)
    except Exception:
        pass
    try:
        if cache_p.exists():
            return json.loads(cache_p.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def read_text_cached(src: pathlib.Path, cache_name: str) -> str:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_p = CACHE_DIR / cache_name
    try:
        if src.exists():
            raw = src.read_text(encoding="utf-8")
            cache_p.write_text(raw, encoding="utf-8")
            return raw
    except Exception:
        pass
    if cache_p.exists():
        return cache_p.read_text(encoding="utf-8")
    raise FileNotFoundError(f"Template not found: {src}")


def fetch_tg_live() -> dict:
    info = {"members": None, "linked_comments": True, "pinned_id": 6, "ok": False}
    token = get_secret("TOK_TG_BOT_TOKEN", TOKEN_FILE)
    if not token:
        return info
    try:
        with urllib.request.urlopen(
            f"https://api.telegram.org/bot{token}/getChatMemberCount?chat_id=@tok_vnutri",
            timeout=12,
        ) as r:
            res = json.loads(r.read().decode("utf-8"))
            if res.get("ok"):
                info["members"] = int(res["result"])
                info["ok"] = True
        with urllib.request.urlopen(
            f"https://api.telegram.org/bot{token}/getChat?chat_id=@tok_vnutri",
            timeout=12,
        ) as r:
            chat = json.loads(r.read().decode("utf-8")).get("result", {})
            info["linked_comments"] = bool(chat.get("linked_chat_id"))
            info["pinned_id"] = chat.get("pinned_message", {}).get("message_id")
    except Exception:
        pass
    return info


def _parse_short_count(s: str) -> int:
    s = (s or "").strip().upper().replace(" ", "")
    try:
        if s.endswith("K"):
            return int(float(s[:-1]) * 1000)
        if s.endswith("M"):
            return int(float(s[:-1]) * 1000000)
        return int(re.sub(r"[^\d]", "", s) or 0)
    except Exception:
        return 0


def fetch_tg_posts_live() -> dict:
    """Parse real public post views from https://t.me/s/tok_vnutri (0 tokens, 0 ₽)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_p = CACHE_DIR / "tg_posts_stats.json"
    default = {"ok": False, "items": []}
    try:
        req = urllib.request.Request(
            "https://t.me/s/tok_vnutri",
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            page = r.read().decode("utf-8", errors="ignore")
        blocks = page.split('data-post="tok_vnutri/')[1:]
        items = []
        for b in blocks:
            pid_m = re.match(r"(\d+)\"", b)
            if not pid_m:
                continue
            pid = pid_m.group(1)
            vm = re.search(r'tgme_widget_message_views">([^<]+)<', b)
            if not vm:
                continue
            views = _parse_short_count(vm.group(1))
            dm = re.search(r'datetime="(\d{4}-\d{2}-\d{2})', b)
            date_str = ""
            if dm:
                p = dm.group(1).split("-")
                date_str = f"{p[2]}.{p[1]}"
            tm = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', b, re.S)
            if tm:
                txt = re.sub(r"<[^>]+>", " ", tm.group(1))
                txt = html_lib.unescape(re.sub(r"\s+", " ", txt)).strip()
                title = txt[:68] + ("…" if len(txt) > 68 else "")
            else:
                am = re.search(r'tgme_widget_message_document_title[^>]*>([^<]+)<', b)
                title = html_lib.unescape(am.group(1)).strip() if am else f"Пост #{pid} (медиа)"
            items.append({
                "title": title,
                "date": date_str or f"#{pid}",
                "url": f"https://t.me/tok_vnutri/{pid}",
                "views": views,
                "sub": f"Пост #{pid} · @tok_vnutri",
            })
        items.reverse()
        out = {"ok": True, "items": items[:15]}
        cache_p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return out
    except Exception:
        return read_json_cached(cache_p, "tg_posts_stats.json", default)


def fetch_vk_live() -> dict:
    """Pull live VK wall/clips views if ~/.config/tok_bot/vk_token is present."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_p = CACHE_DIR / "vk_stats.json"
    default = {"ok": False, "members": None, "items": []}
    token = get_secret("TOK_VK_TOKEN", VK_TOKEN_FILE)
    if not token:
        return read_json_cached(cache_p, "vk_stats.json", default)
    try:
        def vk_api(method: str, qs: str) -> dict:
            url = f"https://api.vk.com/method/{method}?{qs}&access_token={token}&v=5.199"
            with urllib.request.urlopen(url, timeout=15) as r:
                return json.loads(r.read().decode("utf-8"))

        g = vk_api("groups.getById", f"group_id={VK_GROUP_ID}&fields=members_count")
        members = None
        groups = g.get("response", {}).get("groups", [])
        if groups:
            members = int(groups[0].get("members_count") or 0)
        w = vk_api("wall.get", f"owner_id=-{VK_GROUP_ID}&count=15")
        items = []
        for p in w.get("response", {}).get("items", []):
            v = int((p.get("views") or {}).get("count") or 0)
            lk = int((p.get("likes") or {}).get("count") or 0)
            rp = int((p.get("reposts") or {}).get("count") or 0)
            cm = int((p.get("comments") or {}).get("count") or 0)
            dt = datetime.datetime.fromtimestamp(int(p.get("date") or 0), MSK_TZ).strftime("%d.%m")
            txt = (p.get("text") or "").strip().splitlines()
            title = (txt[0][:68] + ("…" if len(txt[0]) > 68 else "")) if txt else f"Запись #{p.get('id')}"
            items.append({
                "title": title,
                "date": dt,
                "url": f"https://vk.ru/wall-{VK_GROUP_ID}_{p.get('id')}",
                "views": v,
                "likes": lk,
                "comments": cm,
                "shares": rp,
                "saves": 0,
            })
        out = {"ok": True, "members": members, "items": items}
        cache_p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return out
    except Exception:
        return read_json_cached(cache_p, "vk_stats.json", default)


def fetch_ig_insights() -> dict:
    """Pull live Instagram Reels insights via ChatPlace MCP using local key (never written to HTML/git)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_p = CACHE_DIR / "ig_insights.json"
    default = {"ok": False, "summary": {}, "items": []}
    api_key = get_secret("TOK_CHATPLACE_KEY", CHATPLACE_KEY_FILE)
    if not api_key:
        return read_json_cached(cache_p, "ig_insights.json", default)

    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    }

    def rpc(method: str, params: dict, sid=None, rid: int = 1):
        h = dict(headers)
        if sid:
            h["Mcp-Session-Id"] = sid
        req = urllib.request.Request(
            CHATPLACE_MCP_URL,
            data=json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}).encode("utf-8"),
            headers=h,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as r:
            new_sid = r.headers.get("Mcp-Session-Id") or r.headers.get("mcp-session-id") or sid
            return new_sid, json.loads(r.read().decode("utf-8"))

    try:
        sid, _ = rpc(
            "initialize",
            {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "tok-hub-sync", "version": "1.0"}},
            rid=1,
        )
        _, res = rpc(
            "tools/call",
            {
                "name": "virale_own_insights",
                "arguments": {"botId": IG_BOT_ID, "periodDays": 30, "limit": 15, "sortBy": "recent"},
            },
            sid=sid,
            rid=2,
        )
        text = res.get("result", {}).get("content", [{}])[0].get("text", "{}")
        parsed = json.loads(text)
        raw_metrics = (parsed.get("summary") or {}).get("metrics")
        if not isinstance(raw_metrics, dict):
            raw_metrics = {}
        out = {
            "ok": True,
            "availability": (parsed.get("summary") or {}).get("availability", "available"),
            "summary": raw_metrics,
            "items": (parsed.get("videos") or {}).get("items") or [],
        }
        cache_p.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return out
    except Exception:
        return read_json_cached(cache_p, "ig_insights.json", default)


def pilot_exists(filename: str) -> bool:
    try:
        return (PILOTS_DIR / filename).exists()
    except Exception:
        return False


def ensure_web_avatar() -> pathlib.Path:
    SYNC_DIR.mkdir(parents=True, exist_ok=True)
    dst_sync = SYNC_DIR / "avatar_tok.jpg"
    dst_hub = HUB_DIR / "avatar_tok.jpg"
    try:
        if AVATAR_SRC.exists():
            # Create lightweight 360x360 JPEG if PIL available, else copy directly
            try:
                from PIL import Image
                im = Image.open(AVATAR_SRC).convert("RGB").resize((360, 360), Image.Resampling.LANCZOS)
                im.save(dst_sync, quality=88, optimize=True)
            except Exception:
                shutil.copy2(AVATAR_SRC, dst_sync)
            try:
                shutil.copy2(dst_sync, dst_hub)
            except Exception:
                pass
            return dst_sync
    except Exception:
        pass
    if dst_sync.exists():
        return dst_sync
    return dst_hub


def build_payload() -> dict:
    pulse = read_json_cached(
        HUB_DIR / "tok_demand_pulse.json",
        "tok_demand_pulse.json",
        {
            "announcements_4_conducted": 0,
            "announcements_4_target": 2,
            "reactions": {"branch_1_compass": 0, "branch_2_wind": 0, "channel_heart": 0},
            "gates": {"tg_threshold_min": 300, "tg_threshold_target": 500, "web_store_ready": False, "product_qa_passed": False},
            "manual_overrides": {"ig_followers": None, "ig_posts": 0, "vk_members": None, "vk_posts": 1, "tt_followers": None, "tt_videos": 0},
        },
    )
    tg = fetch_tg_live()
    tg_count = tg["members"] if tg["members"] is not None else 2
    tg_min = int(pulse.get("gates", {}).get("tg_threshold_min", 300))
    tg_pct = max(1, min(100, round(tg_count / max(1, tg_min) * 100)))

    ov = pulse.get("manual_overrides", {})
    sched = read_json_cached(HUB_DIR / "tok_publish_schedule.json", "tok_publish_schedule.json", {"slots": []})
    audit_db = read_json_cached(HUB_DIR / "tok_reels_audit.json", "tok_reels_audit.json", {"summary": {}, "lessons": {}, "postmortem_by_code": {}, "items": {}})
    audit_items = audit_db.get("items") or {}
    pm_by_code = audit_db.get("postmortem_by_code") or {}
    slots_raw = sched.get("slots", [])
    published_count = sum(1 for s in slots_raw if s.get("status") == "PUBLISHED")
    approved_count = sum(1 for s in slots_raw if s.get("status") == "APPROVED_FOR_PUBLISH")
    ig_posts = max(int(ov.get("ig_posts", 0)), published_count)

    # Live Instagram Insights (views, reach, watch time, saves, shares per Reel)
    ig_live = fetch_ig_insights()
    ig_items = ig_live.get("items", [])
    ig_summary = ig_live.get("summary", {})
    url_to_title = {}
    for s in slots_raw:
        pub_u = s.get("instagram_url") or s.get("published_url")
        if pub_u:
            url_to_title[pub_u.rstrip("/")] = s.get("title", "")

    today_iso = datetime.datetime.now(MSK_TZ).strftime("%Y-%m-%d")
    future_approved_dates = sorted({
        str(s.get("date", ""))
        for s in slots_raw
        if s.get("status") == "APPROVED_FOR_PUBLISH" and str(s.get("date", "")) >= today_iso
    })
    buffer_days = len(future_approved_dates)
    if future_approved_dates:
        bp = future_approved_dates[-1].split("-")
        buffer_until = f"{bp[2]}.{bp[1]}" if len(bp) == 3 else future_approved_dates[-1]
    else:
        buffer_until = "—"

    today_slot = None
    for s in slots_raw:
        if str(s.get("date", "")) == today_iso:
            today_slot = s
            break
    if not today_slot:
        for s in slots_raw:
            if s.get("status") == "APPROVED_FOR_PUBLISH" and str(s.get("date", "")) >= today_iso:
                today_slot = s
                break
    def classify_role(slot: dict) -> tuple:
        ann = str(slot.get("announce") or "").lower()
        fmt = str(slot.get("format") or "").lower()
        ttl = str(slot.get("title") or "").lower()
        if any(k in ann or k in ttl or k in fmt for k in ["карт", "навигац", "медитац", "ветк", "локомотив", "3", "4"]):
            return ("product", "Продукт")
        if any(k in ann for k in ["tg", "телеграм", "1", "2"]) or slot.get("pinned_comment"):
            return ("tg", "→ TG")
        return ("reach", "Охват")

    today_focus = None
    if today_slot:
        dp_t = str(today_slot.get("date", "")).split("-")
        r_key, r_lbl = classify_role(today_slot)
        t_idx = next((i for i, x in enumerate(slots_raw) if x.get("id") == today_slot.get("id")), 0)
        t_aud = audit_items.get(today_slot.get("id") or "")
        today_focus = {
            "is_today": str(today_slot.get("date", "")) == today_iso,
            "date_short": f"{dp_t[2]}.{dp_t[1]}" if len(dp_t) == 3 else str(today_slot.get("date", "")),
            "day": today_slot.get("day", ""),
            "time_msk": today_slot.get("time_msk", "19:00"),
            "title": today_slot.get("title", ""),
            "hz": today_slot.get("hz", ""),
            "status": today_slot.get("status", ""),
            "caption": today_slot.get("caption") or "",
            "pinned_comment": today_slot.get("pinned_comment") or "",
            "role_key": r_key,
            "role_label": r_lbl,
            "cover_missing": not bool(today_slot.get("cover_path")),
            "slot_idx": t_idx,
            "audit": {
                "score": t_aud.get("score"),
                "verdict": t_aud.get("verdict"),
                "fixes_count": len(t_aud.get("fixes") or []),
            } if t_aud else None,
        }

    reels_stats = []
    sum_views = 0
    sum_reach = 0
    sum_likes = 0
    sum_comments = 0
    sum_saves = 0
    sum_shares = 0
    sum_watch_sec = 0.0
    watch_samples = []
    for it in ig_items:
        m = it.get("metrics", {}) or {}
        if not isinstance(m, dict):
            m = {}
        v = int(m.get("views") or 0)
        rc = int(m.get("reach") or 0)
        lk = int(m.get("likes") or 0)
        cm = int(m.get("comments") or 0)
        sv = int(m.get("saves") or 0)
        sh = int(m.get("shares") or 0)
        aw = float(m.get("avgWatchTimeSec") or 0.0)
        tw = float(m.get("totalWatchTimeSec") or 0.0)
        sum_views += v
        sum_reach += rc
        sum_likes += lk
        sum_comments += cm
        sum_saves += sv
        sum_shares += sh
        sum_watch_sec += tw
        if aw > 0:
            watch_samples.append(aw)

        u = (it.get("url") or "").rstrip("/")
        title = url_to_title.get(u, "")
        if not title:
            first_line = (it.get("caption") or "").strip().splitlines()[0] if (it.get("caption") or "").strip() else "Reels"
            title = first_line[:68] + ("…" if len(first_line) > 68 else "")
        pub_raw = str(it.get("publishedAt") or "")[:10]
        p_parts = pub_raw.split("-")
        pub_short = f"{p_parts[2]}.{p_parts[1]}" if len(p_parts) == 3 else pub_raw
        mc = re.search(r"/reel/([A-Za-z0-9_-]+)", it.get("url") or "")
        pm = pm_by_code.get(mc.group(1)) if mc else None
        reels_stats.append({
            "title": title,
            "date": pub_short,
            "url": it.get("url") or "https://www.instagram.com/tok.vnutri/",
            "views": v,
            "reach": rc,
            "likes": lk,
            "comments": cm,
            "saves": sv,
            "shares": sh,
            "avg_watch_sec": round(aw, 1),
            "postmortem": pm,
        })

    total_views = max(sum_views, int(ig_summary.get("views") or 0))
    total_reach = max(sum_reach, int(ig_summary.get("reach") or 0))
    total_saves = max(sum_saves, int(ig_summary.get("saves") or 0))
    total_shares = max(sum_shares, int(ig_summary.get("shares") or 0))
    save_share_rate = round(((total_saves + total_shares) / total_reach) * 100.0, 1) if total_reach > 0 else 0.0
    avg_watch = round(sum(watch_samples) / len(watch_samples), 1) if watch_samples else 0.0
    total_watch_min = round(sum_watch_sec / 60.0, 1)
    max_reel_views = max([r["views"] for r in reels_stats], default=1) or 1
    views_sorted = sorted([r["views"] for r in reels_stats if r["views"] > 0])
    median_views = views_sorted[len(views_sorted) // 2] if len(views_sorted) >= 2 else 0
    for r in reels_stats:
        r["bar_pct"] = max(6, round(r["views"] / max_reel_views * 100)) if r["views"] > 0 else 0
        r["ssr"] = round((r["saves"] + r["shares"]) / r["reach"] * 100.0, 1) if r["reach"] > 0 else 0.0
        r["outlier_x"] = round(r["views"] / median_views, 1) if median_views > 0 else None

    # Metrics history (90d snapshots for 7d delta & Gate 1 ETA)
    hist_path = HUB_DIR / "tok_metrics_history.json"
    hist_data = read_json_cached(hist_path, "tok_metrics_history.json", {"entries": []})
    entries = [e for e in (hist_data.get("entries") or []) if isinstance(e, dict) and e.get("date") != today_iso]
    entries.append({"date": today_iso, "tg": tg_count, "reach": total_reach, "watch": avg_watch, "ssr": save_share_rate})
    entries = sorted(entries, key=lambda x: x["date"])[-90:]
    try:
        hist_path.write_text(json.dumps({"entries": entries}, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (CACHE_DIR / "tok_metrics_history.json").write_text(json.dumps({"entries": entries}, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    today_dt = datetime.date.fromisoformat(today_iso)
    cutoff_iso = (today_dt - datetime.timedelta(days=7)).isoformat()
    older = [e for e in entries if e["date"] <= cutoff_iso]
    base_snap = older[-1] if older else entries[0]
    base_dt = datetime.date.fromisoformat(base_snap["date"])
    win_days = max(1, (today_dt - base_dt).days) if base_snap["date"] != today_iso else 0
    tg_delta = tg_count - int(base_snap.get("tg", tg_count))
    tg_daily_vel = (tg_delta / win_days) if (win_days > 0 and tg_delta > 0) else 0.0
    gate1_eta_days = round((tg_min - tg_count) / tg_daily_vel) if (tg_daily_vel > 0 and tg_count < tg_min) else None

    profile_views = int(ig_summary.get("profileViews") or 0)
    link_taps = int(ig_summary.get("profileLinksTaps") or 0) + int(ig_summary.get("websiteClicks") or 0)
    funnel_cr = {
        "engage_pct": round((total_saves + total_shares) / total_reach * 100.0, 1) if total_reach > 0 else None,
        "profile_pct": round(profile_views / total_reach * 100.0, 1) if total_reach > 0 else None,
        "link_pct": round(link_taps / profile_views * 100.0, 1) if profile_views > 0 else None,
    }

    if buffer_days < 3:
        diag = {"kind": "amber", "label": "Риск срыва ритма", "text": f"Буфер {buffer_days} дн. (<3) · дособрать {3 - buffer_days} слота до {buffer_until}"}
    elif total_reach < 200:
        diag = {"kind": "dim", "label": "Холодный старт IG", "text": f"Охват {total_reach}/200 для статзначимости · фокус: 4 комментария в 18:00 и ритм 19:00"}
    elif avg_watch < 14.0:
        diag = {"kind": "amber", "label": "Усилить хук 0-3с", "text": f"Удержание {avg_watch}с (цель >14с) · ускорить первую фразу и смену кадра"}
    elif save_share_rate < 3.5:
        diag = {"kind": "amber", "label": "Мало виральности", "text": f"Save+Share {save_share_rate}% (цель >3.5%) · добавить 1 острую фразу для пересылки"}
    elif profile_views >= 30 and (link_taps / profile_views * 100.0) < 5.0:
        diag = {"kind": "amber", "label": "Утечка в профиле", "text": f"Клик в ссылку {round(link_taps / profile_views * 100.0, 1)}% (<5%) · усилить шапку @tok.vnutri"}
    else:
        diag = {"kind": "green", "label": "Воронка в норме", "text": f"Удержание {avg_watch}с · Save+Share {save_share_rate}% · масштабировать топ-формат"}

    # Live Telegram post views (@tok_vnutri)
    tg_posts_live = fetch_tg_posts_live()
    tg_items = tg_posts_live.get("items", [])
    tg_views_total = sum(int(i.get("views") or 0) for i in tg_items)
    tg_avg_views = round(tg_views_total / len(tg_items), 1) if tg_items else 0.0
    tg_max_v = max([i["views"] for i in tg_items], default=1) or 1
    for i in tg_items:
        i["bar_pct"] = max(6, round(i["views"] / tg_max_v * 100)) if i["views"] > 0 else 0

    # Live VK stats (or clean fallback from schedule/manual overrides until vk_token is added)
    vk_live = fetch_vk_live()
    vk_sched = read_json_cached(HUB_DIR / "tok_vk_schedule.json", "tok_vk_schedule.json", {"slots": []})
    vk_items = vk_live.get("items", [])
    vk_views_total = sum(int(i.get("views") or 0) for i in vk_items) or int(ov.get("vk_views") or 0)
    vk_max_v = max([i["views"] for i in vk_items], default=1) or 1
    for i in vk_items:
        i["bar_pct"] = max(6, round(i["views"] / vk_max_v * 100)) if i["views"] > 0 else 0
    vk_members = vk_live.get("members") if vk_live.get("members") is not None else ov.get("vk_members")

    # TikTok & YouTube (honest live/manual stats from tok_demand_pulse.json + schedule counts)
    tt_sched = read_json_cached(HUB_DIR / "tok_tiktok_schedule.json", "tok_tiktok_schedule.json", {"slots": []})
    pstats = pulse.get("platform_stats", {}) or {}
    tt_items = pstats.get("tiktok_items", []) or []
    tt_views_total = sum(int(i.get("views") or 0) for i in tt_items) or int(ov.get("tt_views") or 0)
    yt_items = pstats.get("youtube_items", []) or []
    yt_views_total = sum(int(i.get("views") or 0) for i in yt_items) or int(ov.get("yt_views") or 0)

    all_views_total = total_views + tg_views_total + vk_views_total + tt_views_total + yt_views_total
    max_plat_views = max(total_views, tg_views_total, vk_views_total, tt_views_total, yt_views_total, 1)

    ig_posts = max(ig_posts, len(reels_stats))
    if ov.get("ig_followers") is not None:
        ig_metric = f"{ov['ig_followers']}"
    elif total_views > 0:
        ig_metric = f"{total_views} просм."
    else:
        ig_metric = f"{ig_posts} публ."

    pilot_a_ready = pilot_exists("PILOT_A_SYSTEM_E_DENIS_VOICE_FINAL.mp4")
    pilot_b_ready = pilot_exists("PILOT_B_SECOND_LAYER_DENIS_VOICE_FINAL.mp4")

    platforms = [
        {
            "name": "Telegram",
            "handle": "@tok_vnutri",
            "url": "https://t.me/tok_vnutri",
            "status": "LIVE · База",
            "status_kind": "live",
            "primary": True,
            "metric": str(tg_count),
            "metric_sub": f"подписчиков · закреп #{tg.get('pinned_id') or 6}",
            "progress": {
                "pct": tg_pct,
                "left": f"Порог {tg_min}–500",
                "right": f"{tg_count} / {tg_min}",
            },
        },
        {
            "name": "Instagram",
            "handle": "@tok.vnutri",
            "url": "https://www.instagram.com/tok.vnutri/",
            "status": "LIVE · 19:00 МСК",
            "status_kind": "live",
            "primary": True,
            "metric": ig_metric,
            "metric_sub": f"Автопост 19:00 · очередь: {approved_count}",
        },
        {
            "name": "ВКонтакте",
            "handle": "vk.ru/tok_vnutri",
            "url": "https://vk.ru/tok_vnutri",
            "status": "Отложка VK",
            "status_kind": "live",
            "primary": False,
            "metric": "8 слотов",
            "metric_sub": "Отложка · без ссылок t.me/",
        },
        {
            "name": "TikTok",
            "handle": "@denisio_ai",
            "url": "https://www.tiktok.com/@denisio_ai",
            "status": "Очередь 8/8",
            "status_kind": "amber",
            "primary": False,
            "metric": "8 уник. MP4",
            "metric_sub": "AI-метка ON · без «Директ»",
            "cooldowns": ["Имя -> 03.01.2027", "Логин -> 26.01.2027"],
        },
        {
            "name": "YouTube",
            "handle": "ТОК | Shorts",
            "url": "https://www.youtube.com/",
            "status": "К запуску",
            "status_kind": "dim",
            "primary": False,
            "metric": "Баннер OK",
            "metric_sub": "Описание и 4 плейлиста готовы",
        },
    ]

    status_map = {
        "PUBLISHED": ("published", "Опубликовано"),
        "APPROVED_FOR_PUBLISH": ("scheduled", "Запланировано · 19:00"),
        "WAIT_QA": ("voice", "Ждёт приёмки"),
        "PUBLISHING_LOCKED": ("build", "Публикация"),
        "FAILED_MANUAL_CHECK": ("build", "Ручная проверка"),
        "PENDING_MANUAL_CHECK": ("build", "Проверить IG"),
    }
    week1 = []
    for s in slots_raw:
        st_raw = s.get("status", "WAIT_QA")
        st_kind, st_lbl = status_map.get(st_raw, ("voice", "Ждёт приёмки"))
        if st_raw == "APPROVED_FOR_PUBLISH":
            st_lbl = f"В очереди · {s.get('time_msk', '19:00')} МСК"
        d_parts = str(s.get("date", "")).split("-")
        short_date = f"{d_parts[2]}.{d_parts[1]}" if len(d_parts) == 3 else str(s.get("date", ""))
        r_key, r_lbl = classify_role(s)
        cap = s.get("caption") or ""
        hook = cap.strip().splitlines()[0] if cap.strip() else ""
        s_aud = audit_items.get(s.get("id") or "")
        week1.append({
            "id": s.get("id", ""),
            "day": s.get("day", ""),
            "date": short_date,
            "title": s.get("title", ""),
            "format": s.get("format", ""),
            "tone": s.get("tone", "emerald"),
            "hz": s.get("hz", ""),
            "announce": s.get("announce", ""),
            "status_kind": st_kind,
            "status_label": st_lbl,
            "role_key": r_key,
            "role_label": r_lbl,
            "hook": hook,
            "caption": cap,
            "pinned_comment": s.get("pinned_comment") or "",
            "cover_missing": not bool(s.get("cover_path")),
            "audit": s_aud,
        })

    first9 = [
        {"num": 1, "block": 1, "title": "Закреп 1 · Когда внутри тихо, слышно главное", "role": "Лицо канала · Вход", "tone": "emerald", "announce": "1 + 3", "is_branch1": False, "branch_tag": "Суть ТОК"},
        {"num": 2, "block": 2, "title": "Ты не ленивый. Тело нажало на тормоз", "role": "Тело как приёмник", "tone": "amber", "announce": "Чистый", "is_branch1": False, "branch_tag": "Суть ТОК"},
        {"num": 3, "block": 2, "title": "Второй слой · Почему аффирмации не работают", "role": "Шоу · Разрыв шаблона", "tone": "emerald", "announce": "Чистый", "is_branch1": False, "branch_tag": "Суть ТОК"},
        {"num": 4, "block": 2, "title": "Вечерний выдох · Медитация не работает", "role": "Мост к Ветке 2", "tone": "amber", "announce": "1", "is_branch1": False, "branch_tag": "Суть ТОК"},
        {"num": 5, "block": 3, "title": "Что выбираешь именно ты?", "role": "V10 Ч/Б · Стержень", "tone": "platinum", "announce": "Чистый", "is_branch1": False, "branch_tag": "Суть ТОК"},
        {"num": 6, "block": 3, "title": "Почему приходят одни и те же люди?", "role": "6 оптик · Карма", "tone": "emerald", "announce": "Чистый", "is_branch1": False, "branch_tag": "Суть ТОК"},
        {"num": 7, "block": 3, "title": "Не строй в год паузы", "role": "Циклы жизни", "tone": "emerald", "announce": "1", "is_branch1": False, "branch_tag": "Суть ТОК"},
        {"num": 8, "block": 4, "title": "Закреп 2 · Почему город тянет силы", "role": "Навигация · География", "tone": "emerald", "announce": "1 + 3", "is_branch1": True, "branch_tag": "Ветка 1 (1/2)"},
        {"num": 9, "block": 4, "title": "Закреп 3 · Ошибка в 15 минут", "role": "Точность времени", "tone": "emerald", "announce": "1 + 4", "is_branch1": True, "branch_tag": "Ветка 1 (2/2)"},
    ]

    rx = pulse.get("reactions", {})
    ann_done = int(pulse.get("announcements_4_conducted", 0))
    ann_target = int(pulse.get("announcements_4_target", 2))
    g_cfg = pulse.get("gates", {})

    gates = [
        {
            "title": f"Порог {tg_min}–500 тёплых подписчиков в @tok_vnutri",
            "sub": f"Сейчас {tg_count} из {tg_min} ({tg_pct}%)",
            "done": tg_count >= tg_min,
        },
        {
            "title": "Минимум 2 «Тихих анонса №4» с замером реакций",
            "sub": f"Проведено {ann_done} из {ann_target} (первый запланирован на День 14)",
            "done": ann_done >= ann_target,
        },
        {
            "title": "Отдельная веб-витрина вне Instagram (54-ФЗ, 152-ФЗ, оферта)",
            "sub": "Готово" if g_cfg.get("web_store_ready") else "Открывается после Гейта 1 и 2",
            "done": bool(g_cfg.get("web_store_ready")),
        },
        {
            "title": "Приёмка качества и воспроизводимости продукта",
            "sub": "Пройдена" if g_cfg.get("product_qa_passed") else "До старта первых продаж",
            "done": bool(g_cfg.get("product_qa_passed")),
        },
    ]

    return {
        "updated_msk": now_msk(),
        "platforms": platforms,
        "analytics": {
            "source_live": bool(ig_live.get("ok")),
            "all_views": all_views_total,
            "all_posts": len(reels_stats) + len(tg_items) + len(vk_items) + len(tt_items) + len(yt_items),
            "tg_members": tg_count,
            "reels_count": len(reels_stats),
            "total_views": total_views,
            "total_reach": total_reach,
            "avg_watch_sec": avg_watch,
            "total_watch_min": total_watch_min,
            "likes": max(sum_likes, int(ig_summary.get("likes") or 0)),
            "comments": max(sum_comments, int(ig_summary.get("comments") or 0)),
            "saves": total_saves,
            "shares": total_shares,
            "save_share_rate": save_share_rate,
            "buffer_days": buffer_days,
            "buffer_until": buffer_until,
            "approved_slots": approved_count,
            "tg_delta": tg_delta,
            "win_days": win_days,
            "gate1_eta_days": gate1_eta_days,
            "funnel_cr": funnel_cr,
            "diagnosis": diag,
            "lessons": audit_db.get("lessons") or {},
            "audit_summary": audit_db.get("summary") or {},
            "profile_views": profile_views,
            "link_taps": link_taps,
            "reels": reels_stats,
            "overview_rows": [
                {
                    "key": "ig",
                    "name": "Instagram",
                    "handle": "@tok.vnutri",
                    "source": "LIVE · ChatPlace",
                    "source_kind": "live" if ig_live.get("ok") else "dim",
                    "posts": len(reels_stats),
                    "views": total_views,
                    "sub": f"Охват {total_reach} · удержание {avg_watch}с",
                    "bar_pct": max(6, round(total_views / max_plat_views * 100)) if total_views > 0 else 0,
                },
                {
                    "key": "tg",
                    "name": "Telegram",
                    "handle": "@tok_vnutri",
                    "source": "LIVE · Канал",
                    "source_kind": "live" if tg_posts_live.get("ok") else "dim",
                    "posts": len(tg_items),
                    "views": tg_views_total,
                    "sub": f"{tg_count} подп. · ср. {tg_avg_views} просм./пост",
                    "bar_pct": max(6, round(tg_views_total / max_plat_views * 100)) if tg_views_total > 0 else 0,
                },
                {
                    "key": "vk",
                    "name": "ВКонтакте",
                    "handle": "vk.ru/tok_vnutri",
                    "source": "LIVE · VK API" if vk_live.get("ok") else "Ждёт vk_token",
                    "source_kind": "live" if vk_live.get("ok") else "amber",
                    "posts": len(vk_items) or int(ov.get("vk_posts", 1)),
                    "views": vk_views_total,
                    "sub": f"В очереди {len(vk_sched.get('slots', []))} клипов · 19:15 МСК",
                    "bar_pct": max(6, round(vk_views_total / max_plat_views * 100)) if vk_views_total > 0 else 0,
                },
                {
                    "key": "tt",
                    "name": "TikTok",
                    "handle": "@denisio_ai",
                    "source": "Очередь 8/8",
                    "source_kind": "amber",
                    "posts": len(tt_items) or int(ov.get("tt_videos", 0)),
                    "views": tt_views_total,
                    "sub": f"Готово {len(tt_sched.get('slots', []))} уник. MP4 · Студия",
                    "bar_pct": max(6, round(tt_views_total / max_plat_views * 100)) if tt_views_total > 0 else 0,
                },
                {
                    "key": "yt",
                    "name": "YouTube",
                    "handle": "ТОК | Shorts",
                    "source": "К запуску",
                    "source_kind": "dim",
                    "posts": len(yt_items),
                    "views": yt_views_total,
                    "sub": "Баннер, описание и 4 плейлиста готовы",
                    "bar_pct": max(6, round(yt_views_total / max_plat_views * 100)) if yt_views_total > 0 else 0,
                },
            ],
            "tg": {
                "live": bool(tg_posts_live.get("ok")),
                "members": tg_count,
                "views": tg_views_total,
                "posts": len(tg_items),
                "avg_views": tg_avg_views,
                "items": tg_items,
            },
            "vk": {
                "live": bool(vk_live.get("ok")),
                "members": vk_members,
                "views": vk_views_total,
                "posts": len(vk_items) or int(ov.get("vk_posts", 1)),
                "queued": len(vk_sched.get("slots", [])),
                "items": vk_items,
            },
            "tt": {
                "views": tt_views_total,
                "posts": len(tt_items) or int(ov.get("tt_videos", 0)),
                "queued": len(tt_sched.get("slots", [])),
                "items": tt_items,
            },
            "yt": {
                "views": yt_views_total,
                "posts": len(yt_items),
                "items": yt_items,
            },
        },
        "ratio_8_2": {
            "core_count": 7,
            "branch1_count": 2,
            "total": 9,
            "branch1_pct": 22,
            "status": "8 к 2 в норме",
        },
        "week1": week1,
        "first9": first9,
        "today_focus": today_focus,
        "demand": {
            "branch_1_compass": int(rx.get("branch_1_compass", 0)),
            "branch_2_wind": int(rx.get("branch_2_wind", 0)),
            "channel_heart": int(rx.get("channel_heart", 0)),
        },
        "gates": gates,
    }


def render_and_publish(push: bool = True) -> None:
    SYNC_DIR.mkdir(parents=True, exist_ok=True)
    tpl = read_text_cached(TPL_DIR / "tok_hub_template.html", "tok_hub_template.html")

    payload = build_payload()
    data_json = json.dumps(payload, ensure_ascii=False)
    html = tpl.replace("__TOK_HUB_DATA_JSON__", data_json)

    if IS_CLOUD:
        (PAGES_REPO / "index.html").write_text(html, encoding="utf-8")
        print(f"Cloud rendered index.html ({payload['updated_msk']}) | IG={payload['analytics']['total_views']} | TG={payload['analytics']['tg_members']}")
        return

    avatar_file = ensure_web_avatar()
    manifest_raw = read_text_cached(HUB_DIR / "manifest.json", "manifest.json")

    # Write local canonical TOK_Hub.html
    try:
        (HUB_DIR / "TOK_Hub.html").write_text(html, encoding="utf-8")
    except Exception:
        pass
    (SYNC_DIR / "TOK_Hub.html").write_text(html, encoding="utf-8")

    # Sync cloud bundle inside Pages repo so GitHub Actions always has latest template & schedules
    cloud_dir = PAGES_REPO / "cloud"
    cloud_data = cloud_dir / "data"
    cloud_data.mkdir(parents=True, exist_ok=True)
    (cloud_dir / "tok_hub_template.html").write_text(tpl, encoding="utf-8")
    shutil.copy2(pathlib.Path(__file__).resolve(), cloud_dir / "update_tok_hub.py")
    for jf in ["tok_publish_schedule.json", "tok_vk_schedule.json", "tok_tiktok_schedule.json", "tok_yt_schedule.json", "tok_demand_pulse.json", "tok_metrics_history.json", "tok_reels_audit.json"]:
        for cand in (HUB_DIR / jf, CACHE_DIR / jf):
            try:
                if cand.exists():
                    shutil.copy2(cand, cloud_data / jf)
                    break
            except Exception:
                continue

    if not push or not (PAGES_REPO / ".git").exists():
        print("Rendered local TOK_Hub.html (git push skipped or repo not initialized).")
        return

    stable_payload = dict(payload)
    stable_payload.pop("updated_msk", None)
    digest = hashlib.sha256(json.dumps(stable_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    old_digest = STAMP_FILE.read_text(encoding="utf-8").strip() if STAMP_FILE.exists() else ""

    (PAGES_REPO / "index.html").write_text(html, encoding="utf-8")
    (PAGES_REPO / "manifest.json").write_text(manifest_raw, encoding="utf-8")
    if avatar_file.exists():
        shutil.copy2(avatar_file, PAGES_REPO / "avatar_tok.jpg")
    for fav_cand in (
        SYNC_DIR / "favicon_tok.svg",
        PROJECT_DIR / "04_Visual_Concepts" / "TOK_BRAND_LOGO_15_MASTER" / "favicon_tok.svg",
        HUB_DIR / "favicon_tok.svg",
    ):
        try:
            if fav_cand.exists():
                shutil.copy2(fav_cand, PAGES_REPO / "favicon_tok.svg")
                break
        except PermissionError:
            continue

    if digest == old_digest and os.environ.get("TOK_FORCE_PUSH") != "1":
        print("No data change since last push; local HTML updated.")
        return

    add_files = ["index.html", "manifest.json", "avatar_tok.jpg", "cloud"]
    if (PAGES_REPO / "favicon_tok.svg").exists():
        add_files.append("favicon_tok.svg")
    subprocess.run(["git", "-C", str(PAGES_REPO), "add"] + add_files, check=True)
    diff = subprocess.run(["git", "-C", str(PAGES_REPO), "diff", "--cached", "--quiet"])
    if diff.returncode != 0:
        subprocess.run(
            ["git", "-C", str(PAGES_REPO), "commit", "-m", f"Update TOK Hub ({payload['updated_msk']})"],
            check=True,
        )
        subprocess.run(["git", "-C", str(PAGES_REPO), "push", "origin", "main"], check=True)
        STAMP_FILE.write_text(digest + "\n", encoding="utf-8")
        print("Pushed updated TOK Hub to GitHub Pages.")
    else:
        print("Git working tree clean.")


if __name__ == "__main__":
    render_and_publish(push=True)
