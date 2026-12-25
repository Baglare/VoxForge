# Game Voice Studio (VF-027)

Oyun replikleri normal bir Studio projesinde tutulur. Kuyruk, take'ler, kalite denetimi ve yedek ortaktır; ikinci bir veritabanı yoktur.

## Akış

1. **Proje aç.** Motor ve varsayılan dil seçilir.
2. **CSV veya JSON seç, önizle, onayla.** Önizleme hiçbir şey yazmaz. Hatalı satırlar satır numarasıyla listelenir ve içeri alınmaz. Dosya veya proje önizlemeden sonra değişirse onay geçersiz olur.
3. **Karakterlere ses ver.** Ses, projeye kopyalanan izinli bir kayıt veya sürümlü özgün ses profilidir. Sesi olmayan karakter üretilmez; başka bir ses kendiliğinden seçilmez.
4. **Üret.** Yalnız eksik veya değişen satırlar kuyruğa girer. Duraklat, son satırı bitirir ve kalanı bekletir. Uygulama kapansa da "devam et" kaldığı yerden sürer.
5. **Dinle, take seç, onayla.** Onay tek bir WAV'a aittir. Deneme sesi (TEST) onaylanamaz. Metin, ses veya take değişince onay eskir; eski kayıt silinmez.
6. **Dışa aktar.** Tek seferlik ZIP projenin `exports/` klasörüne yazılır. Oyuna gidecek dosyalar için **Sürümler** kullanılır: numaralı paket, önceki sürümle fark ve seçtiğiniz klasöre yazma. VoxForge siz klasör seçmeden hiçbir oyun deposuna yazmaz.

## Çeviri tablosu ve sürümler (VF-032)

- **Çeviri tablosu** ses satırlarından ayrı durur. VoxForge CSV/JSON, Unity Localization CSV ve Unreal String Table CSV okunur ve yazılır. Metindeki satır sonları tabloda korunur; yalnız seslendirilecek metin tek satıra indirilir.
- Metin değişince yalnız o repliğin sesi eskir. Eski metnin elle yazılmış okunuşu yeni metne taşınmaz.
- Aynı dil için iki sütun varsa (`en` ve `en-GB`) tam eşleşen alınır, diğeri uyarıyla bildirilir.
- **Sürüm** her repliğin metin, ses, model, ayar, kayıt ve efekt özetini saklar. Değişmeyen WAV yeniden üretilmez ve özeti aynı kalır. Eksik, hatalı veya test sesli replik varken son sürüm oluşturulamaz.
- Seçilen klasör her zaman tek bir sürümü gösterir. Yalnız bir dilin sürümünü yazarsanız öbür dilin VoxForge dosyaları klasörden çıkar; dışarıda değiştirdiğiniz dosyalara siz onaylamadan dokunulmaz.
- Komut satırı: [OTOMASYON.md](OTOMASYON.md).

## Dosya biçimi

Örnek: [`examples/game_voice/ornek_replikler.csv`](../examples/game_voice/ornek_replikler.csv) (özgün metin, 16 satır, 2 dil, 3 karakter).

| Sütun | Anlamı |
|---|---|
| `line_id`, `language`, `variant` | Birlikte satırın kimliği. Büyük/küçük harf farkı yeni kimlik sayılmaz. |
| `character_id`, `source_text` | `line_id` ile birlikte zorunlu. |
| `spoken_text` | Boşsa okunuş metinden türetilir. Dolu değer elle okunuş sayılır; sonradan boş gelen hücre onu silmez. |
| `emotion`, `delivery_hint` | Not. Motor bunları kendiliğinden uygulamaz. |
| `target_duration_ms` | Hedef; ses zorla uzatılmaz veya kısaltılmaz, fark manifeste yazılır. |
| `device_preset` | `clean`, `radio`, `old_switchboard`, `megaphone`, `phone`, `pa`, `terminal`, `room`, `distant` veya projenin kendi efekti. |
| `voice_version`, `engine_variant` | Bilgi ve uyuşmazlık denetimi; ses veya motor değiştirmez. |

VoxForge'un yazdığı CSV'lerde `=`, `+`, `-` veya `@` ile başlayan hücrenin önüne `'` konur; tablo programı onu formül diye çalıştırmasın diye. Dosya geri alınırken işaret çıkarılır, metin değişmez. JSON dosyalarında ve Unity/Unreal çıktılarında metin olduğu gibidir, çünkü oyun motoru hücreyi olduğu gibi okur.

Not, süre veya efekt değişikliği sesi yeniden ürettirmez. Yeni dosyada olmayan satırlar bildirilir, silinmez.

## Efektler

Efektler temiz kaydın kopyasına uygulanır ve `derived/` klasörüne yazılır. Aynı kayıt ve aynı zincir hep aynı sesi verir. Preset değişince yalnız türev yenilenir. Zincirde kapı (gate) veya kesme yoktur. `speech_kept`, konuşma karelerinin ne kadarının işlenmiş seste hâlâ duyulur düzeyde olduğunu gösterir; anlaşılırlık ölçüsü değildir, son karar dinlemeyle verilir.

## Dışa aktarım

```
oyun_<tarih>/
  clean/<line_id>__<dil>[__<variant>].wav      48 kHz PCM16, mono veya stereo
  processed/<aynı ad>__<efekt>.wav
  reel_<dil>.wav / .srt / .vtt                 satırlar arka arkaya; altyazı zamanları bu kayda göre
  manifest.json / manifest.csv
```

Manifestte motor, model, seed, ses sürümü, referans ve WAV özetleri, süre farkı, kalite sonucu, lisans notu ve özgün örnekleme hızı bulunur. Kalitesi `ok` olmayan ve elle onaylanmamış satır `needs_review` ile işaretlenir. Mock motorla üretilen paket `mock: true` ve `TEST/MOCK` etiketi taşır.

## Henüz doğrulanmayanlar

Gerçek motorla iki dilli 12–20 satırlık üretim ve efektlerin kulakla kabulü yapılmadı: `READY_FOR_MODEL_TEST`, `NEEDS_HUMAN_LISTENING`.
