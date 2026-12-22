import re
from datetime import datetime, date, timedelta
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from keyboards import (
    get_admin_menu_kb,
    get_barbers_menu_kb,
    get_roles_select_kb,
    get_services_checkbox_kb,
    get_services_menu_kb,
    confirm_cancel_service_kb,
    confirm_cancel_barber_kb
)
from database import Barber, Booking, BookingStatus, Service, User, UserRole, Schedule
from states import AddBarberFSM, AddServiceFSM, EditBarberFSM, EditServiceFSM, ManageRoleFSM, ScheduleFSM
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from utils import escape_md, escape_md_code, WEEKDAYS_RU, get_role_label

admin_router = Router()


def is_valid_fio(fio: str) -> bool:
    parts = fio.strip().split()
    if len(parts) != 3:
        return False
    for part in parts:
        if not part.isalpha():
            return False
    return True


def is_valid_phone(phone: str) -> bool:
    """✅ ДОБАВЛЕНО: телефон в формате 077XXXXXX"""
    return bool(re.match(r'^077\d{6}$', phone.strip()))


def is_valid_email(email: str) -> bool:
    """✅ ДОБАВЛЕНО: проверка Email"""
    return bool(re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email.strip()))


@admin_router.callback_query(F.data == "admin_main")
@admin_router.callback_query(F.data == "admin_menu")
async def cb_admin_menu(call: CallbackQuery, user_role: UserRole):
    if user_role not in [UserRole.ADMIN]:
        await call.answer("⛔ Доступ ограничен", show_alert=True)
        return
    await call.message.edit_text("⚙️ *Панель управления FadeMaster*\n\nВы вошли с правами администратора\.\n\n👇 Выберите нужный раздел для управления системой:", reply_markup=get_admin_menu_kb(),
                                 parse_mode="MarkdownV2")


@admin_router.callback_query(F.data == "admin_services")
async def cb_admin_services(call: CallbackQuery):
    await call.message.edit_text("🛠 *Управление услугами*\n\n👇 Добавьте услугу или просмотрите текущий список услуг:", reply_markup=get_services_menu_kb(),
                                 parse_mode="MarkdownV2")


@admin_router.callback_query(F.data == "admin_barbers")
async def cb_admin_barbers(call: CallbackQuery):
    await call.message.edit_text("💈 *Управление сотрудниками*\n\n👇 Добавьте мастера или просмотрите текущий список мастеров:", reply_markup=get_barbers_menu_kb(),
                                 parse_mode="MarkdownV2")


# ======================== ДОБАВЛЕНИЕ УСЛУГИ ========================

@admin_router.callback_query(F.data == "add_service")
async def start_add_service(call: CallbackQuery, state: FSMContext):
    await state.set_state(AddServiceFSM.name)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_add_service")]]

    await call.message.answer(
        "📝 Введите *название* услуги \\(например: Мужская стрижка \\+ борода\\):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )
    await call.answer()


@admin_router.callback_query(F.data == "cancel_add_service")
async def confirm_cancel_add_service(call: CallbackQuery):
    await call.message.edit_text(
        "⚠️ *Вы уверены, что хотите отменить добавление услуги?*",
        reply_markup=confirm_cancel_service_kb,
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data == "confirm_cancel_service")
async def execute_cancel_add_service(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(
        "❌ Добавление услуги отменено",
        reply_markup=get_services_menu_kb(),
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data == "continue_service")
async def continue_add_service(call: CallbackQuery, state: FSMContext):
    await state.set_state(AddServiceFSM.name)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_add_service")]]

    await call.message.edit_text(
        "📝 Введите *название* услуги \\(например: Мужская стрижка \\+ борода\\):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.message(AddServiceFSM.name)
async def process_service_name(message: Message, state: FSMContext):
    await state.update_data(name=message.text)
    await state.set_state(AddServiceFSM.description)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_add_service")]]

    await message.answer(
        "📄 Введите *описание* услуги \\(или отправьте '\\-', чтобы пропустить\\):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.message(AddServiceFSM.description)
async def process_service_description(message: Message, state: FSMContext):
    desc = None if message.text.strip() == "-" else message.text
    await state.update_data(description=desc)
    await state.set_state(AddServiceFSM.price)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_add_service")]]

    await message.answer(
        "💰 Введите *стоимость* услуги в рублях \\(целое число, например: 500\\):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.message(AddServiceFSM.price)
async def process_service_price(message: Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("⚠️ Пожалуйста, введите корректное число для цены", parse_mode="MarkdownV2")
        return
    await state.update_data(price=int(message.text))
    await state.set_state(AddServiceFSM.duration)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_add_service")]]

    await message.answer(
        "⏱ Введите *длительность* выполнения услуги в минутах \\(например: 60\\):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.message(AddServiceFSM.duration)
async def process_service_duration(message: Message, state: FSMContext, session: AsyncSession):
    if not message.text.isdigit():
        await message.answer("⚠️ Пожалуйста, введите корректное число для длительности", parse_mode="MarkdownV2")
        return
    await state.update_data(duration=int(message.text))
    data = await state.get_data()

    new_service = Service(
        name=data["name"],
        description=data["description"],
        price=data["price"],
        duration_minutes=data["duration"]
    )
    session.add(new_service)
    await session.commit()
    await state.clear()
    await message.answer(
        f"✅ *Услуга успешно создана\!*\n\n"
        f"📌 *Название:* `{escape_md_code(new_service.name)}`\n"
        f"💳 *Цена:* `{escape_md_code(new_service.price)}` руб\n"
        f"⏱ *Длительность:* `{new_service.duration_minutes}` мин",
        reply_markup=get_services_menu_kb(),
        parse_mode="MarkdownV2"
    )


# ======================== СПИСОК УСЛУГ ========================

@admin_router.callback_query(F.data == "list_services")
async def show_services_list(call: CallbackQuery, session: AsyncSession):
    res = await session.execute(select(Service))
    services = res.scalars().all()

    if not services:
        text = "⚠️ В базе нет услуг"
        await call.message.edit_text(text, reply_markup=get_services_menu_kb(), parse_mode="MarkdownV2")
        return

    keyboard = []
    for s in services:
        keyboard.append([
            InlineKeyboardButton(
                text=f"✂️ {s.name} ({s.price} руб)",
                callback_data=f"service_{s.id}"
            )
        ])
    keyboard.append([InlineKeyboardButton(text="◀️ Назад", callback_data="admin_services")])

    text = "📋 *Список услуг* \\(кликните для управления\\):\n\n"
    for s in services:
        text += f"✂️ *{escape_md(s.name)}* — {escape_md(s.price)} руб \\({s.duration_minutes} мин\\)\n"

    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
                                 parse_mode="MarkdownV2")


def render_service_card(service: Service) -> tuple[str, InlineKeyboardMarkup]:
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Изменить информацию", callback_data=f"esmenu_{service.id}")],
        [InlineKeyboardButton(text="🗑 Удалить услугу", callback_data=f"delete_service_{service.id}")],
        [InlineKeyboardButton(text="◀️ Назад к списку", callback_data="list_services")]
    ])

    text = (
        f"✂️ *Услуга: {escape_md(service.name)}*\n\n"
        f"💰 *Цена:* `{escape_md_code(service.price)}` руб\n"
        f"⏱ *Длительность:* `{service.duration_minutes}` мин\n"
        f"📄 *Описание:* {escape_md(service.description) if service.description else 'Не указано'}\n\n"
        f"Выберите действие:"
    )
    return text, keyboard


@admin_router.callback_query(F.data.regexp(r"^service_\d+$"))
async def select_service_action(call: CallbackQuery, session: AsyncSession):
    service_id = int(call.data.split("_")[1])
    service = await session.get(Service, service_id)

    if not service:
        await call.answer("❌ Услуга не найдена", show_alert=True)
        return

    text, keyboard = render_service_card(service)
    await call.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


# ======================== РЕДАКТИРОВАНИЕ ИНФОРМАЦИИ ОБ УСЛУГЕ ========================

SERVICE_FIELDS = {
    "name": ("✂️ Название", "Введите новое *название* услуги:"),
    "description": ("📄 Описание", "Введите новое *описание* услуги \\(или отправьте '\\-', чтобы убрать\\):"),
    "price": ("💰 Цена", "Введите новую *цену* услуги в рублях \\(целое число\\):"),
    "duration": ("⏱ Длительность", "Введите новую *длительность* услуги в минутах \\(целое число\\):"),
}


def get_service_current_value(service: Service, field: str) -> str:
    if field == "name":
        return service.name
    if field == "description":
        return service.description or "Не указано"
    if field == "price":
        return str(service.price)
    if field == "duration":
        return str(service.duration_minutes)
    return "N/A"


@admin_router.callback_query(F.data.regexp(r"^esmenu_\d+$"))
async def edit_service_menu(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    await state.clear()
    service_id = int(call.data.split("_")[1])
    service = await session.get(Service, service_id)

    if not service:
        await call.answer("❌ Услуга не найдена", show_alert=True)
        return

    keyboard = [
        [InlineKeyboardButton(text=label, callback_data=f"esfield_{service_id}_{field}")]
        for field, (label, _) in SERVICE_FIELDS.items()
    ]
    keyboard.append([InlineKeyboardButton(text="◀️ Назад к услуге", callback_data=f"service_{service_id}")])

    await call.message.edit_text(
        f"✏️ *Изменение информации: {escape_md(service.name)}*\n\n"
        f"Выберите поле, которое хотите изменить:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data.startswith("esfield_"))
async def edit_service_field_start(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    _, service_id_str, field = call.data.split("_", 2)
    service_id = int(service_id_str)

    if field not in SERVICE_FIELDS:
        await call.answer("❌ Неизвестное поле", show_alert=True)
        return

    service = await session.get(Service, service_id)
    if not service:
        await call.answer("❌ Услуга не найдена", show_alert=True)
        return

    label, hint = SERVICE_FIELDS[field]
    current = get_service_current_value(service, field)

    await state.set_state(EditServiceFSM.waiting_value)
    await state.update_data(edit_service_id=service_id, edit_field=field)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data=f"esmenu_{service_id}")]]

    await call.message.edit_text(
        f"✏️ *{escape_md(label)}*\n\n"
        f"Текущее значение: `{escape_md_code(current)}`\n\n"
        f"{hint}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.message(EditServiceFSM.waiting_value)
async def edit_service_field_save(message: Message, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    service_id = data.get("edit_service_id")
    field = data.get("edit_field")

    service = await session.get(Service, service_id)
    if not service:
        await state.clear()
        await message.answer("❌ Услуга не найдена", reply_markup=get_services_menu_kb(), parse_mode="MarkdownV2")
        return

    value = message.text.strip()

    if field == "name":
        if not value:
            await message.answer("⚠️ Название не может быть пустым", parse_mode="MarkdownV2")
            return
        service.name = value
    elif field == "description":
        service.description = None if value == "-" else value
    elif field == "price":
        if not value.isdigit():
            await message.answer("⚠️ Пожалуйста, введите корректное целое число для цены", parse_mode="MarkdownV2")
            return
        service.price = int(value)
    elif field == "duration":
        if not value.isdigit():
            await message.answer("⚠️ Пожалуйста, введите корректное целое число для длительности", parse_mode="MarkdownV2")
            return
        service.duration_minutes = int(value)

    await session.commit()
    await state.clear()

    label = SERVICE_FIELDS[field][0]
    text, keyboard = render_service_card(service)

    await message.answer(
        f"✅ *Поле «{escape_md(label)}» обновлено\\!*\n\n" + text,
        reply_markup=keyboard,
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data.startswith("delete_service_"))
async def confirm_delete_service(call: CallbackQuery):
    service_id = int(call.data.split("_")[2])

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"confirm_delete_service_{service_id}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"service_{service_id}")
        ]
    ])

    await call.message.edit_text(
        "⚠️ *Вы уверены, что хотите удалить эту услугу?*\n\n"
        "Это действие необратимо\!",
        reply_markup=keyboard,
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data.startswith("confirm_delete_service_"))
async def execute_delete_service(call: CallbackQuery, session: AsyncSession):
    service_id = int(call.data.split("_")[3])
    service = await session.get(Service, service_id)

    if not service:
        await call.answer("❌ Услуга уже удалена", show_alert=True)
        await call.message.edit_text("Услуга удалена", reply_markup=get_services_menu_kb(), parse_mode="MarkdownV2")
        return

    service_name = service.name
    await session.delete(service)
    await session.commit()

    await call.message.edit_text(
        f"✅ *Услуга '{escape_md(service_name)}' успешно удалена\!*",
        reply_markup=get_services_menu_kb(),
        parse_mode="MarkdownV2"
    )


# ======================== ДОБАВЛЕНИЕ БАРБЕРА ========================

@admin_router.callback_query(F.data == "add_barber")
async def start_add_barber(call: CallbackQuery, state: FSMContext):
    await state.set_state(AddBarberFSM.telegram_id)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_add_barber")]]

    await call.message.answer(
        "📲 Введите *Telegram ID* мастера \\(мастер должен предварительно запустить бота\\):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )
    await call.answer()


@admin_router.callback_query(F.data == "cancel_add_barber")
async def confirm_cancel_add_barber(call: CallbackQuery):
    await call.message.edit_text(
        "⚠️ *Вы уверены, что хотите отменить добавление мастера?*",
        reply_markup=confirm_cancel_barber_kb,
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data == "confirm_cancel_barber")
async def execute_cancel_add_barber(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(
        "❌ Добавление мастера отменено",
        reply_markup=get_barbers_menu_kb(),
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data == "continue_barber")
async def continue_add_barber(call: CallbackQuery, state: FSMContext):
    await state.set_state(AddBarberFSM.telegram_id)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_add_barber")]]

    await call.message.edit_text(
        "📲 Введите *Telegram ID* мастера \\(мастер должен предварительно запустить бота\\):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.message(AddBarberFSM.telegram_id)
async def process_barber_tg_id(message: Message, state: FSMContext, session: AsyncSession):
    if not message.text.isdigit():
        await message.answer("⚠️ Введите корректный числовой Telegram ID", parse_mode="MarkdownV2")
        return
    tg_id = int(message.text)
    res = await session.execute(select(User).where(User.telegram_id == tg_id))
    user = res.scalars().first()
    if not user:
        await message.answer(
            "❌ Пользователь с таким Telegram ID не найден в базе\nПопросите его вызвать команду /start",
            parse_mode="MarkdownV2"
        )
        return

    existing = (await session.execute(select(Barber).where(Barber.user_id == user.id))).scalars().first()
    if existing:
        status_note = "активен" if existing.is_active else "деактивирован"
        await message.answer(
            f"❌ У пользователя *{escape_md(user.fio)}* уже есть профиль мастера "
            f"\\(*{escape_md(existing.name)}*, {escape_md(status_note)}\\)\\.\n\n"
            f"Отредактируйте существующий профиль через «📋 Список мастеров», "
            f"либо переключите роль через «🔐 Управление ролями», чтобы его реактивировать\\.",
            parse_mode="MarkdownV2"
        )
        await state.clear()
        return

    await state.update_data(user_db_id=user.id, target_tg_id=tg_id)
    await state.set_state(AddBarberFSM.name)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_add_barber")]]

    await message.answer(
        f"👤 Найден пользователь: *{escape_md(user.fio)}*\n\n"
        f"Введите отображаемое *ФИО* для профиля мастера \\(три слова: Фамилия Имя Отчество\\):\n\n"
        f"Примеры:\n"
        f"✅ `Иванов Иван Иванович`\n"
        f"✅ `Петров Петр Петрович`",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.message(AddBarberFSM.name)
async def process_barber_name(message: Message, state: FSMContext):
    if not is_valid_fio(message.text):
        await message.answer(
            "❌ *Ошибка\!* ФИО должно содержать ровно *три слова* \\(Фамилия Имя Отчество\\)\n\n"
            "Примеры:\n"
            "✅ `Иванов Иван Иванович`\n"
            "✅ `Петрова Мария Сергеевна`\n\n"
            "Пожалуйста, введите ФИО ещё раз:",
            parse_mode="MarkdownV2"
        )
        return

    await state.update_data(name=message.text)
    await state.set_state(AddBarberFSM.specialization)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_add_barber")]]

    await message.answer(
        "📋 Введите *специализацию / описание* мастера:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.message(AddBarberFSM.specialization)
async def process_barber_spec(message: Message, state: FSMContext, session: AsyncSession):
    await state.update_data(specialization=message.text, selected_services=set())
    await state.set_state(AddBarberFSM.services)
    res = await session.execute(select(Service))
    services = res.scalars().all()
    if not services:
        await message.answer("⚠️ В базе пока нет услуг\nСначала добавьте хотя бы одну услугу", parse_mode="MarkdownV2")
        return
    kb = get_services_checkbox_kb(services, set())
    await message.answer("✂️ Отметьте *услуги*, которые выполняет этот мастер:", reply_markup=kb,
                         parse_mode="MarkdownV2")


@admin_router.callback_query(AddBarberFSM.services, F.data.startswith("toggle_service_"))
async def toggle_service_selection(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    service_id = int(call.data.split("_")[-1])
    data = await state.get_data()
    selected = set(data.get("selected_services", []))
    if service_id in selected:
        selected.remove(service_id)
    else:
        selected.add(service_id)
    await state.update_data(selected_services=selected)
    res = await session.execute(select(Service))
    services = res.scalars().all()
    kb = get_services_checkbox_kb(services, selected)
    await call.message.edit_reply_markup(reply_markup=kb)


@admin_router.callback_query(AddBarberFSM.services, F.data == "barber_services_done")
async def finish_add_barber(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    selected_service_ids = data.get("selected_services", set())
    new_barber = Barber(
        user_id=data["user_db_id"],
        name=data["name"],
        specialization=data["specialization"]
    )
    res_user = await session.execute(select(User).where(User.id == data["user_db_id"]))
    user = res_user.scalars().first()
    if user:
        user.role = UserRole.BARBER
    if selected_service_ids:
        res_serv = await session.execute(select(Service).where(Service.id.in_(selected_service_ids)))
        services = res_serv.scalars().all()
        new_barber.services.extend(services)
    session.add(new_barber)

    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        await state.clear()
        await call.message.edit_text(
            "❌ У этого пользователя уже есть профиль мастера \\(создан параллельно\\)\\.\n"
            "Откройте «📋 Список мастеров», чтобы отредактировать его",
            reply_markup=get_barbers_menu_kb(),
            parse_mode="MarkdownV2"
        )
        return

    await state.clear()
    await call.message.edit_text(
        f"✅ *Мастер успешно добавлен\!*\n\n"
        f"👤 *ФИО:* `{escape_md_code(new_barber.name)}`\n"
        f"📋 *Специализация:* `{escape_md_code(new_barber.specialization)}`\n"
        f"✂️ *Закреплено услуг:* `{len(selected_service_ids)}`",
        reply_markup=get_barbers_menu_kb(),
        parse_mode="MarkdownV2"
    )


# ======================== СПИСОК БАРБЕРОВ ========================

@admin_router.callback_query(F.data == "list_barbers")
async def show_barbers_list(call: CallbackQuery, session: AsyncSession):
    res = await session.execute(
        select(Barber).options(selectinload(Barber.user), selectinload(Barber.services))
    )
    barbers = res.scalars().all()

    if not barbers:
        text = "⚠️ В базе нет мастеров"
        await call.message.edit_text(text, reply_markup=get_barbers_menu_kb(), parse_mode="MarkdownV2")
        return

    keyboard = []
    for b in barbers:
        keyboard.append([
            InlineKeyboardButton(text=f"💈 {b.name}", callback_data=f"barber_{b.id}")
        ])
    keyboard.append([InlineKeyboardButton(text="◀️ Назад", callback_data="admin_barbers")])

    text = "💈 *Список мастеров* \\(кликните для управления\\):\n\n"
    for b in barbers:
        services_str = ", ".join([s.name for s in b.services]) if b.services else "Нет услуг"
        text += (
            f"👤 *ФИО \\(профиль\\):* `{escape_md_code(b.name)}`\n"
            f"📝 *ФИО \\(система\\):* `{escape_md_code(b.user.fio if b.user else 'N/A')}`\n"
            f"📋 *Специализация:* `{escape_md_code(b.specialization or 'Без специализации')}`\n"
            f"✂️ *Услуги:* {escape_md(services_str)}\n\n"
        )

    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
                                 parse_mode="MarkdownV2")


async def load_barber_full(session: AsyncSession, barber_id: int):
    res = await session.execute(
        select(Barber).where(Barber.id == barber_id).options(selectinload(Barber.user), selectinload(Barber.services))
    )
    return res.scalars().first()


def render_barber_card(barber: Barber) -> tuple[str, InlineKeyboardMarkup]:
    services_str = ", ".join([s.name for s in barber.services]) if barber.services else "Нет услуг"

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Изменить информацию", callback_data=f"ebmenu_{barber.id}")],
        [InlineKeyboardButton(text="📅 Управлять расписанием", callback_data=f"manage_schedule_{barber.id}")],
        [InlineKeyboardButton(text="🗑 Удалить мастера", callback_data=f"delete_barber_{barber.id}")],
        [InlineKeyboardButton(text="◀️ Назад к списку", callback_data="list_barbers")]
    ])

    text = (
        f"💈 *Мастер: {escape_md(barber.name)}*\n\n"
        f"📝 *ФИО \\(система\\):* `{escape_md_code(barber.user.fio if barber.user else 'N/A')}`\n"
        f"📋 *Специализация:* `{escape_md_code(barber.specialization or 'Не указана')}`\n"
        f"✂️ *Услуги:* {escape_md(services_str)}\n"
        f"📞 *Телефон:* `{escape_md_code(barber.user.phone if barber.user and barber.user.phone else 'Не указан')}`\n"
        f"📧 *Email:* `{escape_md_code(barber.user.email if barber.user and barber.user.email else 'Не указан')}`\n"
        f"🆔 *Telegram ID:* `{barber.user.telegram_id if barber.user else 'N/A'}`\n\n"
        f"Выберите действие:"
    )
    return text, keyboard


@admin_router.callback_query(F.data.regexp(r"^barber_\d+$"))
async def select_barber_action(call: CallbackQuery, session: AsyncSession):
    barber_id = int(call.data.split("_")[1])
    barber = await load_barber_full(session, barber_id)

    if not barber:
        await call.answer("❌ Мастер не найден", show_alert=True)
        return

    text, keyboard = render_barber_card(barber)
    await call.message.edit_text(text, reply_markup=keyboard, parse_mode="MarkdownV2")


@admin_router.callback_query(F.data.startswith("delete_barber_"))
async def confirm_delete_barber(call: CallbackQuery):
    barber_id = int(call.data.split("_")[2])

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"confirm_delete_barber_{barber_id}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data=f"barber_{barber_id}")
        ]
    ])

    await call.message.edit_text(
        "⚠️ *Вы уверены, что хотите удалить этого мастера?*\n\n"
        "Это действие необратимо\!",
        reply_markup=keyboard,
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data.startswith("confirm_delete_barber_"))
async def execute_delete_barber(call: CallbackQuery, session: AsyncSession):
    barber_id = int(call.data.split("_")[3])

    res = await session.execute(
        select(Barber).where(Barber.id == barber_id).options(selectinload(Barber.user))
    )
    barber = res.scalars().first()

    if not barber:
        await call.answer("❌ Мастер уже удален", show_alert=True)
        await call.message.edit_text("Мастер удален", reply_markup=get_barbers_menu_kb(), parse_mode="MarkdownV2")
        return

    active_count = (await session.execute(
        select(func.count()).select_from(Booking).where(
            Booking.barber_id == barber_id,
            Booking.status == BookingStatus.CONFIRMED
        )
    )).scalar_one()

    if active_count > 0:
        keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад к мастеру", callback_data=f"barber_{barber_id}")]
        ])
        await call.answer("❌ У мастера есть активные записи клиентов", show_alert=True)
        await call.message.edit_text(
            f"⚠️ *Нельзя удалить мастера*\n\n"
            f"У мастера '{escape_md(barber.name)}' есть {active_count} активн\\(ых\\) записей клиентов\\.\n"
            f"Сначала отмените или завершите эти записи, затем повторите удаление\\.",
            reply_markup=keyboard,
            parse_mode="MarkdownV2"
        )
        return

    barber_name = barber.name
    user = barber.user
    if user:
        user.role = UserRole.CLIENT

    try:
        await session.delete(barber)
        await session.commit()
    except IntegrityError:
        await session.rollback()
        await call.answer("❌ Не удалось удалить: есть связанные записи в БД", show_alert=True)
        await call.message.edit_text(
            f"⚠️ *Не удалось удалить мастера '{escape_md(barber_name)}'*\n\n"
            f"В базе остались записи \\(бронирования\\), ссылающиеся на этого мастера\\.",
            reply_markup=get_barbers_menu_kb(),
            parse_mode="MarkdownV2"
        )
        return

    role_note = "\nЕго роль в системе возвращена на *Клиент*\\." if user else ""
    await call.message.edit_text(
        f"✅ *Мастер '{escape_md(barber_name)}' успешно удален\\!*{role_note}",
        reply_markup=get_barbers_menu_kb(),
        parse_mode="MarkdownV2"
    )


# ======================== РЕДАКТИРОВАНИЕ ИНФОРМАЦИИ О МАСТЕРЕ ========================

BARBER_FIELDS = {
    "name": ("👤 ФИО (профиль)", "Введите новое ФИО профиля мастера \\(три слова: Фамилия Имя Отчество\\):"),
    "spec": ("📋 Специализация / описание", "Введите новое описание \\(специализацию\\) мастера:"),
    "fio": ("📝 ФИО (система)", "Введите новое ФИО пользователя в системе \\(три слова\\):"),
    "phone": ("📞 Телефон", "Введите новый телефон в формате *077XXXXXX*:"),
    "email": ("📧 Email", "Введите новый Email адрес:"),
}


def get_barber_current_value(barber: Barber, field: str) -> str:
    if field == "name":
        return barber.name
    if field == "spec":
        return barber.specialization or "Не указана"
    if not barber.user:
        return "N/A"
    if field == "fio":
        return barber.user.fio
    if field == "phone":
        return barber.user.phone or "Не указан"
    if field == "email":
        return barber.user.email or "Не указан"
    return "N/A"


@admin_router.callback_query(F.data.startswith("ebmenu_"))
async def edit_barber_menu(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    await state.clear()
    barber_id = int(call.data.split("_")[1])
    barber = await load_barber_full(session, barber_id)

    if not barber:
        await call.answer("❌ Мастер не найден", show_alert=True)
        return

    keyboard = [
        [InlineKeyboardButton(text=label, callback_data=f"ebfield_{barber_id}_{field}")]
        for field, (label, _) in BARBER_FIELDS.items()
    ]
    keyboard.append([InlineKeyboardButton(text="✂️ Услуги мастера", callback_data=f"ebsvc_{barber_id}")])
    keyboard.append([InlineKeyboardButton(text="◀️ Назад к мастеру", callback_data=f"barber_{barber_id}")])

    await call.message.edit_text(
        f"✏️ *Изменение информации: {escape_md(barber.name)}*\n\n"
        f"Выберите поле, которое хотите изменить:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data.startswith("ebfield_"))
async def edit_barber_field_start(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    _, barber_id_str, field = call.data.split("_", 2)
    barber_id = int(barber_id_str)

    if field not in BARBER_FIELDS:
        await call.answer("❌ Неизвестное поле", show_alert=True)
        return

    barber = await load_barber_full(session, barber_id)
    if not barber:
        await call.answer("❌ Мастер не найден", show_alert=True)
        return

    if field in ("fio", "phone", "email") and not barber.user:
        await call.answer("❌ У мастера нет привязанного пользователя", show_alert=True)
        return

    label, hint = BARBER_FIELDS[field]
    current = get_barber_current_value(barber, field)

    await state.set_state(EditBarberFSM.waiting_value)
    await state.update_data(edit_barber_id=barber_id, edit_field=field)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data=f"ebmenu_{barber_id}")]]

    await call.message.edit_text(
        f"✏️ *{escape_md(label)}*\n\n"
        f"Текущее значение: `{escape_md_code(current)}`\n\n"
        f"{hint}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.message(EditBarberFSM.waiting_value)
async def edit_barber_field_save(message: Message, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    barber_id = data.get("edit_barber_id")
    field = data.get("edit_field")

    barber = await load_barber_full(session, barber_id)
    if not barber:
        await state.clear()
        await message.answer("❌ Мастер не найден", reply_markup=get_barbers_menu_kb(), parse_mode="MarkdownV2")
        return

    value = message.text.strip()

    if field in ("name", "fio"):
        if not is_valid_fio(value):
            await message.answer(
                "❌ *Ошибка\\!* ФИО должно содержать ровно *три слова* \\(Фамилия Имя Отчество\\)\n\n"
                "Примеры:\n"
                "✅ `Иванов Иван Иванович`\n"
                "✅ `Петрова Мария Сергеевна`\n\n"
                "Введите значение ещё раз:",
                parse_mode="MarkdownV2"
            )
            return
    elif field == "phone":
        if not is_valid_phone(value):
            await message.answer(
                "❌ *Ошибка\\!* Телефон должен быть в формате *077XXXXXX*\n\n"
                "Пример: `077912345`\n\n"
                "Введите номер ещё раз:",
                parse_mode="MarkdownV2"
            )
            return
    elif field == "email":
        if not is_valid_email(value):
            await message.answer(
                "❌ Некорректный Email адрес\nПример: `your_email@example\\.com`",
                parse_mode="MarkdownV2"
            )
            return
    elif field == "spec":
        if not value:
            await message.answer("⚠️ Описание не может быть пустым", parse_mode="MarkdownV2")
            return

    if field == "name":
        barber.name = value
    elif field == "spec":
        barber.specialization = value
    elif field == "fio":
        barber.user.fio = value
    elif field == "phone":
        barber.user.phone = value
    elif field == "email":
        barber.user.email = value

    await session.commit()
    await state.clear()

    barber = await load_barber_full(session, barber_id)
    label = BARBER_FIELDS[field][0]
    text, keyboard = render_barber_card(barber)

    await message.answer(
        f"✅ *Поле «{escape_md(label)}» обновлено\\!*\n\n" + text,
        reply_markup=keyboard,
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data.startswith("ebsvc_"))
async def edit_barber_services(call: CallbackQuery, session: AsyncSession):
    barber_id = int(call.data.split("_")[1])
    barber = await load_barber_full(session, barber_id)

    if not barber:
        await call.answer("❌ Мастер не найден", show_alert=True)
        return

    services = (await session.execute(select(Service))).scalars().all()
    if not services:
        await call.answer("⚠️ В базе пока нет услуг", show_alert=True)
        return

    selected_ids = {s.id for s in barber.services}
    keyboard = []
    for s in services:
        check = "✅ " if s.id in selected_ids else "🟩 "
        keyboard.append([InlineKeyboardButton(text=f"{check}{s.name}", callback_data=f"ebsvct_{barber_id}_{s.id}")])
    keyboard.append([InlineKeyboardButton(text="◀️ Назад", callback_data=f"ebmenu_{barber_id}")])

    await call.message.edit_text(
        f"✂️ *Услуги мастера {escape_md(barber.name)}*\n\n"
        f"Нажмите на услугу, чтобы добавить или убрать её:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data.startswith("ebsvct_"))
async def toggle_barber_service(call: CallbackQuery, session: AsyncSession):
    _, barber_id_str, service_id_str = call.data.split("_")
    barber_id, service_id = int(barber_id_str), int(service_id_str)

    barber = await load_barber_full(session, barber_id)
    service = await session.get(Service, service_id)

    if not barber or not service:
        await call.answer("❌ Данные не найдены", show_alert=True)
        return

    if any(s.id == service_id for s in barber.services):
        barber.services.remove(service)
        await call.answer(f"➖ {service.name}")
    else:
        barber.services.append(service)
        await call.answer(f"➕ {service.name}")

    await session.commit()

    barber = await load_barber_full(session, barber_id)
    services = (await session.execute(select(Service))).scalars().all()
    selected_ids = {s.id for s in barber.services}

    keyboard = []
    for s in services:
        check = "✅ " if s.id in selected_ids else "🟩 "
        keyboard.append([InlineKeyboardButton(text=f"{check}{s.name}", callback_data=f"ebsvct_{barber_id}_{s.id}")])
    keyboard.append([InlineKeyboardButton(text="◀️ Назад", callback_data=f"ebmenu_{barber_id}")])

    await call.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard))


# ======================== УПРАВЛЕНИЕ РАСПИСАНИЕМ ========================

@admin_router.callback_query(F.data.startswith("manage_schedule_"))
async def manage_barber_schedule(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    barber_id = int(call.data.split("_")[2])
    barber = await session.get(Barber, barber_id)

    if not barber:
        await call.answer("❌ Мастер не найден", show_alert=True)
        return

    await state.set_state(ScheduleFSM.select_period)
    await state.update_data(schedule_barber_id=barber_id)

    keyboard = [
        [InlineKeyboardButton(text="📆 На один день", callback_data="sched_mode_day")],
        [InlineKeyboardButton(text="🗓 На неделю (7 дней)", callback_data="sched_mode_week")],
        [InlineKeyboardButton(text="📅 На месяц (30 дней)", callback_data="sched_mode_month")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data=f"barber_{barber_id}")]
    ]

    await call.message.edit_text(
        f"📅 *Расписание мастера: {escape_md(barber.name)}*\n\n"
        f"Выберите, на какой период задать рабочие часы\\.\n"
        f"При выборе недели или месяца одни и те же часы применятся ко всем дням периода\\.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(ScheduleFSM.select_period, F.data == "sched_mode_day")
async def schedule_mode_day(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    barber_id = data["schedule_barber_id"]

    await state.update_data(schedule_mode="day")
    await state.set_state(ScheduleFSM.select_date)

    today = date.today()
    keyboard = []
    for i in range(7):
        d = today + timedelta(days=i)
        keyboard.append([InlineKeyboardButton(
            text=d.strftime(f"%d.%m ({WEEKDAYS_RU[d.weekday()]})"),
            callback_data=f"schedule_date_{d.strftime('%Y-%m-%d')}"
        )])
    keyboard.append([InlineKeyboardButton(text="◀️ Назад", callback_data=f"manage_schedule_{barber_id}")])

    await call.message.edit_text(
        "📆 *Расписание на один день*\n\nВыберите дату для настройки:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(ScheduleFSM.select_period, F.data.in_({"sched_mode_week", "sched_mode_month"}))
async def schedule_mode_range(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    barber_id = data["schedule_barber_id"]

    mode = "week" if call.data == "sched_mode_week" else "month"
    days_count = 7 if mode == "week" else 30

    today = date.today()
    dates = [(today + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days_count)]

    await state.update_data(schedule_mode=mode, schedule_dates=dates)
    await state.set_state(ScheduleFSM.enter_start_time)

    period_name = "на неделю" if mode == "week" else "на месяц"
    keyboard = [[InlineKeyboardButton(text="◀️ Назад", callback_data=f"manage_schedule_{barber_id}")]]

    await call.message.edit_text(
        f"🕓 *График {escape_md(period_name)}*\n\n"
        f"Период: {escape_md(dates[0])} — {escape_md(dates[-1])} \\({days_count} дней\\)\n\n"
        f"Отправьте время начала работы \\(формат: HH:MM, например: 10:00\\)",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(ScheduleFSM.select_date, F.data.startswith("schedule_date_"))
async def select_schedule_date(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    date_str = call.data.split("_")[2]
    await state.update_data(schedule_dates=[date_str])

    barber_id = (await state.get_data())["schedule_barber_id"]

    res = await session.execute(
        select(Schedule).where(
            Schedule.barber_id == barber_id,
            Schedule.work_date == datetime.strptime(date_str, "%Y-%m-%d").date()
        )
    )
    existing_schedule = res.scalars().first()

    date_str_md = escape_md(date_str)
    if existing_schedule:
        text = (
            f"📅 *Расписание на {date_str_md}*\n\n"
            f"⏰ Текущее время работы:\n"
            f"Начало: {existing_schedule.start_time.strftime('%H:%M')}\n"
            f"Конец: {existing_schedule.end_time.strftime('%H:%M')}\n\n"
            f"Отправьте новое время начала работы \\(формат: HH:MM, например: 10:00\\)"
        )
    else:
        text = f"📅 *Добавить расписание на {date_str_md}*\n\nОтправьте время начала работы \\(формат: HH:MM, например: 10:00\\)"

    keyboard = [[InlineKeyboardButton(text="◀️ Назад", callback_data=f"manage_schedule_{barber_id}")]]

    await state.set_state(ScheduleFSM.enter_start_time)
    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
                                 parse_mode="MarkdownV2")


@admin_router.message(ScheduleFSM.enter_start_time)
async def enter_schedule_start_time(message: Message, state: FSMContext):
    try:
        start_time = datetime.strptime(message.text.strip(), "%H:%M").time()
    except ValueError:
        await message.answer("❌ Неверный формат\nИспользуйте HH:MM \\(например: 10:00\\)", parse_mode="MarkdownV2")
        return

    await state.update_data(schedule_start_time=start_time.strftime("%H:%M"))
    await state.set_state(ScheduleFSM.enter_end_time)
    await message.answer("⏰ Отправьте время окончания работы \\(формат: HH:MM, например: 19:00\\)",
                         parse_mode="MarkdownV2")


@admin_router.message(ScheduleFSM.enter_end_time)
async def enter_schedule_end_time(message: Message, state: FSMContext, session: AsyncSession):
    try:
        end_time = datetime.strptime(message.text.strip(), "%H:%M").time()
    except ValueError:
        await message.answer("❌ Неверный формат\nИспользуйте HH:MM \\(например: 19:00\\)", parse_mode="MarkdownV2")
        return

    data = await state.get_data()
    barber_id = data["schedule_barber_id"]
    dates = data.get("schedule_dates", [])
    start_time_str = data["schedule_start_time"]
    end_time_str = end_time.strftime("%H:%M")
    start_time = datetime.strptime(start_time_str, "%H:%M").time()

    if not dates:
        await state.clear()
        await message.answer("❌ Период не выбран, начните заново", reply_markup=get_barbers_menu_kb(),
                             parse_mode="MarkdownV2")
        return

    if end_time <= start_time:
        await message.answer(
            "❌ Время окончания должно быть позже времени начала\n"
            f"Начало: {escape_md(start_time_str)}\n\nОтправьте время окончания ещё раз:",
            parse_mode="MarkdownV2"
        )
        return

    work_dates = [datetime.strptime(d, "%Y-%m-%d").date() for d in dates]

    old_schedules = (await session.execute(
        select(Schedule).where(
            Schedule.barber_id == barber_id,
            Schedule.work_date.in_(work_dates)
        )
    )).scalars().all()
    for old in old_schedules:
        await session.delete(old)
    await session.flush()

    for work_date in work_dates:
        session.add(Schedule(
            barber_id=barber_id,
            work_date=work_date,
            start_time=start_time,
            end_time=end_time,
            is_working=True
        ))
    await session.commit()

    mode = data.get("schedule_mode", "day")
    await state.clear()

    if mode == "day":
        period_line = f"📅 Дата: {escape_md(dates[0])}"
    else:
        period_line = (
            f"📅 Период: {escape_md(dates[0])} — {escape_md(dates[-1])}\n"
            f"📆 Дней заполнено: {len(work_dates)}"
        )

    await message.answer(
        f"✅ *Расписание успешно установлено\\!*\n\n"
        f"{period_line}\n"
        f"⏰ Время: {escape_md(start_time_str)} \\- {escape_md(end_time_str)}",
        reply_markup=get_barbers_menu_kb(),
        parse_mode="MarkdownV2"
    )


# ======================== УПРАВЛЕНИЕ ДОСТУПОМ ========================

@admin_router.callback_query(F.data == "admin_access")
async def cb_admin_access(call: CallbackQuery, user_role: UserRole, state: FSMContext):
    if user_role != UserRole.ADMIN:
        await call.answer("⛔ Изменять роли может только Администратор", show_alert=True)
        return
    await state.set_state(ManageRoleFSM.target_telegram_id)

    keyboard = [[InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_manage_role")]]

    await call.message.edit_text(
        "🔐 Введите *Telegram ID* пользователя для изменения его роли:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
        parse_mode="MarkdownV2"
    )


@admin_router.callback_query(F.data == "cancel_manage_role")
async def cancel_manage_role(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(
        "❌ Изменение роли отменено",
        reply_markup=get_admin_menu_kb(),
        parse_mode="MarkdownV2"
    )


@admin_router.message(ManageRoleFSM.target_telegram_id)
async def process_target_role_id(message: Message, state: FSMContext, session: AsyncSession):
    if not message.text.isdigit():
        await message.answer("⚠️ Введите корректный Telegram ID", parse_mode="MarkdownV2")
        return
    tg_id = int(message.text)
    res = await session.execute(select(User).where(User.telegram_id == tg_id))
    user = res.scalars().first()
    if not user:
        await message.answer("❌ Пользователь с таким Telegram ID не зарегистрирован в боте", parse_mode="MarkdownV2")
        return
    await state.update_data(target_user_id=user.id)
    await state.set_state(ManageRoleFSM.select_role)
    await message.answer(
        f"👤 *ФИО:* {escape_md(user.fio)}\n"
        f"*Текущая роль:* `{escape_md_code(get_role_label(user.role))}`\n\n"
        f"Выберите новую роль:",
        reply_markup=get_roles_select_kb(),
        parse_mode="MarkdownV2"
    )


async def sync_barber_profile_for_role(session: AsyncSession, user: User, new_role: UserRole) -> str:
    res = await session.execute(select(Barber).where(Barber.user_id == user.id))
    barber = res.scalars().first()

    if new_role == UserRole.BARBER:
        if barber:
            if not barber.is_active:
                barber.is_active = True
                return "\n♻️ Профиль мастера снова активирован\\."
            return ""
        session.add(Barber(user_id=user.id, name=user.fio, specialization=None, is_active=True))
        return "\n💈 Создан базовый профиль мастера \\(заполните специализацию и услуги в разделе «Управление сотрудниками»\\)\\."

    if barber and barber.is_active:
        barber.is_active = False
        return "\n🚫 Профиль мастера деактивирован и скрыт из списка мастеров\\."
    return ""


@admin_router.callback_query(ManageRoleFSM.select_role, F.data.startswith("set_role_"))
async def process_set_role(call: CallbackQuery, state: FSMContext, session: AsyncSession):
    new_role_str = call.data.replace("set_role_", "")
    data = await state.get_data()
    res = await session.execute(select(User).where(User.id == data["target_user_id"]))
    user = res.scalars().first()
    if user:
        new_role = UserRole(new_role_str)
        note = await sync_barber_profile_for_role(session, user, new_role)
        user.role = new_role
        await session.commit()

        role_label = get_role_label(new_role)
        await call.message.edit_text(
            f"✅ Роль пользователя *{escape_md(user.fio)}* изменена на *{escape_md(role_label)}*{note}",
            reply_markup=get_admin_menu_kb(),
            parse_mode="MarkdownV2"
        )
    else:
        await call.message.edit_text("❌ Ошибка при обновлении пользователя", parse_mode="MarkdownV2")
    await state.clear()


@admin_router.callback_query(F.data == "admin_schedule")
async def cb_admin_schedule(call: CallbackQuery, user_role: UserRole):
    if user_role not in [UserRole.ADMIN]:
        await call.answer("⛔ Доступ ограничен", show_alert=True)
        return

    await call.message.edit_text(
        "📅 *Расписание*\n\nУправляйте расписанием через меню Управление сотрудниками",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="◀️ Назад", callback_data="admin_menu")]
        ]),
        parse_mode="MarkdownV2"
    )
    await call.answer()