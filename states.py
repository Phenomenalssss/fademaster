from aiogram.fsm.state import State, StatesGroup

class BookingFSM(StatesGroup):
    choosing_service = State()
    choosing_barber = State()
    choosing_date = State()
    choosing_time = State()
    choosing_target = State()
    entering_name = State()
    entering_phone = State()
    entering_email = State()
    confirm_booking = State()

class AddServiceFSM(StatesGroup):
    name = State()
    description = State()
    price = State()
    duration = State()
    confirm = State()


class AddBarberFSM(StatesGroup):
    telegram_id = State()
    name = State()
    specialization = State()
    services = State()
    confirm = State()


class EditBarberFSM(StatesGroup):
    waiting_value = State()


class EditServiceFSM(StatesGroup):
    waiting_value = State()


class ManageRoleFSM(StatesGroup):
    target_telegram_id = State()
    select_role = State()


class ScheduleFSM(StatesGroup):
    select_barber = State()
    select_period = State()
    select_date = State()
    enter_start_time = State()
    enter_end_time = State()
    confirm = State()


class ProfileFSM(StatesGroup):
    editing_value = State()


class ReviewFSM(StatesGroup):
    waiting_comment = State()