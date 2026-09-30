# Sharing each release beyond YouTube

**Status, 29 Sep 2026.**

- **Built and tested on this PC (`social/`):**
  - The free platforms: Telegram channel, Discord, Bluesky, Mastodon, Tumblr, YouTube playlists.
  - Meta: Instagram Reels, Facebook Page Reels, Threads.
  - The hub page.
- **Not built yet:** the hook into the Modal pipeline (phase 3), and the one-tap share links (X, Reddit, Pinterest, WhatsApp).
- **Nothing here touches Modal.**

Each release goes out as **the Short's vertical clip, posted natively**,
together with **the best way back to the full song on YouTube that each
platform allows**:

| Way back to YouTube | Where |
|---|---|
| Clickable link in the post | Bluesky, Mastodon, Tumblr, Threads, Telegram (a button), Discord (a player) |
| Clickable link in the first comment | Facebook Page |
| "Link in bio", pointing at the hub page | Instagram (links in captions aren't clickable) |

---

## Set-up: what you do outside the code

Logins go in `.env`; the variable names are already listed in `.env.example`.
Plain settings go in `profiles/wavecraft.toml`. After each step, run
`python -m social check`: a ✓ means that platform's login works.

Do the steps in any order. A platform that isn't set up is simply skipped.

**0. Your channel link.** In `profiles/wavecraft.toml`, set
`[channel] youtube = "https://www.youtube.com/@yourhandle"`.

**1. Telegram channel** (5 min)
1. In Telegram: New Channel → Public, and pick a link (e.g. `t.me/wavecraftmusic`).
2. Channel → Administrators → Add Admin → your pipeline bot. Leave "Post messages" on.
3. In `.env`, set `TELEGRAM_BOT_TOKEN=` to the same token the Modal secret holds.
4. In the profile, set `chat = "@wavecraftmusic"`.

**2. Discord** (5 min)
1. In your server, pick a channel such as #new-releases.
2. Edit Channel → Integrations → Webhooks → New Webhook → Copy Webhook URL.
3. In `.env`, set `SOCIAL_WAVECRAFT_DISCORD_WEBHOOK_URL=` to that URL.

**3. Bluesky** (5 min)
1. Make the account at bsky.app.
2. Settings → Privacy and security → App passwords → Add app password.
3. In `.env`, set `SOCIAL_WAVECRAFT_BLUESKY_APP_PASSWORD=`.
4. In the profile, set `handle = "yourname.bsky.social"`.

**4. Mastodon** (10 min)
1. Pick a server whose rules allow automated and AI-made posts. Read its About page before joining, then sign up.
2. Edit profile → tick "This is an automated account".
3. Preferences → Development → New application.
   - Tick only the scopes `read:accounts`, `write:statuses` and `write:media`.
   - Submit, open the application, and copy "Your access token".
4. In `.env`, set `SOCIAL_WAVECRAFT_MASTODON_ACCESS_TOKEN=`.
5. In the profile, set `instance = "https://your.server"`.

**5. Tumblr** (10 min)
1. Make the blog at tumblr.com.
2. Register an app at https://www.tumblr.com/oauth/apps.
   - Any name and website will do.
   - Set **Default callback URL** to `https://localhost/`.
   - Copy the app's OAuth consumer key and secret.
3. Run `python -m social auth tumblr --consumer-key KEY --consumer-secret SECRET`.
   - Open the link it prints and click Allow.
   - Paste back the address you land on.
   - It prints the four `.env` lines.
4. In the profile, set `blog = "yourblog"`.

**6. Facebook Page and Instagram** (about 30 min, once)
1. **Instagram account type.** In the Instagram app: Settings → Account type and tools → Switch to professional account → **Business**.
2. **Page.** Make a Facebook Page for the channel if you don't have one. Link the Instagram account to it (Page settings → Linked accounts → Instagram).
3. **Meta app.** At developers.facebook.com, register as a developer and use Create App.
   - Pick the use cases for **managing a Page** and **Instagram content with Facebook Login**.
   - Leave the app in Development mode. You're its admin, so it can post to your own Page and Instagram without any App Review.
   - From App settings → Basic, note the **App ID** and **App secret**.
4. **User token.** In the Graph API Explorer (developers.facebook.com/tools/explorer), pick your app and generate a **User token**.
   - Give it these permissions: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `pages_manage_engagement`, `instagram_basic`, `instagram_content_publish`, `business_management`.
   - Allow your Page and Instagram when asked.
5. **Page token.** Run `python -m social auth meta --app-id ID --app-secret SECRET --user-token TOKEN`. It prints:
   - the `page_id`;
   - a Page token that doesn't expire;
   - whether Instagram is linked.
6. **Save them.**
   - In `.env`, add the `SOCIAL_WAVECRAFT_FACEBOOK_PAGE_TOKEN=` line.
   - In the profile, put the `page_id` under both `[platforms.facebook]` and `[platforms.instagram]`.

Meta renames its dashboard buttons often. If a permission is missing from the
Explorer's list, add the matching use case to the app first.

**7. Threads** (15 min)
1. Log into Threads once with the Instagram account.
2. Create a second Meta app with the **Access the Threads API** use case (Meta keeps Threads apps separate).
   - Give it the permissions `threads_basic` and `threads_content_publish`.
   - In its Threads settings, add `https://localhost/` as a redirect callback URL.
3. App roles → Roles → Add People → **Threads Tester** → your Threads username. Then accept the invite in Threads: Settings → Account → Website permissions → Invites.
4. Run `python -m social auth threads --app-id ID --app-secret SECRET`.
   - Open the link it prints, allow access, and paste back the address you land on.
   - It prints the `.env` line.
   - The token lasts 60 days, and from then on it's refreshed automatically every week.

**8. YouTube playlists** (3 min)
1. Run `python -m social auth youtube`.
   - It uses the same Google app as uploads (`upload/client_secrets.json`) and asks for playlist permission in the browser.
   - It saves the login under `data/social/`.
   - If Google warns the app is unverified: it's your own app, so choose Advanced → continue.
2. Change the playlist names or genre words in the profile if you like. A playlist is created the first time a matching song is shared.

**9. The hub page** (optional, 15 min)
1. In the Cloudflare dashboard: Workers & Pages → Create → Pages → Direct Upload, and name the project (e.g. `wavecraft`). Its address is then `https://wavecraft.pages.dev`.
2. My Profile → API Tokens → Create Token → Custom, with the permission **Account · Cloudflare Pages · Edit**. Copy the token, and your Account ID from the Workers & Pages overview.
3. In `.env`, set `SOCIAL_WAVECRAFT_HUB_API_TOKEN=` and `SOCIAL_WAVECRAFT_HUB_ACCOUNT_ID=`.
4. In the profile's `[hub]` section, set `mode = "auto"`, `url` and `project`.
5. Run `python -m social hub --deploy` to put the page up.

Without the hub, put your channel's URL in the bios instead. Threads then posts
the YouTube link card rather than the video.

**10. Bios and warm-up**
- Put the hub link (or your channel's) in the bio of Instagram, Threads, Bluesky, Mastodon, Tumblr and the Facebook Page.
- On brand-new accounts, post a couple of things by hand before the first automated post. New accounts that post links straight away get flagged as spam.

---

## Using it

```
python -m social check                        # what's set up; tests each login
python -m social post --youtube LINK --clip short.mp4 --short SHORT_LINK --dry-run
python -m social post --youtube LINK --clip short.mp4 --short SHORT_LINK
python -m social retry --youtube LINK         # fills in whatever failed
python -m social status                       # what went where
python -m social hub                          # build the hub page locally to look at
```

- **What `post` reads:** the song's name, genre and tagline come from the video's YouTube title.
- **The clip:** use the Short's file (YouTube Studio → Content → Shorts → ⋮ → Download).
  - It's trimmed to 45 s with a fade.
  - A platform with tighter limits gets its own smaller copy.
- **Without `--clip`:** platforms that take links get the YouTube link card, and Instagram is skipped.
- **`--dry-run`:** shows every post before anything is sent, including for platforms that aren't set up yet.
- **Private videos:** nothing is posted while the video is still private.
- **Re-running:** running `post` again for the same video is safe. Platforms that already have it are skipped.

Tests (no network, fake APIs): `python -m unittest tests.test_social`

---

## Platforms

| Platform | Mode | Way back | Notes |
|---|---|---|---|
| Telegram channel | Auto | "▶ Full song" button | The pipeline's own bot posts. |
| Discord | Auto | YouTube player embed | Link only: Discord plays it inline. |
| Bluesky | Auto | Link in post | 10 min / 300 MB video, 25 a day. Loud anti-AI-art crowd. |
| Mastodon | Auto | Link and hashtags | Hashtags are how people find posts there. |
| Tumblr | Auto | Link card and tags | 20 videos a day. Anime/art community. |
| Instagram Reels | Auto | Link in bio → hub | Business account. 5 hashtags at most (extras ignored since Dec 2025). |
| Facebook Page Reels | Auto | Link in first comment | API Reels run 3–90 s. |
| Threads | Auto | Link in post | Video only by URL (the hub); otherwise a link card. One topic tag per post. |
| YouTube playlists | Auto | Keeps viewers on the channel | 50 quota units per add. |
| Pinterest | One tap (not built) | The pin links to YouTube | Its rules forbid auto-publishing; pins from an unreviewed app are private. |
| X | One tap (not built) | Link | No free API since Feb 2026 ($0.20 per post with a link). |
| Reddit | One tap (not built) | Link post | API access needs Reddit's approval; subreddit self-promo rules. |
| Snapchat Spotlight | Manual | None | No official posting API. |
| Short → full video | Manual, ~20 s in Studio | YouTube's "Related video" | Not in the Data API, as far as I can find. |

**Dropped:**
- **TikTok:** banned in India, and unaudited apps can only post privately.
- **Moj, Josh, ShareChat:** no public posting API.
- **Facebook Groups:** the API was removed in 2024.
- **LinkedIn:** wrong audience.
- **Pixiv, DeviantArt:** little traffic back to YouTube.
- **SoundCloud and streaming stores:** that's uploading, not redirecting. A distributor's Content ID can also claim your own videos.

---

## How it's built (reusable for any channel)

```
social/                    standalone: imports nothing from YTAuto
  release.py               Release: what went out (name, links, clip, tags)
  profile.py               a channel's settings; logins come from env vars
  captions.py              templates -> text within each platform's limits
  media.py                 trims and shrinks the clip per platform (ffmpeg)
  ledger.py                what was posted where: re-runs never double-post
  tokens.py                refreshed logins (Threads; Instagram Login)
  runner.py                the fan-out: each platform on its own, retries
  hub.py                   the hub page, deployed with Cloudflare's wrangler
  http.py                  one place for requests and error handling
  platforms/               one file per platform, same small interface
  cli.py                   python -m social ...
profiles/wavecraft.toml    this channel's choices
services/social_bridge.py  YTAuto only: song metadata -> Release (not wired in yet)
tests/test_social.py       every platform against a fake API
```

**Adding a platform.**
1. Add one file under `platforms/`.
   - Set its limits: text length, hashtags, video length and size.
   - Set the logins and settings it needs.
   - Write `check()` and `publish()`. The base class's `compose()` builds the caption and fits the clip.
2. Register it in `platforms/__init__.py`.
3. Give it a section in the profile.

**Adding a channel.** Copy `profiles/wavecraft.toml` to `profiles/other.toml`
and give it its own logins (`SOCIAL_OTHER_<PLATFORM>_<KEY>`). That channel's
pipeline then does:

```python
from social import Release, load_profile, share

report = share(Release(youtube_id=..., name=..., genre=..., tagline=..., clip="teaser.mp4"),
               load_profile("other"))
```

Or it runs `python -m social --profile other post ...`.

**Safety rules**
- **Isolation.** Each platform posts on its own. One failing never stops the others.
- **Temporary failures.** Errors like a 5xx or a rate limit are tried 3 times.
- **Ledger.** It records every post, so a retry only fills the gaps.
- **Public videos only.** It checks the video is public first, using YouTube's oEmbed, which needs no login.
- **Captions.** Captions come from templates, so no LLM is involved and nothing depends on Gemini being up.
- **Disclosure line.** The profile adds one line, "🎧 AI-assisted music", to posts and the hub.
  - Some platforms require disclosure of realistic AI audio.
  - Disclosed AI goes over far better than AI people discover later.
  - Set `disclosure = ""` to drop it.
- **Git.** Logins stay out of git: `.env` and `data/social/` are both ignored.

---

## What's next

- **Phase 3: hook into the pipeline.** Deploys to Modal only when you say.
  - Keep the Short's clip after it uploads (today it's deleted).
  - Run sharing as its own Modal function once the Short is up, so a slow platform can't delay YouTube.
  - Send a Telegram summary of what went where, with `/social` and `/share <song>` commands.
- **One-tap links.** Add X, Reddit, Pinterest and WhatsApp buttons to that Telegram summary.
- **Measuring.** A weekly report from YouTube Analytics on which sites send viewers. After 4–6 weeks, drop what doesn't pay back.

## Honest expectations

- **Automation spreads each song, but the clip decides how far it travels.** On Reels, the first two seconds of the teaser matter more than the number of platforms.
- **New accounts.** Warm them up by hand, and keep to one post a day per platform.
- **Anti-AI communities.** Bluesky, Tumblr and Mastodon have vocal anti-AI-art crowds. The weekly report will show whether they're worth keeping.

---

Sources, checked Sept 2026:
- X: [API pricing](https://www.outstand.so/blog/x-api-pricing)
- TikTok: [Content Posting API](https://developers.tiktok.com/docs/en/content-posting-api-get-started)
- Instagram:
  - [publishing](https://developers.facebook.com/docs/instagram-platform/content-publishing/)
  - [resumable uploads](https://developers.facebook.com/docs/instagram-platform/content-publishing/resumable-uploads/)
  - [token refresh](https://developers.facebook.com/docs/instagram-platform/reference/refresh_access_token)
  - [dev mode, own account](https://www.blotato.com/blog/instagram-posting-api)
  - [5-hashtag limit](https://www.socialmediatoday.com/news/instagram-implements-new-limits-on-hashtag-use/808309/)
- Facebook: [Reels publishing](https://developers.facebook.com/docs/video-api/guides/reels-publishing/)
- Threads:
  - [posts](https://developers.facebook.com/docs/threads/posts)
  - [long-lived tokens](https://developers.facebook.com/docs/threads/get-started/long-lived-tokens)
  - [testers, no review](https://singhamandeep.com/threads-api-app-review-permissions/)
- Bluesky: [video upload flow](https://whtwnd.com/bills-appworks.blue/3liei4ywsi42o), [limits](https://useagentsky.com/blog/bluesky-video-limits)
- Mastodon: [media API](https://docs.joinmastodon.org/methods/media/)
- Tumblr: [API](https://github.com/tumblr/docs/blob/master/api.md)
- Pinterest: [access tiers](https://developers.pinterest.com/docs/getting-started/access-tiers/)
- Reddit: [Responsible Builder Policy](https://support.reddithelp.com/hc/en-us/articles/42728983564564-Responsible-Builder-Policy)
- Snapchat: [no public posting API](https://mallary.ai/blog/snapchat-api)
