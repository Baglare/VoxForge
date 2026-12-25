# Gece raporu, VF-025 … VF-030

25 Aralık 2026. Altı paketin modelsiz yapılabilen bütün işi bitti ve yerel dala kaydedildi. Hiçbir model, ağırlık veya yeni bağımlılık indirilmedi. Dal gönderilmedi, PR açılmadı, sürüm çıkarılmadı.

**Sabah tek yapmanız gereken:** `run_desktop.ps1` ile programı açıp `MORNING-CHECKLIST.md` listesini izlemek.

| Dosya | İçinde ne var |
|---|---|
| [MORNING-CHECKLIST.md](MORNING-CHECKLIST.md) | Sabah sırasıyla denenecekler |
| [MODEL-DOWNLOAD-PLAN.md](../vf031-034/MODEL-DOWNLOAD-PLAN.md) | Hangi model, hangi sürüm, nereye, hangi komutla |
| [TEST-RESULTS.md](TEST-RESULTS.md) | Neyin nasıl sınandığı, ölçümler, NOT_RUN hücreleri |
| [CHANGELOG-VF025-030.md](CHANGELOG-VF025-030.md) | Ne değişti |
| [BLOCKERS.md](BLOCKERS.md) | Engeller ve tek adımlık devamları |

## Şimdi ne yapabiliyorsunuz

- Tek pencerede hızlı ses, ses kütüphanesi, oyun replikleri, kitap, dublaj, yönetmen, editör ve model yönetimi.
- Tablodan iki dilli oyun repliği alıp karakter sesi, telsiz ve telefon efekti ve sürümlü dışa aktarım.
- Metinde konuşanları, duyguyu ve duraklamaları önerip onayınızla uygulayan yönetmen.
- Zaman çizelgesinde kesim, geçiş, ortam sesi; WAV, FLAC, MP3, bölümlü M4B ve altyazı.
- Model dosyasını klasöre koyup denetleme. Program indirme yapmaz, eksik modeli hazır göstermez.

## Gerçekten doğrulanan ve doğrulanmayan

Kurulu VoxCPM2 yeni servisten Türkçe ve İngilizce birer cümle üretti, Whisper ikisini de eksiksiz duydu. Bunun dışındaki her şey TEST sesi, gerçek FFmpeg ve otomatik testlerle sınandı. **Yeni modeller, ses kalitesi, efektlerin kulağa gelişi ve pencereden GPU üretimi doğrulanmadı.** Hiçbir kaydı kimse dinlemedi.

## Bulunan ve düzeltilen önemli kusurlar

- `voxforge/models` klasörü `.gitignore` kuralı yüzünden commit'lere girmemişti; temiz kopya açılmazdı. Paket denetimi yakaladı, düzeltildi, temiz dışa aktarımla sınandı. `4d58561` ile `e8bab3c` arasındaki commit'ler tek başına hâlâ açılmaz.
- "hâlâ" doğru okunduğu hâlde şüpheli sayılıyordu. Gerçek kayıt gösterdi, düzeltildi.
- Electron'un npm paketi, dosyası eksikse kendisi indirme yapıyordu. Bağımlılıktan çıkarıldı; özeti denetlenen yerel dosya kullanılıyor.
- VoxCPM2 `7936080b` ile kurulu sürüm aynı dosyalar; 4,6 GB indirmeye gerek yok.

## Dal

| | |
|---|---|
| Başlangıç | `main`, `18d7899` |
| Çalışma dalı | `vf-025-030-studio`, bu depoda, ayrı worktree yok |
| Son kod commit'i | `62efd64` (raporların commit'i bunun üstündedir) |

| Paket | Commit | Dosya | Satır |
|---|---|---|---|
| VF-025 | `f79f951` | 36 | +1447 −141 |
| VF-026 | `4d58561`, `9e1e184` | 15 ve 6 | +984 −36, +2443 −2 |
| VF-027 | `e0fbc3f` | 12 | +1475 −14 |
| VF-028 | `b100834` | 12 | +1566 −1 |
| VF-029 | `e8bab3c` | 11 | +1553 −8 |
| VF-030 | `9851e30`, `62efd64` | 40 ve 7 | +4592 −13, +64 −5 |

Geri almak isterseniz `main` olduğu gibi duruyor. Tek uyarı: programla açtığınız eski projeler v11'e yükselir; `main` sürümü onları açmaz. O durumda projenin yanındaki `project.sqlite.bak-v7` dosyası geri konur.

## Korunanlar

- Kişisel kayıtlar, profiller, projeler, modeller ve veri kümeleri değişmedi, Git'e girmedi. Eski proje denemesi kopyada yapıldı.
- Varsayılan motor, sürümü ve ayarları aynı: VoxCPM2 `32279eff`, CFG 2,0, 10 adım.
- Görevden önce var olan commit'lenmemiş `.ai/*`, `.gitattributes`, `.gitignore` değişikliklerinize ve `stash` kaydına dokunulmadı.
- Gradio ve komut satırı araçları duruyor.

## Diskte kalan

- `desktop/release/electron` (358 MB, programı açmak için gerekli) ve taşınabilir ZIP (215 MB). `desktop/node_modules` yalnız ekranları yeniden derlemek içindir. Üçü de Git dışındadır.
