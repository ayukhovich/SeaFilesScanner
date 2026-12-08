# 📦 Seafile Bot — Telegram + Web UI + Автоконвертация

Приложение объединяет:
- **Вебхук Seafile** — автоматическая конвертация `.docx/.doc` → PDF.
- **Telegram-бот** — навигация по библиотекам, версии, скачивание PDF/исходников.
- **Web UI** — полный аналог бота в браузере + статистика по клику.
- **Планировщик** — отчёты в Telegram и email.
- **Тестовый режим** — конвертация без Seafile/бота.

## 🚀 Установка

```bash
# 1. LibreOffice (обязательно для конвертации)
sudo apt install -y libreoffice

# 2. Python-зависимости
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 3. Настройки
cp .env.example .env
# заполнить .env (SEAFILE_URL, SEAFILE_USERNAME, SEAFILE_PASSWORD, BOT_TOKEN)