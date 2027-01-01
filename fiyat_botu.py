from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import requests

BOT_TOKEN = os.environ.get("BOT_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
IG_USER_ID = os.environ.get("IG_USER_ID", "")
IG_ACCESS_TOKEN = os.environ.get("IG_ACCESS_TOKEN", "")

SENT_FILE = "sent_games.json"
WEB_DATA_FILE = "oyunlar.json"

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; DealFinderBot/1.0)"}

# 1. Ücretsiz Oyun ve Yazılım API (Genel + Android/iOS Mobil)
GIVEAWAY_API = "https://www.gamerpower.com/api/giveaways?sort-by=date"
MOBILE_GIVEAWAY_API = (
    "https://www.gamerpower.com/api/giveaways?platform=android.ios&sort-by=date"
)

# 2. Büyük İndirimli Oyunlar API (%75+ indirim)
DEALS_API = "https://www.cheapshark.com/api/1.0/deals?storeID=1,25&lowerPrice=0&pageSize=10&sortBy=Savings"

# 3. Kupon ve Fırsat Toplayıcı RSS Kaynakları (PC + Android + iOS)
RSS_FEEDS = [
    ("GameDeals", "https://www.reddit.com/r/GameDeals/new/.rss"),
    ("FreeGameFindings", "https://www.reddit.com/r/FreeGameFindings/new/.rss"),
    ("AppHookup", "https://www.reddit.com/r/AppHookup/new/.rss"),
    ("GooglePlayDeals", "https://www.reddit.com/r/googleplaydeals/new/.rss"),
]

# Varsayılan görsel
DEFAULT_IMAGE = (
    "https://images.unsplash.com/photo-1542751371-adc38448a05e?w=800&q=80"
)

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
  metin = re.sub(r"https?://\S+|www\.\S+", "", metin)
  metin = re.sub(
      r"\b[\w-]+\.(com|net|org|io|tr|gg|co|me|store|app)\S*",
      "",
      metin,
      flags=re.IGNORECASE,
  )
  return re.sub(r"[ \t]+", " ", metin).strip()


def load_font(size):
  """Ubuntu (GitHub Actions) ve genel Linux sistemlerdeki fontları sırayla dener."""
  candidates = [
      "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
      "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
      "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
  ]
  for path in candidates:
    if os.path.exists(path):
      try:
        return ImageFont.truetype(path, size)
      except Exception:
        pass
  return ImageFont.load_default()


def wrap_text(text, font, max_width, draw):
  words = text.split()
  lines = []
  current = ""
  for w in words:
    test = f"{current} {w}".strip()
    bbox = draw.textbbox((0, 0), test, font=font)
    if bbox[2] - bbox[0] <= max_width:
      current = test
    else:
      if current:
        lines.append(current)
      current = w
  if current:
    lines.append(current)
  return lines


def upload_temp_image(image_bytes):
  """Hazırlanan afiş görselini Meta API'nin okuyabileceği geçici bir URL'ye yükler."""
  # 1. Seçenek: Litterbox (Catbox geçici - 24 saat, GitHub Actions'ta çok daha stabil)
  try:
    res = requests.post(
        "https://litterbox.catbox.moe/resources/internals/api.php",
        data={"reqtype": "fileupload", "time": "24h"},
        files={"fileToUpload": ("afis.jpg", image_bytes, "image/jpeg")},
        timeout=25,
    )
    if res.status_code == 200 and res.text.strip().startswith("https://"):
      url = res.text.strip()
      print(f"Afiş yüklendi (litterbox): {url}")
      return url
    print(f"litterbox başarısız: {res.status_code} | {res.text[:100]}")
  except Exception as e:
    print("litterbox yükleme hatası:", e)

  # 2. Seçenek: Catbox
  try:
    res = requests.post(
        "https://catbox.moe/user/api.php",
        data={"reqtype": "fileupload"},
        files={"fileToUpload": ("afis.jpg", image_bytes, "image/jpeg")},
        timeout=25,
    )
    if res.status_code == 200 and res.text.strip().startswith("https://"):
      url = res.text.strip()
      print(f"Afiş yüklendi (catbox): {url}")
      return url
    print(f"catbox başarısız: {res.status_code} | {res.text[:100]}")
  except Exception as e:
    print("catbox yükleme hatası:", e)

  # 3. Seçenek: tmpfiles.org
  try:
    res = requests.post(
        "https://tmpfiles.org/api/v1/upload",
        files={"file": ("afis.jpg", image_bytes, "image/jpeg")},
        timeout=25,
    )
    if res.status_code == 200:
      raw_url = res.json().get("data", {}).get("url", "")
      if raw_url:
        direct_url = raw_url.replace("tmpfiles.org/", "tmpfiles.org/dl/")
        print(f"Afiş yüklendi (tmpfiles): {direct_url}")
        return direct_url
    print(f"tmpfiles başarısız: {res.status_code} | {res.text[:100]}")
  except Exception as e:
    print("tmpfiles yükleme hatası:", e)

  return None


def create_ig_banner(image_url, title, platform, badge_text, is_story=False):
  """
    Oyun görselini hiç kırpmadan şık bir afiş şablonuna yerleştirir.
    Story: 1080x1920 (9:16) | Post: 1080x1080 (1:1)
    """
  W, H = (1080, 1920) if is_story else (1080, 1080)

  game_img = None
  for target_url in [image_url, DEFAULT_IMAGE]:
    if not target_url:
      continue
    try:
      resp = requests.get(target_url, headers=HEADERS, timeout=15)
      if resp.status_code == 200:
        game_img = Image.open(BytesIO(resp.content)).convert("RGB")
        break
    except Exception as e:
      print(f"Görsel indirme hatası ({target_url}):", e)

  if game_img is None:
    print("Hiçbir görsel indirilemedi, afiş oluşturulamadı.")
    return None

  # Arka plan: oyun görselinin bulanık ve koyu hali
  bg = game_img.resize((W, H), Image.Resampling.LANCZOS)
  bg = bg.filter(ImageFilter.GaussianBlur(radius=30))
  overlay = Image.new("RGBA", (W, H), (10, 14, 26, 200))
  canvas = Image.alpha_composite(bg.convert("RGBA"), overlay)
  draw = ImageDraw.Draw(canvas)

  # Oyun kapağını kırpmadan ortalayarak sığdır
  max_img_w = W - 100
  max_img_h = 720 if is_story else 520
  ratio = min(max_img_w / game_img.width, max_img_h / game_img.height)
  new_w = int(game_img.width * ratio)
  new_h = int(game_img.height * ratio)
  resized = game_img.resize((new_w, new_h), Image.Resampling.LANCZOS)

  img_x = (W - new_w) // 2
  img_y = 430 if is_story else 210

  # Görsel etrafına ince neon çerçeve
  draw.rounded_rectangle(
      [img_x - 6, img_y - 6, img_x + new_w + 6, img_y + new_h + 6],
      radius=20,
      outline=(255, 107, 0, 255),
      width=5,
  )
  canvas.paste(resized, (img_x, img_y))

  # Üst etiket (Badge)
  font_badge = load_font(46 if is_story else 38)
  badge_clean = linkleri_temizle(badge_text)[:28] or "OYUN FIRSATI"
  bb = draw.textbbox((0, 0), badge_clean, font=font_badge)
  bw, bh = bb[2] - bb[0], bb[3] - bb[1]
  badge_y = 260 if is_story else 75
  draw.rounded_rectangle(
      [(W - bw) // 2 - 40, badge_y - 16, (W + bw) // 2 + 40, badge_y + bh + 22],
      radius=30,
      fill=(255, 85, 0, 255),
  )
  draw.text(
      ((W - bw) // 2, badge_y),
      badge_clean,
      font=font_badge,
      fill=(255, 255, 255, 255),
  )

  # Oyun başlığı
  font_title = load_font(54 if is_story else 42)
  title_clean = linkleri_temizle(title)[:85]
  lines = wrap_text(title_clean, font_title, W - 120, draw)[:3]
  text_y = img_y + new_h + (80 if is_story else 45)
  for line in lines:
    lb = draw.textbbox((0, 0), line, font=font_title)
    lw = lb[2] - lb[0]
    draw.text(
        ((W - lw) // 2, text_y),
        line,
        font=font_title,
        fill=(255, 255, 255, 255),
    )
    text_y += 68 if is_story else 52

  # Platform bilgisi
  if platform:
    font_plat = load_font(38 if is_story else 32)
    plat_txt = f"Platform: {platform[:35]}"
    pb = draw.textbbox((0, 0), plat_txt, font=font_plat)
    pw = pb[2] - pb[0]
    draw.text(
        ((W - pw) // 2, text_y + 20),
        plat_txt,
        font=font_plat,
        fill=(0, 229, 255, 255),
    )

  # Alt çağrı bandı (CTA)
  font_cta = load_font(34 if is_story else 28)
  cta_txt = "Tüm fırsatlar ve linkler profildeki bağlantıda!"
  cb = draw.textbbox((0, 0), cta_txt, font=font_cta)
  cw = cb[2] - cb[0]
  cta_y = H - 220 if is_story else H - 95
  draw.rounded_rectangle(
      [60, cta_y - 20, W - 60, cta_y + 65],
      radius=24,
      fill=(255, 255, 255, 28),
      outline=(255, 255, 255, 80),
      width=2,
  )
  draw.text(
      ((W - cw) // 2, cta_y + 4),
      cta_txt,
      font=font_cta,
      fill=(255, 255, 255, 255),
  )

  # JPEG olarak kaydet ve yükle
  final_rgb = canvas.convert("RGB")
  buf = BytesIO()
  final_rgb.save(buf, format="JPEG", quality=92)
  buf.seek(0)
  return upload_temp_image(buf.getvalue())


def get_5_hashtags(caption_text):
  fallback = "#oyunindirimi #ucretsizoyun #mobiloyun #steam #indirim"
  if not GROQ_API_KEY:
    return fallback
  try:
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    prompt = (
        "Aşağıdaki oyun/uygulama/yazılım fırsatı için Instagram'da keşfete"
        " düşürecek EN ALAKALI TAM OLARAK 5 tane Türkçe veya İngilizce hashtag"
        " yaz. Eğer Android/Google Play veya iOS/App Store fırsatıysa mutlaka"
        " mobil oyun etiketleri de kullan (örn: #mobiloyun #androidoyun #iosoyun"
        " #googleplay #appstore). Sadece 5 hashtag'i aralarında tek boşluk"
        " bırakarak yaz, başka hiçbir kelime, açıklama veya link ekleme.\n\n"
        f"İçerik:\n{caption_text}"
    )
    data = {
        "model": "llama-3.1-8b-instant",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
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
      "parse_mode": "HTML",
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


def post_to_instagram(
    image_url, caption_html, title="", platform="", badge="", is_story=False
):
  if not IG_USER_ID or not IG_ACCESS_TOKEN:
    print("Instagram bilgileri (IG_USER_ID / IG_ACCESS_TOKEN) eksik, atlandı.")
    return False

  # Görseli şık afişe dönüştür (1080x1920 Story veya 1080x1080 Post)
  banner_url = create_ig_banner(
      image_url=image_url,
      title=title or "Günün Oyun Fırsatı",
      platform=platform,
      badge_text=badge or "FIRSAT",
      is_story=is_story,
  )

  # ÖNEMLİ: Afiş yüklenemediyse ham/kırpılmış yatay görseli paylaşma!
  if not banner_url:
    print(
        "UYARI: Afiş oluşturulamadı veya yüklenemedi! Kırpılmış/yazısız görsel"
        " paylaşılmaması için bu gönderim iptal edildi."
    )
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
  payload = {"image_url": banner_url, "access_token": IG_ACCESS_TOKEN}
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
        timeout=20,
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
  today_str = now_tr.strftime("%Y-%m-%d")
  current_minutes = now_tr.hour * 60 + now_tr.minute
  due_slots = []

  for t in IG_POST_TIMES:
    h, m = map(int, t.split(":"))
    slot_minutes = h * 60 + m
    slot_key = f"ig_post_{today_str}_{t}"
    if current_minutes >= slot_minutes and slot_key not in sent_ids:
      due_slots.append(("post", slot_key, t))
      break

  for t in IG_STORY_TIMES:
    h, m = map(int, t.split(":"))
    slot_minutes = h * 60 + m
    slot_key = f"ig_story_{today_str}_{t}"
    if current_minutes >= slot_minutes and slot_key not in sent_ids:
      due_slots.append(("story", slot_key, t))
      break

  return due_slots


def pick_ig_content(ig_candidates, web_games, sent_ids, slot_type):
  for item in ig_candidates:
    ig_flag = f"ig_used_{slot_type}_{item['id']}"
    if ig_flag not in sent_ids:
      return item, ig_flag

  for latest in web_games:
    item_id = latest.get("id", latest.get("title", ""))
    ig_flag = f"ig_used_{slot_type}_{item_id}"
    if ig_flag not in sent_ids:
      badge = (
          "%100 ÜCRETSİZ"
          if latest.get("type") == "free"
          else (latest.get("discount") or "FIRSAT")
      )
      cap = (
          f"🔥 {latest.get('title', 'Günün Fırsatı')}\n\n"
          f"Platform: {latest.get('platform', '')}\n"
          f"İndirim: {latest.get('discount', '')}\n"
          f"{latest.get('note', '')}"
      )
      return {
          "id": item_id,
          "image": latest.get("image", DEFAULT_IMAGE),
          "caption": cap,
          "title": latest.get("title", "Günün Fırsatı"),
          "platform": latest.get("platform", ""),
          "badge": badge,
      }, ig_flag

  if web_games:
    latest = web_games[0]
    badge = (
        "%100 ÜCRETSİZ"
        if latest.get("type") == "free"
        else (latest.get("discount") or "FIRSAT")
    )
    cap = (
        f"🔥 {latest.get('title', 'Günün Fırsatı')}\n\n"
        f"Platform: {latest.get('platform', '')}\n"
        f"İndirim: {latest.get('discount', '')}\n"
        f"{latest.get('note', '')}"
    )
    return {
        "id": latest.get("id", ""),
        "image": latest.get("image", DEFAULT_IMAGE),
        "caption": cap,
        "title": latest.get("title", "Günün Fırsatı"),
        "platform": latest.get("platform", ""),
        "badge": badge,
    }, None

  return None, None


def extract_coupon_with_ai(text):
  if not GROQ_API_KEY:
    return None
  try:
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    prompt = (
        "Aşağıdaki oyun/yazılım/mobil uygulama fırsat başlığını analiz et. "
        "Sadece geçerli bir KUPON KODU (promo/coupon code) veya belirgin bir"
        ' indirim/ücretsiz olma durumu varsa kısa JSON dön: {"platform": "...",'
        ' "code": "KOD veya YOK", "discount": "..."}. Eğer indirim/fırsat'
        f" değilse sadece YOK yaz.\n\nBaşlık: {text}"
    )
    data = {
        "model": "llama-3.1-8b-instant",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.1,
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
  code_match = re.search(
      r"(?:code|coupon|promo)[:\s]+([A-Z0-9]{4,14})\b", text, re.IGNORECASE
  )
  disc_match = re.search(r"(\d{1,3}%\s*(?:off)?|free|100%)", text, re.IGNORECASE)
  if code_match or (disc_match and "free" in disc_match.group(0).lower()):
    return {
        "platform": "Oyun / Mobil Mağaza",
        "code": code_match.group(1).upper() if code_match else "YOK",
        "discount": disc_match.group(1).upper() if disc_match else "Özel İndirim",
    }
  return None


def check_giveaways(
    sent_ids, web_games, ig_candidates, api_url=GIVEAWAY_API, label="PC/Genel"
):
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
          "<i>Kupon gerekmez, mağazadan doğrudan kütüphanene ekleyebilirsin.</i>"
      )
      if send_photo_caption(image, caption):
        sent_ids.add(item_id)
        ig_candidates.append({
            "id": item_id,
            "image": image,
            "caption": caption,
            "title": title,
            "platform": platforms,
            "badge": "%100 ÜCRETSİZ",
        })
        add_to_web(
            web_games,
            {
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
                "note": (
                    "Kupon gerekmez, mağazadan doğrudan kütüphanene"
                    " ekleyebilirsin."
                ),
                "added_at": get_tr_now().strftime("%Y-%m-%d %H:%M"),
            },
        )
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
          "<i>Kupon kodu gerekmeden doğrudan mağazada geçerlidir.</i>"
      )
      if send_photo_caption(image, caption):
        sent_ids.add(deal_id)
        ig_candidates.append({
            "id": deal_id,
            "image": image,
            "caption": caption,
            "title": title,
            "platform": store,
            "badge": f"-%{int(savings)} İNDİRİM",
        })
        add_to_web(
            web_games,
            {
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
                "added_at": get_tr_now().strftime("%Y-%m-%d %H:%M"),
            },
        )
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
        content = (
            content_el.text if content_el is not None and content_el.text else ""
        )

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
            "<i>(Link içermez, ilgili platformdan kodu veya kampanyayı kontrol"
            " edebilirsiniz.)</i>"
        )

        if send_photo_caption(image, caption):
          sent_ids.add(item_id)
          ig_candidates.append({
              "id": item_id,
              "image": image,
              "caption": caption,
              "title": title[:120],
              "platform": platform_text,
              "badge": discount_text,
          })
          add_to_web(
              web_games,
              {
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
                  "note": (
                      "İlgili platformdan kodu veya kampanyayı kontrol"
                      " edebilirsiniz."
                  ),
                  "added_at": get_tr_now().strftime("%Y-%m-%d %H:%M"),
              },
          )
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
      check_giveaways(
          sent_ids, web_games, ig_candidates, GIVEAWAY_API, "PC/Genel"
      )
      + check_giveaways(
          sent_ids,
          web_games,
          ig_candidates,
          MOBILE_GIVEAWAY_API,
          "Android / iOS",
      )
      + check_big_discounts(sent_ids, web_games, ig_candidates)
      + check_rss_coupons(sent_ids, web_games, ig_candidates)
  )

  now_tr = get_tr_now()
  due_slots = get_due_instagram_slots(now_tr, sent_ids)
  ig_posted_count = 0

  if not due_slots:
    print(
        f"Instagram: Şu an (TR {now_tr.strftime('%H:%M')}) bekleyen veya"
        " kaçırılmış paylaşım yok."
    )
  else:
    for slot_type, slot_key, slot_time in due_slots:
      print(
          f"Instagram: {slot_time} ({slot_type}) slotu yakalandı,"
          " paylaşılıyor..."
      )
      item, ig_flag = pick_ig_content(
          ig_candidates, web_games, sent_ids, slot_type
      )

      if item:
        is_story = slot_type == "story"
        if post_to_instagram(
            image_url=item["image"],
            caption_html=item["caption"],
            title=item["title"],
            platform=item["platform"],
            badge=item["badge"],
            is_story=is_story,
        ):
          sent_ids.add(slot_key)
          if ig_flag:
            sent_ids.add(ig_flag)
          ig_posted_count += 1
      else:
        print(
            f"Instagram: {slot_time} ({slot_type}) için paylaşılacak oyun"
            " bulunamadı."
        )

  if total > 0 or ig_posted_count > 0:
    save_sent(sent_ids)
  if total > 0:
    save_web_games(web_games)

  print(
      f"Tamamlandı! (TR Saati: {now_tr.strftime('%H:%M')}) | Telegram/Site:"
      f" {total} yeni fırsat | Instagram: {ig_posted_count} paylaşım yapıldı"
  )


if __name__ == "__main__":
  main()
