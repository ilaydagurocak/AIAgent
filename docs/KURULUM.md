# Kurulum ve çalıştırma

## 1. Ortam

```bash
git clone https://github.com/ilaydagurocak/AIAgent.git
cd AIAgent
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[ui,mcp,dev]"
pytest -q            # 36 test geçmeli
```

Python 3.11 veya üstü gerekir. Testlerin kullandığı sürümler `requirements-lock.txt` dosyasında.

## 2. Veri ve baseline

```bash
python -m tetkik generate            # data/synth: 144 alarm, yarısı şüpheli
python -m tetkik eval                # escalate_all + playbook karşılaştırması
```

Sonuçlar `runs/eval-<tarih>/` klasörüne yazılır. Her alarm için `report.md`, `result.json`, `audit.jsonl` ve `pseudonyms.json` oluşur. Karşılaştırma tablosu `comparison.md` dosyasındadır.

## 3. LLM ile çalıştırma

1. `local.env.example` dosyasını `local.env` adıyla kopyala. Bu dosya `.gitignore` içinde, GitHub'a gitmez.
2. İçini doldur:
   ```
   TETKIK_API_KEY=...        # anahtarı yalnızca bu dosyaya yaz; sohbete, koda ya da commit'e asla yazma
   TETKIK_MODEL=...          # sağlayıcının model adı
   TETKIK_BASE_URL=          # OpenAI için boş bırak; Gemini/Ollama örnekleri dosyada
   ```
3. Önce küçük bir deneme yap:
   ```bash
   python -m tetkik investigate AL0014 --planner llm
   python -m tetkik eval --planner llm --limit 12
   ```
4. Sonuç makulse tam karşılaştırmayı çalıştır. Fiyatlar sağlayıcının 1 milyon token fiyatıdır (USD):
   ```bash
   python -m tetkik eval --planner escalate_all --planner playbook --planner llm --price-in 0.40 --price-out 1.60
   ```
5. Çıkan `comparison.md` tablosunu `results/` klasörüne kopyala ve README'deki "LLM agent" sütununu doldur.

Ücretsiz ve yerel bir seçenek olarak Ollama kullanılabilir (`TETKIK_BASE_URL=http://localhost:11434/v1`). Bunun için seçilen modelin tool calling desteği olmalı.

## 4. Analist konsolu

```bash
streamlit run app/console.py
```

- Soldan çalıştırma klasörünü ve kuyrukları seç.
- Bir alarmın taslağını, kanıtlarını ve denetim zincirinin durumunu gör.
- "Kişi adlarını göster" anahtarı maskeyi kaldırır. Bu işlem denetim kaydına yazılır.
- Kararı gerekçesiyle kaydet. Karar hem `audit.jsonl` dosyasına hem `decisions.jsonl` dosyasına eklenir.
- Belirli bir alarmı doğrudan açmak için adresin sonuna `?alert=AL0014` ekle.

Komut satırından karar yazmak için:

```bash
python -m tetkik review AL0014 --run runs/eval-.../playbook --decision escalate --reason "..." --analyst ilayda
python -m tetkik verify runs/
```

## 5. Ayarlar

Kural eşikleri, politika skorları ve ajan bütçesi `config/tetkik.toml` dosyasındadır. Farklı bir dosya kullanmak için:

```bash
python -m tetkik --config config/tetkik.toml eval
```

## 6. IBM AMLworld verisi (isteğe bağlı)

Kaggle'daki "IBM Transactions for Anti Money Laundering" setinden `HI-Small_Trans.csv` dosyasını indir ve şunu çalıştır:

```bash
python -m tetkik --config config/amlworld_usd.toml import-amlworld HI-Small_Trans.csv --out data/amlworld
python -m tetkik --config config/amlworld_usd.toml eval --data data/amlworld --limit 50
```

Bu veride KYC profili, açıklama ya da izleme listesi yoktur. Bu yüzden yalnızca sayısal kurallar ve geçmiş karşılaştırması çalışır. Eşikleri önce küçük bir örnekte ayarla.
