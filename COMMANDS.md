# Команды pdf-bench

## Точка входа

Готовые команды прописаны в **`run.py`** (словарь `COMMANDS`, по умолчанию `ACTIVE`):

```powershell
cd C:\work\Projects\test_3_models_ocr\pdf-bench
python run.py list
python run.py              # = ACTIVE (сейчас docling)
python run.py docling_force
python run.py gusev
python run.py pipeline_docling
```

Лаунчер без правки файла:

```powershell
.\pdfbench.cmd run --engines docling
.\pdfbench.cmd --help
```

С активацией venv:

```powershell
.\.venv\Scripts\Activate.ps1
pdfbench --help
python -m pdfbench --help
```

Пакетный entry point: `pyproject.toml` → `pdfbench = "pdfbench.cli:app"`.

---

## Скачать выпуск RCSI (OJS)

```powershell
cd C:\work\Projects\test_3_models_ocr\pdf-bench

# FMM том 125 №1 2024 → data/input
python run.py download_16512

# или напрямую:
.\.venv\Scripts\python.exe scripts/download_rcsi_issue.py `
  https://journals.rcsi.science/0015-3230/issue/view/16512

# затем Docling по всем PDF выпуска
python run.py issue_16512
```

## Docling

```powershell
cd C:\work\Projects\test_3_models_ocr\pdf-bench
.\.venv\Scripts\Activate.ps1

# все PDF из data/input (пропуск уже ok)
pdfbench run --engines docling

# принудительный пересчёт
pdfbench run --engines docling --force

# один файл по маске
pdfbench run --engines docling --glob "*Gusev*" --force
pdfbench run --engines docling --glob "*Vasilyev*" --force

# первые N файлов
pdfbench run --engines docling --limit 3 --force
```

`--engines` принимает только `docling`. Значения вроде `marker` или `nano_ocr` завершатся ошибкой.

---

## Нормализация, align, отчёт

```powershell
pdfbench normalize --engines docling

pdfbench align --engines docling
pdfbench align --pdf 0320-7919_2026_06__1_Gusev --engines docling

pdfbench report
pdfbench report --pdf 0320-7919_2026_06__1_Gusev --engines docling
```

---

## Нейросетевая коррекция (Cloud.ru)

Ключ из `.env` или переменной окружения (не из `config.yaml`):

```powershell
copy .env.example .env
# в .env: CLOUD_RU_API_KEY=ваш_ключ

# или на сессию:
$env:CLOUD_RU_API_KEY = "ваш_ключ"
```

В CLI и `corrections.json` — оценка стоимости (₽) по `correction.pricing`.

По умолчанию `correction.enabled: false` — нейросеть в пайплайне **не** запускается
(достаточно постпроцесса). Включить: `--with-correct` или `correction.enabled: true`.

```powershell
# полный пайплайн с нейрокоррекцией
pdfbench pipeline
python run.py pipeline_docling

# без нейросети
pdfbench pipeline --no-correct
python run.py pipeline_docling --no-correct

# только correct
pdfbench correct --pdf 467780-1240381-1-SM
pdfbench correct --pdf 467780-1240381-1-SM --apply

# применить безопасные правки → result.corrected.html/.md/.json
pdfbench correct --pdf 467780-1240381-1-SM --apply

# все текстовые абзацы (не только suspicious)
pdfbench correct --pdf 467780-1240381-1-SM --all

# перезапуск
pdfbench correct --pdf 467780-1240381-1-SM --force
```

---

## Formula enrichment (Docling)

В `config.yaml`:

```yaml
docling:
  do_ocr: false
  do_table_structure: true
  do_formula_enrichment: true   # на CPU очень медленно; лучше GPU
```

После смены флага нужен `--force`:

```powershell
pdfbench run --engines docling --force
pdfbench normalize --engines docling
pdfbench align --engines docling
pdfbench report
```

---

## Результаты

```
data/output/docling/<имя_pdf>/
  result.md | result.html | result.json | meta.json | blocks.json | images/

data/output/summary.md
data/output/summary.csv
data/output/compare.html
```
