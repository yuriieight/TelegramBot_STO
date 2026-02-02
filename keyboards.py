from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton


def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚗 Запис на СТО", callback_data="menu:book")],
        [InlineKeyboardButton("🗓 Мої записи", callback_data="menu:my")],
        [InlineKeyboardButton("ℹ️ Як працює", callback_data="menu:help")],
    ])


def back_cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Назад", callback_data="nav:back")],
        [InlineKeyboardButton("❌ Скасувати", callback_data="nav:cancel")],
    ])


def mechanics_kb(mechanics: list[dict]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton("👨‍🔧 Будь-який майстер", callback_data="mech:any")]]
    for m in mechanics:
        rows.append([InlineKeyboardButton(f"👨‍🔧 {m['name']}", callback_data=f"mech:{m['id']}")])
    rows.append([InlineKeyboardButton("⬅️ Назад", callback_data="nav:back")])
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="nav:cancel")])
    return InlineKeyboardMarkup(rows)


def categories_kb(categories: list[str]) -> InlineKeyboardMarkup:
    rows = []
    for c in categories:
        rows.append([InlineKeyboardButton(f"📂 {c}", callback_data=f"cat:{c}")])
    rows.append([InlineKeyboardButton("⬅️ Назад", callback_data="nav:back")])
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="nav:cancel")])
    return InlineKeyboardMarkup(rows)


def services_kb(services: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for s in services:
        label = f"{s['name']} ({s['duration_min']} хв)"
        rows.append([InlineKeyboardButton(label, callback_data=f"svc:{s['id']}")])
    rows.append([InlineKeyboardButton("⬅️ Назад", callback_data="nav:back")])
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="nav:cancel")])
    return InlineKeyboardMarkup(rows)


def dates_kb(date_items: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    rows = []
    for label, ymd in date_items:
        rows.append([InlineKeyboardButton(label, callback_data=f"date:{ymd}")])
    rows.append([InlineKeyboardButton("⬅️ Назад", callback_data="nav:back")])
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="nav:cancel")])
    return InlineKeyboardMarkup(rows)


def times_kb(times: list[str]) -> InlineKeyboardMarkup:
    rows = []
    row = []
    for t in times:
        row.append(InlineKeyboardButton(t, callback_data=f"time:{t}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    rows.append([InlineKeyboardButton("⬅️ Назад", callback_data="nav:back")])
    rows.append([InlineKeyboardButton("❌ Скасувати", callback_data="nav:cancel")])
    return InlineKeyboardMarkup(rows)


def confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Надіслати заявку", callback_data="confirm:yes"),
            InlineKeyboardButton("❌ Скасувати", callback_data="confirm:no"),
        ]
    ])


def share_contact_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [[KeyboardButton("📲 Надіслати контакт", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def issue_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [[KeyboardButton("Пропустити")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def photos_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [[KeyboardButton("✅ Готово"), KeyboardButton("Пропустити")]],
        resize_keyboard=True,
        one_time_keyboard=False,
    )


def admin_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🟡 Pending на сьогодні", callback_data="admin:pending_today")],
        [InlineKeyboardButton("🟡 Pending на завтра", callback_data="admin:pending_tomorrow")],
        [InlineKeyboardButton("✅ Підтверджені на сьогодні", callback_data="admin:confirmed_today")],
        [InlineKeyboardButton("📋 Усі майбутні (підтверджені)", callback_data="admin:upcoming")],
        [InlineKeyboardButton("⬅️ Вийти", callback_data="menu:main")],
    ])


def admin_appts_kb(items: list[dict], show_actions: bool = False) -> InlineKeyboardMarkup:
    rows = []
    for it in items:
        if show_actions:
            rows.append([
                InlineKeyboardButton(f"✅ ID {it['id']}", callback_data=f"admin_approve:{it['id']}"),
                InlineKeyboardButton(f"❌ ID {it['id']}", callback_data=f"admin_decline:{it['id']}"),
            ])
        rows.append([InlineKeyboardButton(f"🗑 Скасувати ID {it['id']}", callback_data=f"admin_cancel:{it['id']}")])
    rows.append([InlineKeyboardButton("⬅️ Адмін-меню", callback_data="admin:menu")])
    return InlineKeyboardMarkup(rows)


def admin_notify_actions_kb(appt_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Підтвердити", callback_data=f"admin_approve:{appt_id}"),
            InlineKeyboardButton("❌ Відхилити", callback_data=f"admin_decline:{appt_id}"),
        ],
        [InlineKeyboardButton("🗑 Скасувати", callback_data=f"admin_cancel:{appt_id}")],
    ])


def decline_reasons_kb(appt_id: int) -> InlineKeyboardMarkup:
    reasons = [
        ("Немає майстра", "no_mech"),
        ("Немає поста", "no_bay"),
        ("Немає часу", "no_time"),
        ("Потрібні уточнення", "need_info"),
        ("Інше (ввести текст)", "custom"),
    ]
    rows = [[InlineKeyboardButton(text, callback_data=f"decline_reason:{appt_id}:{code}")] for text, code in reasons]
    rows.append([InlineKeyboardButton("⬅️ Назад", callback_data="admin:menu")])
    return InlineKeyboardMarkup(rows)


def my_bookings_kb(items: list[dict]) -> InlineKeyboardMarkup:
    rows = []
    for it in items:
        rows.append([
            InlineKeyboardButton(f"🔁 Перенести {it['id']}", callback_data=f"my_reschedule:{it['id']}"),
            InlineKeyboardButton(f"🗑 Скасувати {it['id']}", callback_data=f"my_cancel:{it['id']}"),
        ])
    rows.append([InlineKeyboardButton("⬅️ Меню", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)



def delete_data_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🗑 Підтвердити видалення даних", callback_data="delete:confirm")],
        [InlineKeyboardButton("↩️ Скасувати", callback_data="delete:cancel")],
    ])
