# VF-031–034 raporu

Tarih: 2026-12-25 · Dal: `vf-025-030-studio` (yalnız bu bilgisayarda; push, PR, birleştirme yok) · Başlangıç: `14173fa`

Hiçbir model, paket veya veri kümesi indirilmedi. Kişisel sesler, asıl projeler ve öbür depolar değiştirilmedi. Tek istisna aşağıda, "Bilmeniz gerekenler" başlığında.

## Sonuç

| Paket | Uygulama | Test sesiyle | Kurulu VoxCPM2 ile | Pencerede | İnsan dinlemesi |
|---|---|---|---|---|---|
| VF-031 Önceki işin kabulü | tamam | GEÇTİ | GEÇTİ (kısa akış) | GEÇTİ | NOT_RUN |
| VF-032 A Komut satırı | tamam | GEÇTİ | NOT_RUN | gerekmez | gerekmez |
| VF-032 A MCP | kod ve sözleşme tamam, sunucu **WAITING_RUNTIME** | sözleşme GEÇTİ | NOT_RUN | izin ekranı GEÇTİ | gerekmez |
| VF-032 B Çeviri tablosu | tamam | GEÇTİ | gerekmez | GEÇTİ (VoxForge, Unity ve Unreal dosyası) | gerekmez |
| VF-032 C Ses sürümleri | tamam | GEÇTİ | NOT_RUN | GEÇTİ (Windows klasör seçme penceresi hariç) | NOT_RUN |
| VF-032 D Kayıt stüdyosu, ses seçimi | tamam | GEÇTİ | NOT_RUN | GEÇTİ (sahte mikrofon) | NOT_RUN |
| VF-032 E Ağız zamanlaması | tahmini zamanlama; gerçek hizalama **WAITING_MODEL** | GEÇTİ | gerekmez | GEÇTİ | NOT_RUN |
| VF-032 E Konuşmayı çevirme | yalnız sözleşme, **WAITING_MODEL** | GEÇTİ | yok | "bekliyor" diye görünür | NOT_RUN |
| VF-033 A Referans inceleme | tamam | GEÇTİ (sentetik sinyal) | NOT_RUN | GEÇTİ | NOT_RUN |
| VF-033 B Kayıt önerisi, karakter ayarı | tamam | GEÇTİ | NOT_RUN | NOT_RUN: test sesinde kapalıdır, gerçek ses ister | NOT_RUN |
| VF-033 C Anlam bazlı bölme | tamam, başlangıçta kapalı | GEÇTİ | NOT_RUN | GEÇTİ (fark ve kopyada deneme) | NOT_RUN |
| VF-033 D Tutarlılık | tamam | GEÇTİ | NOT_RUN | GEÇTİ | NOT_RUN |
| VF-033 E Telaffuz | tamam | GEÇTİ | NOT_RUN | GEÇTİ (kulakla seçme odası hariç) | NOT_RUN |
| VF-033 F Mastering | tamam, başlangıçta kapalı | GEÇTİ (gerçek FFmpeg) | NOT_RUN | GEÇTİ | NOT_RUN |
| VF-033 G Kalite haritası | tamam | GEÇTİ | NOT_RUN | GEÇTİ | gerekmez |
| VF-034 Masaüstü | tamam | GEÇTİ | GEÇTİ (iki cümle) | GEÇTİ | gerekmez |

"Test sesiyle GEÇTİ" yalnız yazılımın çalıştığını söyler, ses kalitesi hakkında bir şey söylemez.

## Ne eklendi

- **Otomasyon.** `voxforge/automation.py` tek komut sözleşmesidir; komut satırı (`voxforge/cli.py`) ve MCP bağdaştırıcısı (`voxforge/mcp_server.py`) onu kullanır. Değişiklik önce denenir, verilen belirteçle uygulanır; plan veya sesler değişirse belirteç geçmez. Dış araç erişimi kapalı başlar ve yalnız seçilen proje ve klasörleri görür. Model indirme, silme, kabuk ve serbest dosya okuma aracı yoktur.
- **Çeviri tablosu.** VoxForge CSV/JSON, Unity Localization ve Unreal String Table. Eksik, yeni, değişen, silinen, çakışan satır ve eskimiş ses ayrı durumlardır. Bir metin değişince yalnız o repliğin sesi eskir.
- **Ses sürümleri.** Numaralı paketler; her replikte metin, ses, model, ayar, kayıt, efekt ve dosya özeti. Klasöre yazma yarıda kalırsa önceki sürüm geri konur; eski sürüme dönmek onu yeniden yazmaktır. Eksik, hatalı veya test sesli replik son sürüme giremez.
- **Kayıt stüdyosu ve dinleme odası.** Ham kayıt değişmez, temizlenmiş hâli ayrı sürümdür. Kör A/B/C odası ses seçimi, karakter ayarı, okunuş ve sahne için ortaktır; bütün sesler puanlanmadan adlar açılmaz ve karar hiçbir projeyi değiştirmez.
- **Kalite.** Referans ölçümleri ve güvenli kesit önerisi, en çok üç adaylı kayıt önerisi (seçimi değiştirmez), aynı karakterin kendi örneklerine göre tutarlılık, kapsamlı okunuş sözlüğü, dört mastering zinciri ve kalite haritası.
- **Masaüstü.** Dört kartlı ana sayfa, oyun ve kitapta aynı altı adım (içe aktar, eşle, planla, üret, incele, aktar), tek iş paneli, isteğe bağlı rehber, ayarlarda basit/profesyonel biçim ve yerel erişim.

Şema v11'den v12'ye çıktı. Eski proje sorulmadan yükseltilmez; yedek ve "Eski sürüme dön" vardır.

## Test

| Kontrol | Komut | Sonuç |
|---|---|---|
| Tam takım | `.venv\Scripts\python.exe -X utf8 -m unittest` ile dört parça birlikte | **276 test, 0 hata, çıkış kodu 0**; 61 + 80 + 53 + 82 test, en uzun parça 180 sn |
| Python denetimi | `python -m ruff check voxforge tests scripts/desktop` | temiz |
| Arayüz tipleri ve derleme | `npx --offline tsc --noEmit`, `npx --offline vite build` | temiz |
| Şema v7 → v12 | iki gerçek projenin kopyası (11 ve 5 satır) | satırlar, dosyalar ve yedek aynı |
| Komut satırı | [OTOMASYON.md](../OTOMASYON.md) içindeki örnek, geçici veriyle | uçtan uca çalıştı; yanlış belirteç 1, bilinmeyen komut 2, MCP yok 3 koduyla çıktı |

Başlangıçta 234 test vardı. Yeni testler `tests/test_vf031…034*.py` dosyalarındadır. Onay kuralı değişince bu turda yazılmış iki test uyarlandı: biri test sesini onaylıyordu, yerine bunun reddedildiğini sınayan test geldi; diğeri onayın sese bağlılığını motor kuralından ayrı deniyor. Tam takımdan sonra yalnız sürüm numarası ve iki arayüz dosyası değişti; arayüz tip denetimi ve pencere denemesiyle yeniden sınandı.

### Pencere (ayrı Windows masaüstünde, sessiz)

- Test sesiyle: oyun akışı baştan sona, Unity ve Unreal dosyası, kitap, bölme kopyası, tutarlılık, okunuş sözlüğü, sürüm ve klasöre yazma, ağız zamanlaması, sahne ve ses seçimi odası, kayıt ve saklamadan önce dinleme.
- 17 sayfa; 620, 900, 1440 ve 1920 genişlikte, %150 boyutta ve açık görünümde: taşma ve sayfa hatası yok.
- Mikrofon izni yalnız kayıt düğmesine basınca açılıyor. Kayıt sahte ses aygıtıyla denendi.

### Kurulu VoxCPM2 (taşınabilir paketten, yazılı tariften tasarlanmış ses)

| | Türkçe | İngilizce |
|---|---|---|
| Duyulan metin | aynısı, karakter hatası 0 | aynısı, karakter hatası 0 |
| Üretim | 6,2 sn · RTF 2,08 | 4,6 sn · RTF 1,27 |
| Denetim (Whisper + ECAPA, işlemci) | 39,4 sn (ilk açılış) | 9,1 sn |

Ses tasarımı, modelin yüklenmesiyle birlikte 54,4 sn sürdü. Süreler iki başka pencere denemesi aynı anda çalışırken ölçüldü; hız ölçümü sayılmaz. Doğallık ölçülmedi.

## Bağımsız inceleme

Bütün değişiklik, işi yazmayan ayrı bir incelemeciye okutuldu. Kritik bulgu çıkmadı. Aşağıdakilerin hepsi önce kırılan bir testle gösterildi, sonra düzeltildi (mikrofon maddesi dışında: kod ve tip denetimiyle).

| Bulgu | Sonuç |
|---|---|
| Çevirisi değişen satır eski okunuşla seslendiriliyordu | Eski okunuş metinle birlikte düşer |
| Kayıt, saklanmadan önce dinlenemiyordu | Sayfanın ses izni düzeltildi, pencerede çalındı |
| Masaüstü ve komut satırı birlikte üretince satırlar hataya düşüyordu | Satırlar sırada bekler, neden yazılır |
| Unity/Unreal metinlerindeki satır sonları kayboluyordu | Tabloda korunur, yalnız sese giden metin tek satırdır |
| Sürüm onayı seslerin değiştiğini fark etmiyordu | Belirteç her sesi ve sürüm türünü kapsar |
| Durdurulan sahne karşılaştırması sürmüyordu | Kaldığı yerden devam eder |
| CSV hücreleri tablo programında formül diye çalışabilirdi | VoxForge CSV'lerinde etkisizleştirilir, geri alınınca metin aynıdır |
| Test sesi "onaylı" sayılabiliyordu | Sunucu reddeder |
| `en` ve `en-GB` sütunları birbirini eziyordu | Tam eşleşen alınır, diğeri uyarılır |
| Sayfadan çıkınca mikrofon açık kalabilirdi | Her çıkış yolunda kapanır |
| Hızlı verilen puanlar kaybolabiliyordu | Yazma sıraya alındı |
| Başlamayan iş boş oda bırakıyordu | Oda silinir |
| Bozulan sürüm kaydı yeni sürümü engelliyordu | Uyarı verilir, yeni sürüm oluşturulabilir |

## Paket

| | |
|---|---|
| Dosya | `desktop\release\VoxForge-1.0.0-rc.2-win-x64-imzasiz.zip` |
| Boyut | 215.388.712 bayt, 2.558 dosya |
| SHA-256 | `9dab1e352a7b2ed3504eea8a2b6b81daa5fa7a6f4164d04ca113293d879e4bb1` |
| Kaynak | commit `0ad2e28` |
| Denetim | ZIP CRC'si, içindeki `dosyalar.json` ile bütün dosya özetleri ve paketteki Python'un açılışı GEÇTİ |
| Temiz klasörden | Test sesli tam akış bu dosyayla GEÇTİ, kalan süreç yok. VoxCPM2 denemesi bir önceki rc.2 derlemesiyle yapıldı; aradaki fark iki arayüz dosyasıdır |

İlk paketleme denemesinde paketteki Python "bellek ayrılamadı" (OpenBLAS) hatasıyla açılmadı. Aynı dosya hemen sonra dört kez sorunsuz açıldı; o an başka programların belleği doldurduğu sanılıyor, nedeni kesinleşmedi. Program açılmazsa önce açık ağır programları kapatıp yeniden deneyin.

İçinde model, FFmpeg, Torch ve kişisel veri yoktur. **İmzasızdır.** Kurulum dosyası yoktur (`electron-builder` yok, WAITING_RUNTIME). Önceki `rc.1` ZIP'i yanında duruyor. Bu bir v1.0 yayını değildir.

## Bilmeniz gerekenler

- **Bir hatam oldu.** Süre ölçen bir deneme betiği, profil klasörü ayrılmadan çalıştı ve gerçek `C:\AvenoxData\Projects\VoxForge\profiles` klasöründe bir an için `deneme-sinyali` adlı bir profil açtı. İşlem hata verip kendi klasörünü sildi. Dört profiliniz duruyor ve değişmedi; yalnız üst klasörün değişme tarihi yenilendi.
- `.ai/` silmeleri ile `.gitattributes` ve `.gitignore` değişiklikleri bu turdan önce vardı. Dokunulmadı, commit'e alınmadı.
- Komut satırı sizin kendi yetkinizle çalışır; "Yerel erişim" ayarı yalnız MCP araçlarını sınırlar.
- Seçilen dışa aktarma klasörü her zaman tek bir sürümü gösterir. Tek dilli sürüm yazmak öbür dilin VoxForge dosyalarını oradan çıkarır; ekranda da yazar.
- Aynı karakterin iki dilde aynı duyulacağı garanti değildir; program bunu iddia etmez.

## Çalıştırılmayanlar

İnsan dinlemesi, yeni modeller, gerçek mikrofon, uzun gerçek üretim, Unity/Unreal içinde açma, MCP'nin gerçek istemciyle kullanımı, dublaj akışının ve proje yükseltme sayfasının pencerede denenmesi, Windows klasör seçme penceresi, ekran okuyucu, yalnız klavyeyle tam gezinti, kurulum dosyası. Tam liste: [BLOCKERS.md](BLOCKERS.md).

## Sonraki adım

1. [QUICKSTART.md](../QUICKSTART.md) ile programı açın.
2. [MODEL-DOWNLOAD-PLAN.md](MODEL-DOWNLOAD-PLAN.md) sırasıyla modeli indirin. VoxCPM2'yi yeniden indirmeyin: kurulu dosya yeni sürümdekiyle aynı özettedir.
3. [TOMORROW-BENCHMARK-PLAN.md](TOMORROW-BENCHMARK-PLAN.md) içindeki ilk görevi verin.
