"""Surveillance des logements CROUS avec notification Telegram.

Conçu pour tourner sur GitHub Actions toutes les 10 minutes.
Notifie uniquement les NOUVEAUX logements (pas de spam).
"""

import json
import os
import re
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup

SEARCH_URL = os.environ["SEARCH_URL"]
BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
STATE_FILE = Path("state.json")
BASE = "https://trouverunlogement.lescrous.fr"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept-Language": "fr-FR,fr;q=0.9",
}


def send_telegram(text: str) -> None:
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    r = requests.post(
        url,
        data={
            "chat_id": CHAT_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=30,
    )
    r.raise_for_status()


def search_via_api() -> dict:
    """Interroge l'API interne du site (méthode principale)."""
    tool_match = re.search(r"/tools/(\d+)/", SEARCH_URL)
    bounds_match = re.search(
        r"bounds=(-?[\d.]+)_(-?[\d.]+)_(-?[\d.]+)_(-?[\d.]+)", SEARCH_URL
    )
    if not tool_match or not bounds_match:
        raise ValueError(
            "SEARCH_URL invalide : il faut une URL avec /tools/<id>/search?bounds=..."
        )
    tool_id = tool_match.group(1)
    lon1, lat1, lon2, lat2 = map(float, bounds_match.groups())

    payload = {
        "idTool": int(tool_id),
        "need_aggregation": True,
        "page": 1,
        "pageSize": 100,
        "sector": None,
        "occupationModes": [],
        "location": [
            {"lon": lon1, "lat": lat1},
            {"lon": lon2, "lat": lat2},
        ],
        "residence": None,
        "precision": 8,
        "equipment": [],
        "price": {"min": 0, "max": 10000000},
        "occupationTypes": "alone",
        "toolMechanism": "residual",
    }
    r = requests.post(
        f"{BASE}/api/fr/search/{tool_id}",
        json=payload,
        headers={**HEADERS, "Content-Type": "application/json"},
        timeout=30,
    )
    r.raise_for_status()
    data = r.json()
    items = data.get("results", {}).get("items", [])

    accommodations = {}
    for item in items:
        acc_id = str(item.get("id"))
        label = item.get("label") or "Logement"
        residence = (item.get("residence") or {}).get("label") or ""
        title = f"{label} — {residence}" if residence else label
        accommodations[acc_id] = {
            "title": title,
            "url": f"{BASE}/tools/{tool_id}/accommodations/{acc_id}",
        }
    return accommodations


def search_via_html() -> dict:
    """Méthode de secours : parse la page HTML directement."""
    r = requests.get(SEARCH_URL, headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    accommodations = {}
    for a in soup.find_all("a", href=True):
        m = re.search(r"/accommodations/(\d+)", a["href"])
        if m:
            acc_id = m.group(1)
            title = a.get_text(strip=True) or f"Logement {acc_id}"
            href = a["href"]
            url = BASE + href if href.startswith("/") else href
            accommodations[acc_id] = {"title": title, "url": url}
    return accommodations


def load_previous_ids() -> set:
    if STATE_FILE.exists():
        try:
            return set(json.loads(STATE_FILE.read_text())["ids"])
        except Exception:
            pass
    return set()


def main() -> None:
    try:
        accommodations = search_via_api()
        print(f"API : {len(accommodations)} logement(s) trouvé(s)")
    except Exception as exc:
        print(f"API en échec ({exc}), tentative via HTML...")
        accommodations = search_via_html()
        print(f"HTML : {len(accommodations)} logement(s) trouvé(s)")

    previous = load_previous_ids()
    current = set(accommodations)
    new_ids = current - previous

    if new_ids:
        lines = [f"🏠 <b>{len(new_ids)} nouveau(x) logement(s) CROUS !</b>", ""]
        for acc_id in sorted(new_ids):
            acc = accommodations[acc_id]
            lines.append(f"• <a href=\"{acc['url']}\">{acc['title']}</a>")
        lines.append("")
        lines.append(f'🔎 <a href="{SEARCH_URL}">Voir la recherche complète</a>')
        send_telegram("\n".join(lines))
        print(f"Notification envoyée : {len(new_ids)} nouveau(x) logement(s)")
    else:
        print(f"Rien de nouveau ({len(current)} logement(s) déjà connu(s))")

    STATE_FILE.write_text(json.dumps({"ids": sorted(current)}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERREUR : {exc}", file=sys.stderr)
        sys.exit(1)
