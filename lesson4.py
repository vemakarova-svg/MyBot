import os
import json
import random

import urllib.request                      # ← НОВОЕ (шаг 1)
import xml.etree.ElementTree as ET         # ← НОВОЕ (шаг 1)

import vk_api
from dotenv import load_dotenv
from vk_api.bot_longpoll import VkBotLongPoll, VkBotEventType
from vk_api.keyboard import VkKeyboard, VkKeyboardColor

load_dotenv()

TOKEN = os.getenv("VK_GROUP_TOKEN")
GROUP_ID = int(os.getenv("VK_GROUP_ID", 0))

CBR_URL = "https://www.cbr.ru/scripts/XML_daily.asp"   # ← НОВОЕ (шаг 2)


def make_keyboard():
    keyboard = VkKeyboard(one_time=False, inline=False)
    keyboard.add_button(
        "Профиль",
        color=VkKeyboardColor.PRIMARY,
        payload={"cmd": "profile"},
    )
    keyboard.add_button(
        "Курсы",
        color=VkKeyboardColor.POSITIVE,
        payload={"cmd": "rates"},
    )
    keyboard.add_line()
    keyboard.add_button(
        "Задания",
        color=VkKeyboardColor.SECONDARY,
        payload={"cmd": "tasks"},
    )
    keyboard.add_button(
        "Помощь",
        color=VkKeyboardColor.NEGATIVE,
        payload={"cmd": "help"},
    )
    return keyboard.get_keyboard()


def load_rates():                          # ← НОВОЕ (шаг 3)
    with urllib.request.urlopen(CBR_URL, timeout=10) as response:   # ← НОВОЕ (шаг 3)
        xml_data = response.read()         # ← НОВОЕ (шаг 3)

    root = ET.fromstring(xml_data)         # ← НОВОЕ (шаг 4)
    rates = {}                             # ← НОВОЕ (шаг 4)

    for valute in root.findall("Valute"):  # ← НОВОЕ (шаг 5)
        code = valute.findtext("CharCode") # ← НОВОЕ (шаг 5)
        name = valute.findtext("Name")     # ← НОВОЕ (шаг 5)
        nominal = valute.findtext("Nominal")  # ← НОВОЕ (шаг 5)
        value = valute.findtext("Value")   # ← НОВОЕ (шаг 5)
        rates[code] = f"{nominal} {name}: {value} руб."   # ← НОВОЕ (шаг 5)

    return rates                           # ← НОВОЕ (шаг 5)


def send_message(vk, peer_id, text, keyboard=None):
    params = {
        "peer_id": peer_id,
        "message": text,
        "random_id": random.randint(1, 2_147_483_647),
    }
    if keyboard:
        params["keyboard"] = keyboard
    vk.messages.send(**params)


def get_command(message):
    payload = message.get("payload")
    if payload:
        return json.loads(payload).get("cmd", "")
    return message.get("text", "").strip().lower()


ANSWERS = {
    "profile": "Профиль появится позже. Сейчас вы тестировщик бота.",
    "tasks": "Задание: добавьте еще одну кнопку.",
    "help": "Нажимайте кнопки или пишите: помощь.",
}


def main():
    if not TOKEN or not GROUP_ID:
        raise RuntimeError("заполните VK_GROUP_TOKEN и VK_GROUP_ID в .env")

    vk_session = vk_api.VkApi(token=TOKEN)
    vk = vk_session.get_api()
    longpoll = VkBotLongPoll(vk_session, GROUP_ID)

    print("Бот запущен")

    for event in longpoll.listen():
        if event.type != VkBotEventType.MESSAGE_NEW:
            continue

        message = event.object.message
        peer_id = message["peer_id"]

        command = get_command(message)

        if command in ("rates", "usd", "eur", "cny"):        # ← НОВОЕ (шаг 6)
            try:                                             # ← НОВОЕ (шаг 6)
                rates = load_rates()                         # ← НОВОЕ (шаг 6)

                if command == "rates":                       # ← НОВОЕ (шаг 7)
                    answer = (                               # ← НОВОЕ (шаг 7)
                            rates["USD"] + "\n" +                # ← НОВОЕ (шаг 7)
                            rates["EUR"] + "\n" +                # ← НОВОЕ (шаг 7)
                            rates["CNY"]                         # ← НОВОЕ (шаг 7)
                    )
                else:                                        # ← НОВОЕ (шаг 7)
                    answer = rates[command.upper()]          # ← НОВОЕ (шаг 7)

            except Exception as error:                       # ← НОВОЕ (шаг 6)
                answer = f"Не удалось получить курс: {error}" # ← НОВОЕ (шаг 6)
        else:                                                # ← НОВОЕ (шаг 6)
            answer = ANSWERS.get(command, "Напишите USD, EUR или CNY.")  # ← НОВОЕ (шаг 6)

        send_message(vk, peer_id, answer, keyboard=make_keyboard())


if __name__ == "__main__":
    main()
