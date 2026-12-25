# Engeller ve bekleyenler

Tarih: 2026-12-25. Hiçbiri bu turdaki modelsiz işi durdurmadı.

## Eksik model veya program

| Konu | Durum | Neden | Devam adımı |
|---|---|---|---|
| MOSS-Nano ONNX, FreyaTTS | Kurulu, ses üretti (25 Aralık akşamı) | Dinleme ve boş kartta hız ölçümü yok | [TOMORROW-BENCHMARK-PLAN.md](TOMORROW-BENCHMARK-PLAN.md) |
| MOSS-Nano PyTorch | WAITING_MODEL | ONNX sürümü kurulu; yalnız sonucu ilginç çıkarsa | [MODEL-DOWNLOAD-PLAN.md](MODEL-DOWNLOAD-PLAN.md) |
| VoxCPM2 GGUF Q8 / F16 | WAITING_MODEL + WAITING_RUNTIME | Dosyalar ve derlenmiş `voxcpm2-cli` yok. Ekran kartı sürümü için NVIDIA CUDA Toolkit da gerekir | Aynı planın "CUDA Toolkit kime gerekli" bölümü |
| MCP sunucusu | WAITING_RUNTIME | `mcp` Python paketi hiçbir ortamda yok. Kod ve sözleşme testleri hazır, gerçek istemciyle denenmedi | [OTOMASYON.md](../OTOMASYON.md): paketi kurun, `--check`, sonra istemcinize ekleyin |
| Gerçek dudak eşleme | WAITING_MODEL | Yerel fonem hizalayıcı yok (`espeak-ng` ve hizalama modeli bulunamadı). Şimdiki zamanlama kelime düzeyinde tahmindir | Bir hizalayıcı seçilince `voxforge/studio/visemes.py` içindeki `aligned` yöntemi bağlanır |
| Konuşmayı konuşmaya çevirme | WAITING_MODEL | Doğrulanmış yerel model yok. Kayıt, izin ve hedef ses bilgisi saklanır, dönüşüm yapılmaz | Model seçilince `speech_to_speech` yeteneğini bildiren motor eklenir |
| Yerel çeviri önerisi | NOT_RUN | Ollama modelleri diskte, bu turda çalıştırılmadı | Çeviri ekranında yerel modeli seçip öneri isteyin; her öneri elle onaylanır |
| Taranmış PDF | WAITING_RUNTIME | OCR aracı kurulu değil | Metin katmanı olan PDF çalışır |
| MSI/EXE kurulum dosyası | WAITING_RUNTIME | `electron-builder` önbellekte yok | Taşınabilir ZIP yeterliyse gerekmez |
| MOSS-TTS v1.5, MOSS Local v1.5, Fish Drama 3 | BLOCKED | 8 GB karta sığmıyor | Ölçülmüş bir düşük bellek yolu çıkarsa yeniden bakılır |

## Çalıştırılmayan denemeler

| Deneme | Durum |
|---|---|
| İnsan dinlemesi: ses seçimi, karakter ayarı, mastering, sahne | NOT_RUN |
| Yeni ekranlardan gerçek VoxCPM2 ile uzun üretim | NOT_RUN; kısa deneme sonucu raporda |
| Gerçek mikrofonla kayıt | NOT_RUN; sahte ses aygıtıyla denendi |
| Pencerede: dublaj akışı, eski proje yükseltme sayfası, çeviri önerisi, karakter ayarı ve okunuş odası, şüpheli satıra alternatif önerisi | Pencerede NOT_RUN; servis testleri var |
| Klasörü Windows'un seçme penceresinden seçmek | NOT_RUN (o pencere otomatik sürülmedi). Seçilmiş klasöre yazma pencerede çalıştı |
| Unity veya Unreal içinde dosyaları açma | NOT_RUN; oyun depolarına dokunulmadı |
| Ekran okuyucu ve yalnız klavyeyle tam gezinti | NOT_RUN |

## Karar bekleyenler

- Depo lisansı yok. Seçilene kadar paketi dağıtmayın.
- Modellerin ticari kullanımı doğrulanmadı; kartlarında yazan lisans plandadır. GGUF dönüşümü bir topluluk deposundandır.
- Kod imzası yok; Windows uyarı gösterebilir.
- `vf-025-030-studio` dalı yalnız bu bilgisayarda. Push, PR ve birleştirme yapılmadı.
