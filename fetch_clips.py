import json
import os
from datetime import datetime, timedelta, timezone
import requests

CLIENT_ID = os.environ["TWITCH_CLIENT_ID"]
CLIENT_SECRET = os.environ["TWITCH_CLIENT_SECRET"]
CHANNEL_LOGIN = "mmgeneral"

# 目標關鍵字（G4 不分大小寫）
KEYWORDS = ["G4", "狂野貝貝兒", "貝貝兒"]

# 每次執行往回抓幾天；若想一次補較久以前的剪輯，可先調大（例如 60 或 180）
DAYS_BACK = 30
JSON_PATH = "mmgeneral/clips.json"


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

# 3. 分頁抓取指定時間區間內的剪輯
started_at = (datetime.now(timezone.utc) - timedelta(days=DAYS_BACK)).strftime("%Y-%m-%dT%H:%M:%SZ")
fetched_clips = []
cursor = None

while True:
    params = {
        "broadcaster_id": broadcaster_id,
        "started_at": started_at,
        "first": 100,
    }
    if cursor:
        params["after"] = cursor

    clips_res = requests.get(
        "https://api.twitch.tv/helix/clips",
        headers=headers,
        params=params,
        timeout=15,
    )
    clips_res.raise_for_status()
    payload = clips_res.json()
    fetched_clips.extend(payload.get("data", []))
    cursor = payload.get("pagination", {}).get("cursor")
    if not cursor:
        break

# 4. 只保留標題符合關鍵字的剪輯
filtered_clips = []
for c in fetched_clips:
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

# 6. 讀取既有 mmgeneral/clips.json 並合併去重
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
    f"共掃描 {len(fetched_clips)} 部剪輯，符合關鍵字 {len(filtered_clips)} 部，"
    f"目前 {JSON_PATH} 總計 {len(all_clips)} 部。"
)
