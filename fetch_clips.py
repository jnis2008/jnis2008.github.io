import json
import os
from datetime import datetime, timedelta, timezone
import requests

CLIENT_ID = os.environ["TWITCH_CLIENT_ID"]
CLIENT_SECRET = os.environ["TWITCH_CLIENT_SECRET"]
CHANNEL_LOGIN = "eat1025"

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

# 2. 查詢 eat1025 的 broadcaster_id
user_res = requests.get(
    "https://api.twitch.tv/helix/users",
    headers=headers,
    params={"login": CHANNEL_LOGIN},
    timeout=15,
)
user_res.raise_for_status()
user_data = user_res.json().get("data", [])
if not user_data:
    raise RuntimeError(f"找不到 Twitch 頻道：{CHANNEL_LOGIN}")
broadcaster_id = user_data[0]["id"]

# 3. 抓取過去 24 小時內的剪輯（若想抓更久，可將 days=1 改為 days=14）
started_at = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
clips_res = requests.get(
    "https://api.twitch.tv/helix/clips",
    headers=headers,
    params={
        "broadcaster_id": broadcaster_id,
        "started_at": started_at,
        "first": 100,
    },
    timeout=15,
)
clips_res.raise_for_status()
fetched_clips = clips_res.json().get("data", [])

# 4. 讀取既有 doaiclips/clips.json 並去重合併
json_path = "doaiclips/clips.json"
try:
    with open(json_path, "r", encoding="utf-8") as f:
        existing_clips = json.load(f)
    if not isinstance(existing_clips, list):
        existing_clips = []
except (FileNotFoundError, json.JSONDecodeError):
    existing_clips = []

existing_ids = {c.get("id") for c in existing_clips if c.get("id")}
new_clips = [c for c in fetched_clips if c.get("id") not in existing_ids]

all_clips = sorted(
    new_clips + existing_clips,
    key=lambda x: x.get("created_at", ""),
    reverse=True,
)

with open(json_path, "w", encoding="utf-8") as f:
    json.dump(all_clips, f, ensure_ascii=False, indent=2)

print(f"新增 {len(new_clips)} 部剪輯，目前總計 {len(all_clips)} 部。")
