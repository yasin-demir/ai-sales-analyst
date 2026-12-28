# Mimari çizimleri

Üç çizim, uzaktan yakına doğru ilerler. Her biri tek bir soruyu cevaplar:

1. [Büyük resim](#1-büyük-resim-luma-kimlerle-konuşur): Luma kimlerle konuşur?
2. [Parçalar](#2-parçalar-luman%C4%B1n-içinde-ne-var): Luma'nın içinde ne var, bilgi nerede durur?
3. [Sorunun yolu](#3-sorunun-yolu-ayşe-sorunca-sırayla-ne-olur): Ayşe sorunca sırayla ne olur?

Renkler üç çizimde de aynıdır: **gri** satıcı ve telefonu, **yeşil** bizim sunucu, **mor** dış servis. Kesikli çerçeve, henüz yazılmamış parçadır.

## 1. Büyük resim: Luma kimlerle konuşur?

```mermaid
flowchart TB
    seller["<b>Satıcı</b><br/>Trendyol'da satış yapar"]
    luma["<b>Luma</b><br/>Satış sorularını cevaplar"]
    model["<b>Model servisi (OpenRouter)</b><br/>Sorunun ne istediğini anlar"]

    seller -->|"dosyalarını yükler, soru sorar"| luma
    luma -->|"soruyu yollar"| model

    classDef person fill:#efefef,stroke:#5e5e5e,color:#2c2c2c
    classDef ours fill:#e1f5ee,stroke:#0f6e56,color:#04342c
    classDef external fill:#eeedfe,stroke:#534ab7,color:#26215c
    class seller person
    class luma ours
    class model external
```

**Akılda kalsın:** Model soruyu anlar, Luma hesaplar. Satıcının satırları ve hesaplanan rakamlar modele gitmez.

Oklar isteğin yönünü gösterir; cevap aynı yoldan geri döner. Soruyla birlikte hesap listesi (tool şeması) ve sohbetin son soruları da modele gider.

## 2. Parçalar: Luma'nın içinde ne var?

```mermaid
flowchart TB
    screen["<b>Telefon ekranı (frontend)</b><br/>Henüz yazılmadı"]

    subgraph server[" "]
        program["<b>Bizim sunucu (backend)</b><br/>İstekleri alır, hesaplar, cevabı yazar<br/>Python, FastAPI"]
        sessions[("<b>Oturumlar</b><br/>Kimin girdiği<br/>SQLite veritabanı")]
        rows[("<b>Satıcının satırları</b><br/>Satış, iade, kesinti<br/>CSV dosyaları")]
    end

    model["<b>Model servisi</b><br/>Hesabı seçer<br/>OpenRouter"]

    screen -->|"soru + token (HTTP)"| program
    program -->|"token'ı kontrol eder"| sessions
    program -->|"satırları okur"| rows
    program -->|"soru + tool şeması (HTTPS)"| model

    classDef person fill:#efefef,stroke:#5e5e5e,color:#2c2c2c
    classDef ours fill:#e1f5ee,stroke:#0f6e56,color:#04342c
    classDef external fill:#eeedfe,stroke:#534ab7,color:#26215c
    class screen person
    class program,sessions,rows ours
    class model external
    style screen stroke-dasharray:6 4
    style server fill:#ffffff,stroke:#0f6e56,color:#04342c
```

**Akılda kalsın:** Bütün parçalar yalnızca sunucudaki programla konuşur. Telefon ne modele ne de kayıtlara doğrudan ulaşabilir.

- **API** ayrı bir bilgisayar değildir; sunucudaki programın dışarıya açılan kapısıdır.
- Sunucu bugün yalnızca geliştiricinin bilgisayarında çalışır, internette değildir.
- İleride satıcının satırları dosyalardan veritabanına taşınacak. Tabloların kodu ve testleri yazıldı, program onları henüz kullanmıyor.

## 3. Sorunun yolu: Ayşe sorunca sırayla ne olur?

Ayşe "Ekimde elime ne kadar geçti?" diye soruyor. Okun yanındaki yazı, o anda gönderilen şeydir. Rakam örnektir.

```mermaid
flowchart TB
    ask["<b>1 · Ayşe'nin telefonu</b><br/>Ayşe soruyu yazar"]
    subgraph checkrow[" "]
        direction LR
        check["<b>2 · Bizim sunucu</b><br/>Token geçerli mi, bakar"] -.- sessions[("Oturumlar")]
    end
    choose["<b>3 · Model servisi</b><br/>Gerekli hesabı seçer"]
    subgraph calcrow[" "]
        direction LR
        calc["<b>4 · Bizim sunucu</b><br/>Seçimi doğrular, hesaplar"] -.- rows[("Ayşe'nin satırları")]
    end
    show["<b>5 · Ayşe'nin telefonu</b><br/>Ayşe cevabı görür"]

    ask -->|"soru + token"| checkrow
    checkrow -->|"soru + tool şeması"| choose
    choose -->|"seçim: hakediş, ekim (tool call)"| calcrow
    calcrow -->|"cevap: 60.000 TL"| show

    classDef person fill:#efefef,stroke:#5e5e5e,color:#2c2c2c
    classDef ours fill:#e1f5ee,stroke:#0f6e56,color:#04342c
    classDef external fill:#eeedfe,stroke:#534ab7,color:#26215c
    class ask,show person
    class check,calc,sessions,rows ours
    class choose external
    style checkrow fill:#f7fbf9,stroke:#b9d9cd
    style calcrow fill:#f7fbf9,stroke:#b9d9cd
```

**Akılda kalsın:** Rakamı her zaman Python hesaplar. Model yalnızca 3. adımda çalışır.

Yol her zaman sona ulaşmaz:

| Ne olursa? | Ayşe ne alır? |
|---|---|
| Token geçersizse (2. adım) | Soru işlenmez, yeniden oturum açması gerekir |
| İki dosya da yüklenmemişse (2. adım) | Önce dosyalarını yüklemesi istenir; modele gidilmez |
| Model cevap vermezse ya da geçersiz bir seçim yollarsa (3. ve 4. adım) | "Birazdan yeniden dener misiniz?" yazısı; rakam gösterilmez |
| Soruda dönem yoksa (4. adım) | Hangi dönemi sorduğu sorulur |

## Ayrıntılar nerede?

Kod dosyaları, araç şeması ve doğrulama kuralları [mimari belgesinde](ARCHITECTURE.md), istek ve cevapların tam biçimi [API akışında](FIRST_API_FLOW.md) anlatılır.

Çizimler Mermaid metnidir, GitHub onları şekle çevirir. Mimari değişince metin de güncellenir. 3. çizim [README](../README.md) içinde de durur; ikisi birlikte değiştirilir. Yeni bir yol (örneğin dosya yükleme) 3. çizime eklenmez, kendi çizimini alır.
