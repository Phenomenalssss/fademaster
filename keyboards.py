from datetime import date, timedelta
from typing import List
from database import UserRole
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from utils import WEEKDAYS_RU, get_first_name

"""
[
    InlineKeyboardButton(text="💈 Наши мастера", callback_data="menu_barbers"),
    InlineKeyboardButton(text="💳 Прайс-лист", callback_data="menu_price")
],"""

def get_main_menu_kb(is_admin: bool = False, is_barber: bool = False) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="👤 Мой аккаунт", callback_data="menu_account")],
        [InlineKeyboardButton(text="📝 Записаться на стрижку", callback_data="menu_booking")],
        [InlineKeyboardButton(text="💈 Наши мастера", callback_data="menu_barbers")],
        [InlineKeyboardButton(text="💳 Наши услуги", callback_data="menu_price")],
        [InlineKeyboardButton(text="📋 Мои записи", callback_data="menu_my_bookings")]
    ]
    if is_barber:
        buttons.append([InlineKeyboardButton(text="🗓 Моё расписание", callback_data="menu_my_schedule")])
    if is_admin:
        buttons.append([InlineKeyboardButton(text="⚙️ Панель управления", callback_data="admin_main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


back_to_menu_kb = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="menu_main")]
    ]
)

target_kb = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="🙋‍♂️ Для себя", callback_data="target_self")],
        [InlineKeyboardButton(text="👥 Для другого человека", callback_data="target_other")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="step_back_barber")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")]
    ]
)


def get_calendar_dates_kb(dates: List[date], page: int = 0, back_callback: str = None) -> InlineKeyboardMarkup:
    """Клавиатура выбора дня из уже отфильтрованного списка дат.

    В отличие от старой версии (которая рисовала подряд ближайшие 30
    дней), сюда передаются только те даты, на которые у мастера
    действительно есть график работы и хотя бы один свободный слот
    (см. utils.get_available_dates).

    back_callback: callback_data кнопки "Назад к предыдущему шагу"
    (не путать с навигацией между страницами календаря)."""
    days_per_page = 7
    start_offset = page * days_per_page
    page_dates = dates[start_offset:start_offset + days_per_page]

    keyboard = []
    for day in page_dates:
        day_str = day.strftime("%Y-%m-%d")
        display_str = day.strftime(f"%d.%m ({WEEKDAYS_RU[day.weekday()]})")
        keyboard.append([InlineKeyboardButton(text=display_str, callback_data=f"date_{day_str}")])

    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"cal_page_{page - 1}"))
    if start_offset + days_per_page < len(dates):
        nav_buttons.append(InlineKeyboardButton(text="Вперед ➡️", callback_data=f"cal_page_{page + 1}"))
    if nav_buttons:
        keyboard.append(nav_buttons)
    if back_callback:
        keyboard.append([InlineKeyboardButton(text="⬅️ Назад к предыдущему шагу", callback_data=back_callback)])
    keyboard.append([InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_booking")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def get_admin_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛠 Управление услугами", callback_data="admin_services")],
        [InlineKeyboardButton(text="💈 Управление сотрудниками", callback_data="admin_barbers")],
        [InlineKeyboardButton(text="🔐 Управление ролями", callback_data="admin_access")],
        [InlineKeyboardButton(text="⬅️ Назад в главное меню", callback_data="menu_main")]
    ])


def get_services_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить услугу", callback_data="add_service")],
        [InlineKeyboardButton(text="📋 Список услуг", callback_data="list_services")],
        [InlineKeyboardButton(text="◀️ Назад в панель", callback_data="admin_menu")]
    ])


def get_barbers_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить барбера", callback_data="add_barber")],
        [InlineKeyboardButton(text="📋 Список мастеров", callback_data="list_barbers")],
        [InlineKeyboardButton(text="◀️ Назад в панель", callback_data="admin_menu")]
    ])


def get_services_checkbox_kb(all_services: list, selected_ids: set) -> InlineKeyboardMarkup:
    buttons = []
    for s in all_services:
        check = "✅ " if s.id in selected_ids else "🟩 "
        buttons.append([InlineKeyboardButton(text=f"{check}{s.name}", callback_data=f"toggle_service_{s.id}")])
    buttons.append([InlineKeyboardButton(text="💾 Сохранить и продолжить", callback_data="barber_services_done")])
    buttons.append([InlineKeyboardButton(text="❌ Отмена добавления", callback_data="cancel_add_barber")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_roles_select_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💈 Барбер", callback_data=f"set_role_{UserRole.BARBER.value}")],
        [InlineKeyboardButton(text="👨‍💼 Администратор", callback_data=f"set_role_{UserRole.ADMIN.value}")],
        [InlineKeyboardButton(text="👤 Снять права (Клиент)", callback_data=f"set_role_{UserRole.CLIENT.value}")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="admin_menu")]
    ])


admin_back_kb = InlineKeyboardMarkup(
    inline_keyboard=[
        [InlineKeyboardButton(text="◀️ Назад в панель", callback_data="admin_menu")]
    ]
)

confirm_cancel_booking_kb = InlineKeyboardMarkup(inline_keyboard=[
    [
        InlineKeyboardButton(text="✅ Да, отменить", callback_data="confirm_cancel_booking"),
        InlineKeyboardButton(text="❌ Продолжить", callback_data="continue_booking")
    ]
])

confirm_cancel_service_kb = InlineKeyboardMarkup(inline_keyboard=[
    [
        InlineKeyboardButton(text="✅ Да, отменить", callback_data="confirm_cancel_service"),
        InlineKeyboardButton(text="❌ Продолжить", callback_data="continue_service")
    ]
])

confirm_cancel_barber_kb = InlineKeyboardMarkup(inline_keyboard=[
    [
        InlineKeyboardButton(text="✅ Да, отменить", callback_data="confirm_cancel_barber"),
        InlineKeyboardButton(text="❌ Продолжить", callback_data="continue_barber")
    ]
])

edit_profile_kb = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="✏️ Редактировать профиль", callback_data="edit_profile")],
    [InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="menu_main")]
])


def get_profile_edit_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📝 ФИО", callback_data="editp_fio")],
        [InlineKeyboardButton(text="📞 Телефон", callback_data="editp_phone")],
        [InlineKeyboardButton(text="📧 Email", callback_data="editp_email")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_account")]
    ])


# ======================== МОИ ЗАПИСИ (КАТЕГОРИИ + ПАГИНАЦИЯ) ========================

def get_my_bookings_menu_kb(current_count: int, past_count: int, canceled_count: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"🟢 Текущие записи ({current_count})", callback_data="myb_cat_cur")],
        [InlineKeyboardButton(text=f"🟠 Прошлые записи ({past_count})", callback_data="myb_cat_past")],
        [InlineKeyboardButton(text=f"🔴 Отменённые записи ({canceled_count})", callback_data="myb_cat_canc")],
        [InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="menu_main")]
    ])


def get_my_bookings_page_kb(
    category: str, page_bookings: List, page: int, has_prev: bool, has_next: bool
) -> InlineKeyboardMarkup:
    """Клавиатура одной страницы (до 5 записей) внутри категории.

    Кнопка отмены показывается только у текущих (неотменённых и ещё не
    прошедших) записей — прошлые и отменённые записи отменять уже нельзя."""
    buttons = []
    if category == "cur":
        for b in page_bookings:
            buttons.append([
                InlineKeyboardButton(text=f"❌ Отменить запись №{b.id}", callback_data=f"cancel_client_booking_{b.id}")
            ])

    nav_row = []
    if has_prev:
        nav_row.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"myb_page_{category}_{page - 1}"))
    if has_next:
        nav_row.append(InlineKeyboardButton(text="Вперед ➡️️", callback_data=f"myb_page_{category}_{page + 1}"))
    if nav_row:
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="⬅️ Назад в Мои записи", callback_data="menu_my_bookings")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_confirm_cancel_client_booking_kb(booking_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Да, отменить", callback_data=f"confirm_cancel_client_booking_{booking_id}"),
            InlineKeyboardButton(text="❌ Нет", callback_data="myb_cat_cur")
        ]
    ])


# ======================== ОЦЕНКА МАСТЕРА ========================

def get_rating_kb(booking_id: int) -> InlineKeyboardMarkup:
    row = [
        InlineKeyboardButton(text=f"{i}⭐", callback_data=f"rate_{booking_id}_{i}")
        for i in range(1, 6)
    ]
    return InlineKeyboardMarkup(inline_keyboard=[row])


def get_after_rating_kb(booking_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Добавить комментарий", callback_data=f"review_comment_{booking_id}")],
        [InlineKeyboardButton(text="✅ Готово", callback_data=f"review_done_{booking_id}")]
    ])


# ======================== СПИСОК МАСТЕРОВ И ОТЗЫВЫ ========================

def get_barbers_list_kb(barbers: List) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text=f"📖 Отзывы: {get_first_name(b.name)}", callback_data=f"barber_reviews_{b.id}")]
        for b in barbers
    ]
    buttons.append([InlineKeyboardButton(text="⬅️ Назад в меню", callback_data="menu_main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


back_to_barbers_kb = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="⬅️ Назад к мастерам", callback_data="menu_barbers")]
])