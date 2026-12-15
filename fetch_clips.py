import json
import os
from datetime import datetime, timedelta, timezone
import requests

CLIENT_ID = os.environ["TWITCH_CLIENT_ID"]
CLIENT_SECRET = os.environ["TWITCH_CLIENT_SECRET"]
CHANNEL_LOGIN = "mmgeneral"

KEYWORDS = ["G4", "狂野貝貝兒", "貝貝兒"]

# 往前掃描總天數（730 = 約 2 年；若歷史剪輯更久可改 1095）與每次視窗天數
TOTAL_DAYS = 730
CHUNK_DAYS = 30
JSON_PATH = "doaiclips/clips.json"


def match_keywords(title: str) -> list[str]:
    t_raw = title or ""
    t_low = t_raw.lower()
    matched = []
    for kw in KEYWORDS:
        if kw.lower() in t_low:
            matched.append(kw)
    return matched


def auto_category(matched: list[str], game_name: str) -> str:
    if "狂野貝貝兒" in matched or "貝貝兒" in matched:
        return "貝貝兒 / 狂野貝貝兒"
    if "G4" in matched:
        return "G4"
    return game_name or "未分類"


def fetch_window(headers: dict, broadcaster_id: str, start_dt: datetime, end_dt: datetime) -> list[dict]:
    results = []
    cursor = None
    params_base = {
        "broadcaster_id": broadcaster_id,
        "started_at": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ended_at": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "first": 100,
    }
    while True:
        params = dict(params_base)
        if cursor:
            params["after"] = cursor
        res = requests.get(
            "https://api.twitch.tv/helix/clips",
            headers=headers,
            params=params,
            timeout=20,
        )
        res.raise_for_status()
        payload = res.json()
        results.extend(payload.get("data", []))
        cursor = payload.get("pagination", {}).get("cursor")
        if not cursor:
            break
    return results


# 1. 取得 App Access Token
token_res = requests.post(
    "https://id.twitch.tv/oauth2/token",
    params={
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "grant_type": "client_credentials",
    },
    timeout=15,
)
token_res.raise_for_status()
access_token = token_res.json()["access_token"]

headers = {
    "Client-ID": CLIENT_ID,
    "Authorization": f"Bearer {access_token}",
}

# 2. 查詢 mmgeneral 的 broadcaster_id
user_res = requests.get(
    "https://api.twitch.tv/helix/users",
    headers=headers,
    params={"login": CHANNEL_LOGIN},
    timeout=15,
)
user_res.raise_for_status()
users = user_res.json().get("data", [])
if not users:
    raise RuntimeError(f"找不到 Twitch 頻道：{CHANNEL_LOGIN}")
broadcaster_id = users[0]["id"]

# 3. 分段時間窗抓取歷史剪輯
now_utc = datetime.now(timezone.utc)
fetched_by_id = {}
scanned_count = 0

current_end = now_utc
earliest_start = now_utc - timedelta(days=TOTAL_DAYS)

while current_end > earliest_start:
    current_start = max(earliest_start, current_end - timedelta(days=CHUNK_DAYS))
    chunk_clips = fetch_window(headers, broadcaster_id, current_start, current_end)
    scanned_count += len(chunk_clips)
    for c in chunk_clips:
        cid = c.get("id")
        if cid:
            fetched_by_id[cid] = c
    current_end = current_start

# 4. 過濾標題包含 G4 / 狂野貝貝兒 / 貝貝兒
filtered_clips = []
for c in fetched_by_id.values():
    matched = match_keywords(c.get("title", ""))
    if matched:
        c["matched_keywords"] = matched
        filtered_clips.append(c)

# 5. 批次查詢 game_id 對應的遊戲名稱
game_ids = list({c.get("game_id") for c in filtered_clips if c.get("game_id")})
game_map = {}
for i in range(0, len(game_ids), 100):
    batch = game_ids[i : i + 100]
    games_res = requests.get(
        "https://api.twitch.tv/helix/games",
        headers=headers,
        params=[("id", gid) for gid in batch],
        timeout=15,
    )
    games_res.raise_for_status()
    for g in games_res.json().get("data", []):
        game_map[g["id"]] = g["name"]

# 6. 讀取既有 doaiclips/clips.json 並合併去重
os.makedirs(os.path.dirname(JSON_PATH), exist_ok=True)
try:
    with open(JSON_PATH, "r", encoding="utf-8") as f:
        existing_clips = json.load(f)
    if not isinstance(existing_clips, list):
        existing_clips = []
except (FileNotFoundError, json.JSONDecodeError):
    existing_clips = []

existing_by_id = {c.get("id"): c for c in existing_clips if c.get("id")}

for c in filtered_clips:
    cid = c.get("id")
    if not cid:
        continue
    gname = game_map.get(c.get("game_id"), "")
    c["game_name"] = gname
    old_item = existing_by_id.get(cid, {})
    c["category"] = old_item.get("category") or auto_category(c["matched_keywords"], gname)
    existing_by_id[cid] = c

all_clips = sorted(
    existing_by_id.values(),
    key=lambda x: x.get("created_at", ""),
    reverse=True,
)

with open(JSON_PATH, "w", encoding="utf-8") as f:
    json.dump(all_clips, f, ensure_ascii=False, indent=2)

print(
    f"分段掃描共 {scanned_count} 筆（去重 {len(fetched_by_id)} 部），"
    f"符合關鍵字 {len(filtered_clips)} 部，目前 {JSON_PATH} 總計 {len(all_clips)} 部。"
)
