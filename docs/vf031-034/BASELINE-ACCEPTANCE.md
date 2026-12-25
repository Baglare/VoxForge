# VF-025–030 çıktısının kabulü (VF-031)

Tarih: 2026-12-25 · Dal: `vf-025-030-studio` · Sınanan commit: `14173fa`

| Kontrol | Sonuç | Kanıt |
|---|---|---|
| Tam hafif test takımı (temiz `git archive` kopyası) | **GEÇTİ** | `python -X utf8 -m unittest discover -s tests` → 234 test, 162,9 sn, çıkış kodu 0 |
| `spans` / `boundaries` testleri gerçekten ölçüyor mu | **EVET** | Test gerçek `engine_worker` ve `audio_join.join_wavs` yolundan geçer; yalnız ses üreten motor sahtedir. Değerler üretilen sesten hesaplanır. Hiçbir beklenti gevşetilmedi. |
| Taşınabilir paket, temiz klasör, ayrı Windows masaüstü | **GEÇTİ** | Aşağıdaki pencere denemesi |
| Gerçek proje kopyalarında v7 → v11 geçişi | **GEÇTİ** | İki kopya (11 ve 5 satır): satır, take, ses, bölüm ve iş kayıtları aynı; WAV dosyaları bayt bayt aynı; `project.sqlite.bak-v7` eski verinin aynısı |
| Eski `main` (`18d7899`) ile geri dönüş | **GEÇTİ** | Eski sürüm v11'i anlaşılır iletiyle reddetti; yedek geri konunca iki projeyi de açtı, bütün satırlar hazır göründü |
| Game Voice, AI Director, Editör, Model Manager (deneme sesiyle) | **GEÇTİ** | `test_vf026…030` dosyaları, takımın içinde |
| Model olmadan açılış, eksik modelin durumu | **GEÇTİ** | `test_vf030_api.test_opens_without_models_and_never_fakes_them` |
| Kapanışta motor süreçlerinin kapanması | **GEÇTİ** | `test_vf030_api` süreç testi ve pencere denemesi: kalan süreç yok |
| Yeni modeller | **ÇALIŞTIRILMADI** | Modelleri kullanıcı indirecek |
| İnsan dinleme kabulü | **ÇALIŞTIRILMADI** | Sesin doğallığı ölçümle kabul edilmez |

## Pencere denemesi (kurulu VoxCPM2, gerçek ses)

Paket boş bir klasöre açıldı ve kullanıcının ekranına dokunmayan ayrı bir Windows masaüstünde
[`window_check.py`](../../scripts/desktop/window_check.py) ile sürüldü. Kişisel kayıt kullanılmadı; ses yazılı
tariften tasarlandı.

| Adım | Ölçülen |
|---|---|
| Ses tasarımı (modelin ilk yüklenmesi dahil) | 63,4 sn |
| Türkçe cümle | 4,6 sn ses · RTF 1,505 · karakter hatası 0 |
| İngilizce cümle | 4,6 sn ses · RTF 1,244 · karakter hatası 0 |
| Ses denetimi (Whisper + ECAPA, işlemci) | ilk 24,3 sn, sonraki 9,1 sn |
| Kitap projesi | 2/2 satır |
| Alternatif take → seç → geri al | seçim 1 oldu, geri alınca 0'a döndü |
| WAV dışa aktarma | tamamlandı |
| Sayfa hatası / sayfadan Node erişimi / kalan süreç | yok / yok / yok |

## Bu aşamada düzeltilen eksik

Önceki sürüm eski bir projeyi açarken veritabanını sormadan yükseltiyordu. Artık:

1. Proje listesi yalnız okur; eski proje "yükseltme gerekli" görünür.
2. Yükseltme, ne olacağını ve yedeğin adını (`project.sqlite.bak-v7`) gösterip onay ister.
3. "Eski sürüme dön" yedeği yerine koyar. O ana kadarki veritabanı silinmez, yanına
   `project.sqlite.v12-<tarih>` adıyla bırakılır. WAV dosyalarına dokunulmaz.

Yükseltmeden sonra yapılan işler eski sürümün veritabanında yoktur; geri dönmeden önce bunu bilin.
Test: `tests/test_vf031_upgrade.py`.
