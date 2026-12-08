"""Writes each Reel's Arabic script with an AI model (Google Gemini free tier, or Claude)."""
from __future__ import annotations

import json
import os
import random
import re
import time

import requests

PROMPT = """You are the head writer of «{name}» (@{handle}), an Arabic Instagram Reels account about {niche}.
Audience: {audience}.

Write ONE short educational Reel script in Modern Standard Arabic (فصحى بسيطة وحيوية), on this theme:
«{pillar}»
{topic_line}
Do NOT repeat any of these recent topics:
{recent}

Rules:
- Exactly {n} scenes. Scene 1 is the hook: a surprising question or claim that makes people stop scrolling (max 14 words of voiceover).
- Every other scene teaches one clear idea in 10-20 words of voiceover. Total voiceover 70-95 words, so the Reel stays around 40 seconds.
- Tell it like a story: hook, curiosity, explanation, a satisfying final "wow" fact. Short, punchy sentences.
- ACCURACY IS CRITICAL: use only well-established, verifiable facts. Never invent numbers, dates, quotes or names. If unsure, leave it out.
- "voice": the voiceover text WITH TASHKEEL (حركات) so it is pronounced correctly, but put sukun on the last letter before a comma or full stop (وقف) so the narration sounds natural. Write numbers as Arabic words in the voice text. Write English terms in Arabic letters in the voice (e.g. شات جي بي تي).
- "headline": 2-5 words shown big on screen, without tashkeel. Wrap the 1-2 key words in *asterisks* to highlight them. English terms may be in English letters here (e.g. *ChatGPT*).
- "emoji": exactly one emoji that illustrates the scene.
- "stat": optional big number for the screen, only for a real well-known figure (like "1947" or "90%"); otherwise "".
- "kicker": only for scene 1, a 1-3 word label like "هل تعلم؟" or "حقيقة صادمة"; "" for other scenes.
- Do NOT add a "follow us" scene; it is added automatically.
- "caption": the Instagram caption in Arabic: a strong first line, 2-3 short lines that add value, then a question that invites comments. Max 600 characters. A few fitting emojis.
- "hashtags": 10-14 hashtags, mixing Arabic and English, relevant to the topic and to tech/AI.

Reply with JSON only, no commentary, in exactly this shape:
{{"topic": "...", "title": "short Arabic title", "scenes": [{{"kicker": "", "headline": "", "emoji": "", "stat": "", "voice": ""}}], "caption": "...", "hashtags": ["#..."]}}
"""


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start : end + 1])


RETRY = {429, 500, 502, 503, 504}


def _gemini(prompt: str, model: str) -> str:
    """Ask Gemini. When a model is busy (common on the free tier), wait and retry, then try backup models."""
    key = os.environ["GEMINI_API_KEY"]
    base = "https://generativelanguage.googleapis.com/v1beta"
    headers = {"x-goog-api-key": key}
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9},
    }
    models = [model, "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-pro-latest"]
    discovered = False
    last = None
    i = 0
    while i < len(models):
        m = models[i]
        i += 1
        if m in models[: i - 1]:
            continue
        for attempt in range(4):
            try:
                r = requests.post(f"{base}/models/{m}:generateContent", headers=headers, json=body, timeout=180)
            except requests.RequestException as e:
                last = e
                time.sleep(10 * (attempt + 1))
                continue
            if r.ok:
                try:
                    parts = r.json()["candidates"][0]["content"]["parts"]
                    return "".join(p.get("text", "") for p in parts)
                except (KeyError, IndexError, ValueError) as e:
                    last = e
                    break
            last = requests.HTTPError(f"{r.status_code} from {m}: {r.text[:200]}")
            if r.status_code in RETRY:
                wait = 15 * (attempt + 1)
                print(f"  Gemini {m} busy ({r.status_code}), retrying in {wait}s")
                time.sleep(wait)
                continue
            break  # 404 (model retired) or another error: try the next model
        if i == len(models) and not discovered:
            discovered = True
            try:
                listing = requests.get(f"{base}/models", headers=headers, timeout=60).json().get("models", [])
                models += [x["name"].split("/")[-1] for x in listing
                           if "generateContent" in x.get("supportedGenerationMethods", [])
                           and ("flash" in x["name"] or "pro" in x["name"])
                           and not any(k in x["name"] for k in ("image", "tts", "audio", "live", "embedding", "vision"))][::-1]
            except (requests.RequestException, ValueError):
                pass
    raise requests.HTTPError(f"Gemini did not answer: {last}")


def _anthropic(prompt: str, model: str) -> str:
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
        json={"model": model, "max_tokens": 4000, "messages": [{"role": "user", "content": prompt}]},
        timeout=180,
    )
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json()["content"])


def validate(script: dict, n: int | None = None) -> dict:
    scenes = [s for s in script.get("scenes", []) if (s.get("voice") or "").strip()]
    if len(scenes) < 3:
        raise ValueError("script has too few scenes")
    for k, s in enumerate(scenes):
        s["voice"] = " ".join(s["voice"].split())
        s["headline"] = (s.get("headline") or "").strip() or s["voice"].split("،")[0][:40]
        s["emoji"] = (s.get("emoji") or "💡").strip()[:8]
        s["stat"] = (s.get("stat") or "").strip()
        s["kicker"] = (s.get("kicker") or "").strip() if k == 0 else ""
    script["scenes"] = scenes
    tags = script.get("hashtags") or []
    script["hashtags"] = [t if t.startswith("#") else "#" + t for t in (x.strip().replace(" ", "_") for x in tags) if t]
    script.setdefault("title", script.get("topic", ""))
    script.setdefault("caption", "")
    return script


def write_script(cfg: dict, history: list[dict], topic: str | None = None) -> dict:
    c = cfg["content"]
    recent = [h.get("title") or h.get("topic", "") for h in history[-60:]]
    pillar = random.choice(c["pillars"])
    prompt = PROMPT.format(
        name=cfg["brand"]["name_ar"],
        handle=cfg["brand"]["handle"],
        niche=c["niche"],
        audience=c["audience"],
        pillar=pillar,
        topic_line=f"Specific topic requested: «{topic}»" if topic else "Choose a specific, surprising topic within this theme.",
        recent="\n".join(f"- {r}" for r in recent) or "- (none yet)",
        n=c.get("scenes", 5),
    )
    llm = cfg["llm"]
    provider = llm.get("provider", "auto")
    if provider == "auto":
        provider = "anthropic" if os.environ.get("ANTHROPIC_API_KEY") else "gemini"
    if provider == "gemini" and not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError("Add a GEMINI_API_KEY (free) or ANTHROPIC_API_KEY secret so the engine can write scripts.")
    last = None
    for _ in range(3):
        try:
            raw = _anthropic(prompt, llm["anthropic_model"]) if provider == "anthropic" else _gemini(prompt, llm["gemini_model"])
            return validate(_extract_json(raw))
        except (ValueError, KeyError, json.JSONDecodeError) as e:  # bad JSON: ask again
            last = e
    raise RuntimeError(f"Could not get a valid script: {last}")
