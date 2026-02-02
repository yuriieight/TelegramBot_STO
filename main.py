from __future__ import annotations

import logging
import asyncio
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo

from telegram import Update, InputMediaPhoto
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import get_settings
from db import connect, init_db
import texts
import keyboards
from utils.html import esc

from services.booking import (
    get_categories,
    get_services_by_category,
    get_service,
    get_mechanics,
    get_mechanic,
    list_available_times,
    create_pending_appointment,
    list_user_upcoming,
    get_appointment,
    cancel_appointment,
    list_admin_range,
    list_pending_reminders,
    mark_reminder_sent,
    confirm_appointment,
    decline_appointment,
    expire_pending,
    delete_user_data
)
from services.reminders import schedule_reminder, unschedule_reminder


logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("booking-bot-sto-plus")

MECH, CAT, SVC, DATE_PICK, TIME_PICK, NAME, PHONE, CAR, ISSUE, PHOTOS, CONFIRM = range(11)


async def ensure_private(update: Update) -> bool:
    """Allow bot usage only in private chats (basic anti-spam / safety)."""
    chat = update.effective_chat
    if chat and chat.type != "private":
        msg = "Цей бот працює лише в особистих повідомленнях. Відкрийте чат зі мною напряму і натисніть /start."
        if update.callback_query:
            try:
                await update.callback_query.answer()
            except Exception:
                pass
            try:
                await update.callback_query.message.reply_text(msg)
            except Exception:
                pass
        else:
            try:
                await update.effective_message.reply_text(msg)
            except Exception:
                pass
        return False
    return True

DECLINE_TEXT = 99


def is_admin(settings, user_id: int) -> bool:
    return user_id in set(settings.admin_ids)


def fmt_dt(dt: datetime) -> str:
    return dt.strftime("%d.%m.%Y %H:%M")


def mech_label(name: str | None) -> str:
    return name or "Будь-який"


async def safe_edit(query, text: str, reply_markup=None):
    try:
        await query.edit_message_text(text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
    except BadRequest:
        await query.message.reply_text(text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_private(update):
        return
    await update.effective_message.reply_text(texts.WELCOME, reply_markup=keyboards.main_menu_kb(), parse_mode=ParseMode.HTML)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_private(update):
        return
    await update.effective_message.reply_text(texts.HELP, reply_markup=keyboards.main_menu_kb(), parse_mode=ParseMode.HTML)

"""
async def whoami(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    uid = update.effective_user.id
    await update.effective_message.reply_text(f"Ваш id: <code>{uid}</code>", parse_mode=ParseMode.HTML)
"""


async def privacy_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_private(update):
        return
    await update.effective_message.reply_text(texts.PRIVACY, reply_markup=keyboards.main_menu_kb(), parse_mode=ParseMode.HTML)


async def delete_me_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_private(update):
        return
    await update.effective_message.reply_text(texts.DELETE_WARN, reply_markup=keyboards.delete_data_kb(), parse_mode=ParseMode.HTML)


async def delete_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_private(update):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    action = query.data.split(":", 1)[1]

    if action == "cancel":
        await safe_edit(query, texts.DELETE_CANCELLED, reply_markup=keyboards.main_menu_kb())
        return ConversationHandler.END

    # confirm
    con = context.application.bot_data["db"]
    _ = delete_user_data(con, query.from_user.id)
    await safe_edit(query, texts.DELETE_DONE, reply_markup=keyboards.main_menu_kb())
    return ConversationHandler.END


async def menu_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_private(update):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    data = query.data

    if data == "menu:main":
        await safe_edit(query, texts.WELCOME, reply_markup=keyboards.main_menu_kb())
        return ConversationHandler.END

    if data == "menu:help":
        await safe_edit(query, texts.HELP, reply_markup=keyboards.main_menu_kb())
        return ConversationHandler.END

    if data == "menu:my":
        await show_my_bookings(query, context)
        return ConversationHandler.END

    return ConversationHandler.END


async def booking_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_private(update):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    con = context.application.bot_data["db"]
    mechanics = get_mechanics(con)

    context.user_data.clear()
    context.user_data["mode"] = "new"
    context.user_data["step"] = "mechanic"

    if mechanics:
        await safe_edit(query, texts.ASK_MECHANIC, reply_markup=keyboards.mechanics_kb(mechanics))
        return MECH

    context.user_data["mechanic_id"] = None
    context.user_data["mechanic_name"] = None
    return await show_categories(query, context)


async def booking_nav(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    action = query.data
    step = context.user_data.get("step")

    if action == "nav:cancel":
        await safe_edit(query, texts.CANCELLED, reply_markup=keyboards.main_menu_kb())
        context.user_data.clear()
        return ConversationHandler.END

    if action == "nav:back":
        if step == "category":
            return await booking_start(query, context)
        if step == "service":
            return await show_categories(query, context)
        if step == "date":
            return await show_services(query, context)
        if step == "time":
            return await show_dates(query, context)
        if step == "name":
            return await show_times(query, context)
        if step == "phone":
            context.user_data["step"] = "name"
            await safe_edit(query, texts.ASK_NAME, reply_markup=keyboards.back_cancel_kb())
            return NAME
        if step == "car":
            context.user_data["step"] = "phone"
            await safe_edit(query, texts.ASK_PHONE, reply_markup=keyboards.back_cancel_kb())
            return PHONE
        if step == "issue":
            context.user_data["step"] = "car"
            await safe_edit(query, texts.ASK_CAR, reply_markup=keyboards.back_cancel_kb())
            return CAR
        if step == "photos":
            context.user_data["step"] = "issue"
            await safe_edit(query, texts.ASK_ISSUE, reply_markup=keyboards.back_cancel_kb())
            return ISSUE

        await safe_edit(query, texts.WELCOME, reply_markup=keyboards.main_menu_kb())
        context.user_data.clear()
        return ConversationHandler.END

    return ConversationHandler.END


async def mechanic_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    data = query.data

    con = context.application.bot_data["db"]

    if data == "mech:any":
        context.user_data["mechanic_id"] = None
        context.user_data["mechanic_name"] = None
    else:
        mid = int(data.split(":", 1)[1])
        m = get_mechanic(con, mid)
        if not m:
            await safe_edit(query, "Майстра не знайдено.", reply_markup=keyboards.main_menu_kb())
            return ConversationHandler.END
        context.user_data["mechanic_id"] = m["id"]
        context.user_data["mechanic_name"] = m["name"]

    return await show_categories(query, context)


async def show_categories(query, context: ContextTypes.DEFAULT_TYPE) -> int:
    con = context.application.bot_data["db"]
    cats = get_categories(con)
    if not cats:
        await safe_edit(query, "Немає послуг.", reply_markup=keyboards.main_menu_kb())
        return ConversationHandler.END

    context.user_data["step"] = "category"
    await safe_edit(query, texts.ASK_CATEGORY, reply_markup=keyboards.categories_kb(cats))
    return CAT


async def category_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    cat = query.data.split(":", 1)[1]
    context.user_data["category"] = cat
    return await show_services(query, context)


async def show_services(query, context: ContextTypes.DEFAULT_TYPE) -> int:
    con = context.application.bot_data["db"]
    cat = context.user_data.get("category")
    services = get_services_by_category(con, cat)
    if not services:
        await safe_edit(query, "У цій категорії немає послуг.", reply_markup=keyboards.main_menu_kb())
        return ConversationHandler.END

    context.user_data["step"] = "service"
    await safe_edit(query, texts.ASK_SERVICE, reply_markup=keyboards.services_kb(services))
    return SVC


async def service_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    service_id = int(query.data.split(":", 1)[1])

    con = context.application.bot_data["db"]
    svc = get_service(con, service_id)
    if not svc:
        await safe_edit(query, "Послугу не знайдено.", reply_markup=keyboards.main_menu_kb())
        return ConversationHandler.END

    context.user_data["service_id"] = svc["id"]
    context.user_data["service_name"] = svc["name"]
    context.user_data["service_category"] = svc["category"]
    context.user_data["duration_min"] = svc["duration_min"]
    context.user_data["price"] = svc["price"]

    return await show_dates(query, context)


async def show_dates(query, context: ContextTypes.DEFAULT_TYPE) -> int:
    settings = context.application.bot_data["settings"]
    tz = settings.tz

    today = datetime.now(tz=tz).date()
    items = []
    for i in range(settings.days_ahead + 1):
        d = today + timedelta(days=i)
        items.append((d.strftime("%a, %d.%m"), d.isoformat()))

    context.user_data["step"] = "date"
    await safe_edit(query, texts.ASK_DATE, reply_markup=keyboards.dates_kb(items))
    return DATE_PICK


async def date_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    ymd = query.data.split(":", 1)[1]
    context.user_data["date"] = ymd
    return await show_times(query, context)


async def show_times(query, context: ContextTypes.DEFAULT_TYPE) -> int:
    settings = context.application.bot_data["settings"]
    con = context.application.bot_data["db"]
    tz = settings.tz

    picked_date = date.fromisoformat(context.user_data["date"])
    duration_min = int(context.user_data["duration_min"])
    mechanic_id = context.user_data.get("mechanic_id")

    times = list_available_times(
        con=con,
        tz=tz,
        service_duration_min=duration_min,
        target_date=picked_date,
        work_start_h=settings.work_start,
        work_end_h=settings.work_end,
        step_min=settings.slot_step_min,
        bays_count=settings.bays_count,
        mechanic_id=mechanic_id,
        working_days=settings.working_days,
        break_start=settings.break_start,
        break_end=settings.break_end,
    )

    context.user_data["step"] = "time"
    if not times:
        await safe_edit(query, texts.NO_SLOTS, reply_markup=keyboards.back_cancel_kb())
        return TIME_PICK

    await safe_edit(query, texts.ASK_TIME, reply_markup=keyboards.times_kb(times))
    return TIME_PICK


async def time_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    t = query.data.split(":", 1)[1]
    context.user_data["time"] = t

    if context.user_data.get("mode") == "reschedule":
        return await build_confirm(update, context)

    context.user_data["step"] = "name"
    await safe_edit(query, texts.ASK_NAME, reply_markup=keyboards.back_cancel_kb())
    return NAME


async def name_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = (update.message.text or "").strip()
    if len(name) < 2:
        await update.message.reply_text("Вкажіть, будь ласка, нормальне ім'я 🙂")
        return NAME

    context.user_data["client_name"] = name
    context.user_data["step"] = "phone"
    await update.message.reply_text(texts.ASK_PHONE, reply_markup=keyboards.share_contact_kb(), parse_mode=ParseMode.HTML)
    return PHONE


async def phone_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    phone = ""
    if update.message.contact:
        phone = update.message.contact.phone_number or ""
    else:
        phone = (update.message.text or "").strip()

    phone_clean = "".join(ch for ch in phone if ch.isdigit() or ch in "+")
    if len(phone_clean) < 8:
        await update.message.reply_text("Схоже на некоректний номер. Введіть ще раз або надішліть контакт 🙂")
        return PHONE

    context.user_data["phone"] = phone_clean
    context.user_data["step"] = "car"
    await update.message.reply_text(texts.ASK_CAR, parse_mode=ParseMode.HTML)
    return CAR


async def car_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    car = (update.message.text or "").strip()
    if len(car) < 3:
        await update.message.reply_text("Вкажіть, будь ласка, авто (марка/модель/номер).")
        return CAR

    context.user_data["car"] = car
    context.user_data["step"] = "issue"
    await update.message.reply_text(texts.ASK_ISSUE, reply_markup=keyboards.issue_kb(), parse_mode=ParseMode.HTML)
    return ISSUE


async def issue_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    issue = (update.message.text or "").strip()
    if issue.lower() == "пропустити":
        issue = ""
    if len(issue) > 800:
        issue = issue[:800]

    context.user_data["issue"] = issue
    context.user_data["photos"] = []
    context.user_data["step"] = "photos"

    await update.message.reply_text(texts.ASK_PHOTOS, reply_markup=keyboards.photos_kb(), parse_mode=ParseMode.HTML)
    return PHOTOS


async def photos_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = (update.message.text or "").strip().lower()
    if text in ("✅ готово", "готово", "пропустити"):
        if text == "пропустити":
            context.user_data["photos"] = []
        return await build_confirm(update, context)

    if update.message.photo:
        photos: list[str] = context.user_data.get("photos", [])
        if len(photos) >= 3:
            await update.message.reply_text("Ліміт 3 фото. Натисніть ✅ Готово.", reply_markup=keyboards.photos_kb())
            return PHOTOS

        file_id = update.message.photo[-1].file_id
        photos.append(file_id)
        context.user_data["photos"] = photos
        await update.message.reply_text(f"Додано фото: {len(photos)}/3. Можеш додати ще або натисни ✅ Готово.",
                                        reply_markup=keyboards.photos_kb())
        return PHOTOS

    await update.message.reply_text("Надішли фото або натисни ✅ Готово / Пропустити.", reply_markup=keyboards.photos_kb())
    return PHOTOS


async def build_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    settings = context.application.bot_data["settings"]
    tz = settings.tz

    ymd = context.user_data["date"]
    hm = context.user_data["time"]
    dt_local = datetime.fromisoformat(f"{ymd}T{hm}:00").replace(tzinfo=tz)
    context.user_data["dt_local_iso"] = dt_local.isoformat()

    photos = context.user_data.get("photos", [])
    txt = texts.CONFIRM_TEMPLATE.format(
        mechanic=esc(mech_label(context.user_data.get("mechanic_name"))),
        category=esc(context.user_data.get("service_category") or context.user_data.get("category") or "—"),
        service=esc(context.user_data["service_name"]),
        dt=esc(fmt_dt(dt_local)),
        duration=esc(str(context.user_data["duration_min"])),
        price=esc(context.user_data["price"] or "—"),
        name=esc(context.user_data.get("client_name") or ""),
        phone=esc(context.user_data.get("phone") or ""),
        car=esc(context.user_data.get("car") or ""),
        issue=esc(context.user_data.get("issue") or "—"),
        photos_count=esc(str(len(photos))),
    )

    context.user_data["step"] = "confirm"
    await update.effective_message.reply_text(txt, reply_markup=keyboards.confirm_kb(), parse_mode=ParseMode.HTML)
    return CONFIRM


async def confirm_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    if query.data == "confirm:no":
        await safe_edit(query, texts.CANCELLED, reply_markup=keyboards.main_menu_kb())
        context.user_data.clear()
        return ConversationHandler.END

    settings = context.application.bot_data["settings"]
    con = context.application.bot_data["db"]
    tz = settings.tz

    service_id = int(context.user_data["service_id"])
    duration_min = int(context.user_data["duration_min"])
    dt_local = datetime.fromisoformat(context.user_data["dt_local_iso"])
    mechanic_id = context.user_data.get("mechanic_id")

    appt_id = create_pending_appointment(
        con=con,
        tz=tz,
        user_id=update.effective_user.id,
        name=context.user_data["client_name"],
        phone=context.user_data["phone"],
        car_info=context.user_data["car"],
        issue_text=context.user_data.get("issue", ""),
        photos=context.user_data.get("photos", []),
        service_id=service_id,
        local_dt=dt_local,
        duration_min=duration_min,
        bays_count=settings.bays_count,
        mechanic_id=mechanic_id,
        pending_expire_min=settings.pending_expire_min,
    )

    if not appt_id:
        await safe_edit(query, texts.BOOKING_FAILED, reply_markup=keyboards.main_menu_kb())
        context.user_data.clear()
        return ConversationHandler.END

    if context.user_data.get("mode") == "reschedule" and context.user_data.get("old_appt_id"):
        old_id = int(context.user_data["old_appt_id"])
        cancel_appointment(con, old_id)
        scheduler: AsyncIOScheduler = context.application.bot_data["scheduler"]
        unschedule_reminder(scheduler, old_id)

    await safe_edit(query, texts.PENDING_OK, reply_markup=keyboards.main_menu_kb())
    await notify_admins_new(context, appt_id)

    context.user_data.clear()
    return ConversationHandler.END


async def show_my_bookings(query, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings = context.application.bot_data["settings"]
    con = context.application.bot_data["db"]
    tz = settings.tz

    items = list_user_upcoming(con, tz, query.from_user.id)
    if not items:
        await safe_edit(query, texts.MY_BOOKINGS_EMPTY, reply_markup=keyboards.main_menu_kb())
        return

    lines = ["<b>Ваші майбутні записи</b>\n"]
    for it in items:
        dt = fmt_dt(it["dt_local"])
        st = "🟡 pending" if it["status"] == "pending" else "✅ confirmed"
        mech = it.get("mechanic_name") or "Будь-який"
        photos_cnt = len(it.get("photos") or [])
        lines.append(
            f"• ID <code>{it['id']}</code> — {st}\n"
            f"  <b>{esc(it['service_name'])}</b> — {esc(dt)}\n"
            f"  🚗 {esc(it['car_info'])} | 👨‍🔧 {esc(mech)} | 🛠 пост #{it['bay_id']} | 📷 {photos_cnt}"
        )

    await safe_edit(query, "\n".join(lines), reply_markup=keyboards.my_bookings_kb(items))


async def my_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    appt_id = int(query.data.split(":", 1)[1])

    settings = context.application.bot_data["settings"]
    con = context.application.bot_data["db"]
    scheduler: AsyncIOScheduler = context.application.bot_data["scheduler"]
    tz = settings.tz

    appt = get_appointment(con, tz, appt_id)
    if not appt or appt["user_id"] != query.from_user.id:
        await safe_edit(query, "Запис не знайдено.", reply_markup=keyboards.main_menu_kb())
        return

    cancel_appointment(con, appt_id)
    unschedule_reminder(scheduler, appt_id)

    await safe_edit(query, "✅ Скасовано.", reply_markup=keyboards.main_menu_kb())


async def my_reschedule(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    appt_id = int(query.data.split(":", 1)[1])

    settings = context.application.bot_data["settings"]
    con = context.application.bot_data["db"]
    tz = settings.tz

    appt = get_appointment(con, tz, appt_id)
    if not appt or appt["user_id"] != query.from_user.id or appt["status"] not in ("pending", "confirmed"):
        await safe_edit(query, "Цей запис не можна перенести.", reply_markup=keyboards.main_menu_kb())
        return ConversationHandler.END

    context.user_data.clear()
    context.user_data["mode"] = "reschedule"
    context.user_data["old_appt_id"] = appt_id

    context.user_data["mechanic_id"] = appt.get("mechanic_id")
    context.user_data["mechanic_name"] = appt.get("mechanic_name")
    context.user_data["category"] = appt.get("category")
    context.user_data["service_id"] = appt.get("service_id")
    context.user_data["service_name"] = appt.get("service_name")
    context.user_data["service_category"] = appt.get("category")
    context.user_data["duration_min"] = appt.get("duration_min")
    context.user_data["price"] = appt.get("price")

    context.user_data["client_name"] = appt.get("user_name")
    context.user_data["phone"] = appt.get("phone")
    context.user_data["car"] = appt.get("car_info")
    context.user_data["issue"] = appt.get("issue_text") or ""
    context.user_data["photos"] = appt.get("photos") or []

    return await show_dates(query, context)


async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings = context.application.bot_data["settings"]
    if not is_admin(settings, update.effective_user.id):
        await update.effective_message.reply_text(texts.ADMIN_DENIED)
        return
    await update.effective_message.reply_text("Адмін-меню:", reply_markup=keyboards.admin_menu_kb())


async def admin_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    settings = context.application.bot_data["settings"]
    if not is_admin(settings, query.from_user.id):
        await safe_edit(query, texts.ADMIN_DENIED, reply_markup=keyboards.main_menu_kb())
        return

    con = context.application.bot_data["db"]
    tz = settings.tz
    now = datetime.now(tz=tz)

    data = query.data
    if data == "admin:menu":
        await safe_edit(query, "Адмін-меню:", reply_markup=keyboards.admin_menu_kb())
        return

    def day_range(d: date):
        start = datetime.combine(d, datetime.min.time(), tzinfo=tz)
        end = start + timedelta(days=1)
        return start, end

    if data == "admin:pending_today":
        start, end = day_range(now.date())
        items = list_admin_range(con, tz, start, end, statuses=("pending",))
        await show_admin_list(query, items, "🟡 Pending на сьогодні", show_actions=True)
        return

    if data == "admin:pending_tomorrow":
        start, end = day_range(now.date() + timedelta(days=1))
        items = list_admin_range(con, tz, start, end, statuses=("pending",))
        await show_admin_list(query, items, "🟡 Pending на завтра", show_actions=True)
        return

    if data == "admin:confirmed_today":
        start, end = day_range(now.date())
        items = list_admin_range(con, tz, start, end, statuses=("confirmed",))
        await show_admin_list(query, items, "✅ Підтверджені на сьогодні", show_actions=False)
        return

    if data == "admin:upcoming":
        start = now
        end = now + timedelta(days=settings.days_ahead + 30)
        items = list_admin_range(con, tz, start, end, statuses=("confirmed",))
        await show_admin_list(query, items, "📋 Усі майбутні (підтверджені)", show_actions=False)
        return


async def show_admin_list(query, items: list[dict], title: str, show_actions: bool) -> None:
    if not items:
        await safe_edit(query, f"{title}:\n(порожньо)", reply_markup=keyboards.admin_menu_kb())
        return

    lines = [f"<b>{esc(title)}</b>\n"]
    for it in items:
        dt = fmt_dt(it["dt_local"])
        mech = it.get("mechanic_name") or "Будь-який"
        issue = (it.get("issue_text") or "").strip()
        photos_cnt = len(it.get("photos") or [])
        issue_part = f" | 📝 {esc(issue)}" if issue else ""
        lines.append(
            f"• ID <code>{it['id']}</code> — <b>{esc(it['service_name'])}</b> — {esc(dt)} — пост #{it['bay_id']}\n"
            f"  👤 {esc(it['user_name'])} ({esc(it['phone'])}) | 🚗 {esc(it['car_info'])} | 👨‍🔧 {esc(mech)} | 📷 {photos_cnt}{issue_part}"
        )

    await safe_edit(query, "\n".join(lines), reply_markup=keyboards.admin_appts_kb(items, show_actions=show_actions))


async def admin_approve(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    settings = context.application.bot_data["settings"]
    if not is_admin(settings, query.from_user.id):
        await safe_edit(query, texts.ADMIN_DENIED, reply_markup=keyboards.main_menu_kb())
        return

    appt_id = int(query.data.split(":", 1)[1])

    con = context.application.bot_data["db"]
    tz = settings.tz
    scheduler: AsyncIOScheduler = context.application.bot_data["scheduler"]

    appt = confirm_appointment(con, tz, appt_id, reminder_before_min=settings.reminder_before_min)
    if not appt:
        await safe_edit(query, "Не вдалося підтвердити.", reply_markup=keyboards.admin_menu_kb())
        return

    if appt.get("reminder_ts"):
        schedule_reminder(scheduler, appt_id, appt["reminder_ts"], context.application.bot_data["reminder_callback"])

    try:
        await context.bot.send_message(
            chat_id=appt["user_id"],
            text=texts.USER_APPROVED.format(
                service=esc(appt["service_name"]),
                dt=esc(fmt_dt(appt["dt_local"])),
                car=esc(appt["car_info"]),
                mechanic=esc(mech_label(appt.get("mechanic_name"))),
                bay=esc(str(appt["bay_id"])),
            ),
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass

    await safe_edit(query, "✅ Підтверджено.", reply_markup=keyboards.admin_menu_kb())


async def admin_decline(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    settings = context.application.bot_data["settings"]
    if not is_admin(settings, query.from_user.id):
        await safe_edit(query, texts.ADMIN_DENIED, reply_markup=keyboards.main_menu_kb())
        return ConversationHandler.END

    appt_id = int(query.data.split(":", 1)[1])
    await safe_edit(query, "Оберіть причину відхилення:", reply_markup=keyboards.decline_reasons_kb(appt_id))
    return ConversationHandler.END


async def decline_reason(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    _, appt_id, code = query.data.split(":", 2)
    appt_id = int(appt_id)

    if code == "custom":
        context.user_data["decline_appt_id"] = appt_id
        await safe_edit(query, "Введіть причину текстом (1 повідомлення):", reply_markup=None)
        return DECLINE_TEXT

    reason_map = {
        "no_mech": "немає вільного майстра",
        "no_bay": "немає вільного поста",
        "no_time": "немає вільного часу",
        "need_info": "потрібні уточнення",
    }
    reason = reason_map.get(code, "інше")
    await do_decline(context, query.message, appt_id, reason)
    return ConversationHandler.END


async def decline_text_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    appt_id = int(context.user_data.get("decline_appt_id") or 0)
    reason = (update.message.text or "").strip()[:200]
    if not appt_id:
        return ConversationHandler.END
    await do_decline(context, update.message, appt_id, reason or "інше")
    context.user_data.pop("decline_appt_id", None)
    return ConversationHandler.END


async def do_decline(context: ContextTypes.DEFAULT_TYPE, msg, appt_id: int, reason: str) -> None:
    settings = context.application.bot_data["settings"]
    con = context.application.bot_data["db"]
    tz = settings.tz
    scheduler: AsyncIOScheduler = context.application.bot_data["scheduler"]

    appt = get_appointment(con, tz, appt_id)
    if not appt:
        await msg.reply_text("Заявку не знайдено.")
        return

    decline_appointment(con, appt_id)
    unschedule_reminder(scheduler, appt_id)

    try:
        await context.bot.send_message(
            chat_id=appt["user_id"],
            text=texts.USER_DECLINED.format(service=esc(appt["service_name"]), dt=esc(fmt_dt(appt["dt_local"])), reason=esc(reason)),
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass

    await msg.reply_text(texts.ADMIN_DECLINED.format(id=esc(str(appt_id)), dt=esc(fmt_dt(appt["dt_local"])), reason=esc(reason)),
                         parse_mode=ParseMode.HTML, reply_markup=keyboards.admin_menu_kb())


async def admin_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    settings = context.application.bot_data["settings"]
    if not is_admin(settings, query.from_user.id):
        await safe_edit(query, texts.ADMIN_DENIED, reply_markup=keyboards.main_menu_kb())
        return

    appt_id = int(query.data.split(":", 1)[1])

    con = context.application.bot_data["db"]
    tz = settings.tz
    scheduler: AsyncIOScheduler = context.application.bot_data["scheduler"]

    appt = get_appointment(con, tz, appt_id)
    if not appt:
        await safe_edit(query, "Запис не знайдено.", reply_markup=keyboards.admin_menu_kb())
        return

    cancel_appointment(con, appt_id)
    unschedule_reminder(scheduler, appt_id)

    try:
        await context.bot.send_message(chat_id=appt["user_id"], text=f"🗑 Ваш запис ID {appt_id} було скасовано адміністратором.")
    except Exception:
        pass

    await safe_edit(query, "✅ Скасовано.", reply_markup=keyboards.admin_menu_kb())


async def notify_admins_new(context: ContextTypes.DEFAULT_TYPE, appt_id: int) -> None:
    settings = context.application.bot_data["settings"]
    con = context.application.bot_data["db"]
    tz = settings.tz

    appt = get_appointment(con, tz, appt_id)
    if not appt:
        return

    photos = appt.get("photos") or []
    msg = texts.ADMIN_NEW_BOOKING.format(
        id=esc(str(appt["id"])),
        service=esc(appt["service_name"]),
        category=esc(appt.get("category") or "—"),
        dt=esc(fmt_dt(appt["dt_local"])),
        name=esc(appt["user_name"]),
        phone=esc(appt["phone"]),
        car=esc(appt["car_info"]),
        issue=esc(appt.get("issue_text") or "—"),
        mechanic=esc(mech_label(appt.get("mechanic_name"))),
        bay=esc(str(appt["bay_id"])),
        photos_count=esc(str(len(photos))),
    )

    for admin_id in settings.admin_ids:
        try:
            await context.bot.send_message(admin_id, msg, parse_mode=ParseMode.HTML, reply_markup=keyboards.admin_notify_actions_kb(appt_id))
            if photos:
                media = [InputMediaPhoto(p) for p in photos[:3]]
                await context.bot.send_media_group(chat_id=admin_id, media=media)
        except Exception:
            pass


async def reminder_callback(appt_id: int, application: Application) -> None:
    settings = application.bot_data["settings"]
    con = application.bot_data["db"]
    tz = settings.tz

    appt = get_appointment(con, tz, appt_id)
    if not appt or appt["status"] != "confirmed":
        return

    text = texts.REMINDER_TEXT.format(
        service=esc(appt["service_name"]),
        dt=esc(fmt_dt(appt["dt_local"])),
        car=esc(appt["car_info"]),
        mechanic=esc(mech_label(appt.get("mechanic_name"))),
    )

    try:
        await application.bot.send_message(chat_id=appt["user_id"], text=text, parse_mode=ParseMode.HTML)
    except Exception:
        pass

    mark_reminder_sent(con, appt_id)


async def pending_expire_job(application: Application) -> None:
    con = application.bot_data["db"]
    expired_ids = expire_pending(con)
    if not expired_ids:
        return
    for appt_id in expired_ids:
        try:
            appt = get_appointment(con, application.bot_data["settings"].tz, appt_id)
            if appt:
                await application.bot.send_message(chat_id=appt["user_id"], text=texts.USER_EXPIRED)
        except Exception:
            pass


async def bootstrap_reminders(application: Application) -> None:
    scheduler: AsyncIOScheduler = application.bot_data["scheduler"]
    con = application.bot_data["db"]
    pending = list_pending_reminders(con)
    for p in pending:
        schedule_reminder(scheduler, p["id"], p["reminder_ts"], application.bot_data["reminder_callback"])
    log.info("Scheduled %s reminders from DB", len(pending))


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.exception("Unhandled exception: %s", context.error)


def build_app() -> Application:
    settings = get_settings()
    con = connect(settings.db_path)
    init_db(con)

    app = Application.builder().token(settings.bot_token).build()
    scheduler = AsyncIOScheduler(timezone=ZoneInfo("UTC"))
    scheduler.start()

    app.bot_data["settings"] = settings
    app.bot_data["db"] = con
    app.bot_data["scheduler"] = scheduler

    def _reminder(appt_id: int):
        asyncio.create_task(reminder_callback(appt_id, app))
    app.bot_data["reminder_callback"] = _reminder

    scheduler.add_job(lambda: asyncio.create_task(pending_expire_job(app)), "interval", minutes=2, id="expire_pending", replace_existing=True)

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
   # app.add_handler(CommandHandler("whoami", whoami))
   # app.add_handler(CommandHandler("admin", admin_cmd))
    app.add_handler(CommandHandler("privacy", privacy_cmd))
    app.add_handler(CommandHandler("delete_me", delete_me_cmd))

    app.add_handler(CallbackQueryHandler(menu_router, pattern=r"^menu:(main|my|help)$"))
    app.add_handler(CallbackQueryHandler(my_cancel, pattern=r"^my_cancel:"))
    app.add_handler(CallbackQueryHandler(delete_router, pattern=r"^delete:"))

    app.add_handler(CallbackQueryHandler(admin_router, pattern=r"^admin:"))
    app.add_handler(CallbackQueryHandler(admin_cancel, pattern=r"^admin_cancel:"))
    app.add_handler(CallbackQueryHandler(admin_approve, pattern=r"^admin_approve:"))
    app.add_handler(CallbackQueryHandler(admin_decline, pattern=r"^admin_decline:"))
    app.add_handler(CallbackQueryHandler(decline_reason, pattern=r"^decline_reason:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, decline_text_received), group=1)

    conv = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(booking_start, pattern=r"^menu:book$"),
            CallbackQueryHandler(my_reschedule, pattern=r"^my_reschedule:"),
        ],
        states={
            MECH: [
                CallbackQueryHandler(booking_nav, pattern=r"^nav:"),
                CallbackQueryHandler(mechanic_chosen, pattern=r"^mech:"),
            ],
            CAT: [
                CallbackQueryHandler(booking_nav, pattern=r"^nav:"),
                CallbackQueryHandler(category_chosen, pattern=r"^cat:"),
            ],
            SVC: [
                CallbackQueryHandler(booking_nav, pattern=r"^nav:"),
                CallbackQueryHandler(service_chosen, pattern=r"^svc:"),
            ],
            DATE_PICK: [
                CallbackQueryHandler(booking_nav, pattern=r"^nav:"),
                CallbackQueryHandler(date_chosen, pattern=r"^date:"),
            ],
            TIME_PICK: [
                CallbackQueryHandler(booking_nav, pattern=r"^nav:"),
                CallbackQueryHandler(time_chosen, pattern=r"^time:"),
            ],
            NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, name_received)],
            PHONE: [
                MessageHandler(filters.CONTACT, phone_received),
                MessageHandler(filters.TEXT & ~filters.COMMAND, phone_received),
            ],
            CAR: [MessageHandler(filters.TEXT & ~filters.COMMAND, car_received)],
            ISSUE: [MessageHandler(filters.TEXT & ~filters.COMMAND, issue_received)],
            PHOTOS: [
                MessageHandler(filters.PHOTO, photos_received),
                MessageHandler(filters.TEXT & ~filters.COMMAND, photos_received),
            ],
            CONFIRM: [CallbackQueryHandler(confirm_handler, pattern=r"^confirm:")],
        },
        fallbacks=[CommandHandler("start", start)],
        per_user=True,
        per_chat=True,
    )
    app.add_handler(conv)

    app.add_error_handler(on_error)
    app.post_init = bootstrap_reminders
    return app


def main():
    app = build_app()
    log.info("STO bot PLUS started")
    app.run_polling(close_loop=False)


if __name__ == "__main__":
    main()
