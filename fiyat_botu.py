import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
import xml.etree.ElementTree as ET
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
IG_USER_ID = os.environ.get("IG_USER_ID", "")
IG_ACCESS_TOKEN = os.environ.get("IG_ACCESS_TOKEN", "")

SENT_FILE = "sent_games.json"
WEB_DATA_FILE = "oyunlar.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; DealFinderBot/1.0)"
}

# 1. Ücretsiz Oyun ve Yazılım API (Genel + Android/iOS Mobil)
GIVEAWAY_API = "https://www.gamerpower.com/api/giveaways?sort-by=date"
MOBILE_GIVEAWAY_API = "https://www.gamerpower.com/api/giveaways?platform=android.ios&sort-by=date"

# 2. Büyük İndirimli Oyunlar API (%75+ indirim)
DEALS_API = "https://www.cheapshark.com/api/1.0/deals?storeID=1,25&lowerPrice=0&pageSize=10&sortBy=Savings"

# 3. Kupon ve Fırsat Toplayıcı RSS Kaynakları (PC + Android + iOS)
RSS_FEEDS = [
    ("GameDeals", "https://www.reddit.com/r/GameDeals/new/.rss"),
    ("FreeGameFindings", "https://www.reddit.com/r/FreeGameFindings/new/.rss"),
    ("AppHookup", "https://www.reddit.com/r/AppHookup/new/.rss"),
    ("GooglePlayDeals", "https://www.reddit.com/r/googleplaydeals/new/.rss"),
]

# Varsayılan görsel (RSS gönderisinde resim yoksa kullanılır)
DEFAULT_IMAGE = "https://images.unsplash.com/photo-1542751371-adc38448a05e?w=800&q=80"

# Instagram Paylaşım Saatleri (Türkiye Saati - UTC+3)
IG_POST_TIMES = ["06:00", "10:00", "13:00", "16:00", "20:00"]
IG_STORY_TIMES = ["08:00", "11:30", "14:30", "17:30", "22:00"]


def get_tr_now():
    return datetime.now(timezone.utc) + timedelta(hours=3)


def load_sent():
    if os.path.exists(SENT_FILE):
        with open(SENT_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_sent(sent_ids):
    with open(SENT_FILE, "w", encoding="utf-8") as f:
        json.dump(list(sent_ids)[-800:], f)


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
    with open(WEB_DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(games[:60], f, ensure_ascii=False, indent=2)


def add_to_web(games, item_dict):
    games.insert(0, item_dict)


def clean_html(text):
    clean = re.sub(r"<[^>]+>", "", text)
    return clean.strip()


def linkleri_temizle(metin):
    """Metin içindeki olası tüm URL ve web sitesi uzantılarını siler."""
    metin = re.sub(r"https?://\S+|www\.\S+", "", metin)
    metin = re.sub(r"\b[\w-]+\.(com|net|org|io|tr|gg|co|me|store|app)\S*", "", metin, flags=re.IGNORECASE)
    return re.sub(r"[ \t]+", " ", metin).strip()


def get_5_hashtags(caption_text):
    """Groq API ile içeriğe (PC/Android/iOS) en alakalı tam 5 hashtag üretir."""
    fallback = "#oyunindirimi #ucretsizoyun #mobiloyun #steam #indirim"
    if not GROQ_API_KEY:
        return fallback
    try:
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json"
        }
        prompt = (
            "Aşağıdaki oyun/uygulama/yazılım fırsatı için Instagram'da keşfete düşürecek "
            "EN ALAKALI TAM OLARAK 5 tane Türkçe veya İngilizce hashtag yaz. "
            "Eğer Android/Google Play veya iOS/App Store fırsatıysa mutlaka mobil oyun etiketleri de kullan "
            "(örn: #mobiloyun #androidoyun #iosoyun #googleplay #appstore). "
            "Sadece 5 hashtag'i aralarında tek boşluk bırakarak yaz, başka hiçbir kelime, açıklama veya link ekleme.\n\n"
            f"İçerik:\n{caption_text}"
        )
        data = {
            "model": "llama-3.1-8b-instant",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3
        }
        res = requests.post(url, headers=headers, json=data, timeout=15)
        if res.status_code == 200:
            reply = res.json()["choices"][0]["message"]["content"].strip()
            tags = re.findall(r"#\w+", reply)
            if len(tags) >= 5:
                return " ".join(tags[:5])
    except Exception as e:
        print("Hashtag üretim hatası:", e)
    return fallback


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


def post_to_instagram(image_url, caption_html, is_story=False):
    if not IG_USER_ID or not IG_ACCESS_TOKEN:
        print("Instagram bilgileri (IG_USER_ID / IG_ACCESS_TOKEN) eksik, atlandı.")
        return False

    clean_caption = linkleri_temizle(clean_html(caption_html))

    if not is_story:
        hashtags = get_5_hashtags(clean_caption)
        clean_caption += (
            "\n\n📲 Tüm fırsatlar ve linkler profildeki bağlantılarda! "
            "(Web sitemiz ve Telegram kanalımız)"
            f"\n\n{hashtags}"
        )

    container_url = f"https://graph.facebook.com/v27.0/{IG_USER_ID}/media"
    payload = {
        "image_url": image_url or DEFAULT_IMAGE,
        "access_token": IG_ACCESS_TOKEN
    }
    if is_story:
        payload["media_type"] = "STORIES"
    else:
        payload["caption"] = clean_caption

    try:
        res = requests.post(container_url, data=payload, timeout=20).json()
        if "id" not in res:
            print("Instagram container hatası:", res)
            return False

        creation_id = res["id"]
        time.sleep(6)

        publish_url = f"https://graph.facebook.com/v27.0/{IG_USER_ID}/media_publish"
        pub_res = requests.post(
            publish_url,
            data={"creation_id": creation_id, "access_token": IG_ACCESS_TOKEN},
            timeout=20
        ).json()

        if "id" in pub_res:
            tur = "Story" if is_story else "Post"
            print(f"Instagram {tur} başarıyla paylaşıldı! ID: {pub_res['id']}")
            return True
        else:
            print("Instagram yayın hatası:", pub_res)
            return False
    except Exception as e:
        print("Instagram bağlantı hatası:", e)
        return False


def get_due_instagram_slots(now_tr, sent_ids):
    """
    Saati gelmiş veya geçmiş ama bugün HENÜZ PAYLAŞILMAMIŞ slotları yakalar.
    Böylece GitHub Actions gecikse bile hiçbir paylaşım asla kaçmaz.
    """
    today_str = now_tr.strftime("%Y-%m-%d")
    current_minutes = now_tr.hour * 60 + now_tr.minute
    due_slots = []

    # Bugün zamanı gelmiş/geçmiş en son paylaşılmamış Post slotunu bul (tek seferde spam yapmamak için en güncel 1 tane)
    for t in IG_POST_TIMES:
        h, m = map(int, t.split(":"))
        slot_minutes = h * 60 + m
        slot_key = f"ig_post_{today_str}_{t}"
        if current_minutes >= slot_minutes and slot_key not in sent_ids:
            due_slots.append(("post", slot_key, t))
            break

    # Bugün zamanı gelmiş/geçmiş en son paylaşılmamış Story slotunu bul
    for t in IG_STORY_TIMES:
        h, m = map(int, t.split(":"))
        slot_minutes = h * 60 + m
        slot_key = f"ig_story_{today_str}_{t}"
        if current_minutes >= slot_minutes and slot_key not in sent_ids:
            due_slots.append(("story", slot_key, t))
            break

    return due_slots


def pick_ig_content(ig_candidates, web_games, sent_ids, slot_type):
    """Instagram için henüz o türde paylaşılmamış en iyi fırsatı seçer."""
    for item_id, img, cap in ig_candidates:
        ig_flag = f"ig_used_{slot_type}_{item_id}"
        if ig_flag not in sent_ids:
            return img, cap, ig_flag

    for latest in web_games:
        item_id = latest.get("id", latest.get("title", ""))
        ig_flag = f"ig_used_{slot_type}_{item_id}"
        if ig_flag not in sent_ids:
            img = latest.get("image", DEFAULT_IMAGE)
            cap = (
                f"🔥 {latest.get('title', 'Günün Fırsatı')}\n\n"
                f"Platform: {latest.get('platform', '')}\n"
                f"İndirim: {latest.get('discount', '')}\n"
                f"{latest.get('note', '')}"
            )
            return img, cap, ig_flag

    # Hepsi kullanılmışsa en güncel fırsatı yedek olarak döndür
    if web_games:
        latest = web_games[0]
        img = latest.get("image", DEFAULT_IMAGE)
        cap = (
            f"🔥 {latest.get('title', 'Günün Fırsatı')}\n\n"
            f"Platform: {latest.get('platform', '')}\n"
            f"İndirim: {latest.get('discount', '')}\n"
            f"{latest.get('note', '')}"
        )
        return img, cap, None

    return None, None, None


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
            "Aşağıdaki oyun/yazılım/mobil uygulama fırsat başlığını analiz et. "
            "Sadece geçerli bir KUPON KODU (promo/coupon code) veya belirgin bir indirim/ücretsiz olma durumu varsa "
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
            "platform": "Oyun / Mobil Mağaza",
            "code": code_match.group(1).upper() if code_match else "YOK",
            "discount": disc_match.group(1).upper() if disc_match else "Özel İndirim"
        }
    return None


def check_giveaways(sent_ids, web_games, ig_candidates, api_url=GIVEAWAY_API, label="PC/Genel"):
    count = 0
    try:
        res = requests.get(api_url, headers=HEADERS, timeout=15)
        if res.status_code != 200:
            return 0
        for item in res.json()[:5]:
            item_id = f"gp_{item.get('id')}"
            if item_id in sent_ids:
                continue
            title = item.get("title", "Ücretsiz Fırsat")
            worth = item.get("worth", "Ücretli")
            platforms = item.get("platforms", label)
            end_date = item.get("end_date", "Sınırlı Süre")
            image = item.get("image", DEFAULT_IMAGE)

            caption = (
                f"🎁 <b>{title}</b>\n\n"
                f"📱 <b>Platform:</b> {platforms}\n"
                f"💰 <b>Normal Fiyat:</b> {worth}\n"
                f"🔥 <b>İndirim:</b> %100 ÜCRETSİZ\n"
                f"⏳ <b>Son Tarih:</b> {end_date}\n\n"
                f"<i>Kupon gerekmez, mağazadan doğrudan kütüphanene ekleyebilirsin.</i>"
            )
            if send_photo_caption(image, caption):
                sent_ids.add(item_id)
                ig_candidates.append((item_id, image, caption))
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
                    "added_at": get_tr_now().strftime("%Y-%m-%d %H:%M")
                })
                count += 1
    except Exception as e:
        print(f"GamerPower ({label}) hatası:", e)
    return count


def check_big_discounts(sent_ids, web_games, ig_candidates):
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
                ig_candidates.append((deal_id, image, caption))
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
                    "added_at": get_tr_now().strftime("%Y-%m-%d %H:%M")
                })
                count += 1
                if count >= 4:
                    break
    except Exception as e:
        print("CheapShark hatası:", e)
    return count


def check_rss_coupons(sent_ids, web_games, ig_candidates):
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
                    ig_candidates.append((item_id, image, caption))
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
                        "added_at": get_tr_now().strftime("%Y-%m-%d %H:%M")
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
    ig_candidates = []

    total = (
        check_giveaways(sent_ids, web_games, ig_candidates, GIVEAWAY_API, "PC/Genel")
        + check_giveaways(sent_ids, web_games, ig_candidates, MOBILE_GIVEAWAY_API, "Android / iOS")
        + check_big_discounts(sent_ids, web_games, ig_candidates)
        + check_rss_coupons(sent_ids, web_games, ig_candidates)
    )

    # Instagram paylaşım kontrolü (Türkiye saati - Asla kaçırmaz)
    now_tr = get_tr_now()
    due_slots = get_due_instagram_slots(now_tr, sent_ids)
    ig_posted_count = 0

    if not due_slots:
        print(f"Instagram: Şu an (TR {now_tr.strftime('%H:%M')}) bekleyen veya kaçırılmış paylaşım yok.")
    else:
        for slot_type, slot_key, slot_time in due_slots:
            print(f"Instagram: {slot_time} ({slot_type}) slotu yakalandı, paylaşılıyor...")
            img_to_post, cap_to_post, ig_flag = pick_ig_content(ig_candidates, web_games, sent_ids, slot_type)

            if img_to_post and cap_to_post:
                is_story = (slot_type == "story")
                if post_to_instagram(img_to_post, cap_to_post, is_story=is_story):
                    sent_ids.add(slot_key)
                    if ig_flag:
                        sent_ids.add(ig_flag)
                    ig_posted_count += 1
            else:
                print(f"Instagram: {slot_time} ({slot_type}) için paylaşılacak oyun bulunamadı.")

    if total > 0 or ig_posted_count > 0:
        save_sent(sent_ids)
    if total > 0:
        save_web_games(web_games)

    print(
        f"Tamamlandı! (TR Saati: {now_tr.strftime('%H:%M')}) | "
        f"Telegram/Site: {total} yeni fırsat | Instagram: {ig_posted_count} paylaşım yapıldı"
    )


if __name__ == "__main__":
    main()
