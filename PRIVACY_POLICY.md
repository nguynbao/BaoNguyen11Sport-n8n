# Privacy Policy — BaoNguyen-n8n (11Sport Pickleball)

**Effective Date:** December 1, 2026  
**Operator:** 11Sport Pickleball (`11sport.vn@gmail.com`)  
**Application:** `BaoNguyen-n8n` (Internal Social Media Automation Tool)

## 1. Overview
This Privacy Policy explains how `BaoNguyen-n8n` ("the Application") collects, uses, stores, and protects information when authorized channel administrators connect TikTok accounts via TikTok OAuth2 (**Login Kit** and **Content Posting API**).

## 2. Information We Collect
When you authorize the Application using TikTok OAuth2, we request only the minimum scopes needed for publishing:
- **`user.info.basic`**: To retrieve your TikTok `open_id`, `display_name`, and `avatar_url` so administrators can verify which channel (VN or EN) is connected.
- **`video.publish` / `video.upload`**: To upload and publish administrator-approved video files and captions to your connected TikTok account.
- **OAuth Tokens**: `access_token`, `refresh_token`, and token expiration timestamps returned by TikTok's OAuth2 token endpoint.

We do **not** collect your TikTok password, private messages, follower lists, or unrelated personal data.

## 3. How We Use Information
Collected data is used strictly to:
1. Authenticate and maintain active publishing sessions with TikTok's official API.
2. Refresh expired OAuth2 access tokens automatically so scheduled publishing works reliably.
3. Upload and publish pre-approved vertical sports videos and captions to our authorized TikTok channels.

## 4. Data Storage & Security
- OAuth2 credentials, `open_id`, and tokens are stored locally on 11Sport Pickleball's private self-hosted Docker server (`/data/media_tmp/tiktok_tokens.json`) with restricted host access.
- Temporary rendered `.mp4` videos and Google Drive preview links are automatically purged after publishing or expiration via our scheduled cleanup workflow (`WF_TT3`).
- We do **not** sell, rent, trade, or share your TikTok data or tokens with any third parties.

## 5. Data Retention & Deletion
- Tokens and basic channel metadata are retained only while the TikTok channel remains connected to the Application.
- You may revoke access at any time from your TikTok app under **Settings and privacy → Security → Manage app permissions**, or request immediate deletion of your stored tokens by emailing **11sport.vn@gmail.com**.

## 6. Contact
If you have any questions or data deletion requests, please contact: **11sport.vn@gmail.com**
