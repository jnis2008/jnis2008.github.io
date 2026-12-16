import express from "express";
import cors from "cors";
import dotenv from "dotenv";

dotenv.config();

const app = express();
const PORT = process.env.PORT || 3001;

app.use(cors());
app.use(express.json());

let cachedToken = null;
let tokenExpiresAt = 0;

// 取得並快取 Twitch App Access Token
async function getTwitchAppToken() {
  const now = Date.now();
  if (cachedToken && now < tokenExpiresAt - 60_000) {
    return cachedToken;
  }

  const params = new URLSearchParams({
    client_id: process.env.TWITCH_CLIENT_ID,
    client_secret: process.env.TWITCH_CLIENT_SECRET,
    grant_type: "client_credentials",
  });

  const res = await fetch("https://id.twitch.tv/oauth2/token", {
    method: "POST",
    body: params,
  });

  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`無法取得 Twitch Token: ${res.status} ${errText}`);
  }

  const data = await res.json();
  cachedToken = data.access_token;
  tokenExpiresAt = now + data.expires_in * 1000;
  return cachedToken;
}

// 查詢實況主 Clip 清單
// 範例: GET /api/clips?login=shroud&first=20
app.get("/api/clips", async (req, res) => {
  try {
    const login = (req.query.login || "").trim().toLowerCase();
    const first = Math.min(Math.max(parseInt(req.query.first || "20", 10), 1), 100);
    const after = req.query.after ? `&after=${encodeURIComponent(req.query.after)}` : "";

    if (!login) {
      return res.status(400).json({ error: "請提供實況主帳號 (login)" });
    }

    const token = await getTwitchAppToken();
    const headers = {
      "Client-ID": process.env.TWITCH_CLIENT_ID,
      Authorization: `Bearer ${token}`,
    };

    // 1. 透過 login 取得 broadcaster_id
    const userRes = await fetch(
      `https://api.twitch.tv/helix/users?login=${encodeURIComponent(login)}`,
      { headers }
    );
    if (!userRes.ok) {
      return res.status(userRes.status).json({ error: "查詢實況主資料失敗" });
    }
    const userData = await userRes.json();
    const broadcaster = userData.data?.[0];

    if (!broadcaster) {
      return res.status(404).json({ error: `找不到實況主帳號：${login}` });
    }

    // 2. 取得 Clips
    const clipsRes = await fetch(
      `https://api.twitch.tv/helix/clips?broadcaster_id=${broadcaster.id}&first=${first}${after}`,
      { headers }
    );
    if (!clipsRes.ok) {
      return res.status(clipsRes.status).json({ error: "取得 Clips 失敗" });
    }
    const clipsData = await clipsRes.json();

    res.json({
      broadcaster: {
        id: broadcaster.id,
        login: broadcaster.login,
        display_name: broadcaster.display_name,
        profile_image_url: broadcaster.profile_image_url,
      },
      clips: clipsData.data || [],
      cursor: clipsData.pagination?.cursor || null,
    });
  } catch (err) {
    console.error(err);
    res.status(500).json({ error: err.message || "伺服器發生錯誤" });
  }
});

app.listen(PORT, () => {
  console.log(`Backend running on http://localhost:${PORT}`);
});
