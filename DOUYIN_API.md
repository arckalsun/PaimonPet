# 抖音直播间评论集成 — API 调用文档

## 概述

BandoriPet 提供了一个 HTTP Webhook 接口，用于接收来自外部抖音直播间评论获取工具的消息。  
消息流经标准化 → 缓冲 → 限速 → 注入聊天管道，最终触发虚拟角色回复与 TTS 语音。

---

## 接口

### `POST http://127.0.0.1:38473/douyin`

**Content-Type:** `application/json`

### 鉴权

复用 `chat_integration_token`（在设置或 `config.json` 中配置）。  
支持三种鉴权方式（任选其一）：

| 方式 | 说明 | 示例 |
|---|---|---|
| **Authorization 头** | Bearer Token | `Authorization: Bearer your-token` |
| **X-Bandori-Token 头** | 自定义头 | `X-Bandori-Token: your-token` |
| **查询参数** | URL query | `POST /douyin?token=your-token` |

> 如果 `chat_integration_token` 未设置（为空），则跳过鉴权。

---

### 请求体格式

```json
{
  "type": "comment",
  "user_id": "6932154789",
  "user_nickname": "张三",
  "content": "主播好可爱啊",
  "room_id": "webcast_123",
  "message_id": "msg_abc_001"
}
```

### 字段说明

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | string | **是** | 事件类型，见下表 |
| `user_id` | string | 否 | 发送者用户 ID（缺省为 `"anonymous"`） |
| `user_nickname` | string | 否 | 发送者昵称（缺省回退到 `user_id`） |
| `content` / `text` | string | 见说明 | 评论文本（`comment` 类型必填） |
| `room_id` / `webcast_id` | string | 否 | 直播间 ID（缺省为 `"douyin_live"`） |
| `message_id` / `id` | string | 否 | 消息去重 ID（缺省自动生成时间戳 ID） |

### 事件类型

| type | 说明 | 文本生成规则 |
|---|---|---|
| `comment` | 评论消息 | 直接取 `content` 字段 |
| `gift` | 送礼 | `"送了 N 个 礼物名"` 或 `"送了 礼物名"` |
| `follow` | 关注 | `"关注了主播"` |
| `like` | 点赞 | `"点了 N 个赞"` 或 `"点了赞"` |
| `share` | 分享 | `"分享了直播间"` |
| `enter` | 进入直播间 | **忽略，不处理** |

---

### 响应

#### 成功

```json
{
  "ok": true,
  "buffered": true
}
```

#### 鉴权失败

```json
{
  "ok": false,
  "error": "unauthorized"
}
```
状态码: `401`

#### 无效事件

```json
{
  "ok": false,
  "error": "not a douyin message event"
}
```
状态码: `200`（业务层面拒绝）

#### 端点未启用

```json
{
  "ok": false,
  "error": "douyin endpoint is not available"
}
```
状态码: `404`（对应 `douyin_enabled: false`）

---

## 调用示例

### cURL

```bash
# 评论消息
curl -X POST http://127.0.0.1:38473/douyin \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer your-token" \
  -d '{
    "type": "comment",
    "user_id": "6932154789",
    "user_nickname": "张三",
    "content": "主播好可爱啊"
  }'

# 送礼
curl -X POST http://127.0.0.1:38473/douyin \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer your-token" \
  -d '{
    "type": "gift",
    "user_nickname": "李四",
    "gift_name": "啤酒",
    "gift_count": 1,
    "repeat_count": 10
  }'

# 关注
curl -X POST http://127.0.0.1:38473/douyin \
  -H "Content-Type: application/json" \
  -H "X-Bandori-Token: your-token" \
  -d '{
    "type": "follow",
    "user_nickname": "王五"
  }'
```

### Python

```python
import requests

API_URL = "http://127.0.0.1:38473/douyin"
TOKEN = "your-token"  # 与 chat_integration_token 一致

def send_douyin_comment(user_nickname: str, content: str, user_id: str = ""):
    """发送一条抖音评论到 BandoriPet"""
    payload = {
        "type": "comment",
        "user_nickname": user_nickname,
        "content": content,
    }
    if user_id:
        payload["user_id"] = user_id
    resp = requests.post(
        API_URL,
        json=payload,
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    return resp.json()

def send_douyin_gift(user_nickname: str, gift_name: str, count: int = 1, repeat: int = 1):
    """发送一条送礼事件"""
    payload = {
        "type": "gift",
        "user_nickname": user_nickname,
        "gift_name": gift_name,
        "gift_count": count,
        "repeat_count": repeat,
    }
    resp = requests.post(
        API_URL,
        json=payload,
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    return resp.json()
```

### Node.js

```javascript
const API_URL = 'http://127.0.0.1:38473/douyin';
const TOKEN = 'your-token';

async function sendComment(nickname, content) {
  const res = await fetch(API_URL, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${TOKEN}`,
    },
    body: JSON.stringify({
      type: 'comment',
      user_nickname: nickname,
      content: content,
    }),
  });
  return res.json();
}
```

---

## 频率控制说明

为保护 LLM API 配额和避免弹窗刷屏，系统内置了以下机制：

| 机制 | 默认值 | 说明 |
|---|---|---|
| **发送间隔** | 3 秒 | 两次 LLM 触发回复之间的最小间隔，此期间的消息会被缓冲丢弃 |
| **缓冲窗口** | 500 毫秒 | QTimer 每 500ms 检查一次缓冲区 |
| **每批上限** | 2 条 | 每次通过限速后最多发送 2 条事件 |
| **优先级** | 礼物 > 评论 > 点赞 > 分享 > 关注 | 高优先级事件优先通过 |
| **发送者去重** | 同批仅 1 条/人 | 避免同一个人连发多条时全部通过 |

在 `config.json` 中可调整：
```json
{
  "douyin_enabled": true,
  "douyin_min_interval": 3.0
}
```

---

## 配置项

| 配置键 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `douyin_enabled` | bool | `false` | 启用抖音集成，设为 `true` 后 `/douyin` 端点才生效 |
| `douyin_min_interval` | float | `3.0` | LLM 触发回复的最小间隔（秒） |
| `chat_integration_enabled` | bool | `false` | HTTP 服务总开关 |
| `chat_integration_port` | int | `38473` | HTTP 服务端口 |
| `chat_integration_token` | string | `""` | 鉴权 token（空表示不鉴权） |

---

## 架构图

```
┌──────────────────────────────┐
│  外部抖音评论获取器          │
│  (你的另一个项目)            │
│      │  POST /douyin         │
│      ▼                      │
│  ChatIntegrationHttpServer   │  ← daemon thread
│      │  normalize + buffer   │
│      ▼                      │
│  DouyinAdapter._buffer       │  ← thread-safe
│      │  QTimer 500ms         │
│      ▼                      │
│  DouyinAdapter._flush_now()  │  ← Qt main thread
│      │  rate limiter gate    │
│      ▼                      │
│  handle_chat_integration     │
│  _message()                  │
│      │                      │
│      ▼                      │
│  DB write → overlay → TTS   │
└──────────────────────────────┘
```
