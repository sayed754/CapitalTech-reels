# Capital Tech Reels engine

Makes Arabic educational Reels for **@capitaltech.ar** on its own:

1. **AI writes the script.** It picks a fresh Tech & AI topic, then writes a hook, 5 short scenes, the Instagram caption and the hashtags. Topics never repeat, because the engine keeps a list of past Reels in `data/history.json`.
2. **Arabic voiceover.** Microsoft's natural Arabic voices are free, and you can switch to ElevenLabs for the most natural sound.
3. **Motion graphics.** Bold Arabic headlines, word-by-word captions, emoji, number count-ups, your logo and a follow screen at the end.
4. **Music and sound effects.** They are generated in code, so there are no copyright strikes.
5. **Delivery.** Each finished Reel (1080×1920 MP4, cover image and caption) is sent to your Telegram and saved on GitHub.

It runs free on GitHub twice a day, at 10:17 and 17:17 Dubai time, and you can start it any time from your phone.

---

## Setup (about 10 minutes, once)

### 1. Get a free AI key for the scripts
Go to **aistudio.google.com**, sign in with Google, open **Get API key**, then **Create API key**, and copy the key.
*(Or use a Claude key from console.anthropic.com.)*

### 2. Make a Telegram bot so the Reels reach your phone
1. In Telegram, message **@BotFather**, send `/newbot` and follow the steps. Copy the **token** it gives you.
2. Open your new bot and press **Start**.
3. Message **@userinfobot**. It replies with your **Id** (a number). Copy it.

### 3. Add the keys to GitHub
In this repository go to **Settings › Secrets and variables › Actions › New repository secret** and add:

| Name | Value |
|---|---|
| `GEMINI_API_KEY` | key from step 1 |
| `TELEGRAM_BOT_TOKEN` | token from BotFather |
| `TELEGRAM_CHAT_ID` | your Id from @userinfobot |
| `ELEVENLABS_API_KEY` | *(optional)* for ElevenLabs voices |

### 4. Pick your voice
Go to **Actions › Voice samples › Run workflow**. About 2 minutes later, 8 Arabic voices arrive in Telegram. Choose one, then edit `config.yaml` and set `edge_voice:` to that voice's name (for example `ar-AE-HamdanNeural`).

### 5. Make your first Reel
Go to **Actions › Make Reels › Run workflow**. You can type a topic or leave it empty. After about 5 minutes the video arrives in Telegram, followed by a message with the caption ready to copy.

> In the GitHub phone app: open the repo, then **Actions**, the workflow, and **Run workflow**.

---

## Everyday use

- **Post:** save the video from Telegram, then post it as a Reel. Long-press the caption message to copy it. You can also choose the cover image that comes with it.
- **Check the facts:** skim the script before posting. The AI is told to use only well-known facts, but you are the editor.
- **Your own ideas:** add lines to `topics.txt`. They are used first.
- **More Reels per day:** change the time or add lines under `schedule` in `.github/workflows/make-reels.yml`.
- **Change the look, CTA or music level:** edit `config.yaml`.
- **Backups:** every run also saves the videos under **Releases** on GitHub.

## Run it on a computer instead
```
pip install -r requirements.txt      # also needs ffmpeg
export GEMINI_API_KEY=...
python make_reel.py --topic "كيف يعمل الواي فاي"
python make_reel.py --script examples/sample_script.json   # render a script you wrote
```

Fonts: Cairo and Noto Color Emoji (SIL Open Font License, see `assets/fonts`).
