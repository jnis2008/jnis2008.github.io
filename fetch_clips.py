import json
import os
from datetime import datetime, timedelta, timezone
import requests

CLIENT_ID = os.environ["TWITCH_CLIENT_ID"]
CLIENT_SECRET = os.environ["TWITCH_CLIENT_SECRET"]
CHANNEL_LOGIN = "mmgeneral"

KEYWORDS = ["G4", "貝貝兒", "狂野貝貝兒"]

# 往前掃描總天數（可依需要調整，例如 365 或 730）與單次時間窗天數
TOTAL_DAYS = 730
CHUNK_DAYS = 30
JSON_PATH = "doaiclips/clips.json"


def has_keyword(title: str) -> bool:
    t_low = (title or "").lower()
    return any(kw.lower() in t_low for kw in KEYWORDS)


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

# 3. 分段抓取剪輯並只保留標題含關鍵字的片段
now_utc = datetime.now(timezone.utc)
earliest_start = now_utc - timedelta(days=TOTAL_DAYS)
current_end = now_utc

scanned_count = 0
matched_by_id = {}

while current_end > earliest_start:
    current_start = max(earliest_start, current_end - timedelta(days=CHUNK_DAYS))
    chunk_clips = fetch_window(headers, broadcaster_id, current_start, current_end)
    scanned_count += len(chunk_clips)
    for c in chunk_clips:
        cid = c.get("id")
        if cid and has_keyword(c.get("title", "")):
            matched_by_id[cid] = c
    current_end = current_start

# 4. 讀取既有 doaiclips/clips.json 並合併去重
os.makedirs(os.path.dirname(JSON_PATH), exist_ok=True)
try:
    with open(JSON_PATH, "r", encoding="utf-8") as f:
        existing_clips = json.load(f)
    if not isinstance(existing_clips, list):
        existing_clips = []
except (FileNotFoundError, json.JSONDecodeError):
    existing_clips = []

merged_by_id = {c.get("id"): c for c in existing_clips if c.get("id")}
for cid, clip in matched_by_id.items():
    merged_by_id[cid] = clip

all_clips = sorted(
    merged_by_id.values(),
    key=lambda x: x.get("created_at", ""),
    reverse=True,
)

with open(JSON_PATH, "w", encoding="utf-8") as f:
    json.dump(all_clips, f, ensure_ascii=False, indent=2)

print(
    f"共掃描 {scanned_count} 筆剪輯，本次符合關鍵字 {len(matched_by_id)} 部，"
    f"目前 {JSON_PATH} 總計 {len(all_clips)} 部。"
)
