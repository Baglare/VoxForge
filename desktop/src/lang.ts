/** Arayüz dili. Türkçe metin anahtardır; karşılığı yoksa Türkçe görünür, böylece hiçbir düğme boş kalmaz. */
let english = false;
export const setLanguage = (language: string) => { english = language === "en"; document.documentElement.lang = english ? "en" : "tr"; };
export const isEnglish = () => english;
export const t = (text: string): string => (english ? (EN[text] ?? text) : text);
export const covered = () => Object.keys(EN).length;

const EN: Record<string, string> = {
  "Ana sayfa": "Home", "Hızlı ses": "Quick voice", "Oyun seslendirme": "Game voices", "Kitap ve dublaj": "Books and dubbing", "Ses kütüphanesi": "Voice library", "Dinleme odası": "Listening room", "Modeller": "Models", "Ayarlar": "Settings", "Geliştirici": "Developer", "Rehber": "Guide",
  "Yönetmen": "Director", "Editör": "Editor", "Ana gezinme": "Main navigation", "Çalma çubuğu": "Player", "Bir satırı dinleyin": "Play a line", "Boşluk tuşu çalar ve duraklatır": "Space plays and pauses", "Bellekte model yok": "No model in memory", "İşler": "Jobs", "İş yok": "No jobs",
  "Ne söylensin?": "What should it say?", "Seslendir": "Speak", "Üretiliyor…": "Working…", "Sesi seç ve seslendir": "Choose a voice", "Son projeler": "Recent projects", "Son işler": "Recent jobs", "Yeni proje": "New project", "Projeyi aç": "Open project",
  "Oyun seslendirme projesi": "Game voice project", "Sesli kitap ve dublaj": "Audiobook and dubbing", "Replik tablosundan oyuna hazır seslere.": "From a line sheet to game-ready audio.", "Uzun metni bölüm bölüm anlatın, altyazıyı zamanına oturtun.": "Narrate long text by chapter, fit subtitles to time.", "Kaydedin, tasarlayın, karakterlere verin.": "Record, design and cast voices.",
  "Söylenecek metin": "Text to speak", "Dil": "Language", "Ses": "Voice", "Ses seçin": "Choose a voice", "Model": "Model", "Anlatım": "Delivery", "Gelişmiş": "Advanced", "Üretilenler": "Results", "Dinle": "Play", "Duraklat": "Pause", "Ses yok": "No audio", "Kaydet": "Save", "Ayrıntı": "Details", "Sesi denetle": "Check audio", "Metni yeniden kullan": "Reuse text",
  "İçe aktar": "Import", "Karakter ve dil": "Cast and languages", "Plan": "Plan", "Üret": "Produce", "İncele": "Review", "Dışa aktar": "Export", "Metin": "Text", "Çeviri": "Translation", "Sesler": "Voices", "Karakterler": "Characters", "Ad": "Name", "Ana dil": "Main language", "Ses motoru": "Voice engine",
  "Durdur": "Stop", "Kaldığı yerden sür": "Resume", "Başarısızları yinele": "Retry failed", "Yeniden dene": "Try again", "Yükleniyor…": "Loading…", "Hazır": "Ready", "Üretilmedi": "Not produced", "Sırada": "Queued", "Üretiliyor": "Producing", "Üretilemedi": "Failed", "Durduruldu": "Stopped", "Projeler": "Projects",
  "Çalışma biçimi": "Working mode", "Basit": "Simple", "Profesyonel": "Professional", "Görünüm": "Theme", "Koyu": "Dark", "Açık": "Light", "Yazı ve düğme boyutu": "Text and button size", "Arayüz dili": "Interface language", "Klasörler": "Folders", "Klavye": "Keyboard", "Yerel erişim": "Local access", "Gizlilik ve yedek": "Privacy and backup", "Kapat": "Close", "Düzenle": "Edit",
  "Kayıt stüdyosu": "Recording studio", "Ses tasarla": "Design a voice", "Kayıtlı sesler": "Saved voices", "Yeni karşılaştırma": "New comparison", "Rehberi aç": "Open the guide", "Gizle": "Hide", "Modelleri yönet": "Manage models",
};
