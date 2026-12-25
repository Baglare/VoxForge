# Değişiklikler, VF-025 … VF-030

## VF-025 Kalite denetimi (`f79f951`, ek düzeltme `9851e30`)
- Denetim Türkçe ve İngilizceyi ayrı kurallarla değerlendirir; süre, hız ve sessizlik ölçümleri kanıtıyla raporda durur.
- Duraklamalar metindeki noktalamayla karşılaştırılır. Metin denetlenmediyse rapor bunu söyler, "başarılı" demez.
- "hâlâ" ile "hala" farkı artık yanlış kelime sayılmaz; WER eklendi. Bu kusuru gerçek VoxCPM2 kaydı gösterdi.

## VF-026 Model yönetimi (`4d58561`, `9e1e184`)
- Her model için sürüm, dosya, boyut, SHA-256 ve lisans kaydı. Durum yalnız diskteki kanıtla değişir.
- Yerel klasör seçme, denetleme, cihaz seçme ve karşılaştırma koşucusu. İndirme kodu yoktur, dış ağ kapalıdır.
- Yeni adaylar: VoxCPM2 GGUF, MOSS-TTS-Nano (ONNX, PyTorch), FreyaTTS-small. Varsayılan motor değişmedi.
- Süreçler arası tek GPU kilidi.

## VF-027 Game Voice Studio (`e0fbc3f`)
- CSV, XLSX ve JSON replik tablosu, satır kimliği, iki dil, karakter sesi, onay ve parmak izi.
- Telsiz, telefon, anons gibi efektler ayrı türev dosyadır; ham kayıt değişmez.
- Sürümlü dışa aktarım: ses, altyazı, manifest ve değişen satır listesi.

## VF-028 AI Director (`b100834`)
- Konuşan, tür, duygu, hız ve duraklama önerir. Metni değiştirmez, onaysız uygulamaz, geri alınır.
- İsteğe bağlı yerel Ollama modeli aynı şemaya bağlıdır; geçersiz yanıt kabul edilmez.
- Sürümlü karakter kartları.

## VF-029 Editör, kitap ve dublaj (`e8bab3c`)
- Tahribatsız çizelge: seviye, yön, geçiş, kesim, boşluk, ortam sesi, kanal susturma, geri alma.
- WAV, FLAC, MP3, bölümlü M4B; SRT ve VTT. Uzun kitap belleğe tümüyle alınmadan yazılır.
- Altyazıdan dublaj: çeviri, zamana uydurma sınırı, çakışma uyarısı. PDF metin katmanı okunur.

## VF-030 Masaüstü (`9851e30`, `62efd64`)
- On sayfalık tek pencere, koyu ve açık görünüm, basit ve profesyonel biçim, klavye kısayolları.
- Belirteçli yerel servis, yalıtılmış Electron penceresi, tarayıcı yedeği.
- İmzasız taşınabilir ZIP ve onu açıp denetleyen paketleyici.

## Veri uyumu
- Studio veritabanı v11 oldu. Eski projeler açılırken adım adım yükseltilir; yükseltmeden önce `project.sqlite.bak-v<eski>` kopyası kendiliğinden alınır. Yedi gerçek projenizin kopyasında v7 → v11 geçişi denendi, eski tabloların hepsi satır satır aynı kaldı; asıllarına dokunulmadı.
- Gradio ve komut satırı araçları duruyor.
