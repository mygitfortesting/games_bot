"""Хендлеры игры «🪞 Эхо-механизм»."""

from dataclasses import asdict

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext

from games.common import run_with_status, safe_html_with_code
from games.echo.ai import EchoRound, generate_echo_round
from games.echo.keyboards import (
    EchoCallback,
    EchoCb,
    echo_round_kb,
    lab_echo_answer_keyboard,
)
from services.ai_client import format_model_footer

echo_router = Router(name="echo")


# Показ правил игры: редактируем текущее сообщение, а не шлём новое.
@echo_router.callback_query(F.data == EchoCb.RULES)
async def rule_echo(callback: types.CallbackQuery) -> None:
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return
    await callback.message.edit_text(
        "🪞 <b>Правила и механика игры «Эхо»</b>\n\n"
        "1. <b>Кейс персонажа:</b> ИИ придумывает одного героя и 4 его жизненные реплики "
        "из разных ситуаций (работа, семья, друзья, быт).\n"
        "2. <b>Поиск паттерна:</b> все 4 фразы маскируются под логику или обстоятельства, "
        "но за ними стоит <b>один общий психологический механизм</b>.\n"
        "3. <b>Выбор хода:</b> изучи 4 варианта ответа и нажми кнопку с номером "
        "(<b>1–4</b>), который точнее всего бьёт в корень сценария.\n"
        "4. <b>Супервизия:</b> после выбора бот откроет разбор — как этот механизм "
        "проявился в каждой реплике и почему остальные варианты были ловушками.",
        reply_markup=echo_round_kb(),
        parse_mode="HTML",
    )


# Хендлер старта игры «ЭХО»: генерируем раунд и складываем его в FSM-хранилище.
@echo_router.callback_query(F.data == EchoCb.START)
async def start_echo(callback: types.CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    status_message = await callback.message.answer("⏳ Генерирую кейс...")
    round_data: EchoRound = await run_with_status(status_message, generate_echo_round)

    # Сохраняем раунд в память пользователя, чтобы потом проверить ответ
    await state.update_data(echo_round=asdict(round_data))

    phrases_text = "\n".join(
        f"{num}. «{safe_html_with_code(phrase)}»"
        for num, phrase in enumerate(round_data.phrases, start=1)
    )
    options_text = "\n".join(
        f"<b>{num}.</b> {safe_html_with_code(option)}"
        for num, option in enumerate(round_data.options, start=1)
    )
    await callback.message.answer(
        f"🪞 <b>Эхо — найди повторяющийся механизм</b>\n\n"
        f"<b>Высказывания персонажа:</b>\n{phrases_text}\n\n"
        f"<b>Варианты ответа:</b>\n{options_text}\n\n"
        f"<i>Выбери номер правильного механизма:</i>"
        f"{format_model_footer(round_data.model_name)}",
        reply_markup=lab_echo_answer_keyboard(round_data.options),
        parse_mode="HTML",
    )


# Проверка ответа: CallbackData-фильтр сам распаковывает номер выбранного варианта.
@echo_router.callback_query(EchoCallback.filter())
async def check_echo_answer(
    callback: types.CallbackQuery,
    callback_data: EchoCallback,
    state: FSMContext,
) -> None:
    await callback.answer()
    if not isinstance(callback.message, types.Message):
        return

    data = await state.get_data()
    round_data: dict | None = data.get("echo_round")
    if not round_data:
        # Раунд не найден: пользователь перезапустил бота или FSM был очищен.
        await callback.message.answer(
            "Раунд устарел. Нажми «Сгенерировать высказывания», чтобы начать заново.",
            reply_markup=echo_round_kb(),
        )
        return

    options: list[str] = round_data["options"]
    correct_index: int = round_data["correct_index"]
    if not 0 <= callback_data.choice < len(options):
        # Кнопка от старого раунда: варианта под таким номером уже нет.
        await callback.message.answer(
            "Этого варианта больше нет. Нажми «Сгенерировать высказывания», "
            "чтобы начать новый раунд.",
            reply_markup=echo_round_kb(),
        )
        return
    chosen_text = options[callback_data.choice]
    correct_text = options[correct_index]

    if callback_data.choice == correct_index:
        header = "✅ <b>Верно! Ты точно поймала механизм.</b>"
    else:
        header = "❌ <b>Не совсем!</b>"

    await callback.message.answer(
        f"{header}\n\n"
        f"Твой выбор: <i>{safe_html_with_code(chosen_text)}</i>\n"
        f"Правильный ответ: <b>{safe_html_with_code(correct_text)}</b>\n\n"
        f"💡 <b>Разбор:</b>\n{safe_html_with_code(round_data['explanation'])}"
        f"{format_model_footer(str(round_data.get('model_name', '')))}",
        reply_markup=echo_round_kb(),
        parse_mode="HTML",
    )
