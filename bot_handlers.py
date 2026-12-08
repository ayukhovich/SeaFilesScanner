import os
from datetime import datetime
from pathlib import Path
from tabulate import tabulate
from aiogram import Router, F
from aiogram.types import (Message, CallbackQuery, InlineKeyboardMarkup,
                            InlineKeyboardButton, FSInputFile)
from aiogram.filters import Command

from settings import settings
from seafile_client import get_libraries, list_dir, get_file_history, download_file
from converter import convert_to_pdf
from database import (add_tg_user, get_source_by_id,
                       get_sources_for_processed, get_db)

router = Router()


def fmt_size(size):
    if not size:
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


@router.message(Command("start"))
async def cmd_start(message: Message):
    add_tg_user(message.chat.id)
    await message.answer("👋 Я бот Seafile. /browse — навигация.")


@router.message(Command("browse"))
async def cmd_browse(message: Message):
    libs = get_libraries()
    if not libs:
        await message.answer("❌ Не удалось получить список библиотек.")
        return
    kb = [[InlineKeyboardButton(text=f"📚 {lib['name']}",
                                 callback_data=f"dir_{lib['id']}_/")]
          for lib in libs]
    await message.answer("Выберите библиотеку:",
                          reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@router.callback_query(F.data.startswith("dir_"))
async def handle_dir(cb: CallbackQuery):
    _, repo_id, path = cb.data.split("_", 2)
    items = list_dir(repo_id, path)
    if items is None:
        await cb.answer("Ошибка доступа к папке.")
        return

    kb = []
    for item in items:
        if item["type"] == "dir":
            kb.append([InlineKeyboardButton(
                text=f"📁 {item['name']}",
                callback_data=f"dir_{repo_id}_{item['path']}"
            )])
        else:
            kb.append([InlineKeyboardButton(
                text=f"📄 {item['name']}",
                callback_data=f"file_{repo_id}_{item['path']}"
            )])
    if path != "/":
        parent = os.path.dirname(path.rstrip("/")) or "/"
        kb.append([InlineKeyboardButton(text="⬅️ Назад",
                                         callback_data=f"dir_{repo_id}_{parent}")])

    await cb.message.edit_text(f"📂 {path}",
                                reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
    await cb.answer()


@router.callback_query(F.data.startswith("file_"))
async def handle_file(cb: CallbackQuery):
    _, repo_id, path = cb.data.split("_", 2)
    versions = get_file_history(repo_id, path)
    if not versions:
        await cb.answer("Нет истории версий.")
        return

    recent = versions[: settings.file_versions_limit]
    table_data, buttons = [], []
    for v in recent:
        dt = datetime.fromtimestamp(v["mtime"]).strftime("%Y-%m-%d %H:%M")
        table_data.append([v["commit_id"][:8], dt,
                           v.get("creator_name", "N/A")[:10],
                           fmt_size(v.get("size", 0))])
        buttons.append([InlineKeyboardButton(
            text=f"📥 Скачать v{v['commit_id'][:6]}",
            callback_data=f"ver_{repo_id}_{v['commit_id']}_{path}"
        )])

    table = tabulate(table_data, headers=["Версия", "Дата", "Автор", "Размер"],
                     tablefmt="simple")
    await cb.message.edit_text(
        f"📄 `{os.path.basename(path)}`\n```\n{table}\n```",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("ver_"))
async def handle_version(cb: CallbackQuery):
    _, repo_id, commit_id, path = cb.data.split("_", 3)
    await cb.answer("⏳ Скачиваю и конвертирую...")

    ext = os.path.splitext(path)[1].lower()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_name = os.path.basename(path)
    raw_local = settings.download_dir / f"{ts}_{base_name}"
    pdf_local = settings.download_dir / f"{ts}_{os.path.splitext(base_name)[0]}.pdf"

    try:
        if not download_file(repo_id, path, raw_local, commit_id):
            await cb.message.answer("❌ Ошибка скачивания.")
            return

        if ext in settings.convert_extensions:
            if convert_to_pdf(raw_local, pdf_local):
                await cb.message.answer_document(FSInputFile(pdf_local))
            else:
                await cb.message.answer("⚠️ Не удалось конвертировать, отправляю оригинал.")
                await cb.message.answer_document(FSInputFile(raw_local))
        else:
            await cb.message.answer_document(FSInputFile(raw_local))
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка: {e}")
    finally:
        for f in (raw_local, pdf_local):
            if f.exists():
                try:
                    f.unlink()
                except Exception:
                    pass


@router.callback_query(F.data.startswith("dl_"))
async def handle_download_by_id(cb: CallbackQuery):
    file_id = int(cb.data.split("_", 1)[1])
    with get_db() as conn:
        row = conn.execute("SELECT * FROM processed_files WHERE id = ?",
                            (file_id,)).fetchone()
    if not row or not row["local_path"] or not os.path.exists(row["local_path"]):
        await cb.answer("❌ PDF недоступен.", show_alert=True)
        return

    await cb.answer("📤 Отправляю PDF...")
    try:
        await cb.message.answer_document(
            FSInputFile(row["local_path"], filename=row["file_name"]),
            caption=f"📕 PDF · {row['file_name']}"
        )
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка: {e}")
        return

    sources = get_sources_for_processed(file_id)
    if sources:
        buttons = [[InlineKeyboardButton(
            text=f"📥 Исходник v{s['version_num']} · {s['original_name'][:30]}",
            callback_data=f"src_{s['id']}"
        )] for s in sources]
        await cb.message.answer("📂 Доступные исходные версии:",
                                 reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data.startswith("src_"))
async def handle_source_download(cb: CallbackQuery):
    src_id = int(cb.data.split("_", 1)[1])
    row = get_source_by_id(src_id)
    if not row or not Path(row["local_path"]).exists():
        await cb.answer("❌ Исходный файл недоступен.", show_alert=True)
        return
    await cb.answer("📤 Отправляю исходник...")
    try:
        await cb.message.answer_document(
            FSInputFile(row["local_path"], filename=row["original_name"]),
            caption=f"📄 Исходник v{row['version_num']} · {row['original_name']}"
        )
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка: {e}")