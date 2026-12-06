#!/usr/bin/env python3
"""Posta su un canale Telegram i nuovi video di uno o piu' canali YouTube.

Usa il feed RSS pubblico di YouTube: non servono API key ne' accesso al canale.
Solo libreria standard, nessuna dipendenza.

Variabili d'ambiente:
  BOT_TOKEN     token dato da @BotFather
  CHAT_ID       @nomecanale (canale pubblico) oppure -100xxxxxxxxxx (canale privato)
  YT_CHANNELS   channel_id (UC...) o @handle, separati da virgola
  INTERVAL      secondi tra un controllo e l'altro (default 600)
  SKIP_SHORTS   "1" per ignorare gli Shorts (default 0)
  STATE_FILE    file dove ricorda i video gia' postati (default seen.json)

Uso:
  python3 yt2tg.py          # resta in esecuzione e controlla ogni INTERVAL secondi
  python3 yt2tg.py --once   # un solo controllo (per cron / GitHub Actions)
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id="
STATE_FILE = os.environ.get("STATE_FILE", "seen.json")
HEADERS = {"User-Agent": "Mozilla/5.0", "Cookie": "CONSENT=YES+1; SOCS=CAI"}


def http_get(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def resolve_channel(value):
    """Accetta un channel_id (UC...) oppure un @handle e restituisce il channel_id."""
    value = value.strip()
    if re.fullmatch(r"UC[\w-]{22}", value):
        return value
    if not value.startswith("@"):
        value = "@" + value
    html = http_get("https://www.youtube.com/" + value).decode("utf-8", "ignore")
    m = re.search(r"channel_id=(UC[\w-]{22})", html) or re.search(r'"channelId":"(UC[\w-]{22})"', html)
    if not m:
        raise RuntimeError(f"channel_id non trovato per {value}: usa direttamente l'ID che inizia con UC")
    return m.group(1)


def parse_feed(xml_bytes):
    """Restituisce i video del feed dal piu' vecchio al piu' recente."""
    root = ET.fromstring(xml_bytes)
    author = root.findtext("a:author/a:name", default="", namespaces=NS)
    videos = []
    for e in root.findall("a:entry", NS):
        link = e.find("a:link", NS)
        videos.append({
            "id": e.findtext("yt:videoId", namespaces=NS),
            "title": e.findtext("a:title", default="", namespaces=NS),
            "link": link.get("href") if link is not None else "",
            "author": author,
        })
    videos.reverse()
    return videos


def send_telegram(token, chat_id, text):
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=30) as r:
        if not json.load(r).get("ok"):
            raise RuntimeError("Telegram ha risposto con ok=false")


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f)


def check(token, chat_id, channels, skip_shorts, state):
    for ch in channels:
        try:
            videos = parse_feed(http_get(FEED_URL + ch))
        except Exception as e:
            print(f"[{ch}] errore nel leggere il feed: {e}", file=sys.stderr)
            continue

        seen = state.get(ch)
        if seen is None:  # prima esecuzione: non inondare il canale con i vecchi video
            state[ch] = [v["id"] for v in videos]
            print(f"[{ch}] prima esecuzione: {len(videos)} video esistenti ignorati")
            continue

        for v in videos:
            if v["id"] in seen:
                continue
            if skip_shorts and "/shorts/" in v["link"]:
                seen.append(v["id"])
                continue
            try:
                send_telegram(token, chat_id, f'🎬 {v["author"]}: {v["title"]}\n{v["link"]}')
            except Exception as e:
                print(f"[{ch}] errore Telegram: {e}", file=sys.stderr)
                break  # riprova al prossimo giro, mantenendo l'ordine
            seen.append(v["id"])
            print(f'[{ch}] postato: {v["title"]}')
            time.sleep(1)
        state[ch] = seen[-300:]


def main():
    token = os.environ["BOT_TOKEN"]
    chat_id = os.environ["CHAT_ID"]
    interval = int(os.environ.get("INTERVAL", "600"))
    skip_shorts = os.environ.get("SKIP_SHORTS") == "1"
    channels = [resolve_channel(c) for c in os.environ["YT_CHANNELS"].split(",") if c.strip()]

    state = load_state()
    while True:
        check(token, chat_id, channels, skip_shorts, state)
        save_state(state)
        if "--once" in sys.argv:
            break
        time.sleep(interval)


if __name__ == "__main__":
    main()
