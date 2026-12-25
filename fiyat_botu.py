import json
import os
import re
from datetime import datetime
import xml.etree.ElementTree as ET
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
SENT_FILE = "sent_games.json"
WEB_DATA_FILE = "oyunlar.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; DealFinderBot/1.0)"
}

# 1. Ücretsiz Oyun ve Yazılım API
GIVEAWAY_API = "https://www.gamerpower.com/api/giveaways?sort-by=date"

# 2. Büyük İndirimli Oyunlar API (%75+ indirim)
DEALS_API = "https://www.cheapshark.com/api/1.0/deals?storeID=1,25&lowerPrice=0&pageSize=10&sortBy=Savings"

# 3. Kupon ve Fırsat Toplayıcı RSS Kaynakları
RSS_FEEDS = [
    ("GameDeals", "https://www.reddit.com/r/GameDeals/new/.rss"),
    ("FreeGameFindings", "https://www.reddit.com/r/FreeGameFindings/new/.rss"),
    ("AppHookup", "https://www.reddit.com/r/AppHookup/new/.rss"),
]

# Varsayılan görsel (RSS gönderisinde resim yoksa kullanılır)
DEFAULT_IMAGE = "https://images.unsplash.com/photo-1542751371-adc38448a05e?w=800&q=80"


def load_sent():
    if os.path.exists(SENT_FILE):
        with open(SENT_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_sent(sent_ids):
    with open(SENT_FILE, "w", encoding="utf-8") as f:
        json.dump(list(sent_ids)[-400:], f)


def load_web_games():
    if os.path.exists(WEB_DATA_FILE):
        try:
            with open(WEB_DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, list) else []
        except Exception:
            return []
    return []


def save_web_games(games):
    # En son eklenen 60 oyunu tutar (site hızlı açılsın diye)
    with open(WEB_DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(games[:60], f, ensure_ascii=False, indent=2)


def add_to_web(games, item_dict):
    games.insert(0, item_dict)


def send_photo_caption(image_url, caption):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto"
    payload = {
        "chat_id": CHAT_ID,
        "photo": image_url or DEFAULT_IMAGE,
        "caption": caption,
        "parse_mode": "HTML"
    }
    try:
        res = requests.post(url, data=payload, timeout=15)
        if res.status_code != 200:
            print("Telegram hatası:", res.status_code, res.text)
            payload["photo"] = DEFAULT_IMAGE
            res = requests.post(url, data=payload, timeout=15)
        return res.status_code == 200
    except Exception as e:
        print("Telegram gönderim hatası:", e)
        return False


def extract_coupon_with_ai(text):
    if not GROQ_API_KEY:
        return None
    try:
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json"
        }
        prompt = (
            "Aşağıdaki oyun/yazılım fırsat başlığını analiz et. "
            "Sadece geçerli bir KUPON KODU (promo/coupon code) veya belirgin bir indirim varsa "
            "kısa JSON dön: {\"platform\": \"...\", \"code\": \"KOD veya YOK\", \"discount\": \"...\"}. "
            "Eğer indirim/fırsat değilse sadece YOK yaz.\n\n"
            f"Başlık: {text}"
        )
        data = {
            "model": "llama-3.1-8b-instant",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1
        }
        res = requests.post(url, headers=headers, json=data, timeout=15)
        if res.status_code == 200:
            reply = res.json()["choices"][0]["message"]["content"].strip()
            if reply.upper() == "YOK":
                return None
            match = re.search(r"\{.*\}", reply, re.DOTALL)
            if match:
                return json.loads(match.group(0))
    except Exception as e:
        print("AI ayrıştırma hatası:", e)
    return None


def extract_coupon_regex(text):
    code_match = re.search(r"(?:code|coupon|promo)[:\s]+([A-Z0-9]{4,14})\b", text, re.IGNORECASE)
    disc_match = re.search(r"(\d{1,3}%\s*(?:off)?|free|100%)", text, re.IGNORECASE)
    if code_match or (disc_match and "free" in disc_match.group(0).lower()):
        return {
            "platform": "Oyun / Yazılım Mağazası",
            "code": code_match.group(1).upper() if code_match else "YOK",
            "discount": disc_match.group(1).upper() if disc_match else "Özel İndirim"
        }
    return None


def check_giveaways(sent_ids, web_games):
    count = 0
    try:
        res = requests.get(GIVEAWAY_API, headers=HEADERS, timeout=15)
        if res.status_code != 200:
            return 0
        for item in res.json()[:5]:
            item_id = f"gp_{item.get('id')}"
            if item_id in sent_ids:
                continue
            title = item.get("title", "Ücretsiz Fırsat")
            worth = item.get("worth", "Ücretli")
            platforms = item.get("platforms", "PC")
            end_date = item.get("end_date", "Sınırlı Süre")
            image = item.get("image", DEFAULT_IMAGE)

            caption = (
                f"🎁 <b>{title}</b>\n\n"
                f"🎮 <b>Platform:</b> {platforms}\n"
                f"💰 <b>Normal Fiyat:</b> {worth}\n"
                f"🔥 <b>İndirim:</b> %100 ÜCRETSİZ\n"
                f"⏳ <b>Son Tarih:</b> {end_date}\n\n"
                f"<i>Kupon gerekmez, mağazadan doğrudan kütüphanene ekleyebilirsin.</i>"
            )
            if send_photo_caption(image, caption):
                sent_ids.add(item_id)
                add_to_web(web_games, {
                    "id": item_id,
                    "title": title,
                    "type": "free",
                    "platform": platforms,
                    "normal_price": worth,
                    "sale_price": "ÜCRETSİZ",
                    "discount": "%100",
                    "coupon": "",
                    "end_date": end_date,
                    "image": image,
                    "note": "Kupon gerekmez, mağazadan doğrudan kütüphanene ekleyebilirsin.",
                    "added_at": datetime.now().strftime("%Y-%m-%d %H:%M")
                })
                count += 1
    except Exception as e:
        print("GamerPower hatası:", e)
    return count


def check_big_discounts(sent_ids, web_games):
    count = 0
    store_names = {"1": "Steam", "25": "Epic Games Store"}
    try:
        res = requests.get(DEALS_API, headers=HEADERS, timeout=15)
        if res.status_code != 200:
            return 0
        for deal in res.json():
            deal_id = f"cs_{deal.get('dealID')}"
            if deal_id in sent_ids:
                continue
            savings = float(deal.get("savings", 0))
            if savings < 75:
                continue
            title = deal.get("title", "İndirimli Oyun")
            store = store_names.get(deal.get("storeID"), "Oyun Mağazası")
            normal_price = deal.get("normalPrice", "0")
            sale_price = deal.get("salePrice", "0")
            image = deal.get("thumb", DEFAULT_IMAGE)

            caption = (
                f"⚡ <b>{title}</b>\n\n"
                f"🏪 <b>Platform:</b> {store}\n"
                f"💵 <b>Normal Fiyat:</b> ${normal_price}\n"
                f"🔥 <b>İndirimli:</b> ${sale_price} (<b>-%{int(savings)}</b>)\n\n"
                f"<i>Kupon kodu gerekmeden doğrudan mağazada geçerlidir.</i>"
            )
            if send_photo_caption(image, caption):
                sent_ids.add(deal_id)
                add_to_web(web_games, {
                    "id": deal_id,
                    "title": title,
                    "type": "discount",
                    "platform": store,
                    "normal_price": f"${normal_price}",
                    "sale_price": f"${sale_price}",
                    "discount": f"-%{int(savings)}",
                    "coupon": "",
                    "end_date": "Sınırlı Süre",
                    "image": image,
                    "note": "Kupon kodu gerekmeden doğrudan mağazada geçerlidir.",
                    "added_at": datetime.now().strftime("%Y-%m-%d %H:%M")
                })
                count += 1
                if count >= 4:
                    break
    except Exception as e:
        print("CheapShark hatası:", e)
    return count


def check_rss_coupons(sent_ids, web_games):
    count = 0
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    for source_name, feed_url in RSS_FEEDS:
        try:
            res = requests.get(feed_url, headers=HEADERS, timeout=15)
            if res.status_code != 200:
                continue
            root = ET.fromstring(res.content)
            entries = root.findall("atom:entry", ns)[:6]
            for entry in entries:
                entry_id_el = entry.find("atom:id", ns)
                title_el = entry.find("atom:title", ns)
                content_el = entry.find("atom:content", ns)
                if entry_id_el is None or title_el is None:
                    continue

                item_id = f"rss_{entry_id_el.text}"
                if item_id in sent_ids:
                    continue

                title = title_el.text or ""
                content = content_el.text if content_el is not None and content_el.text else ""

                img_match = re.search(r'<img[^>]+src="([^">]+)"', content)
                image = img_match.group(1) if img_match else DEFAULT_IMAGE

                parsed = extract_coupon_with_ai(title) or extract_coupon_regex(title)
                if not parsed:
                    continue

                code_text = parsed.get("code", "YOK")
                discount_text = parsed.get("discount", "Özel Fırsat")
                platform_text = parsed.get("platform", source_name)

                code_line = (
                    f"🎟️ <b>Kupon Kodu:</b> <code>{code_text}</code>\n"
                    if code_text and code_text.upper() != "YOK"
                    else ""
                )

                caption = (
                    f"🔥 <b>{title[:120]}</b>\n\n"
                    f"🏪 <b>Platform / Kaynak:</b> {platform_text}\n"
                    f"📉 <b>İndirim:</b> {discount_text}\n"
                    f"{code_line}\n"
                    f"<i>(Link içermez, ilgili platformdan kodu veya kampanyayı kontrol edebilirsiniz.)</i>"
                )

                if send_photo_caption(image, caption):
                    sent_ids.add(item_id)
                    add_to_web(web_games, {
                        "id": item_id,
                        "title": title[:120],
                        "type": "coupon",
                        "platform": platform_text,
                        "normal_price": "",
                        "sale_price": discount_text,
                        "discount": discount_text,
                        "coupon": "" if code_text.upper() == "YOK" else code_text,
                        "end_date": "Sınırlı Süre",
                        "image": image,
                        "note": "İlgili platformdan kodu veya kampanyayı kontrol edebilirsiniz.",
                        "added_at": datetime.now().strftime("%Y-%m-%d %H:%M")
                    })
                    count += 1
                    if count >= 4:
                        break
        except Exception as e:
            print(f"RSS hatası ({source_name}):", e)
    return count


def main():
    sent_ids = load_sent()
    web_games = load_web_games()
    total = (
        check_giveaways(sent_ids, web_games)
        + check_big_discounts(sent_ids, web_games)
        + check_rss_coupons(sent_ids, web_games)
    )
    if total > 0:
        save_sent(sent_ids)
        save_web_games(web_games)
    print(f"Tamamlandı! Toplam {total} yeni görselli fırsat paylaşıldı ve oyunlar.json güncellendi.")


if __name__ == "__main__":
    main()
